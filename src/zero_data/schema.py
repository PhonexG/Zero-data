"""Normalize the public configuration contract before any work starts."""

from __future__ import annotations

import copy
import math
import re
import string
import uuid
from collections import deque
from datetime import datetime
from typing import Any

TYPES = {
    "string",
    "integer",
    "float",
    "decimal",
    "boolean",
    "datetime",
    "uuid",
    "objectid",
    "json",
}
NUMERIC = {"integer", "float", "decimal"}
KEYS = {"sequence", "uuid", "objectid", "hash"}
DISTRIBUTIONS = {
    "normal",
    "uniform",
    "lognormal",
    "exponential",
    "poisson",
    "beta",
    "triangular",
    "gamma",
    "weibull",
    "binomial",
    "geometric",
    "pareto",
    "zipf",
    "mixture",
    "custom_cdf",
}
REMOVED_TEXT_PATTERNS = {"city", "country", "company", "product", "category", "status"}
TEXT_PATTERNS = {
    "text",
    "word",
    "sentence",
    "paragraph",
    "email",
    "username",
    "phone",
    "alphanumeric",
    "mask",
    "regex",
    "url",
    "ipv4",
    "ipv6",
    "mac",
    "semver",
    "log_line",
    "markov",
    "adversarial",
}
FORMATS = {
    "csv",
    "tsv",
    "jsonl",
    "json",
    "sql",
    "sqlite",
    "bson",
    "parquet",
    "arrow",
    "graph_jsonl",
    "cypher",
    "redis_resp",
    "custom_text",
}
GENERATORS = (
    KEYS
    | DISTRIBUTIONS
    | {
        "text",
        "name",
        "choice",
        "boolean",
        "datetime",
        "timeseries",
        "foreign_key",
        "constant",
        "template",
        "lookup",
        "grammar",
        "object",
        "array",
        "one_of",
    }
)
IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}\Z")
CONFIG_KEYS = {
    "version",
    "project_name",
    "description",
    "format",
    "seed",
    "chunk_size",
    "workers",
    "rows_per_file",
    "sql_mode",
    "sql_dialect",
    "csv_options",
    "custom_template",
    "graph_options",
    "redis_options",
    "package",
    "archive_compression",
    "gzip",
    "global_anomalies",
    "tables",
    "splits",
    "llm",
    "rule_packs",
}
TABLE_KEYS = {
    "name",
    "description",
    "rows_count",
    "fields",
    "correlations",
    "scenario",
    "unique_together",
}
FIELD_KEYS = {"name", "description", "type", "generator", "params", "primary_key", "edge_cases"}
RATE_KEYS = {
    "null_probability",
    "null_condition",
    "outlier_probability",
    "outlier_min",
    "outlier_max",
    "outlier_factor",
    "outlier_side",
}
LLM_KEYS = {
    "retries",
    "max_tokens",
    "top_k",
    "temperature",
    "use_rag",
    "source_ids",
}
PARAM_KEYS = {
    "sequence": {"start", "step"},
    "uuid": set(),
    "objectid": set(),
    "hash": {"length", "prefix"},
    "normal": {"mean", "std_dev", "min", "max", "precision", "bounds_mode", "condition_on"},
    "uniform": {"min", "max", "precision", "bounds_mode", "condition_on"},
    "lognormal": {"mean", "std_dev", "min", "max", "precision", "bounds_mode", "condition_on"},
    "exponential": {
        "scale",
        "rate",
        "min",
        "max",
        "precision",
        "bounds_mode",
        "condition_on",
    },
    "poisson": {"lam", "min", "max", "precision", "bounds_mode", "condition_on"},
    "beta": {
        "alpha",
        "beta",
        "loc",
        "scale",
        "min",
        "max",
        "precision",
        "bounds_mode",
        "condition_on",
    },
    "triangular": {"min", "mode", "max", "precision", "bounds_mode", "condition_on"},
    "gamma": {"shape", "scale", "min", "max", "precision", "bounds_mode", "condition_on"},
    "weibull": {"shape", "scale", "min", "max", "precision", "bounds_mode", "condition_on"},
    "binomial": {"n", "p", "min", "max", "precision", "bounds_mode", "condition_on"},
    "geometric": {"p", "min", "max", "precision", "bounds_mode", "condition_on"},
    "pareto": {"shape", "scale", "min", "max", "precision", "bounds_mode", "condition_on"},
    "zipf": {"a", "min", "max", "precision", "bounds_mode", "condition_on"},
    "mixture": {"components", "min", "max", "bounds_mode", "precision", "condition_on"},
    "custom_cdf": {
        "points",
        "x",
        "pdf",
        "min",
        "max",
        "bounds_mode",
        "precision",
        "condition_on",
    },
    "timeseries": {
        "baseline",
        "trend",
        "seasonality_period",
        "seasonality_amplitude",
        "ar1",
        "noise_std",
        "min",
        "max",
        "precision",
    },
    "choice": {"choices", "weights", "condition_on"},
    "boolean": {"true_probability", "condition_on"},
    "datetime": {
        "start",
        "end",
        "mode",
        "rate_per_hour",
        "offset_from",
        "offset_min_seconds",
        "offset_max_seconds",
        "offset_distribution",
        "condition_on",
    },
    "text": {
        "choices",
        "semantic_type",
        "locale",
        "words",
        "min_words",
        "max_words",
        "min_length",
        "max_length",
        "alphabet",
        "mask",
        "regex",
        "corpus",
        "ngram_order",
        "source_field",
        "prefix",
        "suffix",
        "casing",
        "domain",
    },
    "name": {"choices", "first_names", "last_names", "locale", "prefix", "suffix"},
    "constant": {"value"},
    "template": {"template"},
    "lookup": {"source_field", "mapping", "default"},
    "grammar": {"pack", "rule", "bindings"},
    "foreign_key": {
        "parent_table",
        "parent_field",
        "unique",
        "distribution",
        "param",
        "acyclic",
    },
    "object": {"fields"},
    "array": {"item", "min_items", "max_items", "length_distribution", "lam", "p"},
    "one_of": {"variants", "weights"},
}


class ConfigError(ValueError):
    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__("; ".join(errors))


def _number(value: Any) -> bool:
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False


def _integer(value: Any, low: int, high: int) -> bool:
    return type(value) is int and low <= value <= high


def _unknown(value: dict, allowed: set[str], where: str, errors: list[str]) -> None:
    if any(not isinstance(key, str) for key in value):
        errors.append(f"{where}: all keys must be strings")
    for key in value:
        if isinstance(key, str) and key not in allowed:
            errors.append(f"{where}.{key}: unknown setting")


