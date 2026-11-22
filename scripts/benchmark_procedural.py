"""Benchmark an authored JSON scenario schema: generation, writing, audit and RSS.

No bundled pack is selected or vocabulary injected. Supply a local schema with enough
semantic capacity. Measurements exclude durable fsync, ZIP, downloads and LoRA training.
"""

import argparse
import hashlib
import json
import os
import platform
import resource
import tempfile
import time
from pathlib import Path

import orjson

from zero_data.engine import DataGenerator
from zero_data.export import batch_rows
from zero_data.schema import normalize_config


def process_peak_rss_mib() -> float | None:
    """Linux peak for this executable, excluding inherited pre-exec Nix high water."""
    try:
        for line in Path("/proc/self/status").read_text().splitlines():
            if line.startswith("VmHWM:"):
                return round(int(line.split()[1]) / 1024, 2)
    except (OSError, ValueError):
        pass
    return None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    parser.add_argument("--families", type=int)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--rows-per-file", type=int, default=25000)
    parser.add_argument("--directory", type=Path, default=Path("/tmp/opencode"))
    parser.add_argument(
        "--output", type=Path, help="Keep result files in a new empty directory"
    )
    parser.add_argument(
        "--report", type=Path, help="Save benchmark metrics, exclusive creation"
    )
    args = parser.parse_args()
    raw = json.loads(args.config.read_text(encoding="utf-8"))
    raw.update(workers=args.workers, rows_per_file=args.rows_per_file, format="jsonl")
    if args.families is not None:
        for table in raw["tables"]:
            if "scenario" in table:
                table["scenario"]["families"] = args.families
                table["scenario"].pop("family_counts", None)
                table.pop("rows_count", None)
                table.pop("fields", None)
    config = normalize_config(raw)
    if any("scenario" not in table for table in config["tables"]):
        parser.error("Only offline authored scenario tables are measured")
    args.directory.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix="zero-data-procedural-benchmark-", dir=args.directory
    ) as temporary:
        directory = args.output if args.output else Path(temporary) / "dataset"
        started = time.perf_counter()
        generator = DataGenerator(config)
        compile_seconds = time.perf_counter() - started
        # A separate generation-only pass uses exactly the same semantic indices.
        pure_started = time.perf_counter()
        max_text, text_chars, count = 0, 0, 0
        for table in generator.tables:
            size = batch_rows(config, table)
            for offset in range(0, table["rows_count"], size):
                columns = generator.generate_columns(
                    table, min(size, table["rows_count"] - offset), offset
                )
                for text in columns["text"]:
                    max_text = max(max_text, len(text))
                    text_chars += len(text)
                    count += 1
        pure_seconds = time.perf_counter() - pure_started
        generator = DataGenerator(config)
        export_started = time.perf_counter()
        files = generator.save(directory)
        elapsed = time.perf_counter() - export_started
        data_files = [
            p for p in files if p.name.endswith(".jsonl") and ".provenance." not in p.name
        ]
        size = sum(p.stat().st_size for p in data_files)
        data_digest = hashlib.sha256()
        for path in sorted(data_files):
            with path.open("rb") as stream:
                while block := stream.read(1024 * 1024):
                    data_digest.update(block)
        result = {
            "version": 1,
            "schema": str(args.config),
            "schema_sha256": hashlib.sha256(
                orjson.dumps(config, option=orjson.OPT_SORT_KEYS)
            ).hexdigest(),
            "pack_sha256": {
                name: runtime.digest for name, runtime in generator.rule_packs.items()
            },
            "seed": config["seed"],
            "rows": count,
            "families": {
                name: scenario.plan.summary()["families"]
                for name, scenario in generator.scenarios.items()
            },
            "split_rows": {
                name: scenario.plan.split_rows for name, scenario in generator.scenarios.items()
            },
            "workers": generator.execution,
            "compilation_seconds": round(compile_seconds, 6),
            "generation_only_seconds": round(pure_seconds, 6),
            "generation_only_rows_per_second": round(count / pure_seconds),
            "export_seconds": round(elapsed, 6),
            "export_rows_per_second": round(count / elapsed),
            "timings": generator.measurements,
            "data_bytes": size,
            "total_bytes": sum(p.stat().st_size for p in files),
            "data_sha256_in_filename_order": data_digest.hexdigest(),
            "mean_text_characters": round(text_chars / count, 2),
            "max_text_characters": max_text,
            "quality": generator.quality_report,
            "rss_parent_mib": round(
                resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 2
            ),
            "rss_parent_process_mib": process_peak_rss_mib(),
            "rss_largest_child_mib": round(
                resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / 1024, 2
            ),
            "python": platform.python_version(),
            "logical_cpus": os.cpu_count(),
            "notes": [
                "rss_parent_process_mib is Linux /proc/self/status VmHWM for this executable.",
                "ru_maxrss fields can include inherited pre-exec launcher high water; "
                "largest child is not total concurrent RSS and can include helper processes.",
                "Generation-only and export are separate passes; export includes replay audit.",
                "Worker phase seconds are sums, not parallel wall times.",
                "No durable fsync, cold-cache guarantee, ZIP, download or model training.",
            ],
        }
        if args.report:
            with args.report.open("x", encoding="utf-8") as target:
                json.dump(result, target, ensure_ascii=False, indent=2)
                target.write("\n")
        print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
