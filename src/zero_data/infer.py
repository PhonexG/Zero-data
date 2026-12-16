"""Pure offline schema inference from CSV, TSV, JSONL, Parquet and SQL DDL."""

from __future__ import annotations

import base64
import binascii
import csv
import io
import json
import math
import re
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
from scipy import stats as sp_stats

from zero_data.schema import DISTRIBUTIONS, normalize_config

MAX_INFER_BYTES = 2 * 1024 * 1024
MAX_PROFILE_ROWS = 5000
MAX_COLUMNS = 128
RESERVED_TABLE_NAMES = {"schema", "manifest", "load"}
NULL_TOKENS = {"", "null", "none", "na", "n/a", "nan", "nil", "\\n"}

_UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_URL_RE = re.compile(r"^https?://[^\s]+$", re.IGNORECASE)
_IPV4_RE = re.compile(r"^(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)$")
_PHONE_RE = re.compile(r"^\+?[0-9][0-9\s\-().]{6,18}[0-9]$")
_INT_RE = re.compile(r"^[+-]?\d+$")
_DATE_HINT_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}"
    r"(?:[T\s]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?$"
)


def _sanitize_identifier(
    raw: str,
    *,
    fallback_prefix: str = "col",
    used: set[str] | None = None,
    reserved: set[str] | None = None,
) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_]+", "_", raw.strip().lower())
    cleaned = re.sub(r"_+", "_", cleaned).strip("_")
    if not cleaned or cleaned[0].isdigit():
        cleaned = f"{fallback_prefix}_{cleaned}" if cleaned else fallback_prefix
    cleaned = cleaned[:58]
    if reserved and cleaned in reserved:
        cleaned = f"{cleaned}_data"
    candidate = cleaned
    suffix = 2
    while used is not None and candidate in used:
        candidate = f"{cleaned}_{suffix}"
        suffix += 1
    if used is not None:
        used.add(candidate)
    return candidate


def _is_null(value: Any, *, string_source: bool = False) -> bool:
    if value is None:
        return True
    if isinstance(value, (float, np.floating)) and not math.isfinite(float(value)):
        return True
    if isinstance(value, str):
        stripped = value.strip()
        if string_source:
            return stripped.lower() in NULL_TOKENS
        return stripped == ""
    return False


def _parse_iso_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo is not None else value.replace(tzinfo=UTC)
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not _DATE_HINT_RE.match(text):
        return None
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)
    except ValueError:
        return None


def _parse_number(value: Any) -> tuple[bool, float, bool]:
    """Return (ok, float_value, is_integer_like)."""
    if isinstance(value, bool):
        return False, 0.0, False
    if isinstance(value, (int, np.integer)):
        iv = int(value)
        return -(2**62) <= iv <= 2**62, float(iv), True
    if isinstance(value, (float, np.floating)):
        fv = float(value)
        if not math.isfinite(fv):
            return False, 0.0, False
        return True, fv, False
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return False, 0.0, False
        if _INT_RE.match(text):
            try:
                iv = int(text)
            except ValueError:
                return False, 0.0, False
            return -(2**62) <= iv <= 2**62, float(iv), True
        try:
            fv = float(text)
        except ValueError:
            return False, 0.0, False
        if not math.isfinite(fv):
            return False, 0.0, False
        return True, fv, False
    return False, 0.0, False