def _json_value(value: Any, depth: int = 0) -> bool:
    if depth > 64:
        return False
    if value is None or type(value) in (str, bool):
        return True
    if type(value) is int:
        return -(2**63) <= value < 2**63
    if type(value) is float:
        return math.isfinite(value)
    if isinstance(value, list):
        return all(_json_value(item, depth + 1) for item in value)
    if isinstance(value, dict):
        return all(isinstance(k, str) and _json_value(v, depth + 1) for k, v in value.items())
    return False


def valid_value(value: Any, kind: str) -> bool:
    """Use the same type checks for constants, choices and model completions."""
    if kind == "json":
        return _json_value(value)
    if kind == "integer":
        return _integer(value, -(2**63), 2**63 - 1)
    if kind in {"float", "decimal"}:
        return _number(value)
    if kind == "boolean":
        return type(value) is bool
    if not isinstance(value, str):
        return False
    try:
        if kind == "datetime":
            datetime.fromisoformat(value.replace("Z", "+00:00"))
        elif kind == "uuid":
            uuid.UUID(value)
        elif kind == "objectid":
            return bool(re.fullmatch(r"[a-fA-F0-9]{24}", value))
    except ValueError:
        return False
    return True


def _rates(
    value: Any,
    where: str,
    errors: list[str],
    *,
    previous: set[str] | None = None,
) -> dict:
    if not isinstance(value, dict):
        errors.append(f"{where}: expected an object")
        return {}
    _unknown(value, RATE_KEYS, where, errors)
    for key in ("null_probability", "outlier_probability"):
        rate = value.get(key, 0)
        if not _number(rate) or not 0 <= rate <= 1:
            errors.append(f"{where}.{key}: expected a number in [0, 1]")
    if "null_condition" in value:
        cond = value["null_condition"]
        if not isinstance(cond, dict) or set(cond) != {"field", "op", "value", "probability"}:
            errors.append(f"{where}.null_condition: expected field, op, value and probability")
        else:
            ref = cond["field"]
            if ref != "$self" and (
                not isinstance(ref, str) or previous is None or ref not in previous
            ):
                errors.append(
                    f"{where}.null_condition.field: expected '$self' or an earlier field"
                )
            if cond["op"] not in {"eq", "ne", "lt", "le", "gt", "ge", "in"}:
                errors.append(f"{where}.null_condition.op: unsupported comparison operator")
            if cond["op"] == "in" and not isinstance(cond["value"], list):
                errors.append(f"{where}.null_condition.value: 'in' requires a list")
            if not _number(cond["probability"]) or not 0 <= cond["probability"] <= 1:
                errors.append(
                    f"{where}.null_condition.probability: expected a number in [0, 1]"
                )
    for key in ("outlier_min", "outlier_max", "outlier_factor"):
        if key in value and not _number(value[key]):
            errors.append(f"{where}.{key}: expected a finite number")
    if _number(value.get("outlier_factor")) and value["outlier_factor"] <= 0:
        errors.append(f"{where}.outlier_factor: must be positive")
    if all(_number(value.get(k)) for k in ("outlier_min", "outlier_max")):
        if value["outlier_min"] > value["outlier_max"]:
            errors.append(f"{where}: outlier_min must not exceed outlier_max")
    if value.get("outlier_side", "both") not in ("both", "positive", "negative"):
        errors.append(f"{where}.outlier_side: expected both, positive or negative")
    return value


def _validate_numeric_params(
    generator: str,
    kind: str,
    params: dict,
    where: str,
    errors: list[str],
) -> None:
    if "bounds_mode" in params and params["bounds_mode"] not in {"clip", "truncate"}:
        errors.append(f"{where}.params.bounds_mode: expected 'clip' or 'truncate'")
    for key in (
        "min",
        "max",
        "mean",
        "std_dev",
        "scale",
        "rate",
        "alpha",
        "beta",
        "lam",
        "loc",
        "mode",
        "shape",
        "p",
        "a",
    ):
        if key in params and not _number(params[key]):
            errors.append(f"{where}.params.{key}: expected a finite number")
    if all(_number(params.get(k)) for k in ("min", "max")) and params["min"] > params["max"]:
        errors.append(f"{where}: min must not exceed max")
    if generator in DISTRIBUTIONS and kind == "integer":
        for key in ("min", "max"):
            if key in params and not _integer(params[key], -(2**62), 2**62):
                errors.append(
                    f"{where}.params.{key}: expected an integer in the signed 62-bit range"
                )
    if generator == "uniform":
        low = params.get("min", 0)
        high = params.get("max", 100 if kind == "integer" else 1)
        if _number(low) and _number(high) and low > high:
            errors.append(f"{where}: uniform min must not exceed max (including defaults)")
    if generator == "exponential" and "rate" in params and "scale" in params:
        errors.append(f"{where}: choose rate or scale, not both")
    for key in ("std_dev", "scale", "rate", "alpha", "beta", "lam", "shape"):
        if key in params and _number(params[key]) and params[key] <= 0:
            errors.append(f"{where}.params.{key}: must be positive")
    if "precision" in params and not _integer(params["precision"], 0, 12):
        errors.append(f"{where}.params.precision: expected an integer in [0, 12]")
    if generator == "triangular":
        low, high = params.get("min", 0), params.get("max", 1)
        mode = params.get("mode", (low + high) / 2 if _number(low) and _number(high) else 0.5)
        if all(_number(v) for v in (low, mode, high)) and not low <= mode <= high:
            errors.append(f"{where}: triangular needs min <= mode <= max")
        if _number(low) and _number(high) and low == high:
            errors.append(f"{where}: triangular min must be below max")
    if generator in {"binomial", "geometric"}:
        p = params.get("p", 0.5)
        valid = _number(p) and (0 <= p <= 1 if generator == "binomial" else 0 < p <= 1)
        if not valid:
            errors.append(f"{where}.params.p: invalid probability")
    if generator == "binomial" and not _integer(params.get("n", 10), 1, 1_000_000_000):
        errors.append(f"{where}.params.n: expected an integer in [1, 1000000000]")
    if generator == "zipf" and _number(params.get("a", 2)) and params.get("a", 2) <= 1:
        errors.append(f"{where}.params.a: must exceed 1")
    if generator == "uniform" and kind == "integer":
        for key in ("min", "max"):
            if key in params and type(params[key]) is not int:
                errors.append(f"{where}.params.{key}: integer uniform bounds must be integers")
    if generator == "mixture":
        comps = params.get("components")
        if not isinstance(comps, list) or not 1 <= len(comps) <= 16:
            errors.append(f"{where}.params.components: expected 1–16 mixture components")
        else:
            for ci, comp in enumerate(comps):
                c_where = f"{where}.params.components[{ci}]"
                if not isinstance(comp, dict):
                    errors.append(f"{c_where}: expected an object")
                    continue
                _unknown(comp, {"generator", "weight", "params"}, c_where, errors)
                cg = comp.get("generator")
                if cg not in (DISTRIBUTIONS - {"mixture", "custom_cdf"}):
                    errors.append(f"{c_where}.generator: expected a base numeric distribution")
                    continue
                cw = comp.get("weight", 1)
                if not _number(cw) or cw <= 0:
                    errors.append(f"{c_where}.weight: expected a positive finite number")
                cp = comp.get("params", {})
                if not isinstance(cp, dict):
                    errors.append(f"{c_where}.params: expected an object")
                else:
                    _unknown(
                        cp,
                        PARAM_KEYS[cg] - {"condition_on", "bounds_mode"},
                        f"{c_where}.params",
                        errors,
                    )
                    _validate_numeric_params(cg, "float", cp, c_where, errors)
    if generator == "custom_cdf":
        if "points" in params:
            pts = params["points"]
            if (
                not isinstance(pts, list)
                or not 2 <= len(pts) <= 1000
                or any(
                    not isinstance(pt, list)
                    or len(pt) != 2
                    or not _number(pt[0])
                    or not _number(pt[1])
                    for pt in pts
                )
            ):
                errors.append(f"{where}.params.points: expected 2–1000 [x, p] pairs")
            else:
                xs = [pt[0] for pt in pts]
                ps = [pt[1] for pt in pts]
                if any(xs[i] >= xs[i + 1] for i in range(len(xs) - 1)):
                    errors.append(
                        f"{where}.params.points: x values must be strictly increasing"
                    )
                if (
                    ps[0] != 0
                    or ps[-1] != 1
                    or any(ps[i] > ps[i + 1] for i in range(len(ps) - 1))
                ):
                    errors.append(
                        f"{where}.params.points: p must increase monotonically from 0 to 1"
                    )
        elif "x" in params and "pdf" in params:
            xs, pdf = params["x"], params["pdf"]
            if (
                not isinstance(xs, list)
                or not isinstance(pdf, list)
                or not 2 <= len(xs) <= 1000
                or len(xs) != len(pdf)
                or any(not _number(v) for v in xs)
                or any(not _number(v) or v < 0 for v in pdf)
            ):
                errors.append(
                    f"{where}.params: expected equal-length x and nonnegative pdf lists"
                )
            elif any(xs[i] >= xs[i + 1] for i in range(len(xs) - 1)) or sum(pdf) <= 0:
                errors.append(
                    f"{where}.params: x must strictly increase and pdf must have positive sum"
                )
        else:
            errors.append(f"{where}.params: custom_cdf requires 'points' or both 'x' and 'pdf'")


