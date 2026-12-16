"""Comprehensive edge-case stress tests across generators, exporters, seeds, anomalies,
schema inference, procedural LoRA profiles, and local LLM / AI repair loops."""

from __future__ import annotations

import base64
import copy
import json
import runpy
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from zero_data.ai import ConfigAssistant
from zero_data.engine import DataGenerator
from zero_data.infer import infer_schema
from zero_data.local_llm import LocalLLMManager
from zero_data.schema import FORMATS, GENERATORS, TEXT_PATTERNS, ConfigError, normalize_config
from zero_data.server import create_app

FIXTURES = runpy.run_path(str(Path(__file__).parent / "fixtures/procedural.py"))

ALL_7_PROFILES = (
    "messages",
    "qwen-react",
    "alpaca",
    "sharegpt",
    "dpo",
    "pretraining",
    "prompt_completion",
)


def _ordinary_config(
    fields: list[dict], *, rows: int = 25, fmt: str = "jsonl", **extra
) -> dict:
    return {
        "version": 2,
        "project_name": "edge_cases",
        "format": fmt,
        "seed": 42,
        "workers": 1,
        "tables": [{"name": "items", "rows_count": rows, "fields": fields}],
        **extra,
    }


def _simple_scenario_config(
    *,
    fmt: str = "jsonl",
    strict: bool = True,
    families: int = 8,
    profile_kind: str = "messages",
    with_memory: bool = False,
    splits: dict | None = None,
    **extra,
) -> dict:
    pack = {
        "version": 1,
        "name": "edge_pack",
        "slots": {
            "topic": {"type": "string", "choices": ["Alpha", "Beta", "Gamma", "Delta"]},
            "qty": {"type": "integer", "integer": {"min": 1, "max": 50}},
        },
        "rules": {
            "req": {"concat": ["Process ", {"slot": "topic"}, " qty=", {"slot": "qty"}]},
            "ans": {"concat": ["Processed ", {"fact": "topic"}, " (", {"fact": "qty"}, ")"]},
        },
        "paths": [
            {
                "id": "p1",
                "family": "main",
                "family_key": ["topic", "qty"],
                "bucket": "basic",
                "request": {"ref": "req"},
                "request_facts": {"topic": {"slot": "topic"}, "qty": {"slot": "qty"}},
                "steps": [
                    {
                        "id": "s1",
                        "thought": "Checking grounded topic and quantity before answering.",
                        "target": {"final_answer": {"ref": "ans"}},
                    }
                ],
            }
        ],
        "profile": {"kind": profile_kind, "system": "Follow the request accurately."},
        "quality": {"strict": strict},
    }
    if with_memory:
        pack["paths"][0]["memory"] = {"topic": {"slot": "topic"}}
    if profile_kind == "dpo":
        pack["paths"][0]["steps"][0]["rejected"] = "Wrong unprocessed answer"
    cfg: dict = {
        "version": 2,
        "project_name": "edge_scenario",
        "format": fmt,
        "seed": 42,
        "workers": 1,
        "rule_packs": {"edge": pack},
        "tables": [{"name": "training", "scenario": {"pack": "edge", "families": families}}],
        **extra,
    }
    if splits is not None:
        cfg["splits"] = splits
    return cfg