def _fit_numeric_distribution(arr: np.ndarray, *, is_int: bool) -> tuple[str, dict[str, Any]]:
    """Select best-fit distribution among normal/lognormal/uniform/poisson/exponential."""
    n = len(arr)
    lo = float(np.min(arr))
    hi = float(np.max(arr))
    if n == 1 or hi - lo <= 1e-12:
        val: int | float = int(round(lo)) if is_int else round(lo, 6)
        return "constant", {"value": val}

    mean = float(np.mean(arr))
    std = float(np.std(arr, ddof=1)) if n > 1 else 0.0
    candidates: list[tuple[float, str, dict[str, Any]]] = []

    # Uniform
    u_stat = float(
        sp_stats.kstest(arr, sp_stats.uniform(loc=lo, scale=max(hi - lo, 1e-9)).cdf).statistic
    )
    if is_int:
        u_params: dict[str, Any] = {"min": int(round(lo)), "max": int(round(hi))}
    else:
        u_params = {"min": round(lo, 4), "max": round(hi, 4), "precision": 4}
    candidates.append((u_stat, "uniform", u_params))

    # Normal
    if std > 1e-9:
        n_stat = float(sp_stats.kstest(arr, sp_stats.norm(loc=mean, scale=std).cdf).statistic)
        n_params: dict[str, Any] = {"mean": round(mean, 4), "std_dev": round(std, 4)}
        if not is_int:
            n_params["precision"] = 4
        candidates.append((n_stat, "normal", n_params))

    # Lognormal (strictly positive)
    if lo > 0:
        log_arr = np.log(arr)
        lmu = float(np.mean(log_arr))
        lsd = float(np.std(log_arr, ddof=1)) if n > 1 else 0.0
        if lsd > 1e-9 and math.isfinite(lmu) and math.isfinite(lsd) and abs(lmu) < 50:
            ln_stat = float(
                sp_stats.kstest(arr, sp_stats.lognorm(s=lsd, scale=math.exp(lmu)).cdf).statistic
            )
            ln_params: dict[str, Any] = {"mean": round(lmu, 4), "std_dev": round(lsd, 4)}
            if not is_int:
                ln_params["precision"] = 4
            candidates.append((ln_stat, "lognormal", ln_params))

    # Exponential (non-negative)
    if lo >= 0 and mean > 1e-9:
        e_stat = float(sp_stats.kstest(arr, sp_stats.expon(scale=mean).cdf).statistic)
        e_params: dict[str, Any] = {"scale": round(mean, 4)}
        if not is_int:
            e_params["precision"] = 4
        candidates.append((e_stat, "exponential", e_params))

    # Poisson (non-negative integers)
    if is_int and lo >= 0 and mean > 1e-9 and mean < 1_000_000:
        sorted_arr = np.sort(arr)
        ecdf = np.arange(1, n + 1, dtype=np.float64) / n
        tcdf = sp_stats.poisson.cdf(sorted_arr, mean)
        p_stat = float(np.max(np.abs(ecdf - tcdf)))
        candidates.append((p_stat, "poisson", {"lam": round(mean, 4)}))

    candidates.sort(key=lambda item: item[0])
    _, best_gen, best_params = candidates[0]
    return best_gen, best_params


def _infer_mask(values: list[str]) -> str | None:
    """Infer a Zero-Data mask pattern (#, ?, A, *) for fixed-width structured strings."""
    if len(values) < 3:
        return None
    length = len(values[0])
    if not 3 <= length <= 48 or any(len(v) != length for v in values):
        return None
    mask_chars: list[str] = []
    has_wildcard = False
    has_literal = False
    for pos in range(length):
        chars = {v[pos] for v in values}
        if len(chars) == 1:
            ch = next(iter(chars))
            if ch in {"#", "?", "A", "*", "\\"}:
                mask_chars.append("\\" + ch)
            else:
                mask_chars.append(ch)
            has_literal = True
        elif all("0" <= c <= "9" for c in chars):
            mask_chars.append("#")
            has_wildcard = True
        elif all("A" <= c <= "Z" for c in chars):
            mask_chars.append("A")
            has_wildcard = True
        elif all("a" <= c <= "z" for c in chars):
            mask_chars.append("?")
            has_wildcard = True
        elif all(("a" <= c <= "z") or ("0" <= c <= "9") for c in chars):
            mask_chars.append("*")
            has_wildcard = True
        else:
            return None
    if not has_wildcard:
        return None
    # Generalize constant digits adjacent to '#' wildcards (e.g. US-10## -> US-####)
    changed = True
    while changed:
        changed = False
        for idx, token in enumerate(mask_chars):
            if len(token) == 1 and "0" <= token <= "9":
                left_hash = idx > 0 and mask_chars[idx - 1] == "#"
                right_hash = idx + 1 < len(mask_chars) and mask_chars[idx + 1] == "#"
                if left_hash or right_hash:
                    mask_chars[idx] = "#"
                    changed = True
    if not has_literal and len(set(values)) <= 20:
        return None
    return "".join(mask_chars)


def _infer_correlations(
    numeric_series: dict[str, list[float | None]],
    dist_fields: set[str],
) -> list[dict[str, Any]]:
    """Compute significant pairwise Pearson correlations (|r| >= 0.35), PSD-safe."""
    names = [name for name in numeric_series if name in dist_fields]
    if len(names) < 2:
        return []
    candidates: list[tuple[float, str, str, float]] = []
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            f1, f2 = names[i], names[j]
            pairs = [
                (a, b)
                for a, b in zip(numeric_series[f1], numeric_series[f2], strict=True)
                if a is not None and b is not None and math.isfinite(a) and math.isfinite(b)
            ]
            if len(pairs) < 5:
                continue
            x = np.asarray([p[0] for p in pairs], dtype=np.float64)
            y = np.asarray([p[1] for p in pairs], dtype=np.float64)
            if float(np.std(x)) <= 1e-12 or float(np.std(y)) <= 1e-12:
                continue
            r = float(np.corrcoef(x, y)[0, 1])
            if math.isfinite(r) and abs(r) >= 0.35:
                coef = round(max(-0.95, min(0.95, r)), 4)
                candidates.append((abs(coef), f1, f2, coef))
    if not candidates:
        return []
    candidates.sort(key=lambda item: item[0], reverse=True)
    accepted: list[dict[str, Any]] = []
    for _mag, f1, f2, coef in candidates:
        trial = [*accepted, {"field1": f1, "field2": f2, "coefficient": coef}]
        used_names = sorted({p[k] for p in trial for k in ("field1", "field2")})
        mat = np.eye(len(used_names), dtype=np.float64)
        for p in trial:
            a, b = used_names.index(p["field1"]), used_names.index(p["field2"])
            mat[a, b] = mat[b, a] = p["coefficient"]
        if float(np.linalg.eigvalsh(mat).min()) >= 1e-6:
            accepted.append({"field1": f1, "field2": f2, "coefficient": coef})
    return accepted