def _nested_spec(raw: Any, where: str, errors: list[str], depth: int = 0) -> None:
    if depth > 6:
        errors.append(f"{where}: nested document depth exceeds 6")
        return
    if not isinstance(raw, dict):
        errors.append(f"{where}: expected a nested field spec")
        return
    kind = raw.get("type", "string")
    gen = raw.get("generator", "text" if kind == "string" else "uniform")
    if not isinstance(kind, str) or kind not in TYPES:
        errors.append(f"{where}.type: unsupported type")
        return
    if (
        not isinstance(gen, str)
        or gen not in GENERATORS
        or gen in {"foreign_key", "template", "lookup", "grammar"}
    ):
        errors.append(f"{where}.generator: unsupported nested generator")
        return
    params = raw.get("params", {})
    if not isinstance(params, dict):
        errors.append(f"{where}.params: expected an object")
        return
    if gen == "object":
        fields = params.get("fields")
        if not isinstance(fields, list) or not 1 <= len(fields) <= 32:
            errors.append(f"{where}.params.fields: expected 1–32 nested fields")
        else:
            for i, sub in enumerate(fields):
                if (
                    not isinstance(sub, dict)
                    or not isinstance(sub.get("name"), str)
                    or not sub["name"]
                ):
                    errors.append(
                        f"{where}.params.fields[{i}].name: expected non-empty field name"
                    )
                else:
                    _nested_spec(sub, f"{where}.params.fields[{i}]", errors, depth + 1)
    elif gen == "array":
        if "item" not in params:
            errors.append(f"{where}.params.item: required")
        else:
            _nested_spec(params["item"], f"{where}.params.item", errors, depth + 1)
        lo, hi = params.get("min_items", 1), params.get("max_items", 5)
        if not _integer(lo, 0, 256) or not _integer(hi, 0, 256) or lo > hi:
            errors.append(f"{where}.params: expected 0 <= min_items <= max_items <= 256")
        if params.get("length_distribution", "uniform") not in {
            "uniform",
            "poisson",
            "geometric",
        }:
            errors.append(
                f"{where}.params.length_distribution: expected uniform, poisson or geometric"
            )
    elif gen == "one_of":
        variants = params.get("variants")
        if not isinstance(variants, list) or not 1 <= len(variants) <= 16:
            errors.append(f"{where}.params.variants: expected 1–16 variants")
        else:
            for i, var in enumerate(variants):
                _nested_spec(var, f"{where}.params.variants[{i}]", errors, depth + 1)
        weights = params.get("weights")
        if weights is not None and (
            not isinstance(weights, list)
            or not isinstance(variants, list)
            or len(weights) != len(variants)
            or any(not _number(w) or w < 0 for w in weights)
            or sum(weights) <= 0
        ):
            errors.append(
                f"{where}.params.weights: expected positive weights matching variants"
            )


