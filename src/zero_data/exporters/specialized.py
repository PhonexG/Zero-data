"""Specialized exporters: Graph JSONL, Cypher, Redis RESP2 and Custom Template Text."""

from __future__ import annotations

from typing import Any

import numpy as np
import orjson

from zero_data.engine import rows_from_columns


class GraphJsonlExporter:
    """Export rows as graph node/edge JSONL records."""

    @staticmethod
    def write_header(_stream: Any, _table: dict, _config: dict) -> None:
        return None

    @staticmethod
    def write_batch(
        stream: Any, columns: dict[str, np.ndarray], table: dict, _config: dict, _first: bool
    ) -> None:
        fk_fields = [f for f in table["fields"] if f["generator"] == "foreign_key"]
        pk_field = next((f["name"] for f in table["fields"] if f["primary_key"]), None)
        rows = rows_from_columns(columns)
        lines: list[bytes] = []
        for idx, row in enumerate(rows):
            node_id = row[pk_field] if pk_field else f"{table['name']}:{idx}"
            lines.append(
                orjson.dumps(
                    {"kind": "node", "label": table["name"], "id": node_id, "properties": row}
                )
                + b"\n"
            )
            for fk in fk_fields:
                target = row.get(fk["name"])
                if target is not None:
                    lines.append(
                        orjson.dumps(
                            {
                                "kind": "edge",
                                "type": fk["name"].upper(),
                                "from": node_id,
                                "to": target,
                                "target_label": fk["params"]["parent_table"],
                            }
                        )
                        + b"\n"
                    )
        stream.write(b"".join(lines))

    @staticmethod
    def write_footer(_stream: Any, _table: dict, _config: dict) -> None:
        return None


class CypherExporter:
    """Export rows as Neo4j Cypher CREATE statements."""

    @staticmethod
    def write_header(_stream: Any, _table: dict, _config: dict) -> None:
        return None

    @staticmethod
    def write_batch(
        stream: Any, columns: dict[str, np.ndarray], table: dict, _config: dict, _first: bool
    ) -> None:
        rows = rows_from_columns(columns)
        label = table["name"]
        lines = [f"CREATE (:{label} {orjson.dumps(row).decode()});\n".encode() for row in rows]
        stream.write(b"".join(lines))

    @staticmethod
    def write_footer(_stream: Any, _table: dict, _config: dict) -> None:
        return None


def _resp_bulk(val: Any) -> bytes:
    raw = orjson.dumps(val) if isinstance(val, (dict, list)) else str(val).encode()
    return f"${len(raw)}\r\n".encode() + raw + b"\r\n"


class RedisRespExporter:
    """Export rows as Redis RESP2 SET commands."""

    @staticmethod
    def write_header(_stream: Any, _table: dict, _config: dict) -> None:
        return None

    @staticmethod
    def write_batch(
        stream: Any, columns: dict[str, np.ndarray], table: dict, config: dict, _first: bool
    ) -> None:
        prefix = config.get("redis_options", {}).get("key_prefix", table["name"])
        pk_field = next((f["name"] for f in table["fields"] if f["primary_key"]), None)
        rows = rows_from_columns(columns)
        cmds: list[bytes] = []
        for idx, row in enumerate(rows):
            key = f"{prefix}:{row[pk_field] if pk_field else idx}"
            payload = orjson.dumps(row).decode()
            cmds.append(b"*3\r\n$3\r\nSET\r\n" + _resp_bulk(key) + _resp_bulk(payload))
        stream.write(b"".join(cmds))

    @staticmethod
    def write_footer(_stream: Any, _table: dict, _config: dict) -> None:
        return None


class CustomTextExporter:
    """Export rows using a user-supplied format_map template."""

    @staticmethod
    def write_header(_stream: Any, _table: dict, _config: dict) -> None:
        return None

    @staticmethod
    def write_batch(
        stream: Any, columns: dict[str, np.ndarray], _table: dict, config: dict, _first: bool
    ) -> None:
        tmpl = config["custom_template"]
        rows = rows_from_columns(columns)
        lines = [(tmpl.format_map(row) + "\n").encode() for row in rows]
        stream.write(b"".join(lines))

    @staticmethod
    def write_footer(_stream: Any, _table: dict, _config: dict) -> None:
        return None
