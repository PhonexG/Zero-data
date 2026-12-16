#!/usr/bin/env python3
"""Programmatically synthesize 100% Oracle-verified EN + UK SFT and DPO assistant corpora."""

from __future__ import annotations

import argparse
import copy
import json
import random
import sys
from pathlib import Path
from typing import Any

# Allow running directly as `python scripts/assistant_training/generate_corpus.py`
_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT / "src"))

from zero_data.ai import build_system_prompt  # noqa: E402
from zero_data.engine import DataGenerator  # noqa: E402
from zero_data.schema import ConfigError, normalize_config  # noqa: E402

ALL_13_FORMATS = [
    "csv",
    "tsv",
    "jsonl",
    "json",
    "sql",
    "sqlite",
    "bson",
    "parquet",
    "arrow",
    "graph_jsonl",
    "cypher",
    "redis_resp",
    "custom_text",
]


def _oracle_verify(config: dict[str, Any]) -> dict[str, Any]:
    """Validate schema AND run DataGenerator.preview(2) semantic dry-run."""
    normalized = normalize_config(config, max_rows=10_000_000)
    DataGenerator(normalized, max_rows=10_000_000).preview(2)
    return normalized


def _oracle_fails(config: dict[str, Any]) -> bool:
    """Confirm a DPO rejected candidate genuinely fails schema or dry-run validation."""
    try:
        _oracle_verify(config)
    except (ConfigError, ValueError, TypeError):
        return True
    return False


def _make_relational_case(
    rng: random.Random, lang: str, idx: int
) -> tuple[str, dict[str, Any]]:
    fmt = rng.choice(["csv", "sql", "sqlite", "jsonl"])
    rows_parent = rng.choice([25, 40, 60])
    rows_child = rows_parent * rng.choice([2, 3])
    use_acyclic = idx % 2 == 0
    project = f"rel_shop_{idx}"
    cfg: dict[str, Any] = {
        "version": 2,
        "project_name": project,
        "format": fmt,
        "seed": rng.randint(1, 99999),
        "tables": [
            {
                "name": "customers",
                "rows_count": rows_parent,
                "fields": [
                    {
                        "name": "id",
                        "type": "integer",
                        "generator": "sequence",
                        "primary_key": True,
                    },
                    *(
                        [
                            {
                                "name": "referrer_id",
                                "type": "integer",
                                "generator": "foreign_key",
                                "params": {
                                    "parent_table": "customers",
                                    "parent_field": "id",
                                    "acyclic": True,
                                },
                            }
                        ]
                        if use_acyclic
                        else []
                    ),
                    {
                        "name": "email",
                        "type": "string",
                        "generator": "text",
                        "params": {"semantic_type": "email", "domain": "demo.test"},
                    },
                    {
                        "name": "segment",
                        "type": "string",
                        "generator": "choice",
                        "params": {
                            "choices": ["starter", "growth", "enterprise"],
                            "weights": [5, 3, 2],
                        },
                    },
                ],
            },
            {
                "name": "items",
                "rows_count": 20,
                "fields": [
                    {
                        "name": "id",
                        "type": "integer",
                        "generator": "sequence",
                        "primary_key": True,
                    },
                    {
                        "name": "sku",
                        "type": "string",
                        "generator": "text",
                        "params": {"semantic_type": "mask", "mask": "SKU-####"},
                    },
                    {
                        "name": "unit_price",
                        "type": "float",
                        "generator": "lognormal",
                        "params": {"mean": 3.2, "std_dev": 0.5, "precision": 2},
                    },
                ],
            },
            {
                "name": "purchases",
                "rows_count": rows_child,
                "unique_together": [["customer_id", "item_id"]],
                "fields": [
                    {
                        "name": "id",
                        "type": "integer",
                        "generator": "sequence",
                        "primary_key": True,
                    },
                    {
                        "name": "customer_id",
                        "type": "integer",
                        "generator": "foreign_key",
                        "params": {
                            "parent_table": "customers",
                            "parent_field": "id",
                            "distribution": "zipf",
                            "param": 1.3,
                        },
                    },
                    {
                        "name": "item_id",
                        "type": "integer",
                        "generator": "foreign_key",
                        "params": {"parent_table": "items", "parent_field": "id"},
                    },
                    {
                        "name": "quantity",
                        "type": "integer",
                        "generator": "poisson",
                        "params": {"lam": 2, "min": 1, "max": 20},
                    },
                ],
            },
        ],
    }
    if fmt == "csv":
        cfg["csv_options"] = {"delimiter": ",", "quote_style": "necessary", "bom": False}
    elif fmt == "sql":
        cfg["sql_dialect"] = rng.choice(["postgres", "mysql", "sqlite"])
        cfg["sql_mode"] = rng.choice(["copy", "insert"])

    if lang == "uk":
        extra = " з ациклічним полем referrer_id" if use_acyclic else ""
        prompt = (
            f"Створи реляційну схему '{project}' у форматі {fmt}: таблиця customers "
            f"({rows_parent} рядків{extra}, email, segment), таблиця items "
            f"(20 рядків, sku mask, unit_price) та M:N таблиця purchases "
            f"({rows_child} рядків, unique_together customer_id+item_id, zipf FK)."
        )
    else:
        extra = " with an acyclic self-referencing referrer_id" if use_acyclic else ""
        prompt = (
            f"Create relational schema '{project}' exported as {fmt}: customers "
            f"({rows_parent} rows{extra}, email, segment), items (20 rows, mask SKU, "
            f"lognormal price), and M:N purchases ({rows_child} rows, unique_together "
            f"on customer_id & item_id, zipf FK)."
        )
    return prompt, cfg


