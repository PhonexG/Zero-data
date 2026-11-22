"""Pluggable export writers and format registry."""

from __future__ import annotations

from typing import Any

import numpy as np
import orjson
import polars as pl


def columns_to_frame(
    columns: dict[str, np.ndarray], table: dict, *, decimal_precision: int | None = None
) -> pl.DataFrame:
    """Convert column arrays to a typed Polars DataFrame."""
    types = {
        "integer": pl.Int64,
        "float": pl.Float64,
        "decimal": pl.Float64,
        "boolean": pl.Boolean,
    }
    series = []
    for field in table["fields"]:
        values = columns[field["name"]]
        if field["type"] == "json":
            values = [
                orjson.dumps(v).decode() if v is not None else None for v in values.tolist()
            ]
        elif field["type"] == "decimal" and decimal_precision is not None:
            fmt = f"{{:.{decimal_precision}f}}"
            values = [fmt.format(v) if v is not None else None for v in values.tolist()]
            series.append(pl.Series(field["name"], values, dtype=pl.String, strict=True))
            continue
        elif values.dtype == object:
            values = values.tolist()
        series.append(
            pl.Series(
                field["name"], values, dtype=types.get(field["type"], pl.String), strict=True
            )
        )
    return pl.DataFrame(series)


def get_exporter(fmt: str) -> Any:
    from zero_data.exporters.bson_exporter import BsonExporter
    from zero_data.exporters.json_exporter import JsonExporter
    from zero_data.exporters.specialized import (
        CustomTextExporter,
        CypherExporter,
        GraphJsonlExporter,
        RedisRespExporter,
    )
    from zero_data.exporters.sql import SqlExporter, SqliteExporter
    from zero_data.exporters.tabular import ArrowExporter, CsvExporter, ParquetExporter

    registry = {
        "csv": CsvExporter,
        "tsv": CsvExporter,
        "parquet": ParquetExporter,
        "arrow": ArrowExporter,
        "json": JsonExporter,
        "jsonl": JsonExporter,
        "bson": BsonExporter,
        "sql": SqlExporter,
        "sqlite": SqliteExporter,
        "graph_jsonl": GraphJsonlExporter,
        "cypher": CypherExporter,
        "redis_resp": RedisRespExporter,
        "custom_text": CustomTextExporter,
    }
    if fmt not in registry:
        raise ValueError(f"Unsupported export format: {fmt}")
    return registry[fmt]
