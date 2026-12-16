"""Independent, exact disk-backed audit of exported procedural JSONL records."""

from __future__ import annotations

import gzip
import hashlib
import json
import math
import multiprocessing
import os
import queue
import re
import sqlite3
import tempfile
import threading
import time
import unicodedata
from collections import Counter
from collections.abc import Callable
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from pathlib import Path
from typing import Any

import orjson

from zero_data.engine import DataGenerator, GenerationCancelled
from zero_data.procedural.renderer import REACT_KEYS, canonical_record
from zero_data.procedural.runtime import contains_fact
from zero_data.resources import configure_worker_priority, plan_workers, recommend_workers
from zero_data.schema import normalize_config

_AUDIT_GEN: DataGenerator | None = None
_AUDIT_SCRATCH: Path | None = None
_AUDIT_CANCEL: Any = None
_AUDIT_MESSAGES: Any = None
_AUDIT_YIELD: Any = None
_AUDIT_TOKENIZER: Any = None


class AuditFailed(ValueError):
    def __init__(self, report: dict):
        self.report = report
        super().__init__(
            f"Procedural audit failed: {report['failures']} violations; "
            + "; ".join(item["reason"] for item in report["errors"][:3])
        )


def canonical(value) -> str:
    return orjson.dumps(value, option=orjson.OPT_SORT_KEYS).decode()


def normalized(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).casefold().split())


_MASK_RE = re.compile(r"\b[A-Z]{2,}-[A-Za-z0-9]+\b|@\w+|\+?\d[\d\s-]{4,}|\b\d+\b")
_TOK_RE = re.compile(r"[^\W_]+", re.UNICODE)


def _mask_ids_and_numbers(text: str) -> str:
    return _MASK_RE.sub("<ID>", text)


def _normalized_mi(
    joint_counts: dict[tuple[str, str], int],
    row_totals: Counter,
    col_totals: Counter,
    total: int,
) -> float:
    """Max binary token-presence normalized MI: max_t I(1_{t in req}; Y) / H(Y)."""
    if total <= 0 or len(col_totals) <= 1:
        return 0.0
    h_col = -sum((c / total) * math.log2(c / total) for c in col_totals.values() if c > 0)
    if h_col <= 1e-12:
        return 0.0
    by_tok: dict[str, dict[str, int]] = {}
    for (tok, col), cnt in joint_counts.items():
        if cnt > 0 and row_totals[tok] >= 3:
            by_tok.setdefault(tok, {})[col] = cnt
    max_nmi = 0.0
    for tok, col_map in by_tok.items():
        n_present = row_totals[tok]
        n_absent = total - n_present
        if n_present <= 0 or n_absent <= 0:
            continue
        mi = 0.0
        for col, c_total in col_totals.items():
            c1 = col_map.get(col, 0)
            c0 = c_total - c1
            p_y = c_total / total
            if c1 > 0:
                p_1y = c1 / total
                mi += p_1y * math.log2(p_1y / ((n_present / total) * p_y))
            if c0 > 0:
                p_0y = c0 / total
                mi += p_0y * math.log2(p_0y / ((n_absent / total) * p_y))
        nmi = mi / h_col
        if nmi > max_nmi:
            max_nmi = nmi
    return max(0.0, min(1.0, max_nmi))


def _strict_json(text: bytes | str):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError("duplicate JSON key")
            result[key] = value
        return result

    return json.loads(
        text,
        object_pairs_hook=pairs,
        parse_constant=lambda _v: (_ for _ in ()).throw(ValueError("non-finite JSON")),
    )


def _tokenizer():
    filename = os.environ.get("ZDG_TOKENIZER_FILE")
    if not filename:
        return (
            None,
            "No local tokenizer configured; word/character estimates are not token counts",
        )
    try:
        from tokenizers import Tokenizer

        path = Path(filename)
        if not path.is_file() or path.is_symlink() or path.stat().st_size > 100 * 1024 * 1024:
            return None, "Configured local tokenizer file is missing, symlinked or too large"
        return Tokenizer.from_file(
            str(path)
        ), "Exact counts use the explicitly supplied local tokenizer; no model/network calls"
    except (ImportError, OSError, ValueError):
        return (
            None,
            "Local tokenizer unavailable; install the optional tokenizer "
            "dependency in an isolated environment",
        )


def _init_sqlite(connection: sqlite3.Connection, *, with_meta: bool = False) -> None:
    connection.execute("PRAGMA cache_size=-8192")
    connection.execute("PRAGMA temp_store=FILE")
    connection.execute("PRAGMA journal_mode=OFF")
    connection.execute("PRAGMA synchronous=OFF")
    if with_meta:
        connection.executescript("""
            CREATE TABLE identities (kind TEXT, digest BLOB, value TEXT, split TEXT,
                uniq INTEGER, path TEXT, line INTEGER,
                PRIMARY KEY(kind,digest,value)) WITHOUT ROWID;
            CREATE TABLE rows (table_name TEXT, idx INTEGER, sid TEXT,
                step INTEGER, split TEXT, path TEXT, line INTEGER,
                PRIMARY KEY(table_name,idx)) WITHOUT ROWID;
            CREATE TABLE trajectories (sid TEXT PRIMARY KEY, table_name TEXT, split TEXT,
                expected INTEGER, count INTEGER, min_step INTEGER,
                max_step INTEGER, path TEXT, line INTEGER) WITHOUT ROWID;
        """)
    else:
        connection.executescript("""
            CREATE TABLE identities (kind TEXT, digest BLOB, value TEXT, split TEXT,
                PRIMARY KEY(kind,digest,value)) WITHOUT ROWID;
            CREATE TABLE rows (table_name TEXT, idx INTEGER, sid TEXT,
                step INTEGER, split TEXT,
                PRIMARY KEY(table_name,idx)) WITHOUT ROWID;
            CREATE TABLE trajectories (sid TEXT PRIMARY KEY, table_name TEXT, split TEXT,
                expected INTEGER, count INTEGER, min_step INTEGER,
                max_step INTEGER) WITHOUT ROWID;
        """)