def _make_timeseries_corr_case(
    rng: random.Random, lang: str, idx: int
) -> tuple[str, dict[str, Any]]:
    fmt = rng.choice(["parquet", "arrow", "csv", "jsonl"])
    rows = rng.choice([100, 200, 300])
    coeff = round(rng.choice([-0.7, -0.5, 0.55, 0.75]), 2)
    project = f"metrics_ts_{idx}"
    cfg: dict[str, Any] = {
        "version": 2,
        "project_name": project,
        "format": fmt,
        "seed": rng.randint(1, 99999),
        "tables": [
            {
                "name": "telemetry",
                "rows_count": rows,
                "fields": [
                    {
                        "name": "id",
                        "type": "integer",
                        "generator": "sequence",
                        "primary_key": True,
                    },
                    {
                        "name": "ts",
                        "type": "datetime",
                        "generator": "datetime",
                        "params": {
                            "start": "2025-01-01T00:00:00Z",
                            "end": "2025-03-01T00:00:00Z",
                            "mode": "poisson_monotonic",
                            "rate_per_hour": 24.0,
                        },
                    },
                    {
                        "name": "acked_at",
                        "type": "datetime",
                        "generator": "datetime",
                        "params": {
                            "offset_from": "ts",
                            "offset_min_seconds": 1,
                            "offset_max_seconds": 60,
                        },
                    },
                    {
                        "name": "region",
                        "type": "string",
                        "generator": "choice",
                        "params": {"choices": ["eu", "us"], "weights": [1, 1]},
                    },
                    {
                        "name": "signal",
                        "type": "float",
                        "generator": "timeseries",
                        "params": {
                            "baseline": 50.0,
                            "trend": 0.02,
                            "seasonality_period": 24,
                            "seasonality_amplitude": 6.0,
                            "ar1": 0.65,
                            "noise_std": 1.2,
                            "precision": 2,
                        },
                    },
                    {
                        "name": "cpu_load",
                        "type": "float",
                        "generator": "normal",
                        "params": {
                            "mean": 45.0,
                            "std_dev": 10.0,
                            "min": 0.0,
                            "max": 100.0,
                            "precision": 2,
                            "condition_on": {
                                "field": "region",
                                "cases": {
                                    "eu": {"mean": 40.0, "std_dev": 8.0},
                                    "us": {"mean": 55.0, "std_dev": 11.0},
                                },
                            },
                        },
                    },
                    {
                        "name": "power_w",
                        "type": "float",
                        "generator": "normal",
                        "params": {"mean": 180.0, "std_dev": 25.0, "min": 20.0, "precision": 2},
                    },
                ],
                "correlations": [
                    {"field1": "cpu_load", "field2": "power_w", "coefficient": coeff}
                ],
            }
        ],
    }
    if lang == "uk":
        prompt = (
            f"Згенеруй схему часових рядів '{project}' ({rows} рядків, формат {fmt}) з "
            f"монотонним часом ts (poisson_monotonic), acked_at (offset_from), сезонним "
            f"timeseries signal, умовним розподілом cpu_load від region та кореляцією {coeff} "
            f"між cpu_load і power_w."
        )
    else:
        prompt = (
            f"Generate timeseries dataset '{project}' ({rows} rows, {fmt}) with monotonic "
            f"poisson_monotonic timestamps, offset_from acked_at, seasonal AR(1) timeseries "
            f"signal, cpu_load conditioned on region, and correlation {coeff} "
            f"between cpu_load and power_w."
        )
    return prompt, cfg