def _field(
    raw: Any,
    where: str,
    previous: set[str],
    errors: list[str],
    *,
    previous_types: dict[str, str] | None = None,
) -> dict:
    if not isinstance(raw, dict):
        errors.append(f"{where}: expected a field object")
        return {}
    field = copy.deepcopy(raw)
    _unknown(field, FIELD_KEYS, where, errors)
    name = field.get("name")
    if not isinstance(name, str) or not IDENTIFIER.fullmatch(name):
        errors.append(
            f"{where}.name: use an identifier of 1–64 ASCII letters, digits or underscores"
        )
    kind = field.get("type", "string")
    if not isinstance(kind, str) or kind not in TYPES:
        errors.append(f"{where}.type: unsupported type")
        kind = "string"
    generator = field.get(
        "generator",
        {
            "uuid": "uuid",
            "objectid": "objectid",
            "integer": "uniform",
            "float": "normal",
            "decimal": "normal",
            "boolean": "boolean",
            "datetime": "datetime",
            "json": "constant",
        }.get(kind, "text"),
    )
    if generator == "llm":
        errors.append(
            f"{where}.generator: row-level 'llm' generation was removed; "
            "use offline generators, 'grammar', or procedural 'scenario' tables instead"
        )
        generator = "text"
    elif not isinstance(generator, str) or generator not in GENERATORS:
        errors.append(f"{where}.generator: unsupported generator")
        generator = "text"
    params = field.get("params", {})
    if not isinstance(params, dict):
        errors.append(f"{where}.params: expected an object")
        params = {}
    field.update(type=kind, generator=generator, params=params)
    _unknown(params, PARAM_KEYS[generator], f"{where}.params", errors)
    if "description" in field and (
        not isinstance(field["description"], str) or len(field["description"]) > 2000
    ):
        errors.append(f"{where}.description: expected a string of at most 2000 characters")
    primary = field.get(
        "primary_key", isinstance(name, str) and name in {"id", "_id"} and generator in KEYS
    )
    if type(primary) is not bool:
        errors.append(f"{where}.primary_key: expected a boolean")
    field["primary_key"] = bool(primary)
    edge = _rates(field.get("edge_cases", {}), f"{where}.edge_cases", errors, previous=previous)
    field["edge_cases"] = edge
    if primary and any(edge.get(k, 0) for k in ("null_probability", "outlier_probability")):
        errors.append(f"{where}: primary keys cannot have null or outlier anomalies")
    if generator in DISTRIBUTIONS and kind not in NUMERIC:
        errors.append(f"{where}: {generator} requires a numeric type")
    if generator == "timeseries" and kind not in NUMERIC:
        errors.append(f"{where}: timeseries requires a numeric type")
    if generator in {"object", "array", "one_of"} and kind != "json":
        errors.append(f"{where}: {generator} requires type 'json'")
    required_type = {
        "sequence": {"integer"},
        "boolean": {"boolean"},
        "uuid": {"uuid", "string"},
        "objectid": {"objectid", "string"},
        "hash": {"string"},
        "datetime": {"datetime", "string"},
        "name": {"string"},
        "text": {"string"},
        "template": {"string"},
        "grammar": {"string"},
    }
    if generator in required_type and kind not in required_type[generator]:
        errors.append(f"{where}: incompatible type for {generator}")
    if edge.get("outlier_probability", 0) and (
        kind not in NUMERIC or generator == "foreign_key"
    ):
        errors.append(f"{where}: outliers are supported only on non-key numeric fields")
    if generator in DISTRIBUTIONS:
        _validate_numeric_params(generator, kind, params, where, errors)
    if generator == "timeseries":
        for key in (
            "baseline",
            "trend",
            "seasonality_period",
            "seasonality_amplitude",
            "ar1",
            "noise_std",
            "min",
            "max",
        ):
            if key in params and not _number(params[key]):
                errors.append(f"{where}.params.{key}: expected a finite number")
        if "ar1" in params and _number(params["ar1"]) and not -1 < params["ar1"] < 1:
            errors.append(f"{where}.params.ar1: must be in (-1, 1) for stationarity")
        if "noise_std" in params and _number(params["noise_std"]) and params["noise_std"] < 0:
            errors.append(f"{where}.params.noise_std: must be nonnegative")
        if (
            "seasonality_period" in params
            and _number(params["seasonality_period"])
            and params["seasonality_period"] <= 0
        ):
            errors.append(f"{where}.params.seasonality_period: must be positive")
        if "precision" in params and not _integer(params["precision"], 0, 12):
            errors.append(f"{where}.params.precision: expected an integer in [0, 12]")
    if generator in {"object", "array", "one_of"}:
        _nested_spec({"type": kind, "generator": generator, "params": params}, where, errors, 0)
    if "condition_on" in params:
        cond = params["condition_on"]
        if not isinstance(cond, dict) or not {"field", "cases"} <= set(cond):
            errors.append(f"{where}.params.condition_on: expected field and cases")
        else:
            _unknown(
                cond, {"field", "cases", "default"}, f"{where}.params.condition_on", errors
            )
            if not isinstance(cond.get("field"), str) or cond["field"] not in previous:
                errors.append(
                    f"{where}.params.condition_on.field: must reference an earlier field"
                )
            cases = cond.get("cases")
            if not isinstance(cases, dict) or not cases:
                errors.append(f"{where}.params.condition_on.cases: expected a nonempty object")
            else:
                allowed_ov = PARAM_KEYS[generator] - {"condition_on"}
                for ck, cv in cases.items():
                    if not isinstance(cv, dict):
                        errors.append(
                            f"{where}.params.condition_on.cases.{ck}: expected object"
                        )
                    else:
                        _unknown(
                            cv, allowed_ov, f"{where}.params.condition_on.cases.{ck}", errors
                        )
            if "default" in cond and not isinstance(cond["default"], dict):
                errors.append(f"{where}.params.condition_on.default: expected object")
            elif isinstance(cond.get("default"), dict):
                _unknown(
                    cond["default"],
                    PARAM_KEYS[generator] - {"condition_on"},
                    f"{where}.params.condition_on.default",
                    errors,
                )
    if generator == "sequence":
        if (
            not _integer(params.get("start", 1), -(2**62), 2**62)
            or not _integer(params.get("step", 1), -(2**31), 2**31)
            or params.get("step", 1) == 0
        ):
            errors.append(f"{where}: sequence needs an integer start and nonzero integer step")
    if generator == "hash":
        if not _integer(params.get("length", 32), 16 if primary else 1, 64):
            errors.append(f"{where}.params.length: expected 16–64 for keys, 1–64 otherwise")
        if not isinstance(params.get("prefix", ""), str):
            errors.append(f"{where}.params.prefix: expected a string")
    if generator == "choice":
        choices = params.get("choices")
        if not isinstance(choices, list) or not choices:
            errors.append(f"{where}.params.choices: expected a nonempty list")
        elif any(not valid_value(v, kind) for v in choices):
            errors.append(f"{where}.params.choices: values must match the field type")
        weights = params.get("weights")
        if weights is not None and (
            not isinstance(weights, list)
            or not isinstance(choices, list)
            or len(weights) != len(choices)
            or any(not _number(w) or w < 0 for w in weights)
            or not _number(sum(weights))
            or sum(weights) <= 0
        ):
            errors.append(
                f"{where}.params.weights: one nonnegative weight per choice, with positive sum"
            )
    if generator == "boolean":
        probability = params.get("true_probability", 0.5)
        if not _number(probability) or not 0 <= probability <= 1:
            errors.append(f"{where}.params.true_probability: expected a number in [0, 1]")
    if generator == "constant" and "value" not in params:
        errors.append(f"{where}.params.value: required for constant fields")
    elif generator == "constant" and not valid_value(params["value"], kind):
        errors.append(f"{where}.params.value: must match the field type")
    if generator in {"text", "name"}:
        for key in ("choices", "first_names", "last_names", "words", "corpus"):
            if key in params and (
                not isinstance(params[key], list)
                or not params[key]
                or len(params[key]) > 10_000
                or any(not isinstance(v, str) or len(v) > 4000 for v in params[key])
            ):
                errors.append(f"{where}.params.{key}: expected a nonempty list of strings")
        if "semantic_type" in params:
            st = params["semantic_type"]
            if isinstance(st, str) and st in REMOVED_TEXT_PATTERNS:
                errors.append(
                    f"{where}.params.semantic_type: built-in labels were removed; "
                    "use choices, lookup or grammar"
                )
            elif not isinstance(st, str) or st not in TEXT_PATTERNS:
                errors.append(f"{where}.params.semantic_type: unsupported text pattern")
        if params.get("locale", "en") not in ("uk", "en"):
            errors.append(f"{where}.params.locale: expected uk or en")
        if params.get("casing", "original") not in ("original", "lower", "upper", "title"):
            errors.append(f"{where}.params.casing: unsupported letter case")
        for key in ("prefix", "suffix", "mask", "alphabet", "domain", "regex"):
            if key in params and (not isinstance(params[key], str) or len(params[key]) > 2000):
                errors.append(f"{where}.params.{key}: expected text up to 2000 characters")
        if "alphabet" in params and not params["alphabet"]:
            errors.append(f"{where}.params.alphabet: must not be empty")
        if params.get("semantic_type") == "mask" and not params.get("mask"):
            errors.append(f"{where}.params.mask: required for the mask pattern")
        if params.get("semantic_type") == "regex":
            if not params.get("regex"):
                errors.append(f"{where}.params.regex: required for the regex pattern")
            else:
                from zero_data.generators import compile_regex

                try:
                    compile_regex(params["regex"])
                except ValueError as exc:
                    errors.append(f"{where}.params.regex: {exc}")
        if "ngram_order" in params and not _integer(params["ngram_order"], 1, 3):
            errors.append(f"{where}.params.ngram_order: expected an integer in [1, 3]")
        if "source_field" in params and (
            not isinstance(params["source_field"], str)
            or params["source_field"] not in previous
        ):
            errors.append(f"{where}.params.source_field: must reference an earlier field")
        if (
            generator == "text"
            and any(k in params for k in ("min_length", "max_length", "alphabet"))
            and params.get("semantic_type") != "alphanumeric"
        ):
            errors.append(
                f"{where}: character length/alphabet controls require alphanumeric text"
            )
        domain = params.get("domain", "example.test")
        if "domain" in params and (
            not isinstance(domain, str)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]{0,249}\.(?:test|invalid)", domain)
        ):
            errors.append(f"{where}.params.domain: use a reserved .test or .invalid domain")
        for low, high, maximum in (
            ("min_words", "max_words", 100),
            ("min_length", "max_length", 2000),
        ):
            for key in (low, high):
                if key in params and not _integer(params[key], 1, maximum):
                    errors.append(
                        f"{where}.params.{key}: expected an integer in [1, {maximum}]"
                    )
            if (
                all(type(params.get(k)) is int for k in (low, high))
                and params[low] > params[high]
            ):
                errors.append(f"{where}: {low} must not exceed {high}")
        if "choices" not in params:
            pattern = params.get("semantic_type", "text")
            pattern = pattern if isinstance(pattern, str) else "invalid"
            if generator == "name" and not (
                params.get("first_names") and params.get("last_names")
            ):
                errors.append(
                    f"{where}: built-in names were removed; "
                    "provide first_names and last_names or use grammar"
                )
            elif (
                generator == "text"
                and pattern in {"text", "word", "sentence", "paragraph"}
                and not params.get("words")
            ):
                errors.append(
                    f"{where}: built-in vocabulary was removed; use grammar for coherent "
                    "text or supply words for random stress-test text"
                )
            elif (
                generator == "text"
                and pattern == "markov"
                and not params.get("corpus")
                and not params.get("words")
            ):
                errors.append(f"{where}: markov text requires 'corpus' or 'words'")
    if generator == "grammar":
        for key in ("pack", "rule"):
            if not isinstance(params.get(key), str) or not IDENTIFIER.fullmatch(params[key]):
                errors.append(f"{where}.params.{key}: reference an authored rule pack/rule")
        bindings = params.get("bindings", {})
        if not isinstance(bindings, dict) or any(
            not isinstance(k, str) or not isinstance(v, str) or v not in previous
            for k, v in bindings.items()
        ):
            errors.append(f"{where}.params.bindings: map slots to earlier rule fields")
    if generator == "lookup":
        source, mapping = params.get("source_field"), params.get("mapping")
        if not isinstance(source, str) or source not in previous:
            errors.append(f"{where}.params.source_field: reference an earlier rule field")
        if (
            not isinstance(mapping, dict)
            or not mapping
            or len(mapping) > 10_000
            or any(
                not isinstance(k, str) or not valid_value(v, kind) for k, v in mapping.items()
            )
        ):
            errors.append(f"{where}.params.mapping: expected keys and correctly typed values")
        if "default" in params and not valid_value(params["default"], kind):
            errors.append(f"{where}.params.default: must match the field type")
    if generator == "datetime":
        mode = params.get("mode", "uniform")
        if mode not in {"uniform", "poisson_monotonic"}:
            errors.append(f"{where}.params.mode: expected 'uniform' or 'poisson_monotonic'")
        if "rate_per_hour" in params and (
            not _number(params["rate_per_hour"]) or params["rate_per_hour"] <= 0
        ):
            errors.append(f"{where}.params.rate_per_hour: must be positive")
        if "offset_from" in params:
            ref = params["offset_from"]
            if (
                not isinstance(ref, str)
                or ref not in previous
                or (previous_types and previous_types.get(ref) not in {"datetime", "string"})
            ):
                errors.append(
                    f"{where}.params.offset_from: must reference an earlier datetime field"
                )
        for key in ("offset_min_seconds", "offset_max_seconds"):
            if key in params and not _number(params[key]):
                errors.append(f"{where}.params.{key}: expected a finite number")
        if (
            _number(params.get("offset_min_seconds", 0))
            and _number(params.get("offset_max_seconds", 3600))
            and params.get("offset_min_seconds", 0) > params.get("offset_max_seconds", 3600)
        ):
            errors.append(f"{where}: offset_min_seconds must not exceed offset_max_seconds")
        if params.get("offset_distribution", "uniform") not in {"uniform", "exponential"}:
            errors.append(
                f"{where}.params.offset_distribution: expected 'uniform' or 'exponential'"
            )
        try:
            start = datetime.fromisoformat(params.get("start", "2020-01-01"))
            end = datetime.fromisoformat(params.get("end", "2030-01-01"))
            if (
                start.tzinfo is None
                and end.tzinfo is not None
                or start.tzinfo is not None
                and end.tzinfo is None
            ):
                raise ValueError("mixed timezones")
            if start >= end:
                raise ValueError("reversed dates")
        except (ValueError, TypeError):
            errors.append(
                f"{where}: provide ISO dates with start < end and consistent timezones"
            )
    if generator == "template":
        text = params.get("template", "")
        if not isinstance(text, str) or len(text) > 8000 or not text:
            errors.append(
                f"{where}.params.template: expected a string of at most 8000 characters"
            )
        else:
            try:
                for _, ref, spec, conversion in string.Formatter().parse(text):
                    if ref is not None and (
                        ref not in previous | {"index"}
                        or "{" in spec
                        or conversion
                        or len(spec) > 32
                        or any(int(n) > 1000 for n in re.findall(r"\d+", spec))
                    ):
                        errors.append(
                            f"{where}: templates may reference earlier fields or index only"
                        )
            except ValueError:
                errors.append(f"{where}: invalid format template")
    return field


