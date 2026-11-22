"""SQL (Postgres/MySQL/SQLite), native .sqlite DB and bulk-seeding exporters."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import numpy as np
import orjson
import polars as pl

from zero_data.engine import rows_from_columns
from zero_data.exporters import columns_to_frame


def _quote_ident(name: str, dialect: str) -> str:
    if dialect == "mysql":
        return f"`{name}`"
    return f'"{name}"'


def _sql_value(value: Any, dialect: str) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        if dialect == "sqlite":
            return "1" if value else "0"
        return "TRUE" if value else "FALSE"
    if isinstance(value, (int, float)):
        return str(value)
    text = str(value)
    if "\x00" in text:
        raise ValueError("SQL text values cannot contain NUL (\\x00) bytes")
    return "'" + text.replace("'", "''") + "'"


def ddl_for_table(table: dict, *, dialect: str = "postgres") -> str:
    """Generate DDL with NOT NULL, composite PKs, UNIQUE constraints and FK indexes."""
    type_maps = {
        "postgres": {
            "uuid": "UUID",
            "integer": "BIGINT",
            "float": "DOUBLE PRECISION",
            "decimal": "NUMERIC",
            "boolean": "BOOLEAN",
            "datetime": "TIMESTAMPTZ",
            "json": "JSONB",
        },
        "mysql": {
            "uuid": "CHAR(36)",
            "integer": "BIGINT",
            "float": "DOUBLE",
            "decimal": "DECIMAL(18,6)",
            "boolean": "BOOLEAN",
            "datetime": "DATETIME(6)",
            "json": "JSON",
        },
        "sqlite": {
            "uuid": "TEXT",
            "integer": "INTEGER",
            "float": "REAL",
            "decimal": "REAL",
            "boolean": "INTEGER",
            "datetime": "TEXT",
            "json": "TEXT",
        },
    }[dialect]
    pk_fields = [f["name"] for f in table["fields"] if f["primary_key"]]
    cols: list[str] = []
    fk_indexes: list[str] = []
    for field in table["fields"]:
        qname = _quote_ident(field["name"], dialect)
        col = f"{qname} {type_maps.get(field['type'], 'TEXT')}"
        if field["primary_key"] and len(pk_fields) == 1:
            col += " PRIMARY KEY"
        if field["primary_key"] or (
            field["edge_cases"].get("null_probability", 0) == 0
            and not field["edge_cases"].get("null_condition")
            and not field["params"].get("acyclic")
        ):
            col += " NOT NULL"
        if field["generator"] == "foreign_key":
            p = field["params"]
            ptbl = _quote_ident(p["parent_table"], dialect)
            pcol = _quote_ident(p.get("parent_field", "id"), dialect)
            col += f" REFERENCES {ptbl} ({pcol})"
            if dialect == "postgres":
                col += " DEFERRABLE INITIALLY DEFERRED"
            if p.get("unique"):
                col += " UNIQUE"
            idx_name = _quote_ident(f"idx_{table['name']}_{field['name']}", dialect)
            tbl_q = _quote_ident(table["name"], dialect)
            fk_indexes.append(f"CREATE INDEX {idx_name} ON {tbl_q} ({qname});\n")
        cols.append(col)
    if len(pk_fields) > 1:
        pk_list = ", ".join(_quote_ident(n, dialect) for n in pk_fields)
        cols.append(f"PRIMARY KEY ({pk_list})")
    for group in table.get("unique_together", []):
        u_list = ", ".join(_quote_ident(n, dialect) for n in group)
        cols.append(f"UNIQUE ({u_list})")
    tbl_q = _quote_ident(table["name"], dialect)
    return f"CREATE TABLE {tbl_q} ({', '.join(cols)});\n" + "".join(fk_indexes)


class SqlExporter:
    """PostgreSQL COPY/INSERT and MySQL/SQLite INSERT SQL exporter."""

    @staticmethod
    def write_header(stream: Any, table: dict, config: dict) -> None:
        if config["sql_mode"] == "copy" and config.get("sql_dialect", "postgres") == "postgres":
            names = ", ".join(f'"{f["name"]}"' for f in table["fields"])
            stream.write(
                f'COPY "{table["name"]}" ({names}) FROM STDIN WITH (FORMAT text);\n'.encode()
            )

    @staticmethod
    def write_batch(
        stream: Any, columns: dict[str, np.ndarray], table: dict, config: dict, _first: bool
    ) -> None:
        dialect = config.get("sql_dialect", "postgres")
        if config["sql_mode"] == "copy" and dialect == "postgres":
            frame = columns_to_frame(columns, table)
            check = frame.select(pl.col(pl.String).str.contains("\x00", literal=True).any())
            if check.width and any(check.row(0)):
                raise ValueError("PostgreSQL text cannot contain NUL bytes")
            frame = frame.with_columns(
                pl.col(pl.String)
                .str.replace_all("\\", "\\\\", literal=True)
                .str.replace_all("\t", "\\t", literal=True)
                .str.replace_all("\n", "\\n", literal=True)
                .str.replace_all("\r", "\\r", literal=True)
            )
            frame.write_csv(
                stream,
                include_header=False,
                line_terminator="\n",
                separator="\t",
                quote_style="never",
                null_value="\\N",
            )
            return

        rows = rows_from_columns(columns)
        names = ", ".join(_quote_ident(f["name"], dialect) for f in table["fields"])
        tbl_q = _quote_ident(table["name"], dialect)
        for start in range(0, len(rows), 4096):
            batch = rows[start : start + 4096]
            values = []
            for row in batch:
                literals = [
                    _sql_value(orjson.dumps(row[f["name"]]).decode(), dialect)
                    if f["type"] == "json" and row[f["name"]] is not None
                    else _sql_value(row[f["name"]], dialect)
                    for f in table["fields"]
                ]
                values.append("(" + ", ".join(literals) + ")")
            stream.write(
                (
                    f"INSERT INTO {tbl_q} ({names}) VALUES\n" + ",\n".join(values) + ";\n"
                ).encode()
            )

    @staticmethod
    def write_footer(stream: Any, _table: dict, config: dict) -> None:
        if config["sql_mode"] == "copy" and config.get("sql_dialect", "postgres") == "postgres":
            stream.write(b"\\.\n")


class SqliteExporter:
    """Export directly into a ready-to-query SQLite .sqlite database file."""

    @staticmethod
    def export_database(generator: Any, db_path: Path) -> None:
        conn = sqlite3.connect(str(db_path))
        try:
            conn.execute("PRAGMA foreign_keys = OFF")
            conn.execute("PRAGMA journal_mode = WAL")
            conn.execute("PRAGMA synchronous = NORMAL")
            for table in generator.tables:
                conn.executescript(ddl_for_table(table, dialect="sqlite"))
            for table in generator.tables:
                rows_count = table["rows_count"]
                chunk_size = min(generator.config["chunk_size"], 50_000)
                placeholders = ", ".join("?" for _ in table["fields"])
                cols_sql = ", ".join(f'"{f["name"]}"' for f in table["fields"])
                sql = f'INSERT INTO "{table["name"]}" ({cols_sql}) VALUES ({placeholders})'
                for offset in range(0, rows_count, chunk_size):
                    count = min(chunk_size, rows_count - offset)
                    cols = generator.generate_columns(table, count, offset)
                    batch_rows = []
                    field_defs = table["fields"]
                    raw_lists = [cols[f["name"]].tolist() for f in field_defs]
                    for row_vals in zip(*raw_lists, strict=True):
                        converted = []
                        for f, v in zip(field_defs, row_vals, strict=True):
                            if v is None:
                                converted.append(None)
                            elif f["type"] == "json":
                                converted.append(orjson.dumps(v).decode())
                            elif f["type"] == "boolean":
                                converted.append(1 if v else 0)
                            else:
                                converted.append(v)
                        batch_rows.append(tuple(converted))
                    conn.executemany(sql, batch_rows)
            conn.commit()
        finally:
            conn.close()


def seed_database(generator: Any, dsn: str) -> None:
    """Direct bulk-seeding helper for SQLite file/DSN URIs (sqlite:///path.db)."""
    if dsn.startswith("sqlite:///"):
        target = Path(dsn.removeprefix("sqlite:///"))
        SqliteExporter.export_database(generator, target)
        return
    raise ValueError(
        "Direct seeding supports 'sqlite:///...' out of the box; "
        "for PostgreSQL/MySQL, export SQL and pipe via psql/mysql client."
    )