def _make_nosql_case(rng: random.Random, lang: str, idx: int) -> tuple[str, dict[str, Any]]:
    fmt = rng.choice(["jsonl", "json", "bson"])
    rows = rng.choice([50, 100, 150])
    project = f"nosql_docs_{idx}"
    cfg: dict[str, Any] = {
        "version": 2,
        "project_name": project,
        "format": fmt,
        "seed": rng.randint(1, 99999),
        "tables": [
            {
                "name": "events",
                "rows_count": rows,
                "fields": [
                    {
                        "name": "_id",
                        "type": "objectid",
                        "generator": "objectid",
                        "primary_key": True,
                    },
                    {
                        "name": "ip",
                        "type": "string",
                        "generator": "text",
                        "params": {"semantic_type": rng.choice(["ipv4", "ipv6"])},
                    },
                    {
                        "name": "endpoint",
                        "type": "string",
                        "generator": "text",
                        "params": {"semantic_type": "url", "domain": "service.test"},
                    },
                    {
                        "name": "app_version",
                        "type": "string",
                        "generator": "text",
                        "params": {"semantic_type": "semver"},
                    },
                    {
                        "name": "trace",
                        "type": "json",
                        "generator": "object",
                        "params": {
                            "fields": [
                                {
                                    "name": "service",
                                    "type": "string",
                                    "generator": "choice",
                                    "params": {"choices": ["gateway", "auth", "billing"]},
                                },
                                {
                                    "name": "duration_ms",
                                    "type": "integer",
                                    "generator": "gamma",
                                    "params": {"shape": 2.0, "scale": 15.0, "min": 1},
                                },
                            ]
                        },
                    },
                    {
                        "name": "labels",
                        "type": "json",
                        "generator": "array",
                        "params": {
                            "min_items": 1,
                            "max_items": 4,
                            "item": {
                                "type": "string",
                                "generator": "choice",
                                "params": {"choices": ["prod", "canary", "eu", "api"]},
                            },
                        },
                    },
                    {
                        "name": "outcome",
                        "type": "json",
                        "generator": "one_of",
                        "params": {
                            "weights": [4, 1],
                            "variants": [
                                {
                                    "type": "json",
                                    "generator": "object",
                                    "params": {
                                        "fields": [
                                            {
                                                "name": "status",
                                                "type": "string",
                                                "generator": "constant",
                                                "params": {"value": "ok"},
                                            }
                                        ]
                                    },
                                },
                                {
                                    "type": "json",
                                    "generator": "object",
                                    "params": {
                                        "fields": [
                                            {
                                                "name": "code",
                                                "type": "integer",
                                                "generator": "choice",
                                                "params": {"choices": [400, 429, 500]},
                                            }
                                        ]
                                    },
                                },
                            ],
                        },
                    },
                ],
            }
        ],
    }
    if lang == "uk":
        prompt = (
            f"Створи вкладену NoSQL схему '{project}' ({rows} документів у {fmt}) з ObjectId, "
            f"мережевими полями (ip, url, semver), вкладеним object trace, масивом labels та "
            f"поліморфним one_of outcome."
        )
    else:
        prompt = (
            f"Build nested NoSQL schema '{project}' ({rows} docs in {fmt}) with ObjectId, "
            f"network fields (IP, URL, semver), nested object trace, labels array, and "
            f"polymorphic one_of outcome."
        )
    return prompt, cfg


