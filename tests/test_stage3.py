"""Stage 3 tests: statistical realism, relational/NoSQL models, formats and non-LLM text."""

from __future__ import annotations

import gzip
import json
import re
import sqlite3

import numpy as np
import polars as pl
import pytest

from zero_data.engine import DataGenerator
from zero_data.exporters.sql import seed_database
from zero_data.schema import ConfigError


def _base_config(fields: list[dict], *, rows: int = 100, fmt: str = "jsonl", **extra) -> dict:
    return {
        "project_name": "stage3_test",
        "format": fmt,
        "seed": 42,
        "workers": 1,
        "tables": [{"name": "items", "rows_count": rows, "fields": fields}],
        **extra,
    }


def test_conditional_distributions_and_truncated_bounds():
    cfg = _base_config(
        [
            {"name": "tier", "generator": "choice", "params": {"choices": ["low", "high"]}},
            {
                "name": "score",
                "type": "float",
                "generator": "normal",
                "params": {
                    "mean": 50.0,
                    "std_dev": 10.0,
                    "min": 45.0,
                    "max": 55.0,
                    "bounds_mode": "truncate",
                    "condition_on": {
                        "field": "tier",
                        "cases": {
                            "low": {"mean": 10.0, "std_dev": 2.0, "min": 5.0, "max": 15.0},
                            "high": {"mean": 90.0, "std_dev": 2.0, "min": 85.0, "max": 95.0},
                        },
                    },
                },
            },
        ],
        rows=200,
    )
    rows = DataGenerator(cfg).preview(200)["items"]
    low_scores = [r["score"] for r in rows if r["tier"] == "low"]
    high_scores = [r["score"] for r in rows if r["tier"] == "high"]
    assert low_scores and all(5.0 <= v <= 15.0 for v in low_scores)
    assert high_scores and all(85.0 <= v <= 95.0 for v in high_scores)
    # Truncation should not pile up at exact boundary values like clip does.
    assert sum(v in {5.0, 15.0} for v in low_scores) < len(low_scores) * 0.1


def test_mixture_custom_cdf_and_timeseries():
    cfg = _base_config(
        [
            {"name": "id", "type": "integer", "generator": "sequence"},
            {
                "name": "bimodal",
                "type": "float",
                "generator": "mixture",
                "params": {
                    "components": [
                        {
                            "generator": "normal",
                            "weight": 0.5,
                            "params": {"mean": 10, "std_dev": 1},
                        },
                        {
                            "generator": "normal",
                            "weight": 0.5,
                            "params": {"mean": 100, "std_dev": 1},
                        },
                    ],
                    "precision": 2,
                },
            },
            {
                "name": "from_points",
                "type": "float",
                "generator": "custom_cdf",
                "params": {"points": [[0, 0.0], [10, 0.2], [20, 1.0]]},
            },
            {
                "name": "from_pdf",
                "type": "float",
                "generator": "custom_cdf",
                "params": {"x": [0, 5, 10], "pdf": [0.0, 1.0, 0.0]},
            },
            {
                "name": "metric",
                "type": "float",
                "generator": "timeseries",
                "params": {
                    "baseline": 10.0,
                    "trend": 0.5,
                    "seasonality_period": 12,
                    "seasonality_amplitude": 3.0,
                    "ar1": 0.6,
                    "noise_std": 0.5,
                    "precision": 3,
                },
            },
        ],
        rows=200,
    )
    rows = DataGenerator(cfg).preview(200)["items"]
    bimodal = [r["bimodal"] for r in rows]
    assert any(v < 20 for v in bimodal) and any(v > 90 for v in bimodal)
    assert all(0.0 <= r["from_points"] <= 20.0 for r in rows)
    assert all(0.0 <= r["from_pdf"] <= 10.0 for r in rows)
    assert rows[-1]["metric"] > rows[0]["metric"]


