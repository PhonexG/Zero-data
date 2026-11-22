"""Reproducible disk-export benchmark; results are observations, not speed guarantees."""

import argparse
import json
import os
import platform
import resource
import tempfile
import time
from pathlib import Path

from zero_data.engine import DataGenerator


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=1_000_000)
    parser.add_argument("--workers", type=int, default=0)
    parser.add_argument(
        "--format", choices=["csv", "jsonl", "json", "bson", "sql"], default="csv"
    )
    parser.add_argument("--chunk-size", type=int, default=100_000)
    parser.add_argument("--rows-per-file", type=int, default=250_000)
    parser.add_argument(
        "--text", choices=["choice", "words", "sentence", "template"], default="words"
    )
    parser.add_argument("--gzip", action="store_true")
    parser.add_argument("--directory", type=Path, default=Path("/tmp/opencode"))
    args = parser.parse_args()
    text = {
        "choice": {"generator": "choice", "params": {"choices": ["first", "second", "third"]}},
        "words": {
            "generator": "text",
            "params": {"words": ["benchmark", "explicit", "tokens"]},
        },
        "sentence": {
            "generator": "text",
            "params": {
                "semantic_type": "sentence",
                "words": ["benchmark", "explicit", "tokens"],
            },
        },
        "template": {"generator": "template", "params": {"template": "text_{id}"}},
    }[args.text]
    config = {
        "project_name": "benchmark",
        "format": args.format,
        "workers": args.workers,
        "chunk_size": args.chunk_size,
        "rows_per_file": args.rows_per_file,
        "gzip": args.gzip,
        "tables": [
            {
                "name": "data",
                "rows_count": args.rows,
                "fields": [
                    {"name": "id", "type": "integer", "generator": "sequence"},
                    {
                        "name": "score",
                        "type": "float",
                        "generator": "normal",
                        "params": {"mean": 50, "std_dev": 10, "precision": 3},
                    },
                    {
                        "name": "count",
                        "type": "integer",
                        "generator": "uniform",
                        "params": {"min": 0, "max": 1000},
                    },
                    {
                        "name": "group",
                        "generator": "choice",
                        "params": {"choices": ["first", "second", "third"]},
                    },
                    {"name": "text", "type": "string", **text},
                ],
            }
        ],
    }
    args.directory.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix="zero-data-benchmark-", dir=args.directory
    ) as directory:
        generator = DataGenerator(config)
        started = time.perf_counter()
        files = generator.save(directory)
        elapsed = time.perf_counter() - started
        size = sum(
            p.stat().st_size
            for p in files
            if p.name not in {"load.sql", "schema.json", "manifest.json"}
        )
        print(
            json.dumps(
                {
                    "rows": args.rows,
                    "columns": 5,
                    "format": args.format,
                    "text": args.text,
                    "requested_workers": args.workers,
                    "effective_workers": generator.execution["effective_workers"],
                    "chunk_size": args.chunk_size,
                    "effective_batch_rows": generator.execution["tables"][0]["batch_rows"],
                    "rows_per_file": args.rows_per_file,
                    "gzip": args.gzip,
                    "seconds": round(elapsed, 3),
                    "rows_per_second": round(args.rows / elapsed),
                    "data_bytes": size,
                    "mib_per_second": round(size / elapsed / 1024**2, 2),
                    "max_rss_mib_parent": round(
                        resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1
                    ),
                    "max_rss_mib_child": round(
                        resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / 1024, 1
                    ),
                    "logical_cpus": os.cpu_count(),
                    "python": platform.python_version(),
                }
            )
        )


if __name__ == "__main__":
    main()