# ---------------------------------------------------------------------------
# 1. All 33 Generators at rows=1 and rows=25 + all 18 text semantic_types
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("rows", [1, 25])
def test_all_33_generators_at_1_and_25_rows(rows: int):
    assert len(GENERATORS) == 33

    rule_pack = {
        "version": 1,
        "name": "gpack",
        "slots": {"tag": {"type": "string", "choices": ["x", "y"]}},
        "rules": {"label": {"concat": ["tag:", {"slot": "tag"}]}},
        "paths": [
            {
                "id": "p1",
                "family": "f1",
                "family_key": ["tag"],
                "bucket": "b1",
                "request": {"ref": "label"},
                "request_facts": {"tag": {"slot": "tag"}},
                "steps": [{"id": "s1", "target": {"final_answer": {"fact": "tag"}}}],
            }
        ],
    }

    fields = [
        # KEYS (4)
        {"name": "f_seq", "type": "integer", "generator": "sequence", "primary_key": True},
        {"name": "f_uuid", "type": "uuid", "generator": "uuid"},
        {"name": "f_oid", "type": "objectid", "generator": "objectid"},
        {"name": "f_hash", "type": "string", "generator": "hash", "params": {"length": 16}},
        # DISTRIBUTIONS (15)
        {
            "name": "f_norm",
            "type": "float",
            "generator": "normal",
            "params": {"mean": 10, "std_dev": 2},
        },
        {
            "name": "f_unif",
            "type": "float",
            "generator": "uniform",
            "params": {"min": 0, "max": 10},
        },
        {
            "name": "f_logn",
            "type": "float",
            "generator": "lognormal",
            "params": {"mean": 1, "std_dev": 0.5},
        },
        {
            "name": "f_exp",
            "type": "float",
            "generator": "exponential",
            "params": {"scale": 2.0},
        },
        {"name": "f_pois", "type": "integer", "generator": "poisson", "params": {"lam": 4.0}},
        {
            "name": "f_beta",
            "type": "float",
            "generator": "beta",
            "params": {"alpha": 2, "beta": 5},
        },
        {
            "name": "f_tri",
            "type": "float",
            "generator": "triangular",
            "params": {"min": 1, "mode": 3, "max": 9},
        },
        {
            "name": "f_gam",
            "type": "float",
            "generator": "gamma",
            "params": {"shape": 2, "scale": 1.5},
        },
        {
            "name": "f_weib",
            "type": "float",
            "generator": "weibull",
            "params": {"shape": 1.5, "scale": 2.0},
        },
        {
            "name": "f_bin",
            "type": "integer",
            "generator": "binomial",
            "params": {"n": 10, "p": 0.4},
        },
        {"name": "f_geom", "type": "integer", "generator": "geometric", "params": {"p": 0.3}},
        {
            "name": "f_par",
            "type": "float",
            "generator": "pareto",
            "params": {"shape": 2.0, "scale": 1.0},
        },
        {"name": "f_zipf", "type": "integer", "generator": "zipf", "params": {"a": 2.0}},
        {
            "name": "f_mix",
            "type": "float",
            "generator": "mixture",
            "params": {
                "components": [
                    {"generator": "normal", "weight": 0.5, "params": {"mean": 0, "std_dev": 1}},
                    {
                        "generator": "normal",
                        "weight": 0.5,
                        "params": {"mean": 50, "std_dev": 1},
                    },
                ]
            },
        },
        {
            "name": "f_cdf",
            "type": "float",
            "generator": "custom_cdf",
            "params": {"points": [[0, 0.0], [5, 0.5], [10, 1.0]]},
        },
        # OTHER 14 GENERATORS
        {
            "name": "f_text",
            "type": "string",
            "generator": "text",
            "params": {"semantic_type": "sentence"},
        },
        {"name": "f_name", "type": "string", "generator": "name"},
        {
            "name": "f_choice",
            "type": "string",
            "generator": "choice",
            "params": {"choices": ["a", "b"]},
        },
        {
            "name": "f_bool",
            "type": "boolean",
            "generator": "boolean",
            "params": {"true_probability": 0.5},
        },
        {"name": "f_dt", "type": "datetime", "generator": "datetime"},
        {
            "name": "f_ts",
            "type": "float",
            "generator": "timeseries",
            "params": {"baseline": 5.0, "trend": 0.1, "ar1": 0.3, "noise_std": 0.2},
        },
        {
            "name": "f_fk",
            "type": "integer",
            "generator": "foreign_key",
            "params": {"parent_table": "parents", "parent_field": "id"},
        },
        {
            "name": "f_const",
            "type": "string",
            "generator": "constant",
            "params": {"value": "fixed"},
        },
        {
            "name": "f_tmpl",
            "type": "string",
            "generator": "template",
            "params": {"template": "{f_choice}-{f_seq}"},
        },
        {
            "name": "f_lkp",
            "type": "string",
            "generator": "lookup",
            "params": {
                "source_field": "f_choice",
                "mapping": {"a": "A1", "b": "B2"},
                "default": "Z",
            },
        },
        {
            "name": "f_gram",
            "type": "string",
            "generator": "grammar",
            "params": {"pack": "gpack", "rule": "label"},
        },
        {
            "name": "f_obj",
            "type": "json",
            "generator": "object",
            "params": {
                "fields": [
                    {
                        "name": "k",
                        "type": "integer",
                        "generator": "uniform",
                        "params": {"min": 1, "max": 5},
                    }
                ]
            },
        },
        {
            "name": "f_arr",
            "type": "json",
            "generator": "array",
            "params": {
                "item": {
                    "type": "integer",
                    "generator": "uniform",
                    "params": {"min": 0, "max": 9},
                },
                "min_items": 1,
                "max_items": 3,
            },
        },
        {
            "name": "f_oneof",
            "type": "json",
            "generator": "one_of",
            "params": {
                "variants": [
                    {"type": "string", "generator": "constant", "params": {"value": "v1"}},
                    {"type": "integer", "generator": "constant", "params": {"value": 2}},
                ]
            },
        },
        # Conditional distribution check
        {
            "name": "f_cond",
            "type": "float",
            "generator": "normal",
            "params": {
                "mean": 0.0,
                "std_dev": 1.0,
                "condition_on": {
                    "field": "f_choice",
                    "cases": {
                        "a": {"mean": 10.0, "std_dev": 0.1},
                        "b": {"mean": 90.0, "std_dev": 0.1},
                    },
                },
            },
        },
    ]

    used_gens = {f["generator"] for f in fields}
    assert used_gens == GENERATORS, f"Missing generators: {GENERATORS - used_gens}"

    cfg = {
        "version": 2,
        "project_name": "all_33_gens",
        "format": "jsonl",
        "seed": 42,
        "rule_packs": {"gpack": rule_pack},
        "tables": [
            {
                "name": "parents",
                "rows_count": max(1, rows),
                "fields": [
                    {
                        "name": "id",
                        "type": "integer",
                        "generator": "sequence",
                        "primary_key": True,
                    }
                ],
            },
            {"name": "child", "rows_count": rows, "fields": fields},
        ],
    }

    out = DataGenerator(cfg).preview(rows)
    assert len(out["child"]) == rows
    for row in out["child"]:
        assert set(row.keys()) == {f["name"] for f in fields}
        assert row["f_const"] == "fixed"
        assert row["f_lkp"] in {"A1", "B2"}
        assert row["f_gram"] in {"tag:x", "tag:y"}
        assert isinstance(row["f_obj"], dict) and "k" in row["f_obj"]
        assert isinstance(row["f_arr"], list) and 1 <= len(row["f_arr"]) <= 3
        assert row["f_oneof"] in {"v1", 2}