def test_datetime_poisson_monotonic_and_offset_from():
    cfg = _base_config(
        [
            {
                "name": "created_at",
                "type": "datetime",
                "generator": "datetime",
                "params": {
                    "start": "2026-01-01T00:00:00Z",
                    "end": "2026-12-31T23:59:59Z",
                    "mode": "poisson_monotonic",
                    "rate_per_hour": 30.0,
                },
            },
            {
                "name": "processed_at",
                "type": "datetime",
                "generator": "datetime",
                "params": {
                    "offset_from": "created_at",
                    "offset_min_seconds": 10,
                    "offset_max_seconds": 60,
                    "offset_distribution": "exponential",
                },
            },
        ],
        rows=50,
    )
    rows = DataGenerator(cfg).preview(50)["items"]
    created = [r["created_at"] for r in rows]
    assert created == sorted(created)
    assert all(r["processed_at"] >= r["created_at"] for r in rows)


def test_mar_mnar_null_condition_and_float64_dtype_preservation():
    cfg = _base_config(
        [
            {"name": "status", "generator": "choice", "params": {"choices": ["ok", "error"]}},
            {
                "name": "latency",
                "type": "float",
                "generator": "normal",
                "params": {"mean": 100.0, "std_dev": 10.0},
                "edge_cases": {"outlier_probability": 0.1},
            },
            {
                "name": "error_detail",
                "type": "string",
                "generator": "constant",
                "params": {"value": "trace"},
                "edge_cases": {
                    "null_condition": {
                        "field": "status",
                        "op": "eq",
                        "value": "ok",
                        "probability": 1.0,
                    }
                },
            },
        ],
        rows=100,
    )
    gen = DataGenerator(cfg)
    cols = gen.generate_columns(gen.tables[0], 100, 0)
    # Outliers without nulls must preserve float64 dtype (not degrade to object).
    assert cols["latency"].dtype == np.float64
    rows = gen.preview(100)["items"]
    assert all((r["error_detail"] is None) == (r["status"] == "ok") for r in rows)


def test_relational_composite_pk_fk_distributions_and_acyclic_self_fk():
    cfg = {
        "project_name": "rel_test",
        "format": "sqlite",
        "seed": 42,
        "workers": 1,
        "tables": [
            {
                "name": "users",
                "rows_count": 10,
                "fields": [
                    {
                        "name": "id",
                        "type": "integer",
                        "generator": "sequence",
                        "primary_key": True,
                    },
                    {
                        "name": "manager_id",
                        "type": "integer",
                        "generator": "foreign_key",
                        "params": {
                            "parent_table": "users",
                            "parent_field": "id",
                            "acyclic": True,
                        },
                    },
                ],
            },
            {
                "name": "tags",
                "rows_count": 5,
                "fields": [
                    {
                        "name": "id",
                        "type": "integer",
                        "generator": "sequence",
                        "primary_key": True,
                    },
                ],
            },
            {
                "name": "user_tags",
                "rows_count": 20,
                "fields": [
                    {
                        "name": "user_id",
                        "type": "integer",
                        "generator": "foreign_key",
                        "primary_key": True,
                        "params": {"parent_table": "users", "parent_field": "id"},
                    },
                    {
                        "name": "tag_id",
                        "type": "integer",
                        "generator": "foreign_key",
                        "primary_key": True,
                        "params": {"parent_table": "tags", "parent_field": "id"},
                    },
                    {
                        "name": "hot_user",
                        "type": "integer",
                        "generator": "foreign_key",
                        "params": {
                            "parent_table": "users",
                            "parent_field": "id",
                            "distribution": "zipf",
                            "param": 2.0,
                        },
                    },
                ],
            },
        ],
    }
    gen = DataGenerator(cfg)
    preview = gen.preview(20)
    assert preview["users"][0]["manager_id"] is None
    assert all(r["manager_id"] < r["id"] for r in preview["users"][1:])
    pairs = [(r["user_id"], r["tag_id"]) for r in preview["user_tags"]]
    assert len(set(pairs)) == 20


