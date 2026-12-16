"""Native batch encoders, shared process pool, double-buffered I/O and shard merging."""

from __future__ import annotations

import gzip
import math
import multiprocessing
import os
import queue
import threading
import time
from collections.abc import Callable
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from pathlib import Path
from typing import Any

import numpy as np
import orjson

# Parallelism belongs to the shard pool. Avoid N processes each starting N native threads.
os.environ.setdefault("POLARS_MAX_THREADS", "1")

from zero_data.engine import DataGenerator, GenerationCancelled
from zero_data.exporters import get_exporter
from zero_data.exporters.sql import SqliteExporter, ddl_for_table
from zero_data.generators import mix64, stable_seed
from zero_data.resources import (
    configure_worker_priority,
    detect_resources,
    plan_workers,
    recommend_workers,
)

_WORKER: DataGenerator | None = None
_CANCEL: Any = None
_MESSAGES: Any = None
_YIELD_RATIO: Any = None
_MEMORY_TARGET = 64 * 1024 * 1024


def _row_memory(table: dict) -> int:
    if "scenario" in table:
        return 128 * 1024  # Long nested histories require bounded document batches.
    estimate = 0
    for field in table["fields"]:
        p, generator, kind = field["params"], field["generator"], field["type"]
        if kind in {"integer", "float", "decimal", "boolean"}:
            estimate += 32
        elif kind == "json":
            examples = p.get("choices", [p.get("value", {})])
            estimate += max(len(orjson.dumps(v)) for v in examples) * 4 + 128
        elif "choices" in p or "value" in p:
            examples = p.get("choices", [p.get("value", "")])
            estimate += max(len(str(v)) for v in examples) * 8 + 64
        elif generator == "text" and p.get("semantic_type", "text") in {
            "text",
            "word",
            "sentence",
            "paragraph",
        }:
            words = p.get(
                "max_words",
                p.get(
                    "min_words",
                    {"word": 1, "sentence": 14, "paragraph": 70}.get(p.get("semantic_type"), 6),
                ),
            )
            length = max((len(w) for w in p.get("words", [])), default=16)
            estimate += words * (length + 1) * 8 + 64
        elif generator == "text":
            estimate += max(p.get("max_length", 64), len(p.get("mask", ""))) * 8 + 64
        elif generator == "grammar":
            estimate += 256 * 1024
        elif generator == "template":
            estimate += len(p.get("template", "")) * 8 + 512
        else:
            examples = p.get("choices", [])
            estimate += max((len(str(v)) for v in examples), default=64) * 8 + 64
        estimate += (len(p.get("prefix", "")) + len(p.get("suffix", ""))) * 8
    return max(estimate, 1)