def _make_anomalies_splits_case(
    rng: random.Random, lang: str, idx: int
) -> tuple[str, dict[str, Any]]:
    fmt = rng.choice(["jsonl", "csv", "parquet"])
    rows = rng.choice([100, 200, 250])
    project = f"ml_anomalies_{idx}"
    cfg: dict[str, Any] = {
        "version": 2,
        "project_name": project,
        "format": fmt,
        "seed": rng.randint(1, 99999),
        "global_anomalies": {"null_probability": 0.02},
        "splits": {"train": 0.8, "validation": 0.1, "test": 0.1, "group_by": "cohort"},
        "tables": [
            {
                "name": "samples",
                "rows_count": rows,
                "fields": [
                    {"name": "id", "type": "uuid", "generator": "uuid", "primary_key": True},
                    {
                        "name": "cohort",
                        "type": "string",
                        "generator": "choice",
                        "params": {"choices": ["a", "b", "c"], "weights": [4, 4, 2]},
                    },
                    {
                        "name": "income",
                        "type": "float",
                        "generator": "mixture",
                        "params": {
                            "min": 1000,
                            "precision": 2,
                            "components": [
                                {
                                    "generator": "normal",
                                    "weight": 0.65,
                                    "params": {"mean": 40000, "std_dev": 9000},
                                },
                                {
                                    "generator": "lognormal",
                                    "weight": 0.35,
                                    "params": {"mean": 11.4, "std_dev": 0.35},
                                },
                            ],
                        },
                        "edge_cases": {
                            "null_condition": {
                                "field": "cohort",
                                "op": "eq",
                                "value": "c",
                                "probability": 0.25,
                            },
                            "outlier_probability": 0.04,
                            "outlier_factor": 3.5,
                            "outlier_side": "positive",
                        },
                    },
                    {
                        "name": "score",
                        "type": "float",
                        "generator": "beta",
                        "params": {"alpha": 2.0, "beta": 4.0, "precision": 4},
                    },
                    {
                        "name": "flagged",
                        "type": "boolean",
                        "generator": "boolean",
                        "params": {"true_probability": 0.12},
                    },
                ],
            }
        ],
    }
    if lang == "uk":
        prompt = (
            f"Створи ML-датасет '{project}' ({rows} рядків, {fmt}) з бімодальним mixture, "
            f"MAR пропусками (null_condition по cohort), викидами (outlier_factor=3.5), "
            f"глобальними пропусками 2% та розбиттям 80/10/10 з group_by cohort."
        )
    else:
        prompt = (
            f"Create ML dataset '{project}' ({rows} rows, {fmt}) with bimodal mixture income, "
            f"MAR missingness conditioned on cohort, positive outliers (outlier_factor=3.5), "
            f"2% global nulls, and 80/10/10 group_by cohort splits."
        )
    return prompt, cfg


