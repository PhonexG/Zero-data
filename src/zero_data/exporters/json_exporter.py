"""Streaming JSON and JSONL exporters without intermediate full-frame copies."""

from __future__ import annotations

from typing import Any

import numpy as np
import orjson

from zero_data.engine import rows_from_columns
from zero_data.exporters import columns_to_frame


class JsonExporter:
    """Stream JSONL via Polars/orjson and JSON arrays directly via orjson chunks."""

    @staticmethod
    def write_header(stream: Any, _table: dict, config: dict) -> None:
        if config["format"] == "json":
            stream.write(b"[")

    @staticmethod
    def write_batch(
        stream: Any, columns: dict[str, np.ndarray], table: dict, config: dict, first: bool
    ) -> None:
        fmt = config["format"]
        if fmt == "jsonl" and not any(f["type"] == "json" for f in table["fields"]):
            columns_to_frame(columns, table).write_ndjson(stream)
            return
        rows = rows_from_columns(columns)
        is_first = first
        for start in range(0, len(rows), 4096):
            batch = rows[start : start + 4096]
            if fmt == "jsonl":
                stream.write(b"".join(orjson.dumps(row) + b"\n" for row in batch))
            else:
                prefix = b"" if is_first else b","
                stream.write(prefix + b",".join(orjson.dumps(row) for row in batch))
                is_first = False

    @staticmethod
    def write_footer(stream: Any, _table: dict, config: dict) -> None:
        if config["format"] == "json":
            stream.write(b"]\n")
