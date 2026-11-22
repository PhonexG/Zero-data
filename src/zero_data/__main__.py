"""Small CLI for schemas, previews and file exports; no server required."""

import argparse
import json
import sys
from pathlib import Path

from zero_data.engine import DataGenerator
from zero_data.export import execution_plan
from zero_data.schema import ConfigError, normalize_config


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Generate synthetic datasets from a JSON schema"
    )
    parser.add_argument("config", type=Path, help="Path to a dataset schema")
    parser.add_argument("-o", "--output", type=Path, default=Path("output"))
    parser.add_argument(
        "--preview", type=int, metavar="ROWS", help="Print a bounded preview instead of saving"
    )
    parser.add_argument(
        "--validate", action="store_true", help="Only validate and normalize the schema"
    )
    parser.add_argument(
        "--audit",
        type=Path,
        metavar="DIRECTORY",
        help="Independently audit exported procedural JSONL using this schema",
    )
    parser.add_argument(
        "--plan", action="store_true", help="Show effective workers and shard/batch sizes"
    )
    args = parser.parse_args()
    try:
        config = normalize_config(json.loads(args.config.read_text(encoding="utf-8")))
        if args.audit is not None:
            from zero_data.procedural.audit import audit_dataset

            report = audit_dataset(args.audit, config)
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 0 if report["status"] == "passed" else 1
        if args.validate:
            print(json.dumps(config, ensure_ascii=False, indent=2))
            return 0
        if args.plan:
            print(json.dumps(execution_plan(config), indent=2))
            return 0
        generator = DataGenerator(config)
        if args.preview is not None:
            if not 1 <= args.preview <= 100:
                parser.error("--preview must be in [1, 100]")
            print(json.dumps(generator.preview(args.preview), ensure_ascii=False, indent=2))
        else:
            for path in generator.save(args.output):
                print(path)
        return 0
    except (OSError, ValueError, ConfigError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