def _make_format_showcase_case(
    rng: random.Random, lang: str, idx: int
) -> tuple[str, dict[str, Any]]:
    fmt = ALL_13_FORMATS[idx % len(ALL_13_FORMATS)]
    project = f"fmt_{fmt}_{idx}"
    cfg: dict[str, Any] = {
        "version": 2,
        "project_name": project,
        "format": fmt,
        "seed": rng.randint(1, 99999),
        "tables": [
            {
                "name": "records",
                "rows_count": 30,
                "fields": [
                    {
                        "name": "id",
                        "type": "integer",
                        "generator": "sequence",
                        "primary_key": True,
                    },
                    {
                        "name": "code",
                        "type": "string",
                        "generator": "text",
                        "params": {
                            "semantic_type": "alphanumeric",
                            "min_length": 6,
                            "max_length": 10,
                        },
                    },
                    {
                        "name": "value",
                        "type": "float",
                        "generator": "uniform",
                        "params": {"min": 0.0, "max": 100.0, "precision": 2},
                    },
                ],
            }
        ],
    }
    if fmt == "custom_text":
        cfg["custom_template"] = "{id}|{code}={value}"
    elif fmt in {"graph_jsonl", "cypher"}:
        cfg["graph_options"] = {"node_label": "Record", "id_field": "id"}
    elif fmt == "redis_resp":
        cfg["redis_options"] = {"key_prefix": "rec", "id_field": "id"}
    elif fmt == "csv":
        cfg["csv_options"] = {"delimiter": ";", "quote_style": "always", "bom": True}

    if lang == "uk":
        prompt = (
            f"Створи компактний датасет '{project}' (30 рядків) у форматі '{fmt}' "
            f"із числовим id, кодом alphanumeric та значенням value."
        )
    else:
        prompt = (
            f"Create compact dataset '{project}' (30 rows) exported as '{fmt}' with "
            f"sequence id, alphanumeric code, and uniform float value."
        )
    return prompt, cfg


def _make_procedural_case(
    rng: random.Random, lang: str, idx: int
) -> tuple[str, dict[str, Any]]:
    profiles = [
        "messages",
        "qwen-react",
        "alpaca",
        "sharegpt",
        "dpo",
        "prompt_completion",
        "pretraining",
    ]
    kind = profiles[idx % len(profiles)]
    project = f"lora_{kind.replace('-', '_')}_{idx}"
    pack_name = f"pack_{idx}"

    if kind == "qwen-react":
        pack: dict[str, Any] = {
            "version": 1,
            "name": pack_name,
            "profile": {
                "kind": "qwen-react",
                "system": "You are a support assistant. Verify ticket status with get_ticket.",
            },
            "tools": {
                "get_ticket": {
                    "description": "Fetch support ticket status.",
                    "input": {
                        "type": "object",
                        "properties": {"ticket_id": {"type": "string"}},
                        "required": ["ticket_id"],
                        "additionalProperties": False,
                    },
                    "observation": {
                        "type": "object",
                        "properties": {
                            "ticket_id": {"type": "string"},
                            "state": {"type": "string"},
                        },
                        "required": ["ticket_id", "state"],
                        "additionalProperties": False,
                    },
                    "grounded_args": ["ticket_id"],
                }
            },
            "slots": {
                "ticket_id": {"type": "string", "identifier": {"prefix": "TCK-", "length": 6}},
                "state": {"type": "string", "choices": ["open", "pending", "resolved"]},
            },
            "rules": {
                "ask": {
                    "concat": [
                        {"choose": ["Check ticket ", "Status of ", "Update on "]},
                        {"slot": "ticket_id"},
                        "?",
                    ]
                }
            },
            "paths": [
                {
                    "id": "lookup_ticket",
                    "family": "tickets",
                    "family_key": ["ticket_id"],
                    "bucket": "lookup",
                    "request": {"ref": "ask"},
                    "request_facts": {"ticket_id": {"slot": "ticket_id"}},
                    "steps": [
                        {
                            "id": "call_get_ticket",
                            "thought": "Look up the ticket using get_ticket.",
                            "target": {
                                "tool": "get_ticket",
                                "args": {"object": {"ticket_id": {"fact": "ticket_id"}}},
                            },
                            "observation": {
                                "object": {
                                    "ticket_id": {"fact": "ticket_id"},
                                    "state": {"slot": "state"},
                                }
                            },
                            "reveal": {"state": {"slot": "state"}},
                            "terminal": False,
                        },
                        {
                            "id": "reply",
                            "thought": "Share the verified status.",
                            "target": {
                                "final_answer": {
                                    "concat": [
                                        "Ticket ",
                                        {"fact": "ticket_id"},
                                        " is ",
                                        {"fact": "state"},
                                        ".",
                                    ]
                                }
                            },
                            "terminal": True,
                        },
                    ],
                }
            ],
        }
    else:
        step: dict[str, Any] = {
            "id": "answer",
            "target": {
                "final_answer": {
                    "concat": [
                        "Plan ",
                        {"fact": "plan"},
                        " for ",
                        {"fact": "seats"},
                        " seats.",
                    ]
                }
            },
            "terminal": True,
        }
        if kind == "dpo":
            step["rejected"] = {"concat": ["Sorry, I do not know plan ", {"fact": "plan"}, "."]}
        pack = {
            "version": 1,
            "name": pack_name,
            "profile": {
                "kind": kind,
                "system": "You are a concise SaaS billing assistant.",
            },
            "slots": {
                "plan": {"type": "string", "choices": ["starter", "pro", "team", "enterprise"]},
                "seats": {"type": "integer", "integer": {"min": 2, "max": 50}},
            },
            "rules": {
                "ask": {
                    "concat": [
                        {"choose": ["Summarize ", "Explain ", "Confirm "]},
                        {"slot": "plan"},
                        " plan for ",
                        {"slot": "seats"},
                        " seats.",
                    ]
                }
            },
            "paths": [
                {
                    "id": "plan_summary",
                    "family": "billing",
                    "family_key": ["plan", "seats"],
                    "bucket": "summary",
                    "request": {"ref": "ask"},
                    "request_facts": {
                        "plan": {"slot": "plan"},
                        "seats": {"slot": "seats"},
                    },
                    "steps": [step],
                }
            ],
        }

    cfg: dict[str, Any] = {
        "version": 2,
        "project_name": project,
        "format": "jsonl",
        "seed": rng.randint(1, 99999),
        "splits": {"train": 0.8, "validation": 0.1, "test": 0.1},
        "rule_packs": {pack_name: pack},
        "tables": [{"name": "training", "scenario": {"pack": pack_name, "families": 15}}],
    }
    if lang == "uk":
        prompt = (
            f"Створи процедурний LoRA-датасет '{project}' з rule_pack (профіль '{kind}') "
            f"та розбиттям 80/10/10 для навчання асистента."
        )
    else:
        prompt = (
            f"Create a procedural LoRA dataset '{project}' using rule_packs with profile "
            f"'{kind}' and 80/10/10 train/validation/test splits."
        )
    return prompt, cfg