def _profile_tabular(
    table_name: str,
    columns: list[tuple[str, list[Any]]],
    *,
    string_source: bool,
) -> tuple[dict[str, Any], dict[str, Any]]:
    if not columns:
        raise ValueError("No columns found in input data")
    n_rows = len(columns[0][1])
    if n_rows == 0:
        raise ValueError("Input dataset contains zero rows")

    used_cols: set[str] = set()
    fields: list[dict[str, Any]] = []
    numeric_series: dict[str, list[float | None]] = {}
    dist_fields: set[str] = set()
    pii_redacted: list[str] = []

    for raw_name, raw_vals in columns[:MAX_COLUMNS]:
        col_name = _sanitize_identifier(raw_name, fallback_prefix="col", used=used_cols)
        null_mask = [_is_null(v, string_source=string_source) for v in raw_vals]
        null_count = sum(null_mask)
        null_prob = round(null_count / n_rows, 4)
        non_null = [v for v, is_n in zip(raw_vals, null_mask, strict=True) if not is_n]

        field: dict[str, Any] = {"name": col_name}
        is_pk = False

        if not non_null:
            field.update(
                type="string",
                generator="text",
                params={"semantic_type": "alphanumeric", "min_length": 4, "max_length": 12},
            )
        elif any(isinstance(v, (dict, list)) for v in non_null):
            field.update(type="json", generator="constant", params={"value": {}})
            pii_redacted.append(col_name)
        elif all(isinstance(v, bool) for v in non_null) or (
            string_source
            and all(
                isinstance(v, str) and v.strip().lower() in {"true", "false"} for v in non_null
            )
        ):
            true_count = sum(
                (v is True) or (isinstance(v, str) and v.strip().lower() == "true")
                for v in non_null
            )
            field.update(
                type="boolean",
                generator="boolean",
                params={"true_probability": round(true_count / len(non_null), 4)},
            )
        elif all(isinstance(v, str) and _UUID_RE.match(v.strip()) for v in non_null):
            distinct_cnt = len({v.strip().lower() for v in non_null})
            is_pk = (
                col_name in {"id", "_id"} and null_count == 0 and distinct_cnt == len(non_null)
            )
            field.update(type="uuid", generator="uuid", params={})
        else:
            parsed_dts = [_parse_iso_datetime(v) for v in non_null]
            if all(dt is not None for dt in parsed_dts):
                dts = [dt for dt in parsed_dts if dt is not None]
                lo_dt, hi_dt = min(dts), max(dts)
                if lo_dt >= hi_dt:
                    hi_dt = lo_dt + timedelta(days=1)
                field.update(
                    type="datetime",
                    generator="datetime",
                    params={
                        "start": lo_dt.isoformat().replace("+00:00", "Z"),
                        "end": hi_dt.isoformat().replace("+00:00", "Z"),
                    },
                )
            else:
                parsed_nums = [_parse_number(v) for v in non_null]
                if all(ok for ok, _fv, _ii in parsed_nums):
                    is_int = all(ii for _ok, _fv, ii in parsed_nums)
                    arr = np.asarray([fv for _ok, fv, _ii in parsed_nums], dtype=np.float64)
                    # Check monotonic integer sequence
                    is_seq = False
                    seq_start = 1
                    seq_step = 1
                    if is_int and null_count == 0 and len(arr) >= 2:
                        int_arr = np.rint(arr).astype(np.int64)
                        diffs = np.diff(int_arr)
                        if (
                            np.all(diffs == diffs[0])
                            and diffs[0] != 0
                            and -(2**31) <= int(diffs[0]) <= 2**31
                            and -(2**62) <= int(int_arr[0]) <= 2**62
                        ):
                            is_seq = True
                            seq_start = int(int_arr[0])
                            seq_step = int(diffs[0])
                    if is_seq:
                        is_pk = col_name in {"id", "_id"}
                        field.update(
                            type="integer",
                            generator="sequence",
                            params={"start": seq_start, "step": seq_step},
                        )
                    else:
                        gen_name, gen_params = _fit_numeric_distribution(arr, is_int=is_int)
                        field.update(
                            type="integer" if is_int else "float",
                            generator=gen_name,
                            params=gen_params,
                        )
                        if gen_name in DISTRIBUTIONS:
                            dist_fields.add(col_name)
                            series: list[float | None] = []
                            for v, is_n in zip(raw_vals, null_mask, strict=True):
                                if is_n:
                                    series.append(None)
                                else:
                                    ok, fv, _ = _parse_number(v)
                                    series.append(fv if ok else None)
                            numeric_series[col_name] = series
                else:
                    # String profiler — never copy raw high-cardinality text or PII
                    str_vals = [str(v).strip() for v in non_null]
                    total_s = len(str_vals)
                    email_ratio = sum(bool(_EMAIL_RE.match(s)) for s in str_vals) / total_s
                    url_ratio = sum(bool(_URL_RE.match(s)) for s in str_vals) / total_s
                    ipv4_ratio = sum(bool(_IPV4_RE.match(s)) for s in str_vals) / total_s
                    phone_ratio = (
                        sum(
                            bool(_PHONE_RE.match(s)) and any(c in "+-() " for c in s)
                            for s in str_vals
                        )
                        / total_s
                    )
                    if email_ratio >= 0.9:
                        field.update(
                            type="string",
                            generator="text",
                            params={"semantic_type": "email", "domain": "example.test"},
                        )
                        pii_redacted.append(col_name)
                    elif url_ratio >= 0.9:
                        field.update(
                            type="string",
                            generator="text",
                            params={"semantic_type": "url", "domain": "example.test"},
                        )
                        pii_redacted.append(col_name)
                    elif ipv4_ratio >= 0.9:
                        field.update(
                            type="string",
                            generator="text",
                            params={"semantic_type": "ipv4"},
                        )
                        pii_redacted.append(col_name)
                    elif phone_ratio >= 0.9:
                        field.update(
                            type="string",
                            generator="text",
                            params={"semantic_type": "phone"},
                        )
                        pii_redacted.append(col_name)
                    else:
                        counts = Counter(str_vals)
                        distinct = len(counts)
                        inferred_mask = _infer_mask(str_vals)
                        # Only copy low-cardinality categorical labels (<=20 distinct,
                        # and not all-unique PII rows on samples >= 6).
                        allow_choice = (
                            1 <= distinct <= 20
                            and all(len(k) <= 256 for k in counts)
                            and not (distinct == total_s and total_s >= 6)
                            and not (distinct == total_s and inferred_mask is not None)
                        )
                        if allow_choice:
                            ordered = counts.most_common(20)
                            field.update(
                                type="string",
                                generator="choice",
                                params={
                                    "choices": [k for k, _ in ordered],
                                    "weights": [round(c / total_s, 4) for _, c in ordered],
                                },
                            )
                        elif inferred_mask is not None:
                            field.update(
                                type="string",
                                generator="text",
                                params={"semantic_type": "mask", "mask": inferred_mask},
                            )
                            pii_redacted.append(col_name)
                        else:
                            lengths = [len(s) for s in str_vals]
                            lo_len = max(1, min(lengths))
                            hi_len = min(2000, max(lo_len, max(lengths)))
                            field.update(
                                type="string",
                                generator="text",
                                params={
                                    "semantic_type": "alphanumeric",
                                    "min_length": lo_len,
                                    "max_length": hi_len,
                                },
                            )
                            pii_redacted.append(col_name)

        if is_pk:
            field["primary_key"] = True
        elif null_prob > 0:
            field["edge_cases"] = {"null_probability": null_prob}
        fields.append(field)

    correlations = _infer_correlations(numeric_series, dist_fields)
    table: dict[str, Any] = {
        "name": table_name,
        "rows_count": max(100, min(100_000, n_rows)),
        "fields": fields,
    }
    if correlations:
        table["correlations"] = correlations
    summary = {
        "table": table_name,
        "rows_profiled": n_rows,
        "columns_count": len(fields),
        "correlations_found": len(correlations),
        "pii_redacted_columns": pii_redacted,
    }
    return table, summary