@pytest.mark.parametrize("rows", [1, 25])
@pytest.mark.parametrize("locale", ["en", "uk"])
def test_all_18_text_semantic_types_and_name_without_words(rows: int, locale: str):
    assert len(TEXT_PATTERNS) == 18
    fields = [{"name": "id", "type": "integer", "generator": "sequence", "primary_key": True}]
    for st in sorted(TEXT_PATTERNS):
        params: dict = {"semantic_type": st, "locale": locale}
        if st == "mask":
            params["mask"] = "AB-###-??"
        elif st == "regex":
            params["regex"] = r"[A-Z]{2}-[0-9]{3}"
        elif st == "markov":
            params["corpus"] = ["alpha beta gamma delta", "beta gamma epsilon zeta"]
        fields.append(
            {"name": f"t_{st}", "type": "string", "generator": "text", "params": params}
        )

    fields.append(
        {"name": "n_auto", "type": "string", "generator": "name", "params": {"locale": locale}}
    )

    cfg = _ordinary_config(fields, rows=rows)
    out = DataGenerator(cfg).preview(rows)["items"]
    assert len(out) == rows
    for row in out:
        for st in TEXT_PATTERNS:
            val = row[f"t_{st}"]
            assert isinstance(val, str) and len(val) > 0, f"Empty output for {st} ({locale})"
        assert "@" in row["t_email"] and (
            row["t_email"].endswith(".test") or row["t_email"].endswith(".invalid")
        )
        assert row["t_username"].isascii()
        assert isinstance(row["n_auto"], str) and " " in row["n_auto"]


