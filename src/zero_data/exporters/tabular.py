"""Tabular exporters: CSV, TSV, Parquet and Arrow IPC."""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from zero_data.exporters import columns_to_frame


class CsvExporter:
    """Streaming CSV/TSV writer with delimiter, quote_style, BOM and decimal precision."""

    @staticmethod
    def write_header(stream: Any, table: dict, config: dict) -> None:
        opts = config.get("csv_options", {})
        if opts.get("bom"):
            stream.write(b"\xef\xbb\xbf")
        sep = "\t" if config["format"] == "tsv" else opts.get("delimiter", ",")
        stream.write((sep.join(f["name"] for f in table["fields"]) + "\n").encode())

    @staticmethod
    def write_batch(
        stream: Any, columns: dict[str, np.ndarray], table: dict, config: dict, _first: bool
    ) -> None:
        opts = config.get("csv_options", {})
        sep = "\t" if config["format"] == "tsv" else opts.get("delimiter", ",")
        quote_style = opts.get("quote_style", "necessary")
        frame = columns_to_frame(
            columns, table, decimal_precision=opts.get("decimal_precision")
        )
        frame.write_csv(
            stream,
            include_header=False,
            line_terminator="\n",
            separator=sep,
            quote_style=quote_style,
            null_value="",
        )

    @staticmethod
    def write_footer(_stream: Any, _table: dict, _config: dict) -> None:
        return None


class ParquetExporter:
    """Streaming Parquet writer via temporary batch parts and Polars sink_parquet."""

    def __init__(self, path: Path, table: dict, config: dict) -> None:
        self.path = path
        self.table = table
        self.config = config
        self._tmpdir = tempfile.TemporaryDirectory(prefix="zdg-pq-", dir=path.parent)
        self._parts: list[Path] = []

    def write(self, columns: dict[str, np.ndarray]) -> None:
        if not columns or not len(next(iter(columns.values()))):
            return
        frame = columns_to_frame(columns, self.table)
        part_path = Path(self._tmpdir.name) / f"part-{len(self._parts):05d}.parquet"
        frame.write_parquet(part_path)
        self._parts.append(part_path)

    def close(self) -> None:
        try:
            if not self._parts:
                empty = columns_to_frame(
                    {f["name"]: np.empty(0, dtype=object) for f in self.table["fields"]},
                    self.table,
                )
                empty.write_parquet(self.path)
            elif len(self._parts) == 1:
                self._parts[0].replace(self.path)
            else:
                pl.scan_parquet([str(p) for p in self._parts]).sink_parquet(self.path)
        finally:
            self._tmpdir.cleanup()

    @staticmethod
    def merge_chunks(chunk_paths: list[Path], final_path: Path) -> None:
        non_empty = [p for p in chunk_paths if p.exists() and p.stat().st_size > 0]
        if len(non_empty) == 1:
            non_empty[0].replace(final_path)
        elif non_empty:
            pl.scan_parquet([str(p) for p in non_empty]).sink_parquet(final_path)


class ArrowExporter:
    """Streaming Arrow IPC writer."""

    def __init__(self, path: Path, table: dict, config: dict) -> None:
        self.path = path
        self.table = table
        self.config = config
        self._tmpdir = tempfile.TemporaryDirectory(prefix="zdg-arrow-", dir=path.parent)
        self._parts: list[Path] = []

    def write(self, columns: dict[str, np.ndarray]) -> None:
        if not columns or not len(next(iter(columns.values()))):
            return
        frame = columns_to_frame(columns, self.table)
        part_path = Path(self._tmpdir.name) / f"part-{len(self._parts):05d}.arrow"
        frame.write_ipc(part_path)
        self._parts.append(part_path)

    def close(self) -> None:
        try:
            if not self._parts:
                empty = columns_to_frame(
                    {f["name"]: np.empty(0, dtype=object) for f in self.table["fields"]},
                    self.table,
                )
                empty.write_ipc(self.path)
            elif len(self._parts) == 1:
                self._parts[0].replace(self.path)
            else:
                pl.concat([pl.read_ipc(p) for p in self._parts]).write_ipc(self.path)
        finally:
            self._tmpdir.cleanup()

    @staticmethod
    def merge_chunks(chunk_paths: list[Path], final_path: Path) -> None:
        non_empty = [p for p in chunk_paths if p.exists() and p.stat().st_size > 0]
        if len(non_empty) == 1:
            non_empty[0].replace(final_path)
        elif non_empty:
            pl.concat([pl.read_ipc(p) for p in non_empty]).write_ipc(final_path)