def _split_sql_items(body: str) -> list[str]:
    items: list[str] = []
    buf: list[str] = []
    depth = 0
    quote: str | None = None
    for ch in body:
        if quote is not None:
            buf.append(ch)
            if ch == quote:
                quote = None
            continue
        if ch in {"'", '"', "`"}:
            quote = ch
            buf.append(ch)
        elif ch == "(":
            depth += 1
            buf.append(ch)
        elif ch == ")":
            depth = max(0, depth - 1)
            buf.append(ch)
        elif ch == "," and depth == 0:
            part = "".join(buf).strip()
            if part:
                items.append(part)
            buf = []
        else:
            buf.append(ch)
    tail = "".join(buf).strip()
    if tail:
        items.append(tail)
    return items


def _strip_sql_ident(raw: str) -> str:
    raw = raw.strip()
    if "." in raw:
        raw = raw.split(".")[-1]
    return raw.strip('"`[]')


def _sql_type_to_zdg(sql_type: str) -> str:
    t = sql_type.upper().strip()
    base = t.split("(")[0].strip()
    if base in {
        "INT",
        "INTEGER",
        "BIGINT",
        "SMALLINT",
        "TINYINT",
        "SERIAL",
        "BIGSERIAL",
        "INT4",
        "INT8",
        "INT2",
    }:
        return "integer"
    if base in {"FLOAT", "DOUBLE", "REAL", "FLOAT4", "FLOAT8"} or t.startswith(
        "DOUBLE PRECISION"
    ):
        return "float"
    if base in {"DECIMAL", "NUMERIC", "MONEY"}:
        return "decimal"
    if base in {"BOOL", "BOOLEAN"}:
        return "boolean"
    if base == "UUID":
        return "uuid"
    if base in {"TIMESTAMP", "TIMESTAMPTZ", "DATETIME", "DATE"} or t.startswith("TIMESTAMP"):
        return "datetime"
    if base in {"JSON", "JSONB"}:
        return "json"
    return "string"