def _correlations(value: Any, fields: list[dict], where: str, errors: list[str]) -> None:
    if value is None or value == [] or value == {}:
        return
    numeric = {f["name"] for f in fields if f.get("generator") in DISTRIBUTIONS}
    if isinstance(value, dict) and "matrix" in value:
        _unknown(value, {"fields", "matrix"}, where, errors)
        names, matrix = value.get("fields"), value.get("matrix")
        if (
            not isinstance(names, list)
            or len(names) < 2
            or any(not isinstance(n, str) or n not in numeric for n in names)
            or len(set(names)) != len(names)
        ):
            errors.append(
                f"{where}: matrix fields must name distinct numeric distribution fields"
            )
            return
        if (
            not isinstance(matrix, list)
            or len(matrix) != len(names)
            or any(
                not isinstance(row, list)
                or len(row) != len(names)
                or any(not _number(v) or not -1 <= v <= 1 for v in row)
                for row in matrix
            )
        ):
            errors.append(f"{where}: matrix dimensions/values are invalid")
            return
        if any(
            matrix[i][i] != 1
            or any(abs(matrix[i][j] - matrix[j][i]) > 1e-8 for j in range(len(names)))
            for i in range(len(names))
        ):
            errors.append(f"{where}: matrix must be symmetric with a unit diagonal")
            return
    else:
        if isinstance(value, dict):
            _unknown(value, {"pairs"}, where, errors)
        pairs = (
            value
            if isinstance(value, list)
            else value.get("pairs")
            if isinstance(value, dict)
            else None
        )
        if not isinstance(pairs, list):
            errors.append(f"{where}: expected a pair list or a matrix object")
            return
        for pair in pairs:
            if (
                not isinstance(pair, dict)
                or not isinstance(pair.get("field1"), str)
                or not isinstance(pair.get("field2"), str)
                or pair["field1"] not in numeric
                or pair["field2"] not in numeric
                or pair["field1"] == pair["field2"]
                or not _number(pair.get("coefficient"))
                or not -1 <= pair["coefficient"] <= 1
            ):
                errors.append(
                    f"{where}: pairs require different numeric fields "
                    "and coefficient in [-1, 1]"
                )
                return
            _unknown(pair, {"field1", "field2", "coefficient"}, where, errors)
        names = sorted({p[k] for p in pairs for k in ("field1", "field2")})
        matrix = [[int(i == j) for j in range(len(names))] for i in range(len(names))]
        seen = set()
        for pair in pairs:
            identity = tuple(sorted((pair["field1"], pair["field2"])))
            if identity in seen:
                errors.append(f"{where}: duplicate correlation pair")
                return
            seen.add(identity)
            i, j = names.index(pair["field1"]), names.index(pair["field2"])
            matrix[i][j] = matrix[j][i] = pair["coefficient"]
    if matrix:
        import numpy as np

        if np.linalg.eigvalsh(matrix).min() < -1e-8:
            errors.append(f"{where}: correlation matrix must be positive semidefinite")