def batch_rows(config: dict, table: dict) -> int:
    """Soft memory guard for text/JSON-heavy batches; not a hard RSS guarantee."""
    if "scenario" in table:
        quality = config["rule_packs"][table["scenario"]["pack"]]["quality"]
        memory = quality["max_chars"] * 24 + quality["memory_max_chars"] * 8 + 16_384
        return max(1, min(config["chunk_size"], _MEMORY_TARGET // memory))
    return max(1, min(config["chunk_size"], _MEMORY_TARGET // _row_memory(table)))


def execution_plan(config: dict) -> dict:
    """Report real shard/chunk concurrency and host resource capacities."""
    resources = detect_resources()
    cpus = resources["logical_cpus"]
    recommended = recommend_workers()
    requested = config["workers"]
    plans = []
    for table in config["tables"]:
        is_proc = "scenario" in table
        rows = table["rows_count"]
        rows_per_file = config["rows_per_file"]
        if rows_per_file == 0:
            est_chunks = min(rows, max(1, (requested or recommended) * 4))
            workers = plan_workers(requested, est_chunks, total_rows=rows, procedural=is_proc)
            parts = 1 if workers == 1 else min(rows, workers * 4)
            work_chunks = parts
        else:
            parts = math.ceil(rows / rows_per_file)
            if parts == 1:
                est_chunks = (
                    min(rows, max(1, (requested or recommended) * 4)) if rows >= 2 else 1
                )
                workers = plan_workers(
                    requested, est_chunks, total_rows=rows, procedural=is_proc
                )
                work_chunks = 1 if workers == 1 else est_chunks
            else:
                work_chunks = parts
                workers = plan_workers(requested, parts, total_rows=rows, procedural=is_proc)
        plans.append(
            {
                "table": table["name"],
                "parts": parts,
                "work_chunks": work_chunks,
                "workers": workers,
                "batch_rows": batch_rows(config, table),
                "procedural": is_proc,
                "audit": "exact disk-backed JSONL"
                if is_proc and config["format"] == "jsonl"
                else None,
            }
        )
    return {
        "mode": "auto" if requested == 0 else "manual",
        "cpu_capacity": cpus,
        "physical_cores": resources["physical_cores"],
        "available_memory_mib": resources["available_memory_mib"],
        "recommended_workers": recommended,
        "requested_workers": requested,
        "effective_workers": max(p["workers"] for p in plans),
        "tables": plans,
        "notes": [
            "Workers generate, encode and write in parallel with double-buffered I/O; "
            "no row dictionaries cross processes.",
            "Single-file exports use parallel chunk generation and sequential merge "
            "when multiple workers are active.",
            "The batch memory estimate is a soft guard, not a total-memory reservation.",
            "Scenario JSONL audit replays semantics and builds exact disk indexes after "
            "writing; plan extra time/disk, not just generation throughput.",
        ],
    }


def split_names(config: dict) -> list[str]:
    return (
        [name for name in ("train", "validation", "test") if config["splits"].get(name, 0)]
        if config.get("splits")
        else ["all"]
    )


def shard_name(
    config: dict,
    table: dict,
    part: int,
    split: str,
    *,
    total_parts: int | None = None,
) -> str:
    if "scenario" in table:
        profile = config["rule_packs"][table["scenario"]["pack"]]["profile"]
        split = profile.get("split_names", {}).get(split, split)
    suffix = "" if split == "all" else f".{split}"
    multi = (
        total_parts > 1
        if total_parts is not None
        else table["rows_count"] > config["rows_per_file"]
    )
    if multi:
        suffix += f".part-{part + 1:05d}"
    gz = (
        ".gz"
        if config["gzip"] and config["format"] not in {"parquet", "arrow", "sqlite"}
        else ""
    )
    return f"{table['name']}{suffix}.{config['format']}{gz}"


def _split_masks(
    columns: dict[str, np.ndarray],
    offset: int,
    count: int,
    config: dict,
    table: str,
    *,
    effective_seed: int | None = None,
) -> dict[str, np.ndarray | None]:
    if not config.get("splits"):
        return {"all": None}
    seed_val = effective_seed if effective_seed is not None else config["seed"]
    splits = config["splits"]
    if "split" in columns and any(
        t["name"] == table and "scenario" in t for t in config["tables"]
    ):
        settings = next(t["scenario"] for t in config["tables"] if t["name"] == table)
        aliases = config["rule_packs"][settings["pack"]]["profile"].get("split_names", {})
        return {
            name: columns["split"] == aliases.get(name, name) for name in split_names(config)
        }
    if group := splits.get("group_by"):
        # Hash each distinct scalar once; nested groups still use stable canonical JSON.
        values = columns[group].tolist()
        try:
            seeds = {v: stable_seed(seed_val, "split", v) for v in values}
            hashes = np.asarray([seeds[v] for v in values], dtype=np.uint64)
        except TypeError:
            hashes = np.asarray(
                [stable_seed(seed_val, "split", v) for v in values], dtype=np.uint64
            )
    else:
        indices = np.arange(offset, offset + count, dtype=np.uint64)
        hashes = mix64(indices ^ np.uint64(stable_seed(seed_val, "split", table)))
    quantiles = hashes.astype(np.float64) / 2**64
    train, validation = splits.get("train", 0), splits.get("validation", 0)
    masks = {
        "train": quantiles < train,
        "validation": (quantiles >= train) & (quantiles < train + validation),
        "test": quantiles >= train + validation,
    }
    return {name: masks[name] for name in split_names(config)}


class BatchWriter:
    """Write one shard or chunk in big native batches; footer ownership never leaks."""

    def __init__(
        self,
        path: Path,
        table: dict,
        config: dict,
        created: Callable[[Path], None],
        *,
        include_header: bool = True,
        include_footer: bool = True,
        raw_uncompressed: bool = False,
    ):
        self.table = table
        self.fmt = config["format"]
        self.config = config
        self.first = True
        self.include_footer = include_footer
        self._exporter = get_exporter(self.fmt)
        self._columnar: Any = None
        if self.fmt in {"parquet", "arrow"}:
            created(path)
            self._columnar = self._exporter(path, table, config)
            self.raw = None
            self.file = None
            return
        self.raw = path.open("xb")
        self.file: Any = self.raw
        try:
            created(path)
            if config["gzip"] and not raw_uncompressed:
                self.file = gzip.GzipFile(
                    fileobj=self.raw, mode="wb", filename="", mtime=0, compresslevel=1
                )
            if include_header:
                self._exporter.write_header(self.file, table, config)
        except BaseException:
            self.file.close()
            self.raw.close()
            raise

    def write(self, columns: dict[str, np.ndarray]) -> None:
        if not columns or not len(next(iter(columns.values()))):
            return
        if self._columnar is not None:
            self._columnar.write(columns)
            self.first = False
            return
        self._exporter.write_batch(self.file, columns, self.table, self.config, self.first)
        self.first = False

    def close(self) -> None:
        if self._columnar is not None:
            self._columnar.close()
            return
        try:
            if self.include_footer:
                self._exporter.write_footer(self.file, self.table, self.config)
        finally:
            self.file.close()
            self.raw.close()


def _write_range(
    generator: DataGenerator,
    table_index: int,
    start: int,
    end: int,
    part: int,
    total_parts: int,
    output_dir: Path,
    created: Callable[[Path], None],
    progress: Callable[[int], None],
    cancelled: Callable[[], bool] | None,
    *,
    raw_chunks: bool = False,
    yield_ratio: Any = None,
    cancel_event: Any = None,
) -> dict:
    config, table = generator.config, generator.tables[table_index]
    size = batch_rows(config, table)
    counts = {split: 0 for split in split_names(config)}
    nulls = {f["name"]: 0 for f in table["fields"]}
    writers: dict[str, BatchWriter] = {}
    names: dict[str, str] = {}
    provenance_stream = None
    provenance_name: str | None = None
    generation_seconds, encoding_seconds, provenance_seconds = 0.0, 0.0, 0.0

    write_queue: queue.Queue[tuple[dict[str, np.ndarray], int, int] | None] = queue.Queue(
        maxsize=2
    )
    writer_error: list[BaseException] = []
    writer_abort = threading.Event()

    def writer_loop() -> None:
        nonlocal encoding_seconds, provenance_seconds
        try:
            while True:
                item = write_queue.get()
                if item is None:
                    break
                columns, offset, count = item
                if provenance_stream is not None:
                    provenance_started = time.perf_counter()
                    provenance_stream.write(
                        b"".join(
                            orjson.dumps({"id": record_id, "family_id": family_id, **metadata})
                            + b"\n"
                            for record_id, family_id, metadata in zip(
                                columns["id"],
                                columns["family_id"],
                                columns["provenance"],
                                strict=True,
                            )
                        )
                    )
                    provenance_seconds += time.perf_counter() - provenance_started
                for name, values in columns.items():
                    nulls[name] += values.tolist().count(None) if values.dtype == object else 0
                encoding_started = time.perf_counter()
                for split, mask in _split_masks(
                    columns,
                    offset,
                    count,
                    config,
                    table["name"],
                    effective_seed=generator.effective_seed,
                ).items():
                    selected = (
                        columns
                        if mask is None
                        else {name: values[mask] for name, values in columns.items()}
                    )
                    writers[split].write(selected)
                    counts[split] += count if mask is None else int(mask.sum())
                encoding_seconds += time.perf_counter() - encoding_started
                progress(count)
        except BaseException as exc:
            writer_error.append(exc)
            writer_abort.set()

    writer_thread = threading.Thread(target=writer_loop, daemon=True)
    try:
        if cancelled and cancelled():
            raise GenerationCancelled()
        for split in counts:
            if raw_chunks:
                name = f".tmp-chunk-{table['name']}-{split}-{part:05d}.bin"
            else:
                name = shard_name(config, table, part, split, total_parts=total_parts)
            writers[split] = BatchWriter(
                output_dir / name,
                table,
                config,
                created,
                include_header=not raw_chunks,
                include_footer=not raw_chunks,
                raw_uncompressed=raw_chunks,
            )
            names[split] = name
        if "scenario" in table:
            if raw_chunks:
                provenance_name = f".tmp-prov-{table['name']}-{part:05d}.jsonl"
            else:
                provenance_name = f"{table['name']}.provenance.part-{part + 1:05d}.jsonl"
            provenance_stream = (output_dir / provenance_name).open("xb")
            created(output_dir / provenance_name)

        writer_thread.start()
        offset = start
        while offset < end:
            if cancelled and cancelled():
                raise GenerationCancelled()
            if writer_abort.is_set():
                raise writer_error[0]
            # Always seed on the same absolute batch grid, even when a shard cuts a batch.
            aligned = offset - offset % size
            generation_started = time.perf_counter()
            columns = generator.generate_columns(
                table, min(size, table["rows_count"] - aligned), aligned
            )
            work_dt = time.perf_counter() - generation_started
            generation_seconds += work_dt
            stop = min(end, aligned + size)
            columns = {
                name: values[offset - aligned : stop - aligned]
                for name, values in columns.items()
            }
            count = stop - offset
            while True:
                if cancelled and cancelled():
                    raise GenerationCancelled()
                if writer_abort.is_set():
                    raise writer_error[0]
                try:
                    write_queue.put((columns, offset, count), timeout=0.05)
                    break
                except queue.Full:
                    continue
            if yield_ratio is not None:
                ratio = float(yield_ratio.value)
                if ratio > 0.001:
                    pause = min(0.025, work_dt * ratio / max(1.0 - ratio, 0.1))
                    if pause >= 0.001:
                        if cancel_event is not None:
                            cancel_event.wait(pause)
                        else:
                            time.sleep(pause)
            offset = stop

        while True:
            if writer_abort.is_set():
                raise writer_error[0]
            try:
                write_queue.put(None, timeout=0.05)
                break
            except queue.Full:
                continue
        writer_thread.join()
        if writer_error:
            raise writer_error[0]
    finally:
        if writer_thread.is_alive():
            writer_abort.set()
            try:
                write_queue.get_nowait()
            except queue.Empty:
                pass
            try:
                write_queue.put_nowait(None)
            except queue.Full:
                pass
            writer_thread.join(timeout=5.0)
        for writer in writers.values():
            writer.close()
        if provenance_stream is not None:
            provenance_stream.close()

    file_list = list(names.values())
    if provenance_name is not None:
        file_list.append(provenance_name)
    return {
        "table": table["name"],
        "part": part + 1,
        "rows": end - start,
        "splits": counts,
        "nulls": nulls,
        "files": file_list,
        "split_files": names,
        "provenance_file": provenance_name,
        "generation_worker_seconds": round(generation_seconds, 6),
        "encoding_write_worker_seconds": round(encoding_seconds, 6),
        "provenance_worker_seconds": round(provenance_seconds, 6),
    }


def _worker_init(config: dict, event: Any, messages: Any, yield_ratio: Any) -> None:
    global _WORKER, _CANCEL, _MESSAGES, _YIELD_RATIO
    configure_worker_priority()
    _WORKER = DataGenerator(config)
    _CANCEL, _MESSAGES, _YIELD_RATIO = event, messages, yield_ratio


def _worker_range(args: tuple[int, int, int, int, int, str, bool]) -> dict:
    assert _WORKER is not None
    table_index, start, end, part, total_parts, directory, raw_chunks = args
    return _write_range(
        _WORKER,
        table_index,
        start,
        end,
        part,
        total_parts,
        Path(directory),
        lambda path: _MESSAGES.put(("created", path.name)),
        lambda count: _MESSAGES.put(("rows", count)),
        _CANCEL.is_set,
        raw_chunks=raw_chunks,
        yield_ratio=_YIELD_RATIO,
        cancel_event=_CANCEL,
    )


def _merge_single_file_chunks(
    config: dict,
    table: dict,
    chunk_results: list[dict],
    output_dir: Path,
    owned: set[Path],
    created: Callable[[Path], None],
) -> tuple[list[str], dict]:
    """Merge parallel temporary chunks into one deterministic output file per split."""
    fmt = config["format"]
    exporter = get_exporter(fmt)
    merged_files: list[str] = []
    splits = split_names(config)
    for split in splits:
        final_name = shard_name(config, table, 0, split, total_parts=1)
        final_path = output_dir / final_name
        chunk_paths = [output_dir / part["split_files"][split] for part in chunk_results]
        if fmt in {"parquet", "arrow"}:
            created(final_path)
            exporter.merge_chunks(chunk_paths, final_path)
            for chunk_path in chunk_paths:
                chunk_path.unlink(missing_ok=True)
                owned.discard(chunk_path)
        else:
            raw = final_path.open("xb")
            stream: Any = raw
            try:
                created(final_path)
                if config["gzip"]:
                    stream = gzip.GzipFile(
                        fileobj=raw, mode="wb", filename="", mtime=0, compresslevel=1
                    )
                exporter.write_header(stream, table, config)
                wrote_json_chunk = False
                for chunk_path in chunk_paths:
                    if chunk_path.stat().st_size > 0:
                        if fmt == "json":
                            if wrote_json_chunk:
                                stream.write(b",")
                            wrote_json_chunk = True
                        with chunk_path.open("rb") as src:
                            while block := src.read(4 * 1024 * 1024):
                                stream.write(block)
                    chunk_path.unlink(missing_ok=True)
                    owned.discard(chunk_path)
                exporter.write_footer(stream, table, config)
            finally:
                stream.close()
                raw.close()
        merged_files.append(final_name)

    if "scenario" in table:
        prov_name = f"{table['name']}.provenance.part-00001.jsonl"
        prov_path = output_dir / prov_name
        with prov_path.open("xb") as dst:
            created(prov_path)
            for part in chunk_results:
                p_file = part.get("provenance_file")
                if not p_file:
                    continue
                src_path = output_dir / p_file
                with src_path.open("rb") as src:
                    while block := src.read(4 * 1024 * 1024):
                        dst.write(block)
                src_path.unlink(missing_ok=True)
                owned.discard(src_path)
        merged_files.append(prov_name)

    merged_splits = {s: sum(p["splits"][s] for p in chunk_results) for s in splits}
    merged_nulls = {
        f["name"]: sum(p["nulls"][f["name"]] for p in chunk_results) for f in table["fields"]
    }
    merged_part = {
        "table": table["name"],
        "part": 1,
        "rows": table["rows_count"],
        "splits": merged_splits,
        "nulls": merged_nulls,
        "files": merged_files,
        "generation_worker_seconds": round(
            sum(p["generation_worker_seconds"] for p in chunk_results), 6
        ),
        "encoding_write_worker_seconds": round(
            sum(p["encoding_write_worker_seconds"] for p in chunk_results), 6
        ),
        "provenance_worker_seconds": round(
            sum(p["provenance_worker_seconds"] for p in chunk_results), 6
        ),
    }
    return merged_files, merged_part


def _write_metadata(path: Path, payload: bytes, created: Callable[[Path], None]) -> None:
    with path.open("xb") as stream:
        created(path)
        stream.write(payload)


def _write_training_ready_files(
    generator: DataGenerator,
    config: dict,
    table_stats: dict[str, dict],
    output_dir: Path,
    files: list[Path],
    created: Callable[[Path], None],
    cancelled: Callable[[], bool] | None,
) -> dict[str, list[str]]:
    """Emit companion *.train_ready.*.jsonl files with ONLY framework-native keys."""
    if not generator.scenarios or config["format"] != "jsonl":
        return {}
    from zero_data.procedural.renderer import training_record

    result: dict[str, list[str]] = {}
    gz = ".gz" if config["gzip"] else ""
    for table in generator.tables:
        tname = table["name"]
        if tname not in generator.scenarios:
            continue
        profile = config["rule_packs"][table["scenario"]["pack"]]["profile"]
        aliases = profile.get("split_names", {})
        parts = table_stats[tname]["parts"]
        all_shard_names = [
            fname
            for part in parts
            for fname in part["files"]
            if ".provenance." not in fname and ".train_ready." not in fname
        ]
        table_out: list[str] = []
        for split in split_names(config):
            alias = aliases.get(split, split)
            if split == "all":
                sources = [output_dir / fname for fname in all_shard_names]
                out_name = f"{tname}.train_ready.jsonl{gz}"
            else:
                sources = [
                    output_dir / fname
                    for fname in all_shard_names
                    if fname in {f"{tname}.{alias}.jsonl", f"{tname}.{alias}.jsonl.gz"}
                    or fname.startswith(f"{tname}.{alias}.part-")
                ]
                out_name = f"{tname}.train_ready.{alias}.jsonl{gz}"
            out_path = output_dir / out_name
            raw = out_path.open("xb")
            dst: Any = raw
            try:
                created(out_path)
                if config["gzip"]:
                    dst = gzip.GzipFile(
                        fileobj=raw, mode="wb", filename="", mtime=0, compresslevel=1
                    )
                for src_path in sources:
                    opener = gzip.open if src_path.name.endswith(".gz") else open
                    with opener(src_path, "rb") as src:
                        for line in src:
                            if cancelled and cancelled():
                                raise GenerationCancelled()
                            if not line.strip():
                                continue
                            rec = orjson.loads(line)
                            dst.write(orjson.dumps(training_record(rec, profile)) + b"\n")
            finally:
                dst.close()
                raw.close()
            files.append(out_path)
            table_out.append(out_name)
        table_stats[tname]["training_files"] = table_out
        result[tname] = table_out
    return result


def export_dataset(
    generator: DataGenerator,
    output_dir: Path,
    *,
    progress: Callable[[int, int], None] | None = None,
    cancelled: Callable[[], bool] | None = None,
    phase: Callable[[str], None] | None = None,
    audit_progress: Callable[[int, int], None] | None = None,
    yield_ratio: Any = None,
) -> list[Path]:
    """Export with a single shared process pool, double-buffered I/O and atomic rollback."""
    output_dir.mkdir(parents=True, exist_ok=True)
    if any(output_dir.iterdir()):
        raise ValueError(
            "Output directory must be empty; existing files will not be overwritten"
        )
    owned: set[Path] = set()
    files: list[Path] = []
    config = generator.config
    resolved_config = {**config, "seed": generator.effective_seed}
    generator.execution = execution_plan(config)
    total, completed = sum(t["rows_count"] for t in generator.tables), 0
    started = time.perf_counter()

    def report(count: int) -> None:
        nonlocal completed
        completed += count
        if progress:
            progress(completed, total)

    pool_workers = (
        1
        if config["format"] == "sqlite"
        else max(p["workers"] for p in generator.execution["tables"])
    )
    pool: ProcessPoolExecutor | None = None
    cancel_event: Any = None
    messages: Any = None
    if pool_workers > 1:
        context = multiprocessing.get_context("spawn")
        cancel_event, messages = context.Event(), context.Queue()
        pool = ProcessPoolExecutor(
            max_workers=pool_workers,
            mp_context=context,
            initializer=_worker_init,
            initargs=(resolved_config, cancel_event, messages, yield_ratio),
        )

    def drain(*, notify: bool = True) -> None:
        if messages is None:
            return
        while True:
            try:
                kind, value = messages.get_nowait()
            except queue.Empty:
                break
            if kind == "created":
                owned.add(output_dir / value)
            elif notify:
                report(value)

    def _shutdown_pool() -> None:
        nonlocal pool
        if pool is None:
            return
        if cancel_event is not None:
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
            if messages is not None:
                messages.close()
                messages.join_thread()
            pool = None

    try:
        try:
            table_stats = {}
            if config["format"] == "sqlite":
                db_path = output_dir / f"{config['project_name']}.sqlite"
                owned.add(db_path)
                SqliteExporter.export_database(generator, db_path)
                files.append(db_path)
                for table in generator.tables:
                    table_stats[table["name"]] = {
                        "rows": table["rows_count"],
                        "splits": {"all": table["rows_count"]},
                        "nulls": {f["name"]: 0 for f in table["fields"]},
                        "parts": [
                            {
                                "table": table["name"],
                                "part": 1,
                                "rows": table["rows_count"],
                                "files": [db_path.name],
                            }
                        ],
                        "generation_worker_seconds": 0.0,
                        "encoding_write_worker_seconds": 0.0,
                        "provenance_worker_seconds": 0.0,
                    }
                report(total)
            else:
                for index, table in enumerate(generator.tables):
                    plan = generator.execution["tables"][index]
                    rows_count = table["rows_count"]
                    stats: dict[str, Any] = {
                        "rows": rows_count,
                        "splits": {s: 0 for s in split_names(config)},
                        "nulls": {f["name"]: 0 for f in table["fields"]},
                        "parts": [],
                        "generation_worker_seconds": 0.0,
                        "encoding_write_worker_seconds": 0.0,
                        "provenance_worker_seconds": 0.0,
                    }
                    single_file_parallel = plan["parts"] == 1 and plan["workers"] > 1
                    num_tasks = plan["work_chunks"] if single_file_parallel else plan["parts"]
                    if config["rows_per_file"] == 0 or single_file_parallel:
                        base, rem = divmod(rows_count, num_tasks)
                        ranges: list[tuple[int, int]] = []
                        cursor = 0
                        for i in range(num_tasks):
                            step = base + (1 if i < rem else 0)
                            ranges.append((cursor, cursor + step))
                            cursor += step
                    else:
                        rpf = config["rows_per_file"]
                        ranges = [
                            (p * rpf, min((p + 1) * rpf, rows_count)) for p in range(num_tasks)
                        ]

                    part_results: list[dict] = []
                    if plan["workers"] == 1 or pool is None:
                        for p_idx, (r_start, r_end) in enumerate(ranges):
                            res = _write_range(
                                generator,
                                index,
                                r_start,
                                r_end,
                                p_idx,
                                plan["parts"],
                                output_dir,
                                owned.add,
                                report,
                                cancelled,
                            )
                            part_results.append(res)
                    else:
                        table_start_completed = completed
                        offsets = iter(enumerate(ranges))
                        pending: set[Any] = set()

                        def submit_next(
                            _offsets=offsets,
                            _pending=pending,
                            _idx=index,
                            _parts=plan["parts"],
                            _sfp=single_file_parallel,
                        ) -> None:
                            nxt = next(_offsets, None)
                            if nxt is not None:
                                p_idx, (r_start, r_end) = nxt
                                _pending.add(
                                    pool.submit(
                                        _worker_range,
                                        (
                                            _idx,
                                            r_start,
                                            r_end,
                                            p_idx,
                                            _parts,
                                            str(output_dir),
                                            _sfp,
                                        ),
                                    )
                                )

                        for _ in range(plan["workers"] * 2):
                            submit_next()
                        while pending:
                            if cancelled and cancelled():
                                raise GenerationCancelled()
                            done, _ = wait(pending, timeout=0.1, return_when=FIRST_COMPLETED)
                            drain(notify=True)
                            for future in done:
                                pending.remove(future)
                                result = future.result()
                                for name in result["files"]:
                                    owned.add(output_dir / name)
                                part_results.append(result)
                                submit_next()
                        drain(notify=True)
                        target_completed = table_start_completed + rows_count
                        if completed < target_completed:
                            report(target_completed - completed)

                    part_results.sort(key=lambda part: part["part"])
                    if single_file_parallel:
                        merged_files, merged_part = _merge_single_file_chunks(
                            config, table, part_results, output_dir, owned, owned.add
                        )
                        part_results = [merged_part]
                        files.extend(output_dir / name for name in merged_files)
                    else:
                        for part in part_results:
                            files.extend(output_dir / name for name in part["files"])

                    for part in part_results:
                        part.pop("split_files", None)
                        part.pop("provenance_file", None)
                        stats["parts"].append(part)
                        for key in (
                            "generation_worker_seconds",
                            "encoding_write_worker_seconds",
                            "provenance_worker_seconds",
                        ):
                            stats[key] += part[key]
                        for key in ("splits", "nulls"):
                            for name, value in part[key].items():
                                stats[key][name] += value
                    table_stats[table["name"]] = stats
        finally:
            _shutdown_pool()

        if cancelled and cancelled():
            raise GenerationCancelled()
        if config["format"] == "sql":
            dialect = config.get("sql_dialect", "postgres")
            loader = (
                "\\set ON_ERROR_STOP on\nBEGIN;\nSET standard_conforming_strings = on;\n"
                if dialect == "postgres"
                else "BEGIN;\n"
            )
            loader += "".join(ddl_for_table(t, dialect=dialect) for t in generator.tables)
            for path in files:
                if config["gzip"]:
                    if dialect == "postgres":
                        loader += f"\\! gunzip -k -f {path.name}\n"
                    loader += f"\\ir {path.name.removesuffix('.gz')}\n"
                else:
                    loader += f"\\ir {path.name}\n"
            loader += "COMMIT;\n"
            path = output_dir / "load.sql"
            _write_metadata(path, loader.encode(), owned.add)
            files.append(path)
        schema_path = output_dir / "schema.json"
        _write_metadata(
            schema_path,
            orjson.dumps(resolved_config, option=orjson.OPT_INDENT_2) + b"\n",
            owned.add,
        )
        files.append(schema_path)
        generation_elapsed = time.perf_counter() - started
        quality_report = None
        training_files: dict[str, list[str]] = {}
        if generator.scenarios:
            packs_path = output_dir / "rule-packs.json"
            _write_metadata(
                packs_path,
                orjson.dumps(config["rule_packs"], option=orjson.OPT_INDENT_2) + b"\n",
                owned.add,
            )
            files.append(packs_path)
            family_path = output_dir / "family-split.json"
            _write_metadata(
                family_path,
                orjson.dumps(
                    {
                        name: runtime.plan.summary()
                        for name, runtime in generator.scenarios.items()
                    },
                    option=orjson.OPT_INDENT_2,
                )
                + b"\n",
                owned.add,
            )
            files.append(family_path)
            if phase:
                phase("auditing")
            from zero_data.procedural.audit import AuditFailed, audit_dataset

            quality_report = audit_dataset(
                output_dir,
                resolved_config,
                cancelled=cancelled,
                files=files,
                progress=audit_progress,
                yield_ratio=yield_ratio,
            )
            generator.quality_report = quality_report
            quality_path = output_dir / "quality-report.json"
            _write_metadata(
                quality_path,
                orjson.dumps(quality_report, option=orjson.OPT_INDENT_2) + b"\n",
                owned.add,
            )
            files.append(quality_path)
            strict = any(
                runtime.runtime.pack["quality"]["strict"]
                for runtime in generator.scenarios.values()
            )
            if quality_report["status"] == "failed" and strict:
                raise AuditFailed(quality_report)
            if quality_report["status"] == "not_checked" and strict:
                raise ValueError(
                    "Strict scenario export requires independently audited JSONL; "
                    "disable strict explicitly for other formats"
                )
            training_files = _write_training_ready_files(
                generator,
                resolved_config,
                table_stats,
                output_dir,
                files,
                owned.add,
                cancelled,
            )
        elapsed = time.perf_counter() - started
        generator.measurements = {
            "generation_write_wall_seconds": round(generation_elapsed, 6),
            "generation_worker_seconds": round(
                sum(s["generation_worker_seconds"] for s in table_stats.values()), 6
            ),
            "encoding_write_worker_seconds": round(
                sum(s["encoding_write_worker_seconds"] for s in table_stats.values()), 6
            ),
            "provenance_worker_seconds": round(
                sum(s["provenance_worker_seconds"] for s in table_stats.values()), 6
            ),
            "audit_wall_seconds": quality_report["seconds"] if quality_report else 0,
            "end_to_end_wall_seconds": round(elapsed, 6),
            "notes": [
                "Worker phase times are sums across workers, not parallel wall times.",
                "Buffered encode/write includes encoder work, not durable fsync; "
                "end-to-end excludes ZIP/download.",
            ],
        }
        manifest_notes = [
            "All rows are synthetic; review generated content before training.",
            "Rules reproduce with the same schema, seed, batch grid and dependencies.",
            "Workers and shard size do not change rule rows; concatenate by part number.",
            "Splits use source-row shard boundaries; some split shards can be empty.",
            "PostgreSQL: psql -f load.sql; decompress .sql.gz shards first.",
            "BSON is a document stream, not a mongodump archive; decimals are floats.",
        ]
        if training_files:
            manifest_notes.append(
                "Procedural JSONL exports include both full auditable shards and clean "
                "*.train_ready.*.jsonl companion files ready for TRL/Unsloth/Axolotl."
            )
        manifest = {
            "version": 2,
            "project_name": config["project_name"],
            "seed": config["seed"],
            "effective_seed": generator.effective_seed,
            "format": config["format"],
            "sql_mode": config["sql_mode"] if config["format"] == "sql" else None,
            "tables": table_stats,
            "execution": generator.execution,
            "generation_seconds": round(generation_elapsed, 6),
            "audit_seconds": quality_report["seconds"] if quality_report else 0,
            "end_to_end_seconds": round(elapsed, 6),
            "rows_per_second": round(total / generation_elapsed),
            "quality": quality_report,
            "timings": generator.measurements,
            **({"training_files": training_files} if training_files else {}),
            "files": [{"name": f.name, "bytes": f.stat().st_size} for f in files],
            "notes": manifest_notes,
        }
        manifest_path = output_dir / "manifest.json"
        _write_metadata(
            manifest_path, orjson.dumps(manifest, option=orjson.OPT_INDENT_2) + b"\n", owned.add
        )
        files.append(manifest_path)
        return files
    except BaseException:
        _shutdown_pool()
        for path in owned:
            path.unlink(missing_ok=True)
        raise