def _corrupt_for_dpo(valid_cfg: dict[str, Any], rng: random.Random) -> dict[str, Any]:
    """Generate a realistic invalid config that the Oracle confirms fails validation."""
    bad = copy.deepcopy(valid_cfg)
    mode = rng.choice(
        [
            "llm_generator",
            "removed_semantic_type",
            "unknown_top_key",
            "bad_splits_sql",
            "bad_array_key",
            "missing_tables",
        ]
    )
    if mode == "llm_generator":
        if "scenario" in bad["tables"][0]:
            bad["tables"][0]["rows_count"] = 12345  # invalid override on scenario
        else:
            bad["tables"][0]["fields"].append(
                {"name": "bio", "type": "string", "generator": "llm"}
            )
    elif mode == "removed_semantic_type":
        if "scenario" in bad["tables"][0]:
            bad["tables"][0]["fields"] = [{"name": "x", "type": "string", "generator": "text"}]
        else:
            bad["tables"][0]["fields"].append(
                {
                    "name": "city_name",
                    "type": "string",
                    "generator": "text",
                    "params": {"semantic_type": "city"},
                }
            )
    elif mode == "unknown_top_key":
        bad["api_key"] = "sk-invalid-secret"
    elif mode == "bad_splits_sql":
        bad["format"] = "sql"
        bad["splits"] = {"train": 0.8, "validation": 0.1, "test": 0.1}
    elif mode == "bad_array_key":
        if "scenario" in bad["tables"][0]:
            bad["format"] = "csv"  # strict procedural requires jsonl
        else:
            bad["tables"][0]["fields"].append(
                {
                    "name": "bad_arr",
                    "type": "json",
                    "generator": "array",
                    "params": {"element": {"type": "string", "generator": "uuid"}},
                }
            )
    else:
        bad["tables"] = []

    if not _oracle_fails(bad):
        bad["tables"] = []
    return bad