def normalize_config(raw: Any, *, max_rows: int = 1_000_000_000) -> dict:
    """Return an independent, validated schema in deterministic dependency order."""
    if not isinstance(raw, dict):
        raise ConfigError(["Configuration must be a JSON object"])
    try:
        config = copy.deepcopy(raw)
    except RecursionError:
        raise ConfigError(["Configuration nesting is too deep"]) from None
    errors: list[str] = []
    _unknown(config, CONFIG_KEYS, "config", errors)
    if config.get("version", 2) != 2 or type(config.get("version", 2)) is not int:
        errors.append("version: expected 2; legacy schemas must be migrated")
    config["version"] = 2
    if "description" in config and (
        not isinstance(config["description"], str) or len(config["description"]) > 16000
    ):
        errors.append("description: expected a string of at most 16000 characters")
    project = config.setdefault("project_name", "dataset")
    if not isinstance(project, str) or not IDENTIFIER.fullmatch(project):
        errors.append("project_name: use an identifier of 1–64 ASCII characters")
    config.setdefault("format", "jsonl")
    if not isinstance(config["format"], str) or config["format"] not in FORMATS:
        errors.append("format: unsupported export format")
    for key, default, choices in (
        ("sql_mode", "copy", ("copy", "insert")),
        ("sql_dialect", "postgres", ("postgres", "mysql", "sqlite")),
        ("package", "files", ("files", "zip")),
        ("archive_compression", "stored", ("stored", "deflate")),
    ):
        if config.setdefault(key, default) not in choices:
            errors.append(f"{key}: expected {' or '.join(choices)}")
    if "csv_options" in config:
        opts = config["csv_options"]
        if not isinstance(opts, dict):
            errors.append("csv_options: expected an object")
        else:
            _unknown(
                opts,
                {"delimiter", "quote_style", "bom", "decimal_precision"},
                "csv_options",
                errors,
            )
            if "delimiter" in opts and (
                not isinstance(opts["delimiter"], str) or len(opts["delimiter"]) != 1
            ):
                errors.append("csv_options.delimiter: expected a single character")
            if "quote_style" in opts and opts["quote_style"] not in {
                "necessary",
                "always",
                "never",
            }:
                errors.append("csv_options.quote_style: expected necessary, always or never")
            if "bom" in opts and type(opts["bom"]) is not bool:
                errors.append("csv_options.bom: expected a boolean")
            if (
                "decimal_precision" in opts
                and opts["decimal_precision"] is not None
                and not _integer(opts["decimal_precision"], 0, 12)
            ):
                errors.append("csv_options.decimal_precision: expected integer in [0, 12]")
    if config.get("format") == "custom_text":
        tmpl = config.get("custom_template")
        if not isinstance(tmpl, str) or not tmpl or len(tmpl) > 8000:
            errors.append(
                "custom_template: required string up to 8000 characters for custom_text format"
            )
    elif "custom_template" in config and (
        not isinstance(config["custom_template"], str) or len(config["custom_template"]) > 8000
    ):
        errors.append("custom_template: expected string up to 8000 characters")
    for opt_key in ("graph_options", "redis_options"):
        if opt_key in config and not isinstance(config[opt_key], dict):
            errors.append(f"{opt_key}: expected an object")
    for key, default, low, high in (
        ("seed", 42, 0, 2**53 - 1),
        ("chunk_size", 100_000, 1, 500_000),
        ("workers", 0, 0, 64),
        ("rows_per_file", 1_000_000, 0, 1_000_000_000),
    ):
        if not _integer(config.setdefault(key, default), low, high):
            errors.append(f"{key}: expected an integer in [{low}, {high}]")
    if type(config.setdefault("gzip", False)) is not bool:
        errors.append("gzip: expected a boolean")
    config["global_anomalies"] = _rates(
        config.get("global_anomalies", {}), "global_anomalies", errors
    )
    from zero_data.procedural.contract import PackError, normalize_pack
    from zero_data.procedural.plan import ScenarioPlan, generated_fields

    packs = config.get("rule_packs", {})
    if not isinstance(packs, dict) or len(packs) > 16:
        errors.append("rule_packs: expected at most 16 named packs")
        packs = {}
    normalized_packs = {}
    for key, pack in packs.items():
        if not isinstance(key, str) or not IDENTIFIER.fullmatch(key):
            errors.append("rule_packs: keys must be identifiers")
            continue
        try:
            normalized_packs[key] = normalize_pack(pack, f"rule_packs.{key}")
        except PackError as error:
            errors.extend(error.errors)
    if packs:
        config["rule_packs"] = normalized_packs
    tables = config.get("tables")
    if not isinstance(tables, list) or not 1 <= len(tables) <= 32:
        raise ConfigError([*errors, "tables: expected 1–32 tables"])
    table_map: dict[str, dict] = {}
    total_rows = 0
    normalized = []
    for index, table in enumerate(tables):
        where = f"tables[{index}]"
        if not isinstance(table, dict):
            errors.append(f"{where}: expected an object")
            continue
        _unknown(table, TABLE_KEYS, where, errors)
        if "description" in table and (
            not isinstance(table["description"], str) or len(table["description"]) > 2000
        ):
            errors.append(f"{where}.description: expected a string of at most 2000 characters")
        name = table.get("name")
        if (
            not isinstance(name, str)
            or not IDENTIFIER.fullmatch(name)
            or name in table_map
            or name in {"schema", "manifest", "load"}
        ):
            errors.append(f"{where}.name: invalid or duplicate table identifier")
            continue
        rows = table.get("rows_count", 100)
        if "scenario" in table:
            settings = table["scenario"]
            pack_name = settings.get("pack") if isinstance(settings, dict) else None
            if not isinstance(pack_name, str) or pack_name not in normalized_packs:
                errors.append(f"{where}.scenario.pack: reference a validated rule pack")
                continue
            if table.get("correlations") or any(config["global_anomalies"].values()):
                errors.append(
                    f"{where}.scenario: correlations/global anomalies "
                    "cannot mutate validated training records"
                )
            if normalized_packs[pack_name]["quality"]["strict"] and config["format"] != "jsonl":
                errors.append(
                    f"{where}.scenario: strict actual-file audit requires JSONL; "
                    "disable quality.strict explicitly for other exports"
                )
            try:
                plan = ScenarioPlan(
                    normalized_packs[pack_name],
                    settings,
                    config["seed"],
                    config.get("splits") if isinstance(config.get("splits"), dict) else None,
                )
                rows = plan.rows
                expected_fields = generated_fields(normalized_packs[pack_name]["profile"])
                if "fields" in table and table["fields"] != expected_fields:
                    errors.append(
                        f"{where}.fields: scenario fields are derived; "
                        "omit fields instead of overriding training records"
                    )
                table["fields"] = expected_fields
                if "rows_count" in table and table["rows_count"] != rows:
                    errors.append(
                        f"{where}.rows_count: scenario row count is derived "
                        f"from complete families ({rows})"
                    )
            except PackError as error:
                errors.extend(f"{where}.{message}" for message in error.errors)
                continue
        if not _integer(rows, 1, max_rows):
            errors.append(f"{where}.rows_count: expected an integer in [1, {max_rows}]")
        else:
            total_rows += rows
        raw_fields = table.get("fields")
        if not isinstance(raw_fields, list) or not 1 <= len(raw_fields) <= 128:
            errors.append(f"{where}.fields: expected 1–128 fields")
            continue
        previous: set[str] = set()
        previous_types: dict[str, str] = {}
        seen: set[str] = set()
        fields = []
        for j, raw_field in enumerate(raw_fields):
            field = _field(
                raw_field,
                f"{where}.fields[{j}]",
                previous,
                errors,
                previous_types=previous_types,
            )
            if field.get("generator") == "grammar":
                params = field["params"]
                pack = (
                    normalized_packs.get(params.get("pack"))
                    if isinstance(params.get("pack"), str)
                    else None
                )
                if not pack or params.get("rule") not in pack["rules"]:
                    errors.append(f"{where}.fields[{j}].params: unknown pack or grammar rule")
                elif isinstance(params.get("bindings", {}), dict) and any(
                    k not in pack["slots"] or "derive" in pack["slots"][k]
                    for k in params.get("bindings", {})
                ):
                    errors.append(
                        f"{where}.fields[{j}].params.bindings: bind only existing input slots"
                    )
            if isinstance(field.get("name"), str):
                if field["name"] in seen:
                    errors.append(f"{where}.fields[{j}]: duplicate field name")
                seen.add(field["name"])
                previous.add(field["name"])
                previous_types[field["name"]] = field["type"]
                fields.append(field)
        pk_fields = [f for f in fields if f["primary_key"]]
        if len(pk_fields) == 1 and pk_fields[0]["generator"] not in KEYS:
            errors.append(
                f"{where}.fields: single primary key requires a deterministic key generator"
            )
        elif len(pk_fields) > 1 and any(
            f["generator"] not in (KEYS | {"foreign_key"}) for f in pk_fields
        ):
            errors.append(
                f"{where}.fields: composite primary key fields must be "
                "deterministic keys or foreign keys"
            )
        if "unique_together" in table:
            ut = table["unique_together"]
            if not isinstance(ut, list) or any(
                not isinstance(group, list)
                or not 2 <= len(group) <= 8
                or len(set(group)) != len(group)
                or any(not isinstance(fn, str) or fn not in seen for fn in group)
                for group in ut
            ):
                errors.append(
                    f"{where}.unique_together: expected lists of 2–8 distinct "
                    "existing field names"
                )
        result = {**table, "name": name, "rows_count": rows, "fields": fields}
        _correlations(result.get("correlations"), fields, f"{where}.correlations", errors)
        table_map[name] = result
        normalized.append(result)
    if total_rows > max_rows:
        errors.append(f"Total rows across all tables must not exceed {max_rows}")
    dependencies = {name: set() for name in table_map}
    for table in normalized:
        for field in table["fields"]:
            if field["generator"] != "foreign_key":
                continue
            params = field["params"]
            parent_name, parent_field = (
                params.get("parent_table"),
                params.get("parent_field", "id"),
            )
            parent = table_map.get(parent_name) if isinstance(parent_name, str) else None
            key = (
                next((f for f in parent["fields"] if f["name"] == parent_field), None)
                if parent
                else None
            )
            if (
                not key
                or not key["primary_key"]
                or key["generator"] not in KEYS
                or key["type"] != field["type"]
            ):
                errors.append(
                    f"{table['name']}.{field['name']}: "
                    "reference a compatible deterministic primary key"
                )
                continue
            if parent_name != table["name"]:
                dependencies[table["name"]].add(parent_name)
            if type(params.get("unique", False)) is not bool:
                errors.append(f"{table['name']}.{field['name']}: unique must be a boolean")
            if type(params.get("acyclic", False)) is not bool:
                errors.append(f"{table['name']}.{field['name']}: acyclic must be a boolean")
            if params.get("acyclic") and parent_name != table["name"]:
                errors.append(
                    f"{table['name']}.{field['name']}: acyclic is only supported "
                    "for self-referencing foreign keys"
                )
            fk_dist = params.get("distribution", "uniform")
            if fk_dist not in {"uniform", "zipf", "pareto", "poisson"}:
                errors.append(
                    f"{table['name']}.{field['name']}.params.distribution: "
                    "expected uniform, zipf, pareto or poisson"
                )
            if "param" in params:
                pv = params["param"]
                if not _number(pv) or pv <= 0 or (fk_dist == "zipf" and pv <= 1):
                    errors.append(
                        f"{table['name']}.{field['name']}.params.param: "
                        "expected positive parameter (>1 for zipf)"
                    )
            if (
                params.get("unique")
                and _integer(table["rows_count"], 1, max_rows)
                and _integer(parent["rows_count"], 1, max_rows)
                and table["rows_count"] > parent["rows_count"]
            ):
                errors.append(
                    f"{table['name']}.{field['name']}: "
                    "unique references exceed the parent row count"
                )
        # Check M:N unique pair capacity for composite PK or unique_together over 2 FK fields
        pk_names = [f["name"] for f in table["fields"] if f["primary_key"]]
        unique_groups = list(table.get("unique_together", []))
        if len(pk_names) >= 2:
            unique_groups.append(pk_names)
        field_by_name = {f["name"]: f for f in table["fields"]}
        for group in unique_groups:
            if len(group) == 2 and all(
                field_by_name.get(fn, {}).get("generator") == "foreign_key" for fn in group
            ):
                p1 = table_map.get(field_by_name[group[0]]["params"].get("parent_table"))
                p2 = table_map.get(field_by_name[group[1]]["params"].get("parent_table"))
                if p1 and p2 and _integer(table["rows_count"], 1, max_rows):
                    if table["rows_count"] > p1["rows_count"] * p2["rows_count"]:
                        errors.append(
                            f"{table['name']}: rows_count exceeds unique FK pair capacity"
                        )
    pending = deque(name for name, deps in dependencies.items() if not deps)
    order = []
    while pending:
        name = pending.popleft()
        order.append(table_map[name])
        for other, deps in dependencies.items():
            if name in deps:
                deps.remove(name)
                if not deps:
                    pending.append(other)
    if len(order) != len(table_map):
        errors.append("Foreign-key dependencies contain a cycle")
    splits = config.get("splits")
    if splits is not None:
        if isinstance(splits, dict):
            _unknown(splits, {"train", "validation", "test", "group_by"}, "splits", errors)
        if (
            not isinstance(splits, dict)
            or any(
                not _number(splits.get(k, 0)) or not 0 <= splits.get(k, 0) <= 1
                for k in ("train", "validation", "test")
            )
            or abs(sum(splits.get(k, 0) for k in ("train", "validation", "test")) - 1) > 1e-8
        ):
            errors.append(
                "splits: train, validation and test fractions must be nonnegative and sum to 1"
            )
        elif config["format"] in {"sql", "sqlite"}:
            errors.append("splits: SQL/SQLite export does not support dataset splits")
        elif "group_by" in splits and (
            not isinstance(splits["group_by"], str)
            or any(
                splits["group_by"] not in {f["name"] for f in t["fields"]} for t in normalized
            )
        ):
            errors.append("splits.group_by: the field must exist in every table")
    try:
        config["llm"] = normalize_llm(config.get("llm", {}))
    except ConfigError as error:
        errors.extend(error.errors)
    if not errors:
        split_count = (
            sum(config["splits"].get(k, 0) > 0 for k in ("train", "validation", "test"))
            if config.get("splits")
            else 1
        )
        if config["rows_per_file"] == 0:
            data_files = sum(min(t["rows_count"], 256) for t in normalized) * split_count
        else:
            data_files = (
                sum(math.ceil(t["rows_count"] / config["rows_per_file"]) for t in normalized)
                * split_count
            )
        if data_files > 10_000:
            errors.append("rows_per_file: increase this limit to keep at most 10000 data files")
    if errors:
        raise ConfigError(errors)
    config["tables"] = order
    return config