def test_nosql_nested_and_bson_decimal128(tmp_path):
    from bson import Decimal128, decode_all

    cfg = _base_config(
        [
            {"name": "_id", "type": "objectid", "generator": "objectid", "primary_key": True},
            {
                "name": "price",
                "type": "decimal",
                "generator": "uniform",
                "params": {"min": 1, "max": 99, "precision": 2},
            },
            {
                "name": "doc",
                "type": "json",
                "generator": "object",
                "params": {
                    "fields": [
                        {
                            "name": "tags",
                            "type": "json",
                            "generator": "array",
                            "params": {
                                "min_items": 2,
                                "max_items": 4,
                                "item": {
                                    "type": "string",
                                    "generator": "text",
                                    "params": {"choices": ["a", "b"]},
                                },
                            },
                        },
                        {
                            "name": "extra",
                            "type": "json",
                            "generator": "one_of",
                            "params": {
                                "variants": [
                                    {
                                        "type": "integer",
                                        "generator": "uniform",
                                        "params": {"min": 1, "max": 5},
                                    },
                                    {"type": "boolean", "generator": "boolean"},
                                ]
                            },
                        },
                    ]
                },
            },
        ],
        rows=20,
        fmt="bson",
    )
    DataGenerator(cfg).save(tmp_path)
    docs = decode_all((tmp_path / "items.bson").read_bytes())
    assert len(docs) == 20
    assert isinstance(docs[0]["price"], Decimal128)
    assert 2 <= len(docs[0]["doc"]["tags"]) <= 4


@pytest.mark.parametrize(
    "fmt",
    ["parquet", "arrow", "tsv", "sqlite", "graph_jsonl", "cypher", "redis_resp", "custom_text"],
)
def test_stage3_export_formats_roundtrip(tmp_path, fmt):
    fields = [
        {"name": "id", "type": "integer", "generator": "sequence", "primary_key": True},
        {
            "name": "val",
            "type": "float",
            "generator": "normal",
            "params": {"mean": 10, "std_dev": 2, "precision": 2},
        },
        {"name": "flag", "type": "boolean", "generator": "boolean"},
    ]
    extra = {"custom_template": "{id}:{val}:{flag}"} if fmt == "custom_text" else {}
    cfg = _base_config(
        fields, rows=40, fmt=fmt, workers=2 if fmt in {"parquet", "arrow"} else 1, **extra
    )
    DataGenerator(cfg).save(tmp_path)
    if fmt == "parquet":
        df = pl.read_parquet(tmp_path / "items.parquet")
        assert df.shape == (40, 3)
    elif fmt == "arrow":
        df = pl.read_ipc(tmp_path / "items.arrow")
        assert df.shape == (40, 3)
    elif fmt == "tsv":
        lines = (tmp_path / "items.tsv").read_text().splitlines()
        assert len(lines) == 41 and lines[0] == "id\tval\tflag"
    elif fmt == "sqlite":
        conn = sqlite3.connect(str(tmp_path / "stage3_test.sqlite"))
        try:
            assert conn.execute("SELECT count(*) FROM items").fetchone()[0] == 40
        finally:
            conn.close()
    elif fmt == "graph_jsonl":
        recs = [
            json.loads(line)
            for line in (tmp_path / "items.graph_jsonl").read_text().splitlines()
        ]
        assert len(recs) == 40 and recs[0]["kind"] == "node"
    elif fmt == "cypher":
        lines = (tmp_path / "items.cypher").read_text().splitlines()
        assert len(lines) == 40 and lines[0].startswith("CREATE (:items ")
    elif fmt == "redis_resp":
        raw = (tmp_path / "items.redis_resp").read_bytes()
        assert raw.startswith(b"*3\r\n$3\r\nSET\r\n")
    elif fmt == "custom_text":
        lines = (tmp_path / "items.custom_text").read_text().splitlines()
        assert len(lines) == 40 and lines[0].startswith("1:")