def generate_corpus(
    count: int = 100,
    *,
    out_dir: Path,
    seed: int = 42,
    dpo_ratio: float = 0.5,
) -> dict[str, Any]:
    rng = random.Random(seed)
    builders = [
        _make_relational_case,
        _make_timeseries_corr_case,
        _make_nosql_case,
        _make_anomalies_splits_case,
        _make_format_showcase_case,
        _make_procedural_case,
    ]
    sys_prompt = build_system_prompt()
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    sft_path = out_dir / "sft.jsonl"
    dpo_path = out_dir / "dpo.jsonl"

    sft_count = 0
    dpo_count = 0
    with (
        sft_path.open("w", encoding="utf-8") as sft_f,
        dpo_path.open("w", encoding="utf-8") as dpo_f,
    ):
        for idx in range(count):
            lang = "uk" if idx % 2 == 1 else "en"
            builder = builders[idx % len(builders)]
            prompt, raw_cfg = builder(rng, lang, idx)
            # Oracle-verify EVERY sample via normalize_config() + DataGenerator.preview(2)!
            _oracle_verify(raw_cfg)
            user_content = json.dumps(
                {"request": prompt, "current_schema": None, "references": []},
                ensure_ascii=False,
            )
            chosen_json = json.dumps(raw_cfg, ensure_ascii=False, separators=(",", ":"))
            sft_record = {
                "messages": [
                    {"role": "system", "content": sys_prompt},
                    {"role": "user", "content": user_content},
                    {"role": "assistant", "content": chosen_json},
                ],
                "meta": {
                    "id": idx,
                    "language": lang,
                    "category": builder.__name__.removeprefix("_make_").removesuffix("_case"),
                    "format": raw_cfg["format"],
                },
            }
            sft_f.write(json.dumps(sft_record, ensure_ascii=False) + "\n")
            sft_count += 1

            if rng.random() < dpo_ratio:
                bad_cfg = _corrupt_for_dpo(raw_cfg, rng)
                assert _oracle_fails(bad_cfg), "DPO rejected sample unexpectedly passed oracle"
                rejected_json = json.dumps(bad_cfg, ensure_ascii=False, separators=(",", ":"))
                dpo_record = {
                    "prompt": [
                        {"role": "system", "content": sys_prompt},
                        {"role": "user", "content": user_content},
                    ],
                    "chosen": [{"role": "assistant", "content": chosen_json}],
                    "rejected": [{"role": "assistant", "content": rejected_json}],
                    "meta": {"id": idx, "language": lang},
                }
                dpo_f.write(json.dumps(dpo_record, ensure_ascii=False) + "\n")
                dpo_count += 1

    summary = {
        "sft_count": sft_count,
        "dpo_count": dpo_count,
        "oracle_verified": True,
        "sft_path": str(sft_path),
        "dpo_path": str(dpo_path),
    }
    (out_dir / "summary.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8"
    )
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Generate Oracle-verified EN+UK SFT & DPO training corpus for Zero-Data."
    )
    parser.add_argument(
        "--count", type=int, default=120, help="Number of SFT examples to generate"
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=Path(".zero-data/assistant_corpus"),
        help="Output directory for sft.jsonl and dpo.jsonl",
    )
    parser.add_argument("--seed", type=int, default=42, help="Deterministic RNG seed")
    parser.add_argument(
        "--dpo-ratio",
        type=float,
        default=0.5,
        help="Fraction of examples that also emit a DPO chosen/rejected pair",
    )
    args = parser.parse_args(argv)
    if args.count < 1:
        parser.error("--count must be >= 1")
    summary = generate_corpus(
        count=args.count,
        out_dir=args.out_dir,
        seed=args.seed,
        dpo_ratio=args.dpo_ratio,
    )
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