def _audit_unit(
    generator: DataGenerator,
    connection: sqlite3.Connection,
    path: Path,
    table_name: str,
    start_byte: int,
    end_byte: int | None,
    tokenizer: Any,
    limit: int,
    *,
    cancelled: Callable[[], bool] | None = None,
    progress_cb: Callable[[int], None] | None = None,
    yield_ratio: Any = None,
    cancel_event: Any = None,
    with_meta: bool = False,
) -> dict:
    scenario = generator.scenarios[table_name]
    quality = scenario.runtime.pack["quality"]
    profile = scenario.runtime.pack["profile"]
    expected_fields = {f["name"] for f in generator.table_map[table_name]["fields"]}
    suffix = "<|im_end|>\n" if profile["kind"] == "qwen-react" else profile["completion_suffix"]

    counters = {
        key: Counter() for key in ("splits", "buckets", "outcomes", "paths", "list_positions")
    }
    table_counts: Counter = Counter()
    positions: dict[str, Counter] = {}
    failed_checks: Counter = Counter()
    errors: list[dict] = []
    failures = 0
    processed = 0
    empty_memory = 0
    nonliteral = 0
    payload_count = 0
    max_chars = 0
    max_tokens = 0
    max_memory_tokens = 0
    pending_progress = 0
    unigrams: set[str] = set()
    bigrams: set[tuple[str, str]] = set()
    trigrams: set[tuple[str, str, str]] = set()
    total_1 = 0
    total_2 = 0
    total_3 = 0
    req_tok_counts: Counter = Counter()
    req_bucket_joint: Counter = Counter()
    req_outcome_joint: Counter = Counter()

    def fail(
        reason: str,
        file_name: str = "",
        line: int = 0,
        check: str = "structural_grounding_trajectories",
    ) -> None:
        nonlocal failures
        failures += 1
        failed_checks[check] += 1
        if len(errors) < limit:
            errors.append({"file": file_name, "line": line, "reason": reason})

    def identity(
        kind: str, value: str, split: str, *, unique: bool = False, line: int = 0
    ) -> None:
        digest = hashlib.sha256(value.encode()).digest()
        previous = connection.execute(
            "SELECT split FROM identities WHERE kind=? AND digest=? AND value=?",
            (kind, digest, value),
        ).fetchone()
        if previous:
            if previous[0] != split:
                fail(f"{kind}: cross-split leakage", path.name, line, "duplicates_leakage")
            elif unique:
                fail(f"{kind}: duplicate record/payload", path.name, line, "duplicates_leakage")
        else:
            if with_meta:
                connection.execute(
                    "INSERT INTO identities VALUES(?,?,?,?,?,?,?)",
                    (kind, digest, value, split, int(unique), path.name, line),
                )
            else:
                connection.execute(
                    "INSERT INTO identities VALUES(?,?,?,?)", (kind, digest, value, split)
                )

    opener = gzip.open if path.name.endswith(".gz") else open
    batch_started = time.perf_counter()
    with opener(path, "rb") as stream:
        if start_byte > 0:
            stream.seek(start_byte)
        line_number = 0
        while True:
            if end_byte is not None and stream.tell() >= end_byte:
                break
            line = stream.readline(4 * 1024 * 1024 + 1)
            if not line:
                break
            line_number += 1
            if cancelled and cancelled():
                raise GenerationCancelled()
            if len(line) > 4 * 1024 * 1024:
                fail("JSONL record exceeds 4 MiB", path.name, line_number)
                break
            processed += 1
            pending_progress += 1
            try:
                record = _strict_json(line)
                if not isinstance(record, dict) or set(record) != expected_fields:
                    raise ValueError("Record keys do not match scenario schema")
                provenance = record["provenance"]
                index = provenance["record_index"]
                if type(index) is not int:
                    raise ValueError("record_index must be an integer")
                expected = scenario.record(index, copy_record=False)
                if canonical(record) != canonical(expected):
                    raise ValueError(
                        "Record differs from grounded deterministic replay "
                        "(request, target, facts, state, history or renderer)"
                    )
                record = canonical_record(record, profile)
                filename_split = next(
                    (
                        split
                        for split in ("train", "validation", "test")
                        if f".{profile.get('split_names', {}).get(split, split)}." in path.name
                    ),
                    "all",
                )
                if record["split"] != filename_split:
                    raise ValueError("Record split disagrees with shard filename/plan")
                completion = record["completion"]
                if record["text"] != record["prompt"] + completion or record[
                    "assistant_prefix_end_char"
                ] != len(record["prompt"]):
                    raise ValueError("Text/prefix boundary violates renderer contract")
                if suffix and not completion.endswith(suffix):
                    raise ValueError("Completion is missing the profile suffix")
                content = completion[: -len(suffix)] if suffix else completion
                messages = record["messages"]
                assistant_ok = (
                    content.endswith(messages[-1]["content"])
                    if profile["kind"] == "pretraining"
                    else messages[-1] == {"role": "assistant", "content": content}
                )
                if (
                    len(messages) != 3 + 2 * len(record["history"])
                    or not assistant_ok
                    or messages[1] != {"role": "user", "content": record["request"]}
                ):
                    raise ValueError(
                        "Structured messages disagree with request/completion/history"
                    )
                if profile["kind"] == "qwen-react":
                    payload = _strict_json(content)
                    if tuple(payload) != REACT_KEYS:
                        raise ValueError("Completion must have five keys in contract order")
                    branches = sum(
                        payload[k] is not None
                        for k in ("tool", "final_answer", "clarification")
                    )
                    if branches != 1 or (payload["tool"] is None) != (payload["args"] is None):
                        raise ValueError("Completion has ambiguous outcome or invalid args")
                    if (
                        not isinstance(payload["thought"], str)
                        or len(payload["thought"]) > 512
                        or any(
                            payload[key] != record["target"].get(key) for key in REACT_KEYS[1:]
                        )
                    ):
                        raise ValueError("Completion disagrees with canonical target")
                    if (
                        quality.get("min_thought_chars", 0) > 0
                        and len(payload["thought"].strip()) < quality["min_thought_chars"]
                    ):
                        fail(
                            "thought shorter than min_thought_chars "
                            f"({quality['min_thought_chars']})",
                            path.name,
                            line_number,
                            "structural_grounding_trajectories",
                        )
                    if quality.get("check_not_found_grounding") and any(
                        isinstance(h.get("observation"), dict)
                        and (
                            h["observation"].get("status") == "not_found"
                            or h["observation"].get("items") == []
                        )
                        for h in record["history"]
                    ):
                        hidden_vals = [
                            v
                            for v in provenance.get("semantic_key", {}).values()
                            if isinstance(v, str)
                            and v
                            and not contains_fact(record["request"], v)
                            and not contains_fact(provenance.get("memory"), v)
                            and not any(
                                contains_fact(h.get("observation"), v)
                                for h in record["history"]
                            )
                        ]
                        out_text = " ".join(
                            str(x)
                            for x in (
                                payload.get("thought"),
                                payload.get("final_answer"),
                                payload.get("clarification"),
                            )
                            if x
                        )
                        if any(contains_fact(out_text, hv) for hv in hidden_vals):
                            fail(
                                "not_found response/thought hallucinated unrevealed entity",
                                path.name,
                                line_number,
                                "structural_grounding_trajectories",
                            )
                    for turn, item in enumerate(record["history"]):
                        previous = _strict_json(messages[2 + 2 * turn]["content"])
                        if messages[2 + 2 * turn]["role"] != "assistant" or previous != {
                            "thought": item["thought"],
                            **{key: item["target"].get(key) for key in REACT_KEYS[1:]},
                        }:
                            raise ValueError("Assistant history disagrees with target")
                        observation = messages[3 + 2 * turn]
                        if (
                            observation["role"] != "tool"
                            or observation["name"] != item["target"]["tool"]
                            or _strict_json(observation["content"]) != item["observation"]
                        ):
                            raise ValueError("Tool history disagrees with observation")
                try:
                    if with_meta:
                        connection.execute(
                            "INSERT INTO rows VALUES(?,?,?,?,?,?,?)",
                            (
                                table_name,
                                index,
                                record["scenario_id"],
                                provenance["step"],
                                record["split"],
                                path.name,
                                line_number,
                            ),
                        )
                    else:
                        connection.execute(
                            "INSERT INTO rows VALUES(?,?,?,?,?)",
                            (
                                table_name,
                                index,
                                record["scenario_id"],
                                provenance["step"],
                                record["split"],
                            ),
                        )
                except sqlite3.IntegrityError:
                    fail(
                        "Duplicate absolute record index",
                        path.name,
                        line_number,
                        "duplicates_leakage",
                    )
                sid = record["scenario_id"]
                trajectory = connection.execute(
                    "SELECT split,expected FROM trajectories WHERE sid=?", (sid,)
                ).fetchone()
                if trajectory and trajectory != (record["split"], provenance["steps"]):
                    fail("Trajectory metadata/split changed", path.name, line_number)
                if with_meta:
                    connection.execute(
                        "INSERT INTO trajectories VALUES(?,?,?,?,1,?,?,?,?) "
                        "ON CONFLICT(sid) DO UPDATE SET count=count+1,"
                        "min_step=min(min_step,excluded.min_step),"
                        "max_step=max(max_step,excluded.max_step)",
                        (
                            sid,
                            table_name,
                            record["split"],
                            provenance["steps"],
                            provenance["step"],
                            provenance["step"],
                            path.name,
                            line_number,
                        ),
                    )
                else:
                    connection.execute(
                        "INSERT INTO trajectories VALUES(?,?,?,?,1,?,?) "
                        "ON CONFLICT(sid) DO UPDATE SET count=count+1,"
                        "min_step=min(min_step,excluded.min_step),"
                        "max_step=max(max_step,excluded.max_step)",
                        (
                            sid,
                            table_name,
                            record["split"],
                            provenance["steps"],
                            provenance["step"],
                            provenance["step"],
                        ),
                    )
                identity_checks = [
                    ("id", record["id"], True),
                    ("family_id", record["family_id"], False),
                    ("scenario_id", sid, False),
                    ("request", normalized(record["request"]), False),
                    ("prompt_completion", canonical([record["prompt"], completion]), True),
                ]
                if record["prompt"]:
                    identity_checks.append(("prompt", record["prompt"], False))
                for kind, value, unique in identity_checks:
                    identity(kind, value, record["split"], unique=unique, line=line_number)
                if record["outcome"] == "tool":
                    args = record["target"]["args"]
                    for argument in quality["payload_args"]:
                        if argument in args:
                            payload_count += 1
                            identity(
                                "payload",
                                canonical(args[argument]),
                                record["split"],
                                unique=quality["unique_payloads"],
                                line=line_number,
                            )
                            if quality.get("unique_masked_payloads"):
                                identity(
                                    "masked_payload",
                                    _mask_ids_and_numbers(str(args[argument])),
                                    record["split"],
                                    unique=True,
                                    line=line_number,
                                )
                toks = _TOK_RE.findall(content.casefold())
                if toks:
                    total_1 += len(toks)
                    unigrams.update(toks)
                    if len(toks) >= 2:
                        total_2 += len(toks) - 1
                        bigrams.update(zip(toks, toks[1:], strict=False))
                    if len(toks) >= 3:
                        total_3 += len(toks) - 2
                        trigrams.update(zip(toks, toks[1:], toks[2:], strict=False))
                req_toks = set(_TOK_RE.findall(record["request"].casefold()))
                for rt in req_toks:
                    req_tok_counts[rt] += 1
                    req_bucket_joint[(rt, record["bucket"])] += 1
                    req_outcome_joint[(rt, record["outcome"])] += 1
                for name, key in (
                    ("splits", "split"),
                    ("buckets", "bucket"),
                    ("outcomes", "outcome"),
                ):
                    counters[name][record[key]] += 1
                counters["paths"][provenance["path"]] += 1
                table_counts["rows"] += 1
                table_counts["empty_memory"] += not provenance["memory"]
                table_counts["nonliteral"] += provenance["nonliteral"] is True
                empty_memory += not provenance["memory"]
                nonliteral += provenance["nonliteral"] is True
                table_counts["grounded_tool_rows"] += (
                    record["outcome"] == "tool" and provenance["identity_grounded"]
                )
                if selection := provenance.get("selection"):
                    key = str(selection["items"])
                    histogram = positions.setdefault(key, Counter())
                    histogram[str(selection["position"])] += 1
                    counters["list_positions"][
                        f"{table_name}:{key}:{selection['position']}"
                    ] += 1
                max_chars = max(max_chars, len(record["text"]))
                if tokenizer is not None:
                    token_count = len(tokenizer.encode(record["text"]).ids)
                    memory_count = len(tokenizer.encode(canonical(provenance["memory"])).ids)
                    max_tokens = max(max_tokens, token_count)
                    max_memory_tokens = max(max_memory_tokens, memory_count)
                    if (
                        token_count > quality["context_tokens"]
                        or memory_count > quality["memory_tokens"]
                    ):
                        fail(
                            "Exact local-tokenizer context/memory budget exceeded",
                            path.name,
                            line_number,
                            "token_budgets",
                        )
                if pending_progress >= 500:
                    connection.commit()
                    if progress_cb:
                        progress_cb(pending_progress)
                    pending_progress = 0
                    if yield_ratio is not None:
                        ratio = float(yield_ratio.value)
                        if ratio > 0.001:
                            work_dt = time.perf_counter() - batch_started
                            pause = min(0.025, work_dt * ratio / max(1.0 - ratio, 0.1))
                            if pause >= 0.001:
                                if cancel_event is not None:
                                    cancel_event.wait(pause)
                                else:
                                    time.sleep(pause)
                        batch_started = time.perf_counter()
            except (ValueError, KeyError, TypeError, RecursionError, OverflowError) as error:
                fail(str(error), path.name, line_number)

    connection.commit()
    if pending_progress and progress_cb:
        progress_cb(pending_progress)

    return {
        "table_name": table_name,
        "processed": processed,
        "empty_memory": empty_memory,
        "nonliteral": nonliteral,
        "payload_count": payload_count,
        "max_chars": max_chars,
        "max_tokens": max_tokens,
        "max_memory_tokens": max_memory_tokens,
        "counters": {k: dict(v) for k, v in counters.items()},
        "table_counts": dict(table_counts),
        "positions": {k: dict(v) for k, v in positions.items()},
        "failed_checks": dict(failed_checks),
        "errors": errors,
        "failures": failures,
        "unigrams": unigrams,
        "bigrams": bigrams,
        "trigrams": trigrams,
        "total_1": total_1,
        "total_2": total_2,
        "total_3": total_3,
        "req_tok_counts": req_tok_counts,
        "req_bucket_joint": req_bucket_joint,
        "req_outcome_joint": req_outcome_joint,
    }