def normalize_llm(raw: Any) -> dict:
    if not isinstance(raw, dict):
        raise ConfigError(["llm: expected an object"])
    try:
        llm = copy.deepcopy(raw)
    except RecursionError:
        raise ConfigError(["LLM option nesting is too deep"]) from None
    errors: list[str] = []
    _unknown(llm, LLM_KEYS, "llm", errors)
    for key, default, low, high in (
        ("retries", 1, 0, 3),
        ("max_tokens", 4096, 128, 32_768),
        ("top_k", 4, 1, 20),
    ):
        if not _integer(llm.setdefault(key, default), low, high):
            errors.append(f"llm.{key}: expected an integer in [{low}, {high}]")
    if not _number(llm.setdefault("temperature", 0.3)) or not 0 <= llm["temperature"] <= 2:
        errors.append("llm.temperature: expected a number in [0, 2]")
    if type(llm.setdefault("use_rag", True)) is not bool:
        errors.append("llm.use_rag: expected a boolean")
    sources = llm.setdefault("source_ids", [])
    if (
        not isinstance(sources, list)
        or len(sources) > 100
        or any(not isinstance(v, str) or not re.fullmatch(r"[a-f0-9]{24}", v) for v in sources)
    ):
        errors.append(
            "llm.source_ids: expected up to 100 document IDs (24 lowercase hex characters)"
        )
    if errors:
        raise ConfigError(errors)
    return llm
