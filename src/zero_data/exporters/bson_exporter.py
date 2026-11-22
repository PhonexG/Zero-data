"""BSON document stream exporter with native ObjectId, UUID, datetime and Decimal128."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

import numpy as np
from bson import BSON, Binary, Decimal128, ObjectId

from zero_data.engine import rows_from_columns


class BsonExporter:
    @staticmethod
    def write_header(_stream: Any, _table: dict, _config: dict) -> None:
        return None

    @staticmethod
    def _encode_row(row: dict, table: dict) -> bytes:
        for field in table["fields"]:
            name, kind = field["name"], field["type"]
            val = row[name]
            if val is None:
                continue
            if kind == "objectid":
                row[name] = ObjectId(val)
            elif kind == "uuid":
                row[name] = Binary.from_uuid(uuid.UUID(val))
            elif kind == "datetime":
                row[name] = datetime.fromisoformat(val.replace("Z", "+00:00"))
            elif kind == "decimal":
                row[name] = Decimal128(Decimal(str(val)))
        payload = BSON.encode(row)
        if len(payload) > 16 * 1024 * 1024:
            raise ValueError("A generated BSON document exceeds MongoDB's 16 MiB limit")
        return payload

    @classmethod
    def write_batch(
        cls,
        stream: Any,
        columns: dict[str, np.ndarray],
        table: dict,
        _config: dict,
        _first: bool,
    ) -> None:
        rows = rows_from_columns(columns)
        for start in range(0, len(rows), 4096):
            batch = rows[start : start + 4096]
            stream.write(b"".join(cls._encode_row(row, table) for row in batch))

    @staticmethod
    def write_footer(_stream: Any, _table: dict, _config: dict) -> None:
        return None