def _audit_worker_init(
    config: dict, scratch: str, cancel_event: Any, messages: Any, yield_ratio: Any
) -> None:
    global \
        _AUDIT_GEN, \
        _AUDIT_SCRATCH, \
        _AUDIT_CANCEL, \
        _AUDIT_MESSAGES, \
        _AUDIT_YIELD, \
        _AUDIT_TOKENIZER
    configure_worker_priority()
    _AUDIT_GEN = DataGenerator(config)
    _AUDIT_SCRATCH = Path(scratch)
    _AUDIT_CANCEL = cancel_event
    _AUDIT_MESSAGES = messages
    _AUDIT_YIELD = yield_ratio
    _AUDIT_TOKENIZER, _ = _tokenizer()


def _audit_worker_run(args: tuple[int, str, str, int, int | None, int]) -> dict:
    assert _AUDIT_GEN is not None and _AUDIT_SCRATCH is not None
    unit_idx, path_str, table_name, start_byte, end_byte, limit = args
    db_path = _AUDIT_SCRATCH / f"part-{unit_idx}.sqlite"
    connection = sqlite3.connect(str(db_path))
    try:
        _init_sqlite(connection, with_meta=True)
        res = _audit_unit(
            _AUDIT_GEN,
            connection,
            Path(path_str),
            table_name,
            start_byte,
            end_byte,
            _AUDIT_TOKENIZER,
            limit,
            cancelled=_AUDIT_CANCEL.is_set,
            progress_cb=lambda count: _AUDIT_MESSAGES.put(("rows", count)),
            yield_ratio=_AUDIT_YIELD,
            cancel_event=_AUDIT_CANCEL,
            with_meta=True,
        )
        res["db_path"] = str(db_path)
        return res
    finally:
        connection.close()