# ---------------------------------------------------------------------------
# 2. All 13 Export Formats (ordinary + scenario) via preview API & save()
# ---------------------------------------------------------------------------

ORDINARY_FORMAT_CASES = [
    ("csv", {}),
    ("tsv", {}),
    ("parquet", {}),
    ("arrow", {}),
    ("jsonl", {}),
    ("json", {}),
    ("bson", {}),
    ("sql", {"sql_dialect": "postgres", "sql_mode": "copy"}),
    ("sql", {"sql_dialect": "postgres", "sql_mode": "insert"}),
    ("sql", {"sql_dialect": "mysql", "sql_mode": "copy"}),
    ("sql", {"sql_dialect": "mysql", "sql_mode": "insert"}),
    ("sql", {"sql_dialect": "sqlite", "sql_mode": "copy"}),
    ("sql", {"sql_dialect": "sqlite", "sql_mode": "insert"}),
    ("sqlite", {}),
    ("graph_jsonl", {}),
    ("cypher", {}),
    ("redis_resp", {}),
    ("custom_text", {"custom_template": "{id}|{label}"}),
]


@pytest.mark.parametrize("fmt,extra", ORDINARY_FORMAT_CASES)
def test_all_13_formats_ordinary_preview_and_save(tmp_path: Path, fmt: str, extra: dict):
    assert {c[0] for c in ORDINARY_FORMAT_CASES} == FORMATS
    cfg = _ordinary_config(
        [
            {"name": "id", "type": "integer", "generator": "sequence", "primary_key": True},
            {
                "name": "label",
                "type": "string",
                "generator": "choice",
                "params": {"choices": ["a", "b"]},
            },
            {
                "name": "val",
                "type": "float",
                "generator": "normal",
                "params": {"mean": 10, "std_dev": 2},
            },
        ],
        rows=10,
        fmt=fmt,
        **extra,
    )
    out_dir = tmp_path / f"ord_{fmt}_{extra.get('sql_dialect', '')}_{extra.get('sql_mode', '')}"
    DataGenerator(cfg).save(out_dir)
    manifest = json.loads((out_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["format"] == fmt
    assert manifest["files"]

    with TestClient(create_app(data_dir=tmp_path / "api")) as client:
        resp = client.post("/api/v1/preview/", json={"config": cfg, "rows": 5})
        assert resp.status_code == 200, f"{fmt} {extra}: {resp.text}"
        body = resp.json()
        assert len(body["tables"]["items"]) == 5


SCENARIO_FORMAT_CASES = [
    ("csv", {}),
    ("tsv", {}),
    ("parquet", {}),
    ("arrow", {}),
    ("jsonl", {}),
    ("json", {}),
    ("bson", {}),
    ("sql", {"sql_dialect": "postgres", "sql_mode": "copy"}),
    ("sql", {"sql_dialect": "postgres", "sql_mode": "insert"}),
    ("sql", {"sql_dialect": "mysql", "sql_mode": "insert"}),
    ("sql", {"sql_dialect": "sqlite", "sql_mode": "insert"}),
    ("sqlite", {}),
    ("graph_jsonl", {}),
    ("cypher", {}),
    ("redis_resp", {}),
    ("custom_text", {"custom_template": "{request} -> {completion}"}),
]


@pytest.mark.parametrize("fmt,extra", SCENARIO_FORMAT_CASES)
def test_all_13_formats_scenario_preview_and_save(tmp_path: Path, fmt: str, extra: dict):
    assert {c[0] for c in SCENARIO_FORMAT_CASES} == FORMATS
    strict = fmt == "jsonl"
    cfg = _simple_scenario_config(fmt=fmt, strict=strict, families=6, **extra)

    out_dir = (
        tmp_path / f"scen_{fmt}_{extra.get('sql_dialect', '')}_{extra.get('sql_mode', '')}"
    )
    DataGenerator(cfg).save(out_dir)
    manifest = json.loads((out_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["format"] == fmt
    assert manifest["files"]

    with TestClient(create_app(data_dir=tmp_path / "api")) as client:
        resp = client.post("/api/v1/preview/", json={"config": cfg, "rows": 4})
        assert resp.status_code == 200, f"scenario {fmt} {extra}: {resp.text}"
        body = resp.json()
        assert len(body["tables"]["training"]) >= 1


# ---------------------------------------------------------------------------
# 3. Seed Edge Cases
# ---------------------------------------------------------------------------


def test_seed_edge_cases_none_zero_max_and_determinism(tmp_path: Path):
    base_fields = [
        {"name": "id", "type": "integer", "generator": "sequence", "primary_key": True},
        {
            "name": "x",
            "type": "float",
            "generator": "normal",
            "params": {"mean": 0, "std_dev": 1},
        },
        {"name": "name", "type": "string", "generator": "name"},
    ]

    # seed=None produces distinct effective_seed across instances
    cfg_none = _ordinary_config(base_fields, rows=10, seed=None)
    g1, g2 = DataGenerator(cfg_none), DataGenerator(cfg_none)
    assert g1.effective_seed != g2.effective_seed
    assert 0 <= g1.effective_seed < 2**53
    assert 0 <= g2.effective_seed < 2**53

    # seed=0 and seed=2**53 - 1 are both valid and deterministic
    for boundary_seed in (0, 2**53 - 1):
        cfg = _ordinary_config(base_fields, rows=15, seed=boundary_seed)
        r1 = DataGenerator(cfg).preview(15)["items"]
        r2 = DataGenerator(cfg).preview(15)["items"]
        assert r1 == r2
        d1, d2 = tmp_path / f"s_{boundary_seed}_1", tmp_path / f"s_{boundary_seed}_2"
        DataGenerator(cfg).save(d1)
        DataGenerator(cfg).save(d2)
        assert (d1 / "items.jsonl").read_bytes() == (d2 / "items.jsonl").read_bytes()


# ---------------------------------------------------------------------------
# 4. Anomalies & Correlations Edge Cases
# ---------------------------------------------------------------------------


def test_anomalies_null_prob_0_and_1_and_outliers():
    cfg = _ordinary_config(
        [
            {"name": "id", "type": "integer", "generator": "sequence", "primary_key": True},
            {
                "name": "never_null",
                "type": "float",
                "generator": "normal",
                "params": {"mean": 10.0, "std_dev": 1.0},
                "edge_cases": {"null_probability": 0.0},
            },
            {
                "name": "always_null",
                "type": "float",
                "generator": "normal",
                "params": {"mean": 10.0, "std_dev": 1.0},
                "edge_cases": {"null_probability": 1.0},
            },
            {
                "name": "spiky",
                "type": "float",
                "generator": "uniform",
                "params": {"min": 10.0, "max": 20.0},
                "edge_cases": {"outlier_probability": 0.5, "outlier_factor": 10.0},
            },
        ],
        rows=100,
    )
    rows = DataGenerator(cfg).preview(100)["items"]
    assert all(r["never_null"] is not None for r in rows)
    assert all(r["always_null"] is None for r in rows)
    outliers = [r["spiky"] for r in rows if r["spiky"] > 20.0 or r["spiky"] < 10.0]
    assert len(outliers) >= 20


@pytest.mark.parametrize(
    "op,value,predicate",
    [
        ("eq", 5, lambda v: v == 5),
        ("ne", 5, lambda v: v != 5),
        ("lt", 5, lambda v: v < 5),
        ("le", 5, lambda v: v <= 5),
        ("gt", 5, lambda v: v > 5),
        ("ge", 5, lambda v: v >= 5),
        ("in", [2, 4, 6], lambda v: v in {2, 4, 6}),
    ],
)
def test_mar_null_condition_all_7_ops(op: str, value, predicate):
    cfg = _ordinary_config(
        [
            {"name": "seq", "type": "integer", "generator": "sequence", "params": {"start": 1}},
            {
                "name": "target",
                "type": "string",
                "generator": "constant",
                "params": {"value": "ok"},
                "edge_cases": {
                    "null_condition": {
                        "field": "seq",
                        "op": op,
                        "value": value,
                        "probability": 1.0,
                    }
                },
            },
        ],
        rows=10,
    )
    rows = DataGenerator(cfg).preview(10)["items"]
    for r in rows:
        assert (r["target"] is None) == predicate(r["seq"])


def test_mnar_self_null_condition():
    cfg = _ordinary_config(
        [
            {
                "name": "score",
                "type": "integer",
                "generator": "uniform",
                "params": {"min": 1, "max": 10},
                "edge_cases": {
                    "null_condition": {
                        "field": "$self",
                        "op": "gt",
                        "value": 5,
                        "probability": 1.0,
                    }
                },
            }
        ],
        rows=50,
    )
    rows = DataGenerator(cfg).preview(50)["items"]
    non_null = [r["score"] for r in rows if r["score"] is not None]
    assert non_null and all(v <= 5 for v in non_null)
    assert any(r["score"] is None for r in rows)


def test_near_singular_psd_correlations():
    cfg = _ordinary_config(
        [
            {
                "name": "a",
                "type": "float",
                "generator": "normal",
                "params": {"mean": 0, "std_dev": 1},
            },
            {
                "name": "b",
                "type": "float",
                "generator": "normal",
                "params": {"mean": 0, "std_dev": 1},
            },
            {
                "name": "c",
                "type": "float",
                "generator": "normal",
                "params": {"mean": 0, "std_dev": 1},
            },
        ],
        rows=100,
    )
    cfg["tables"][0]["correlations"] = [
        {"field1": "a", "field2": "b", "coefficient": 0.99},
        {"field1": "b", "field2": "c", "coefficient": 0.99},
        {"field1": "a", "field2": "c", "coefficient": 0.98},
    ]
    rows = DataGenerator(cfg).preview(100)["items"]
    assert len(rows) == 100
    assert all(r["a"] is not None and r["b"] is not None and r["c"] is not None for r in rows)


def test_unique_together_mn_at_exact_capacity():
    cfg = {
        "version": 2,
        "project_name": "exact_mn",
        "format": "jsonl",
        "seed": 42,
        "tables": [
            {
                "name": "users",
                "rows_count": 4,
                "fields": [
                    {
                        "name": "id",
                        "type": "integer",
                        "generator": "sequence",
                        "primary_key": True,
                    }
                ],
            },
            {
                "name": "roles",
                "rows_count": 5,
                "fields": [
                    {
                        "name": "id",
                        "type": "integer",
                        "generator": "sequence",
                        "primary_key": True,
                    }
                ],
            },
            {
                "name": "user_roles",
                "rows_count": 20,  # Exact capacity: 4 * 5 == 20
                "unique_together": [["user_id", "role_id"]],
                "fields": [
                    {
                        "name": "user_id",
                        "type": "integer",
                        "generator": "foreign_key",
                        "params": {"parent_table": "users", "parent_field": "id"},
                    },
                    {
                        "name": "role_id",
                        "type": "integer",
                        "generator": "foreign_key",
                        "params": {"parent_table": "roles", "parent_field": "id"},
                    },
                ],
            },
        ],
    }
    rows = DataGenerator(cfg).preview(20)["user_roles"]
    pairs = {(r["user_id"], r["role_id"]) for r in rows}
    assert len(pairs) == 20


@pytest.mark.parametrize("rows", [1, 20])
def test_acyclic_self_fk_at_1_and_20_rows(rows: int):
    cfg = _ordinary_config(
        [
            {"name": "id", "type": "integer", "generator": "sequence", "primary_key": True},
            {
                "name": "parent_id",
                "type": "integer",
                "generator": "foreign_key",
                "params": {"parent_table": "items", "parent_field": "id", "acyclic": True},
            },
        ],
        rows=rows,
    )
    out = DataGenerator(cfg).preview(rows)["items"]
    assert len(out) == rows
    assert out[0]["parent_id"] is None
    for row in out[1:]:
        if row["parent_id"] is not None:
            assert row["parent_id"] < row["id"]


# ---------------------------------------------------------------------------
# 5. Schema Inference (infer.py) Edge Cases
# ---------------------------------------------------------------------------


def test_infer_edge_cases_csv_jsonl_sql_and_corrupt_400(tmp_path: Path):
    # 1-row CSV with all-null column, Unicode/special headers, quoted commas
    csv_text = (
        'ID,"Ціна (₴)","User #1 / Name!",AllNull,Notes\n1,19.99,"Smith, Jr.",,"a, b, c"\n'
    )
    res = infer_schema(filename="edge.csv", content=csv_text)
    norm = normalize_config(res["config"])
    preview = DataGenerator(norm).preview(3)
    assert len(next(iter(preview.values()))) == 3

    # JSONL with nested objects and missing keys across rows
    jsonl_text = (
        '{"id": 1, "meta": {"a": 1}, "only_first": "hi"}\n'
        '{"id": 2, "meta": {"a": 2, "b": 3}, "only_second": 42}\n'
    )
    res_j = infer_schema(filename="nested.jsonl", content=jsonl_text)
    norm_j = normalize_config(res_j["config"])
    assert len(DataGenerator(norm_j).preview(3)[norm_j["tables"][0]["name"]]) == 3

    # SQL CREATE TABLE IF NOT EXISTS with backticks and comments
    sql_text = """
    -- Leading line comment
    /* Multi-line
       block comment */
    CREATE TABLE IF NOT EXISTS `user_events` (
        `event_id` BIGINT PRIMARY KEY,
        `user_name` VARCHAR(120) NOT NULL, -- inline comment
        `amount` DECIMAL(10, 2),
        `created_at` TIMESTAMP
    );
    """
    res_s = infer_schema(filename="ddl.sql", content=sql_text)
    norm_s = normalize_config(res_s["config"])
    assert norm_s["tables"][0]["name"] == "user_events"
    assert len(DataGenerator(norm_s).preview(3)["user_events"]) == 3

    # Empty / corrupt files via API must return clean 400 (NEVER 500)
    with TestClient(create_app(data_dir=tmp_path)) as client:
        for fname, raw in [
            ("empty.csv", b""),
            ("header_only.csv", b"a,b,c\n"),
            ("corrupt.jsonl", b"{not valid json\n"),
            ("corrupt.parquet", b"NOT_A_PARQUET_FILE"),
            ("empty.sql", b"-- just a comment\n"),
        ]:
            payload = {
                "filename": fname,
                "content_base64": base64.b64encode(raw).decode("ascii"),
            }
            resp = client.post("/api/v1/schema/infer/", json=payload)
            assert resp.status_code == 400, f"{fname} returned {resp.status_code}: {resp.text}"


# ---------------------------------------------------------------------------
# 6. LoRA / Procedural Edge Cases
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("kind", ALL_7_PROFILES)
@pytest.mark.parametrize("with_memory", [False, True])
def test_all_7_lora_profiles_memory_and_train_ready_export(
    tmp_path: Path, kind: str, with_memory: bool
):
    cfg = _simple_scenario_config(
        fmt="jsonl",
        strict=True,
        families=12,
        profile_kind=kind,
        with_memory=with_memory,
        splits={"train": 0.8, "validation": 0.1, "test": 0.1},
    )
    out_dir = tmp_path / f"lora_{kind}_{with_memory}"
    DataGenerator(cfg).save(out_dir)

    manifest = json.loads((out_dir / "manifest.json").read_text(encoding="utf-8"))
    train_files = manifest["training_files"]["training"]
    assert train_files

    records = []
    for fname in train_files:
        for line in (out_dir / fname).read_text(encoding="utf-8").splitlines():
            if line.strip():
                records.append(json.loads(line))
    assert records

    for rec in records:
        blob = json.dumps(rec, ensure_ascii=False)
        if not with_memory:
            assert "Memory: []" not in blob
        else:
            if kind != "pretraining":
                assert "Memory:" in blob


def test_procedural_families_1_with_splits_and_huge_100k_fast_preview(tmp_path: Path):
    # families=1 with 80/10/10 splits raises clean ConfigError under default strict tolerance
    cfg_strict_one = _simple_scenario_config(
        fmt="jsonl",
        strict=True,
        families=1,
        splits={"train": 0.8, "validation": 0.1, "test": 0.1},
    )
    with pytest.raises(ConfigError, match="split_tolerance"):
        normalize_config(cfg_strict_one)

    # families=1 with relaxed split_tolerance saves cleanly
    cfg_one = copy.deepcopy(cfg_strict_one)
    cfg_one["tables"][0]["scenario"]["split_tolerance"] = 0.5
    out_dir = tmp_path / "fam_1"
    DataGenerator(cfg_one).save(out_dir)
    manifest = json.loads((out_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["files"]

    # families=100,000 fast preview (<1s)
    cfg_huge = copy.deepcopy(FIXTURES["inventory_config"](10))
    pack = cfg_huge["rule_packs"]["inventory"]
    pack["slots"]["code"] = {"type": "string", "identifier": {"length": 8}}
    pack["paths"][0]["family_key"] = ["code"]
    cfg_huge["tables"][0]["scenario"]["families"] = 100_000
    cfg_huge.pop("splits", None)

    t0 = time.perf_counter()
    rows = DataGenerator(cfg_huge).preview(10)["training"]
    elapsed = time.perf_counter() - t0
    assert len(rows) == 10
    assert elapsed < 1.0, f"Preview took {elapsed:.3f}s (>=1s)"


# ---------------------------------------------------------------------------
# 7. Local LLM & AI Edge Cases
# ---------------------------------------------------------------------------


def test_local_llm_missing_binary_and_model_clean_status(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ZDG_LLAMA_SERVER", str(tmp_path / "does-not-exist-llama-server"))
    monkeypatch.setattr("shutil.which", lambda _name: None)

    mgr = LocalLLMManager(tmp_path / "llm_root")
    st = mgr.status()
    assert st["running"] is False
    assert st["binary_available"] is False
    assert st["installed_models"] == []

    with TestClient(create_app(data_dir=tmp_path / "api_llm")) as client:
        r_status = client.get("/api/v1/ai/local/status/")
        assert r_status.status_code == 200
        body = r_status.json()
        assert body["running"] is False
        assert body["binary_available"] is False

        r_start = client.post("/api/v1/ai/local/start/", json={"preset": "bonsai-8b"})
        assert r_start.status_code in {400, 404, 409, 422, 502, 503}
        assert r_start.status_code != 500


def test_config_assistant_repair_loop_on_malformed_json(schema):
    valid_json = json.dumps(schema)
    calls = {"n": 0}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            _ = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            calls["n"] += 1
            content = (
                '{"version": 2, "project_name": "broken", "tables": ['
                if calls["n"] == 1
                else valid_json
            )
            payload = json.dumps({"choices": [{"message": {"content": content}}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        assistant = ConfigAssistant(
            base_url=f"http://127.0.0.1:{server.server_port}/v1",
            model="bonsai-8b",
            timeout=5,
        )
        res = assistant.generate_config("Create a simple dataset", options={"retries": 2})
        assert calls["n"] == 2
        assert res["config"]["project_name"] == schema["project_name"]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