def _infer_from_sql(text: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    cleaned = re.sub(r"/\*.*?\*/", " ", text, flags=re.DOTALL)
    cleaned = re.sub(r"--[^\n]*", " ", cleaned)
    header_re = re.compile(
        r"CREATE\s+(?:TEMP(?:ORARY)?\s+)?TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?"
        r"([\"`\[]?[\w.]+[\"`\]]?)\s*\(",
        re.IGNORECASE,
    )
    used_tables: set[str] = set()
    parsed_tables: list[dict[str, Any]] = []
    fk_links: list[tuple[str, str, str, str, bool]] = []

    pos = 0
    while match := header_re.search(cleaned, pos):
        raw_tname = _strip_sql_ident(match.group(1))
        tname = _sanitize_identifier(
            raw_tname, fallback_prefix="table", used=used_tables, reserved=RESERVED_TABLE_NAMES
        )
        start = match.end()
        depth = 1
        quote: str | None = None
        i = start
        while i < len(cleaned) and depth > 0:
            ch = cleaned[i]
            if quote is not None:
                if ch == quote:
                    quote = None
            elif ch in {"'", '"', "`"}:
                quote = ch
            elif ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
            i += 1
        body = cleaned[start : i - 1]
        pos = i

        items = _split_sql_items(body)
        used_cols: set[str] = set()
        col_defs: list[dict[str, Any]] = []
        table_pks: set[str] = set()
        for item in items:
            upper = item.upper().lstrip()
            if upper.startswith("CONSTRAINT "):
                # Strip CONSTRAINT <name>
                parts = item.split(None, 2)
                item = parts[2] if len(parts) >= 3 else item
                upper = item.upper().lstrip()
            if upper.startswith("PRIMARY KEY"):
                pk_m = re.search(r"\(([^)]+)\)", item)
                if pk_m:
                    for col in pk_m.group(1).split(","):
                        table_pks.add(_sanitize_identifier(_strip_sql_ident(col)))
                continue
            if upper.startswith("FOREIGN KEY"):
                fk_m = re.search(
                    r"FOREIGN\s+KEY\s*\(([^)]+)\)\s*REFERENCES\s+([\"`\[]?[\w.]+[\"`\]]?)\s*\(([^)]+)\)",
                    item,
                    re.IGNORECASE,
                )
                if fk_m:
                    src_col = _sanitize_identifier(
                        _strip_sql_ident(fk_m.group(1).split(",")[0])
                    )
                    ref_tbl = _sanitize_identifier(
                        _strip_sql_ident(fk_m.group(2)),
                        fallback_prefix="table",
                        reserved=RESERVED_TABLE_NAMES,
                    )
                    ref_col = _sanitize_identifier(
                        _strip_sql_ident(fk_m.group(3).split(",")[0])
                    )
                    fk_links.append((tname, src_col, ref_tbl, ref_col, False))
                continue
            if upper.startswith(("UNIQUE", "CHECK", "INDEX", "KEY ")):
                continue

            col_m = re.match(
                r"^([\"`\[]?[A-Za-z_][A-Za-z0-9_$]*[\"`\]]?)\s+([A-Za-z][A-Za-z0-9_]*(?:\s+PRECISION|\s+WITH\s+TIME\s+ZONE|\s+WITHOUT\s+TIME\s+ZONE)?(?:\s*\([^)]*\))?)(.*)$",
                item.strip(),
                re.IGNORECASE | re.DOTALL,
            )
            if not col_m:
                continue
            col_name = _sanitize_identifier(
                _strip_sql_ident(col_m.group(1)), fallback_prefix="col", used=used_cols
            )
            raw_type = col_m.group(2).strip()
            rest = col_m.group(3).strip()
            rest_upper = rest.upper()
            zdg_type = _sql_type_to_zdg(raw_type)
            is_pk = "PRIMARY KEY" in rest_upper
            not_null = "NOT NULL" in rest_upper or is_pk
            is_unique = "UNIQUE" in rest_upper

            ref_m = re.search(
                r"REFERENCES\s+([\"`\[]?[\w.]+[\"`\]]?)\s*(?:\(([^)]+)\))?",
                rest,
                re.IGNORECASE,
            )
            if ref_m:
                ref_tbl = _sanitize_identifier(
                    _strip_sql_ident(ref_m.group(1)),
                    fallback_prefix="table",
                    reserved=RESERVED_TABLE_NAMES,
                )
                ref_col = (
                    _sanitize_identifier(_strip_sql_ident(ref_m.group(2)))
                    if ref_m.group(2)
                    else "id"
                )
                fk_links.append((tname, col_name, ref_tbl, ref_col, is_unique))

            enum_choices: list[str] | None = None
            enum_m = re.search(r"ENUM\s*\(([^)]+)\)", raw_type, re.IGNORECASE)
            if enum_m:
                enum_choices = [
                    c.strip().strip("'\"")
                    for c in enum_m.group(1).split(",")
                    if c.strip().strip("'\"")
                ]
            else:
                chk_m = re.search(r"\bIN\s*\(([^)]+)\)", rest, re.IGNORECASE)
                if chk_m:
                    parsed_c = [
                        c.strip().strip("'\"")
                        for c in chk_m.group(1).split(",")
                        if c.strip().strip("'\"")
                    ]
                    if parsed_c and zdg_type == "string":
                        enum_choices = parsed_c

            col_defs.append(
                {
                    "name": col_name,
                    "type": zdg_type,
                    "primary_key": is_pk,
                    "not_null": not_null,
                    "enum_choices": enum_choices,
                }
            )

        for cd in col_defs:
            if cd["name"] in table_pks:
                cd["primary_key"] = True
                cd["not_null"] = True

        fields: list[dict[str, Any]] = []
        for cd in col_defs[:MAX_COLUMNS]:
            cname = cd["name"]
            ctype = cd["type"]
            field: dict[str, Any] = {"name": cname, "type": ctype}
            if cd["primary_key"]:
                field["primary_key"] = True
                if ctype == "integer":
                    field.update(generator="sequence", params={"start": 1})
                elif ctype == "uuid":
                    field.update(generator="uuid", params={})
                else:
                    field.update(type="string", generator="hash", params={"length": 16})
            elif cd["enum_choices"]:
                field.update(
                    type="string",
                    generator="choice",
                    params={"choices": cd["enum_choices"]},
                )
            elif ctype == "integer":
                field.update(generator="uniform", params={"min": 1, "max": 1000})
            elif ctype in {"float", "decimal"}:
                field.update(
                    generator="normal",
                    params={"mean": 100.0, "std_dev": 25.0, "precision": 2},
                )
            elif ctype == "boolean":
                field.update(generator="boolean", params={"true_probability": 0.5})
            elif ctype == "uuid":
                field.update(generator="uuid", params={})
            elif ctype == "datetime":
                field.update(
                    generator="datetime",
                    params={
                        "start": "2023-01-01T00:00:00Z",
                        "end": "2026-01-01T00:00:00Z",
                    },
                )
            elif ctype == "json":
                field.update(generator="constant", params={"value": {}})
            else:
                if "email" in cname:
                    field.update(
                        generator="text",
                        params={"semantic_type": "email", "domain": "example.test"},
                    )
                elif "phone" in cname or "mobile" in cname:
                    field.update(generator="text", params={"semantic_type": "phone"})
                elif "url" in cname or "website" in cname:
                    field.update(
                        generator="text",
                        params={"semantic_type": "url", "domain": "example.test"},
                    )
                elif cname in {"ip", "ip_address", "ipv4"}:
                    field.update(generator="text", params={"semantic_type": "ipv4"})
                elif "username" in cname:
                    field.update(generator="text", params={"semantic_type": "username"})
                else:
                    field.update(
                        generator="text",
                        params={
                            "semantic_type": "alphanumeric",
                            "min_length": 8,
                            "max_length": 20,
                        },
                    )
            if not cd["not_null"] and not cd["primary_key"]:
                field["edge_cases"] = {"null_probability": 0.05}
            fields.append(field)

        if fields:
            parsed_tables.append({"name": tname, "rows_count": 1000, "fields": fields})

    if not parsed_tables:
        raise ValueError("No valid CREATE TABLE statements found in SQL DDL")

    # Wire valid foreign keys (skipping self-cycles or missing parents)
    by_name = {t["name"]: t for t in parsed_tables}
    for child_tbl, child_col, parent_tbl, parent_col, is_unique in fk_links:
        if child_tbl == parent_tbl or child_tbl not in by_name or parent_tbl not in by_name:
            continue
        p_field = next(
            (f for f in by_name[parent_tbl]["fields"] if f["name"] == parent_col), None
        )
        c_field = next(
            (f for f in by_name[child_tbl]["fields"] if f["name"] == child_col), None
        )
        if (
            p_field
            and c_field
            and p_field.get("primary_key")
            and p_field["generator"] in {"sequence", "uuid", "objectid", "hash"}
            and p_field["type"] == c_field["type"]
            and not c_field.get("primary_key")
        ):
            fk_params: dict[str, Any] = {
                "parent_table": parent_tbl,
                "parent_field": parent_col,
            }
            if is_unique:
                fk_params["unique"] = True
            c_field["generator"] = "foreign_key"
            c_field["params"] = fk_params

    summary = {
        "source_format": "sql",
        "rows_profiled": 0,
        "tables": [
            {"table": t["name"], "columns_count": len(t["fields"])} for t in parsed_tables
        ],
        "columns_count": sum(len(t["fields"]) for t in parsed_tables),
        "correlations_found": 0,
        "pii_redacted_columns": [],
    }
    return parsed_tables, summary


def _load_delimited(text: str, delimiter: str) -> list[tuple[str, list[Any]]]:
    stream = io.StringIO(text.lstrip("\ufeff"))
    reader = csv.DictReader(stream, delimiter=delimiter)
    if not reader.fieldnames:
        raise ValueError("CSV/TSV file has no header row")
    headers = [h if h is not None else f"col_{i}" for i, h in enumerate(reader.fieldnames)]
    cols: dict[str, list[Any]] = {h: [] for h in headers}
    for row_idx, row in enumerate(reader):
        if row_idx >= MAX_PROFILE_ROWS:
            break
        for h in headers:
            cols[h].append(row.get(h))
    return [(h, cols[h]) for h in headers]


def _load_jsonl_or_json(text: str) -> list[tuple[str, list[Any]]]:
    stripped = text.strip()
    if not stripped:
        raise ValueError("Empty JSON/JSONL content")
    records: list[dict[str, Any]] = []
    if stripped.startswith("["):
        data = json.loads(stripped)
        if not isinstance(data, list) or not all(isinstance(r, dict) for r in data):
            raise ValueError("JSON array must contain object records")
        records = data[:MAX_PROFILE_ROWS]
    else:
        for line in stripped.splitlines():
            line = line.strip()
            if not line:
                continue
            obj = json.loads(line)
            if not isinstance(obj, dict):
                raise ValueError("Each JSONL line must be a JSON object")
            records.append(obj)
            if len(records) >= MAX_PROFILE_ROWS:
                break
    if not records:
        raise ValueError("No records found in JSON/JSONL input")
    headers: list[str] = []
    seen: set[str] = set()
    for rec in records:
        for k in rec:
            ks = str(k)
            if ks not in seen:
                seen.add(ks)
                headers.append(ks)
    return [(h, [rec.get(h) for rec in records]) for h in headers]


def _load_parquet(raw_bytes: bytes) -> list[tuple[str, list[Any]]]:
    try:
        import polars as pl

        frame = pl.read_parquet(io.BytesIO(raw_bytes)).head(MAX_PROFILE_ROWS)
        return [(name, frame[name].to_list()) for name in frame.columns]
    except ImportError:
        pass
    except Exception as exc:
        raise ValueError(f"Failed to read Parquet file: {exc}") from None
    try:
        import pyarrow.parquet as pq

        table = pq.read_table(io.BytesIO(raw_bytes)).slice(0, MAX_PROFILE_ROWS)
        return [(name, table[name].to_pylist()) for name in table.column_names]
    except ImportError:
        raise ValueError(
            "Parquet inference requires polars or pyarrow to be installed"
        ) from None
    except Exception as exc:
        raise ValueError(f"Failed to read Parquet file: {exc}") from None


def infer_schema(
    *,
    filename: str,
    content: str | None = None,
    content_base64: str | None = None,
    project_name: str | None = None,
) -> dict[str, Any]:
    """Infer a validated Zero-Data v2 schema offline from sample data or SQL DDL."""
    if content_base64 is not None:
        try:
            raw_bytes = base64.b64decode(content_base64, validate=True)
        except (ValueError, binascii.Error):
            raise ValueError("Invalid base64 content") from None
    elif content is not None:
        raw_bytes = content.encode("utf-8")
    else:
        raise ValueError("Provide either 'content' or 'content_base64'")

    if not raw_bytes:
        raise ValueError("Uploaded file is empty")
    if len(raw_bytes) > MAX_INFER_BYTES:
        raise ValueError("File exceeds the 2 MB offline inference limit")

    path = Path(filename or "sample.csv")
    ext = path.suffix.lower()
    stem = path.stem or "dataset"
    proj = _sanitize_identifier(
        project_name or stem, fallback_prefix="dataset", reserved=RESERVED_TABLE_NAMES
    )
    table_name = _sanitize_identifier(
        stem, fallback_prefix="records", reserved=RESERVED_TABLE_NAMES
    )

    source_format = ext.lstrip(".")
    is_parquet = ext in {".parquet", ".pq"} or raw_bytes[:4] == b"PAR1"

    if is_parquet:
        columns = _load_parquet(raw_bytes)
        table, tbl_summary = _profile_tabular(table_name, columns, string_source=False)
        tables = [table]
        output_format = "parquet"
        summary = {
            "source_format": "parquet",
            "rows_profiled": tbl_summary["rows_profiled"],
            "tables": [tbl_summary],
            "columns_count": tbl_summary["columns_count"],
            "correlations_found": tbl_summary["correlations_found"],
            "pii_redacted_columns": tbl_summary["pii_redacted_columns"],
        }
    else:
        try:
            text = raw_bytes.decode("utf-8")
        except UnicodeDecodeError:
            text = raw_bytes.decode("utf-8", errors="replace")

        if ext in {".sql", ".ddl"} or (
            ext not in {".csv", ".tsv", ".jsonl", ".ndjson", ".json"}
            and re.search(r"\bCREATE\s+(?:TEMP(?:ORARY)?\s+)?TABLE\b", text, re.IGNORECASE)
        ):
            tables, summary = _infer_from_sql(text)
            output_format = "sql"
        elif ext in {".jsonl", ".ndjson", ".json"} or (
            ext not in {".csv", ".tsv"} and text.lstrip().startswith(("{", "["))
        ):
            columns = _load_jsonl_or_json(text)
            table, tbl_summary = _profile_tabular(table_name, columns, string_source=False)
            tables = [table]
            output_format = "jsonl"
            summary = {
                "source_format": source_format or "jsonl",
                "rows_profiled": tbl_summary["rows_profiled"],
                "tables": [tbl_summary],
                "columns_count": tbl_summary["columns_count"],
                "correlations_found": tbl_summary["correlations_found"],
                "pii_redacted_columns": tbl_summary["pii_redacted_columns"],
            }
        elif ext == ".tsv":
            columns = _load_delimited(text, "\t")
            table, tbl_summary = _profile_tabular(table_name, columns, string_source=True)
            tables = [table]
            output_format = "tsv"
            summary = {
                "source_format": "tsv",
                "rows_profiled": tbl_summary["rows_profiled"],
                "tables": [tbl_summary],
                "columns_count": tbl_summary["columns_count"],
                "correlations_found": tbl_summary["correlations_found"],
                "pii_redacted_columns": tbl_summary["pii_redacted_columns"],
            }
        else:
            first_line = text.lstrip("\ufeff").splitlines()[0] if text.strip() else ""
            delimiter = (
                "\t"
                if ("\t" in first_line and "," not in first_line)
                else (";" if (";" in first_line and "," not in first_line) else ",")
            )
            columns = _load_delimited(text, delimiter)
            table, tbl_summary = _profile_tabular(table_name, columns, string_source=True)
            tables = [table]
            output_format = "csv"
            summary = {
                "source_format": "csv",
                "rows_profiled": tbl_summary["rows_profiled"],
                "tables": [tbl_summary],
                "columns_count": tbl_summary["columns_count"],
                "correlations_found": tbl_summary["correlations_found"],
                "pii_redacted_columns": tbl_summary["pii_redacted_columns"],
            }

    inferred = {
        "version": 2,
        "project_name": proj,
        "format": output_format,
        "seed": None,
        "tables": tables,
    }
    normalized = normalize_config(inferred)
    return {"config": normalized, "summary": summary}