def _split_jsonl_byte_ranges(path: Path, parts: int) -> list[tuple[int, int | None]]:
    size = path.stat().st_size
    if parts <= 1 or size <= 256 * 1024:
        return [(0, None)]
    ranges: list[tuple[int, int | None]] = []
    with path.open("rb") as stream:
        start = 0
        for i in range(1, parts):
            target = (size * i) // parts
            if target <= start:
                continue
            stream.seek(target)
            stream.readline()
            end = stream.tell()
            if end > start:
                ranges.append((start, end))
                start = end
        if start < size:
            ranges.append((start, None))
    return ranges or [(0, None)]


def audit_dataset(
    directory: str | Path,
    config: dict | None = None,
    *,
    cancelled: Callable[[], bool] | None = None,
    progress: Callable[[int, int], None] | None = None,
    files: list[Path] | None = None,
    yield_ratio: Any = None,
) -> dict:
    directory = Path(directory)
    if config is None:
        schema_path = directory / "schema.json"
        if schema_path.is_symlink() or schema_path.stat().st_size > 2_200_000:
            raise ValueError("Audit schema must be a bounded regular local file")
    config = normalize_config(
        config if config is not None else _strict_json((directory / "schema.json").read_bytes())
    )
    if config.get("seed") is None:
        schema_path = directory / "schema.json"
        if schema_path.is_file() and not schema_path.is_symlink():
            saved_schema = _strict_json(schema_path.read_bytes())
            if isinstance(saved_schema, dict) and type(saved_schema.get("seed")) is int:
                config = {**config, "seed": saved_schema["seed"]}
    generator = DataGenerator(config)
    started = time.perf_counter()
    tokenizer, token_note = _tokenizer()
    total = sum(runtime.plan.rows for runtime in generator.scenarios.values())
    counters: dict[str, Counter] = {
        key: Counter() for key in ("splits", "buckets", "outcomes", "paths", "list_positions")
    }
    table_counters = {name: Counter() for name in generator.scenarios}
    positions: dict[str, dict[str, Counter]] = {name: {} for name in generator.scenarios}
    failed_checks: Counter = Counter()
    errors, failures, processed, empty_memory, nonliteral, payload_count = [], 0, 0, 0, 0, 0
    max_chars, max_tokens, max_memory_tokens, index_bytes = 0, 0, 0, 0
    unigrams: set[str] = set()
    bigrams: set[tuple[str, str]] = set()
    trigrams: set[tuple[str, str, str]] = set()
    total_1, total_2, total_3 = 0, 0, 0
    req_tok_counts: Counter = Counter()
    req_bucket_joint: Counter = Counter()
    req_outcome_joint: Counter = Counter()
    limit = max(
        (r.runtime.pack["quality"]["max_errors"] for r in generator.scenarios.values()),
        default=50,
    )

    def fail(
        reason: str,
        path: str = "",
        line: int = 0,
        check: str = "structural_grounding_trajectories",
    ):
        nonlocal failures
        failures += 1
        failed_checks[check] += 1
        if len(errors) < limit:
            errors.append({"file": path, "line": line, "reason": reason})

    if not generator.scenarios:
        return {
            "version": 1,
            "status": "not_checked",
            "failures": 0,
            "rows": 0,
            "errors": [],
            "checks": {
                "procedural": {
                    "status": "not_checked",
                    "reason": "No scenario tables in schema",
                }
            },
            "seconds": 0,
        }
    if config["format"] != "jsonl":
        return {
            "version": 1,
            "status": "not_checked",
            "failures": 0,
            "rows": 0,
            "errors": [],
            "checks": {
                "procedural": {
                    "status": "not_checked",
                    "reason": "Independent training audit requires JSONL; other formats "
                    "keep existing serialization semantics",
                }
            },
            "seconds": 0,
        }
    selected = (
        files
        if files is not None
        else list(directory.glob("*.jsonl")) + list(directory.glob("*.jsonl.gz"))
    )
    selected = sorted(
        p
        for p in selected
        if ".provenance." not in p.name
        and ".train_ready." not in p.name
        and p.name != "provenance.jsonl"
    )
    for filename, expected in (
        ("rule-packs.json", config.get("rule_packs", {})),
        (
            "family-split.json",
            {name: scenario.plan.summary() for name, scenario in generator.scenarios.items()},
        ),
    ):
        snapshot = directory / filename
        try:
            if (
                snapshot.is_symlink()
                or snapshot.stat().st_size > 2_200_000
                or _strict_json(snapshot.read_bytes()) != expected
            ):
                fail(
                    f"{filename}: snapshot differs from supplied configuration/plan",
                    check="snapshots",
                )
        except (OSError, ValueError, RecursionError):
            fail(f"{filename}: required local snapshot missing or invalid", check="snapshots")

    valid_files: list[tuple[Path, str]] = []
    for path in selected:
        table_name = next(
            (
                name
                for name in generator.scenarios
                if path.name == f"{name}.jsonl" or path.name.startswith(f"{name}.")
            ),
            None,
        )
        if table_name is None:
            continue
        if path.is_symlink() or path.parent.resolve() != directory.resolve():
            fail("Audit input must be an owned regular shard, not a symlink", path.name)
            continue
        valid_files.append((path, table_name))

    w_audit = plan_workers(
        config["workers"],
        max(1, len(valid_files), recommend_workers()),
        total_rows=total,
        procedural=True,
    )
    work_units: list[tuple[Path, str, int, int | None]] = []
    if len(valid_files) == 1 and w_audit > 1 and not valid_files[0][0].name.endswith(".gz"):
        single_path, single_table = valid_files[0]
        for sb, eb in _split_jsonl_byte_ranges(single_path, w_audit):
            work_units.append((single_path, single_table, sb, eb))
    else:
        for path, table_name in valid_files:
            work_units.append((path, table_name, 0, None))

    temporary_root = Path(os.environ.get("ZDG_AUDIT_TMP_DIR", str(directory.parent)))
    temporary_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="zero-data-audit-", dir=temporary_root) as scratch:
        connection = sqlite3.connect(str(Path(scratch) / "index.sqlite"))
        try:
            _init_sqlite(connection, with_meta=False)

            if w_audit > 1 and len(work_units) > 1:
                context = multiprocessing.get_context("spawn")
                cancel_event = context.Event()
                messages = context.Queue()
                pool = ProcessPoolExecutor(
                    max_workers=min(w_audit, len(work_units)),
                    mp_context=context,
                    initializer=_audit_worker_init,
                    initargs=(config, scratch, cancel_event, messages, yield_ratio),
                )
                live_processed = 0

                def drain(*, notify: bool = True) -> None:
                    nonlocal live_processed
                    while True:
                        try:
                            _kind, value = messages.get_nowait()
                        except queue.Empty:
                            break
                        if notify:
                            live_processed += value
                            if progress:
                                progress(min(live_processed, total), total)

                pending = {
                    pool.submit(
                        _audit_worker_run,
                        (idx, str(p), tbl, sb, eb, limit),
                    )
                    for idx, (p, tbl, sb, eb) in enumerate(work_units)
                }
                unit_results: list[dict] = []
                try:
                    while pending:
                        if cancelled and cancelled():
                            raise GenerationCancelled()
                        done, _ = wait(pending, timeout=0.1, return_when=FIRST_COMPLETED)
                        drain(notify=True)
                        for future in done:
                            pending.remove(future)
                            unit_results.append(future.result())
                    drain(notify=True)
                finally:
                    cancel_event.set()
                    shutdown = threading.Thread(
                        target=pool.shutdown, kwargs={"wait": True, "cancel_futures": True}
                    )
                    shutdown.start()
                    try:
                        while shutdown.is_alive():
                            drain(notify=False)
                            shutdown.join(timeout=0.1)
                        drain(notify=False)
                    finally:
                        messages.close()
                        messages.join_thread()

                for res in unit_results:
                    processed += res["processed"]
                    empty_memory += res["empty_memory"]
                    nonliteral += res["nonliteral"]
                    payload_count += res["payload_count"]
                    max_chars = max(max_chars, res["max_chars"])
                    max_tokens = max(max_tokens, res["max_tokens"])
                    max_memory_tokens = max(max_memory_tokens, res["max_memory_tokens"])
                    for k, d in res["counters"].items():
                        counters[k].update(d)
                    table_counters[res["table_name"]].update(res["table_counts"])
                    for length, hist in res["positions"].items():
                        positions[res["table_name"]].setdefault(length, Counter()).update(hist)
                    failed_checks.update(res["failed_checks"])
                    failures += res["failures"]
                    unigrams.update(res["unigrams"])
                    bigrams.update(res["bigrams"])
                    trigrams.update(res["trigrams"])
                    total_1 += res["total_1"]
                    total_2 += res["total_2"]
                    total_3 += res["total_3"]
                    req_tok_counts.update(res["req_tok_counts"])
                    req_bucket_joint.update(res["req_bucket_joint"])
                    req_outcome_joint.update(res["req_outcome_joint"])
                    for err in res["errors"]:
                        if len(errors) < limit:
                            errors.append(err)

                    db_path = Path(res["db_path"])
                    connection.execute("ATTACH DATABASE ? AS part", (str(db_path),))
                    for dup_path, dup_line in connection.execute(
                        "SELECT p.path, p.line FROM part.rows p "
                        "JOIN main.rows m ON m.table_name=p.table_name AND m.idx=p.idx"
                    ):
                        fail(
                            "Duplicate absolute record index",
                            dup_path,
                            dup_line,
                            "duplicates_leakage",
                        )
                    connection.execute(
                        "INSERT OR IGNORE INTO main.rows "
                        "SELECT table_name, idx, sid, step, split FROM part.rows"
                    )
                    for t_path, t_line in connection.execute(
                        "SELECT p.path, p.line FROM part.trajectories p "
                        "JOIN main.trajectories m ON m.sid=p.sid "
                        "WHERE m.split<>p.split OR m.expected<>p.expected"
                    ):
                        fail("Trajectory metadata/split changed", t_path, t_line)
                    connection.execute(
                        "INSERT INTO main.trajectories "
                        "SELECT sid, table_name, split, expected, count, min_step, max_step "
                        "FROM part.trajectories WHERE 1=1 "
                        "ON CONFLICT(sid) DO UPDATE SET count=count+excluded.count,"
                        "min_step=min(min_step,excluded.min_step),"
                        "max_step=max(max_step,excluded.max_step)"
                    )
                    for kind, i_path, i_line in connection.execute(
                        "SELECT p.kind, p.path, p.line FROM part.identities p "
                        "JOIN main.identities m "
                        "ON m.kind=p.kind AND m.digest=p.digest AND m.value=p.value "
                        "WHERE m.split<>p.split"
                    ):
                        fail(
                            f"{kind}: cross-split leakage", i_path, i_line, "duplicates_leakage"
                        )
                    for kind, i_path, i_line in connection.execute(
                        "SELECT p.kind, p.path, p.line FROM part.identities p "
                        "JOIN main.identities m "
                        "ON m.kind=p.kind AND m.digest=p.digest AND m.value=p.value "
                        "WHERE p.uniq=1 AND m.split=p.split"
                    ):
                        fail(
                            f"{kind}: duplicate record/payload",
                            i_path,
                            i_line,
                            "duplicates_leakage",
                        )
                    connection.execute(
                        "INSERT OR IGNORE INTO main.identities "
                        "SELECT kind, digest, value, split FROM part.identities"
                    )
                    connection.commit()
                    connection.execute("DETACH DATABASE part")
                    db_path.unlink(missing_ok=True)
            else:
                for path, table_name, sb, eb in work_units:
                    res = _audit_unit(
                        generator,
                        connection,
                        path,
                        table_name,
                        sb,
                        eb,
                        tokenizer,
                        limit,
                        cancelled=cancelled,
                        progress_cb=(
                            (lambda c, base=processed: progress(min(base + c, total), total))
                            if progress
                            else None
                        ),
                        yield_ratio=yield_ratio,
                        with_meta=False,
                    )
                    processed += res["processed"]
                    empty_memory += res["empty_memory"]
                    nonliteral += res["nonliteral"]
                    payload_count += res["payload_count"]
                    max_chars = max(max_chars, res["max_chars"])
                    max_tokens = max(max_tokens, res["max_tokens"])
                    max_memory_tokens = max(max_memory_tokens, res["max_memory_tokens"])
                    for k, d in res["counters"].items():
                        counters[k].update(d)
                    table_counters[table_name].update(res["table_counts"])
                    for length, hist in res["positions"].items():
                        positions[table_name].setdefault(length, Counter()).update(hist)
                    failed_checks.update(res["failed_checks"])
                    failures += res["failures"]
                    unigrams.update(res["unigrams"])
                    bigrams.update(res["bigrams"])
                    trigrams.update(res["trigrams"])
                    total_1 += res["total_1"]
                    total_2 += res["total_2"]
                    total_3 += res["total_3"]
                    req_tok_counts.update(res["req_tok_counts"])
                    req_bucket_joint.update(res["req_bucket_joint"])
                    req_outcome_joint.update(res["req_outcome_joint"])
                    for err in res["errors"]:
                        if len(errors) < limit:
                            errors.append(err)

            for table_name, scenario in generator.scenarios.items():
                actual = connection.execute(
                    "SELECT count(*), min(idx), max(idx) FROM rows WHERE table_name=?",
                    (table_name,),
                ).fetchone()
                if actual != (scenario.plan.rows, 0, scenario.plan.rows - 1):
                    fail(
                        f"{table_name}: missing/extra records "
                        "or incomplete absolute index range"
                    )
            broken = connection.execute(
                "SELECT count(*) FROM trajectories WHERE count<>expected "
                "OR min_step<>0 OR max_step<>expected-1"
            ).fetchone()[0]
            if broken:
                fail(f"{broken} incomplete/duplicated trajectories")
            distinct_payloads = connection.execute(
                "SELECT count(*) FROM identities WHERE kind='payload'"
            ).fetchone()[0]
            distinct_masked_payloads = connection.execute(
                "SELECT count(*) FROM identities WHERE kind='masked_payload'"
            ).fetchone()[0]
            families = connection.execute(
                "SELECT split,count(*) FROM identities WHERE kind='family_id' GROUP BY split"
            ).fetchall()
            d1 = round(len(unigrams) / max(total_1, 1), 6)
            d2 = round(len(bigrams) / max(total_2, 1), 6)
            d3 = round(len(trigrams) / max(total_3, 1), 6)
            mi_bucket = round(
                _normalized_mi(
                    req_bucket_joint, req_tok_counts, counters["buckets"], processed
                ),
                6,
            )
            mi_outcome = round(
                _normalized_mi(
                    req_outcome_joint, req_tok_counts, counters["outcomes"], processed
                ),
                6,
            )
            shortcut_mi = max(mi_bucket, mi_outcome)
            for name, scenario in generator.scenarios.items():
                quality = scenario.runtime.pack["quality"]
                for dn, val, key in (
                    ("distinct_1", d1, "min_distinct_1"),
                    ("distinct_2", d2, "min_distinct_2"),
                    ("distinct_3", d3, "min_distinct_3"),
                ):
                    if key in quality and val < quality[key]:
                        fail(
                            f"{name}.{dn}: {val:.4f} below {quality[key]:.4f}",
                            check="diversity",
                        )
                if "max_shortcut_mi" in quality and shortcut_mi > quality["max_shortcut_mi"]:
                    fail(
                        f"{name}.shortcut_mi: {shortcut_mi:.4f} exceeds "
                        f"{quality['max_shortcut_mi']:.4f}",
                        check="shortcut_leakage",
                    )
            for scenario in generator.scenarios.values():
                quality = scenario.runtime.pack["quality"]
                if quality["require_tokenizer"] and tokenizer is None:
                    fail(
                        "Exact tokenizer verification required "
                        "but no local tokenizer is available",
                        check="token_budgets",
                    )
            for name, scenario in generator.scenarios.items():
                quality = scenario.runtime.pack["quality"]
                counts = table_counters[name]
                for metric, bounds in quality["ranges"].items():
                    denominator = (
                        counts["rows"]
                        if metric == "empty_memory"
                        else counts["grounded_tool_rows"]
                    )
                    fraction = counts[metric] / max(denominator, 1)
                    if not bounds[0] <= fraction <= bounds[1]:
                        fail(
                            f"{name}.{metric}: measured fraction {fraction:.6f} "
                            "outside authored range",
                            check="coverage",
                        )
                if quality["list_positions"] == "all":
                    if not positions[name]:
                        fail(
                            f"{name}: list position coverage required "
                            "but no selections recorded",
                            check="coverage",
                        )
                    for length, histogram in positions[name].items():
                        if set(histogram) != {str(i) for i in range(int(length))}:
                            fail(
                                f"{name}: correct element does not cover "
                                f"all {length} list positions",
                                check="coverage",
                            )
            connection.commit()
            index_bytes = (Path(scratch) / "index.sqlite").stat().st_size
        finally:
            connection.close()
    if progress:
        progress(processed, total)
    return {
        "version": 1,
        "status": "failed" if failures else "passed",
        "rows": processed,
        "expected_rows": total,
        "failures": failures,
        "errors": errors,
        "seconds": round(time.perf_counter() - started, 6),
        "metrics": {
            **{k: dict(v) for k, v in counters.items()},
            "families_by_split": dict(families),
            "empty_memory_fraction": empty_memory / max(processed, 1),
            "nonliteral_fraction": nonliteral
            / max(sum(c["grounded_tool_rows"] for c in table_counters.values()), 1),
            "by_table": {
                name: {
                    **dict(counts),
                    "empty_memory_fraction": counts["empty_memory"] / max(counts["rows"], 1),
                    "nonliteral_fraction": counts["nonliteral"]
                    / max(counts["grounded_tool_rows"], 1),
                    "list_positions": {
                        length: dict(hist) for length, hist in positions[name].items()
                    },
                }
                for name, counts in table_counters.items()
            },
            "payloads": payload_count,
            "unique_payloads": distinct_payloads,
            "unique_payload_fraction": distinct_payloads / max(payload_count, 1),
            "masked_unique_payloads": distinct_masked_payloads,
            "masked_unique_payload_fraction": distinct_masked_payloads / max(payload_count, 1),
            "distinct_1": d1,
            "distinct_2": d2,
            "distinct_3": d3,
            "shortcut_mi": shortcut_mi,
            "shortcut_mi_bucket": mi_bucket,
            "shortcut_mi_outcome": mi_outcome,
            "max_characters": max_chars,
            "max_tokens": max_tokens if tokenizer else None,
            "max_memory_tokens": max_memory_tokens if tokenizer else None,
            "audit_index_bytes": index_bytes,
        },
        "checks": {
            "structural_grounding_trajectories": {
                "status": "failed"
                if failed_checks["structural_grounding_trajectories"]
                else "passed",
                "method": "Actual files + deterministic semantic replay",
            },
            "duplicates_leakage": {
                "status": "failed" if failed_checks["duplicates_leakage"] else "passed",
                "method": "Exact SQLite indexes including original values "
                "(hash collisions do not merge records)",
            },
            "token_budgets": {
                "status": "failed"
                if failed_checks["token_budgets"]
                else "passed"
                if tokenizer
                else "not_checked",
                "reason": token_note,
            },
            "snapshots": {
                "status": "failed" if failed_checks["snapshots"] else "passed",
                "method": "Local rule-pack and family-plan snapshot comparison",
            },
            "coverage": {
                "status": "failed" if failed_checks["coverage"] else "passed",
                "method": "Per-table authored ranges and recorded list positions",
            },
            "diversity": {
                "status": "failed" if failed_checks["diversity"] else "passed",
                "method": "Distinct-1/2/3 token n-gram ratios across completions",
            },
            "shortcut_leakage": {
                "status": "failed" if failed_checks["shortcut_leakage"] else "passed",
                "method": "Normalized mutual information for request tokens vs bucket/outcome",
            },
            "budget_estimates": {
                "status": "approximate" if not tokenizer else "not_checked",
                "reason": "Character limits are exact; no inferred token count is certified",
            },
            "linguistic_review": {
                "status": "not_checked",
                "reason": "Review representative complete trajectories manually; "
                "scripts cannot prove natural language quality",
            },
            "lora_training": {
                "status": "not_checked",
                "reason": "No downstream training/evaluation performed",
            },
        },
        "notes": [
            "Family-key semantics depend on authored rules; "
            "exact deduplication is not semantic-equivalence proof.",
            "Numeric suffixes and random IDs alone do not prove meaningful payload diversity.",
            "Top-level passed means implemented mandatory checks passed, "
            "not all possible quality checks.",
            "audit_index_bytes is the final temporary SQLite file size, "
            "not a peak of all filesystem allocations; the index is removed after audit.",
        ],
    }
