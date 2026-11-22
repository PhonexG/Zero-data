"""Audit existing procedural JSONL shards from their saved schema and rule snapshots."""

import argparse
import json
from pathlib import Path

from zero_data.procedural.audit import audit_dataset


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument(
        "--report", type=Path, help="Save report separately, exclusive creation"
    )
    args = parser.parse_args()
    try:
        report = audit_dataset(args.directory)
        if args.report:
            with args.report.open("x", encoding="utf-8") as target:
                json.dump(report, target, ensure_ascii=False, indent=2)
                target.write("\n")
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["status"] == "passed" else 1
    except (OSError, ValueError) as error:
        parser.exit(1, f"Audit error: {error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