def test_sql_dialects_nul_check_gzip_loader_and_seed_database(tmp_path):
    cfg = _base_config(
        [
            {"name": "id", "type": "integer", "generator": "sequence", "primary_key": True},
            {
                "name": "bad",
                "type": "string",
                "generator": "constant",
                "params": {"value": "ab\x00cd"},
            },
        ],
        rows=5,
        fmt="sql",
        sql_mode="insert",
        sql_dialect="mysql",
    )
    with pytest.raises(ValueError, match="NUL"):
        DataGenerator(cfg).save(tmp_path / "nul")

    cfg_gz = _base_config(
        [{"name": "id", "type": "integer", "generator": "sequence", "primary_key": True}],
        rows=10,
        fmt="sql",
        gzip=True,
    )
    DataGenerator(cfg_gz).save(tmp_path / "gz")
    loader = (tmp_path / "gz" / "load.sql").read_text()
    assert "\\! gunzip -k -f items.sql.gz" in loader
    assert (
        gzip.decompress((tmp_path / "gz" / "items.sql.gz").read_bytes())
        .decode()
        .startswith("COPY")
    )

    db_file = tmp_path / "seeded.db"
    seed_database(
        DataGenerator(
            _base_config(
                [
                    {
                        "name": "id",
                        "type": "integer",
                        "generator": "sequence",
                        "primary_key": True,
                    }
                ],
                rows=15,
            )
        ),
        f"sqlite:///{db_file}",
    )
    conn = sqlite3.connect(str(db_file))
    try:
        assert conn.execute("SELECT count(*) FROM items").fetchone()[0] == 15
    finally:
        conn.close()


def test_non_llm_text_generators_and_removed_patterns():
    with pytest.raises(ConfigError, match="built-in labels were removed"):
        DataGenerator(
            _base_config(
                [{"name": "c", "generator": "text", "params": {"semantic_type": "city"}}]
            )
        )

    cfg = _base_config(
        [
            {
                "name": "full_name",
                "generator": "name",
                "params": {"first_names": ["Олександр"], "last_names": ["Ковальчук"]},
            },
            {
                "name": "email",
                "generator": "text",
                "params": {
                    "semantic_type": "email",
                    "source_field": "full_name",
                    "domain": "corp.test",
                },
            },
            {
                "name": "phone_uk",
                "generator": "text",
                "params": {"semantic_type": "phone", "locale": "uk"},
            },
            {
                "name": "sku",
                "generator": "text",
                "params": {"semantic_type": "mask", "mask": "AA-###"},
            },
            {
                "name": "code",
                "generator": "text",
                "params": {"semantic_type": "regex", "regex": r"(ERR|WARN)-[0-9]{3}"},
            },
            {
                "name": "markov_txt",
                "generator": "text",
                "params": {
                    "semantic_type": "markov",
                    "corpus": [
                        "fast reliable offline data engine",
                        "offline data generation without llm",
                    ],
                    "min_words": 4,
                    "max_words": 6,
                },
            },
            {"name": "adv", "generator": "text", "params": {"semantic_type": "adversarial"}},
        ],
        rows=25,
    )
    rows = DataGenerator(cfg).preview(25)["items"]
    assert all(r["email"].endswith("@corp.test") and "kovalchuk" in r["email"] for r in rows)
    assert all(r["phone_uk"].startswith("+380 00 555 ") for r in rows)
    assert all(re.fullmatch(r"[A-Z]{2}-\d{3}", r["sku"]) for r in rows)
    assert all(re.fullmatch(r"(ERR|WARN)-\d{3}", r["code"]) for r in rows)
    assert all(4 <= len(r["markov_txt"].split()) <= 6 for r in rows)
    assert any(
        "<|im_end|>" in r["adv"] or "<script>" in r["adv"] or "\u202e" in r["adv"] for r in rows
    )
