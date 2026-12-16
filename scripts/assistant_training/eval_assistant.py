#!/usr/bin/env python3
"""40-prompt EN & UK automated benchmark for Zero-Data ConfigAssistant endpoints."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT / "src"))

from zero_data.ai import ConfigAssistant, ModelError  # noqa: E402
from zero_data.engine import DataGenerator  # noqa: E402
from zero_data.schema import ConfigError, normalize_config  # noqa: E402


def _has_generator(cfg: dict[str, Any], gen: str) -> bool:
    for table in cfg.get("tables", []):
        for field in table.get("fields", []):
            if field.get("generator") == gen:
                return True
    return False


def _has_semantic(cfg: dict[str, Any], st: str) -> bool:
    for table in cfg.get("tables", []):
        for field in table.get("fields", []):
            if field.get("params", {}).get("semantic_type") == st:
                return True
    return False


def _has_condition_on(cfg: dict[str, Any]) -> bool:
    for table in cfg.get("tables", []):
        for field in table.get("fields", []):
            if "condition_on" in field.get("params", {}):
                return True
    return False


def _has_profile(cfg: dict[str, Any], kind: str) -> bool:
    return any(
        isinstance(p, dict) and p.get("profile", {}).get("kind") == kind
        for p in cfg.get("rule_packs", {}).values()
    )


def _check_requirements(cfg: dict[str, Any], checks: dict[str, Any]) -> tuple[int, int]:
    passed = 0
    total = 0
    if "format" in checks:
        total += 1
        if cfg.get("format") == checks["format"]:
            passed += 1
    if "min_tables" in checks:
        total += 1
        if len(cfg.get("tables", [])) >= checks["min_tables"]:
            passed += 1
    for gen in checks.get("generators", []):
        total += 1
        if _has_generator(cfg, gen):
            passed += 1
    for st in checks.get("semantic_types", []):
        total += 1
        if _has_semantic(cfg, st):
            passed += 1
    if checks.get("correlations"):
        total += 1
        if any(t.get("correlations") for t in cfg.get("tables", [])):
            passed += 1
    if checks.get("splits"):
        total += 1
        if isinstance(cfg.get("splits"), dict):
            passed += 1
    if checks.get("rule_packs"):
        total += 1
        if bool(cfg.get("rule_packs")):
            passed += 1
    if "profile" in checks:
        total += 1
        if _has_profile(cfg, checks["profile"]):
            passed += 1
    if checks.get("condition_on"):
        total += 1
        if _has_condition_on(cfg):
            passed += 1
    if checks.get("unique_together"):
        total += 1
        if any(t.get("unique_together") for t in cfg.get("tables", [])):
            passed += 1
    if checks.get("null_condition"):
        total += 1
        found = any(
            "null_condition" in f.get("edge_cases", {})
            for t in cfg.get("tables", [])
            for f in t.get("fields", [])
        )
        if found:
            passed += 1
    if checks.get("acyclic"):
        total += 1
        found = any(
            f.get("params", {}).get("acyclic") is True
            for t in cfg.get("tables", [])
            for f in t.get("fields", [])
        )
        if found:
            passed += 1
    if checks.get("csv_options"):
        total += 1
        if isinstance(cfg.get("csv_options"), dict) and cfg["csv_options"]:
            passed += 1
    if checks.get("custom_template"):
        total += 1
        if isinstance(cfg.get("custom_template"), str) and cfg["custom_template"]:
            passed += 1
    if checks.get("graph_options"):
        total += 1
        if isinstance(cfg.get("graph_options"), dict):
            passed += 1
    if checks.get("redis_options"):
        total += 1
        if isinstance(cfg.get("redis_options"), dict):
            passed += 1
    return passed, max(1, total)


# 40-prompt EN (20) + UK (20) benchmark suite
BENCHMARK_PROMPTS: list[dict[str, Any]] = [
    # --- English (20) ---
    {
        "id": "en_01_basic_csv",
        "lang": "en",
        "prompt": (
            "Create a CSV dataset of 500 SaaS users with sequence id, email, "
            "plan choice, and normal monthly spend."
        ),
        "checks": {
            "format": "csv",
            "generators": ["sequence", "choice", "normal"],
            "semantic_types": ["email"],
        },
    },
    {
        "id": "en_02_rel_1n_sql",
        "lang": "en",
        "prompt": (
            "PostgreSQL SQL schema with two tables: accounts (100 rows) "
            "and invoices (400 rows) linked via foreign_key."
        ),
        "checks": {"format": "sql", "min_tables": 2, "generators": ["foreign_key"]},
    },
    {
        "id": "en_03_rel_mn_unique",
        "lang": "en",
        "prompt": (
            "Relational JSONL schema with students, courses, and an M:N enrollments "
            "table enforcing unique_together on student_id and course_id."
        ),
        "checks": {
            "format": "jsonl",
            "min_tables": 3,
            "generators": ["foreign_key"],
            "unique_together": True,
        },
    },
    {
        "id": "en_04_acyclic_org",
        "lang": "en",
        "prompt": (
            "Employees table exported as SQLite with self-referencing "
            "acyclic manager_id foreign key."
        ),
        "checks": {"format": "sqlite", "generators": ["foreign_key"], "acyclic": True},
    },
    {
        "id": "en_05_timeseries_iot",
        "lang": "en",
        "prompt": (
            "Parquet IoT sensor readings with poisson_monotonic datetime, "
            "seasonal timeseries temperature, and correlated humidity."
        ),
        "checks": {
            "format": "parquet",
            "generators": ["datetime", "timeseries"],
            "correlations": True,
        },
    },
    {
        "id": "en_06_correlations_matrix",
        "lang": "en",
        "prompt": (
            "Financial portfolio table in Arrow format with 3 correlated "
            "numeric fields (income, debt, credit_limit)."
        ),
        "checks": {"format": "arrow", "correlations": True},
    },
    {
        "id": "en_07_condition_on",
        "lang": "en",
        "prompt": (
            "JSONL pricing dataset where amount uses condition_on "
            "over tier (free vs pro vs enterprise)."
        ),
        "checks": {"format": "jsonl", "condition_on": True},
    },
    {
        "id": "en_08_nested_nosql",
        "lang": "en",
        "prompt": (
            "MongoDB BSON event documents with ObjectId _id, nested object user_meta, "
            "array of string tags, and polymorphic one_of payload."
        ),
        "checks": {"format": "bson", "generators": ["objectid", "object", "array", "one_of"]},
    },
    {
        "id": "en_09_network_logs",
        "lang": "en",
        "prompt": (
            "JSONL server audit logs with ipv4, url, semver, mac address, and log_line fields."
        ),
        "checks": {"format": "jsonl", "semantic_types": ["ipv4", "url", "semver"]},
    },
    {
        "id": "en_10_mar_anomalies_splits",
        "lang": "en",
        "prompt": (
            "Credit risk ML dataset in JSONL with MAR null_condition missingness, "
            "numeric outliers, and 80/10/10 train/validation/test splits."
        ),
        "checks": {"format": "jsonl", "null_condition": True, "splits": True},
    },
    {
        "id": "en_11_mixture_beta",
        "lang": "en",
        "prompt": (
            "Fraud analytics table in Parquet using a 2-component mixture "
            "transaction amount and beta fraud probability score."
        ),
        "checks": {"format": "parquet", "generators": ["mixture", "beta"]},
    },
    {
        "id": "en_12_csv_semicolon",
        "lang": "en",
        "prompt": (
            "European CSV export with semicolon delimiter and UTF-8 BOM "
            "in csv_options for 200 product SKUs with mask pattern."
        ),
        "checks": {"format": "csv", "csv_options": True, "semantic_types": ["mask"]},
    },
    {
        "id": "en_13_custom_text",
        "lang": "en",
        "prompt": (
            "Custom text export using custom_template '{id}:{code}' "
            "for 100 alphanumeric records."
        ),
        "checks": {"format": "custom_text", "custom_template": True},
    },
    {
        "id": "en_14_graph_cypher",
        "lang": "en",
        "prompt": (
            "Neo4j Cypher export of 100 graph nodes with graph_options and UUID primary keys."
        ),
        "checks": {"format": "cypher", "generators": ["uuid"], "graph_options": True},
    },
    {
        "id": "en_15_redis_resp",
        "lang": "en",
        "prompt": (
            "Redis RESP export for session cache entries with redis_options and hash keys."
        ),
        "checks": {"format": "redis_resp", "redis_options": True},
    },
    {
        "id": "en_16_sft_messages",
        "lang": "en",
        "prompt": (
            "Procedural LoRA SFT dataset with rule_packs (messages profile) "
            "for IT helpdesk Q&A and 80/10/10 splits."
        ),
        "checks": {
            "format": "jsonl",
            "rule_packs": True,
            "profile": "messages",
            "splits": True,
        },
    },
    {
        "id": "en_17_sft_react",
        "lang": "en",
        "prompt": (
            "Procedural qwen-react tool-calling training dataset with a get_order tool, "
            "grounded order_id argument, and observation step."
        ),
        "checks": {"format": "jsonl", "rule_packs": True, "profile": "qwen-react"},
    },
    {
        "id": "en_18_dpo_pref",
        "lang": "en",
        "prompt": (
            "Procedural DPO preference pair dataset (dpo profile) with chosen "
            "final_answer and rejected answer for billing support."
        ),
        "checks": {"format": "jsonl", "rule_packs": True, "profile": "dpo"},
    },
    {
        "id": "en_19_alpaca_lora",
        "lang": "en",
        "prompt": (
            "Procedural Alpaca instruction dataset (alpaca profile) with rule_packs "
            "generating 20 families of math/unit Q&A."
        ),
        "checks": {"format": "jsonl", "rule_packs": True, "profile": "alpaca"},
    },
    {
        "id": "en_20_sharegpt_chat",
        "lang": "en",
        "prompt": (
            "Procedural ShareGPT dataset (sharegpt profile) for customer FAQ "
            "dialogues with rule_packs."
        ),
        "checks": {"format": "jsonl", "rule_packs": True, "profile": "sharegpt"},
    },
    # --- Ukrainian (20) ---
    {
        "id": "uk_01_basic_csv",
        "lang": "uk",
        "prompt": (
            "Створи CSV датасет на 300 користувачів з id (sequence), email, "
            "тарифом choice та сумою витрат lognormal."
        ),
        "checks": {
            "format": "csv",
            "generators": ["sequence", "choice", "lognormal"],
            "semantic_types": ["email"],
        },
    },
    {
        "id": "uk_02_rel_1n_sql",
        "lang": "uk",
        "prompt": (
            "Згенеруй SQL схему з двома таблицями: клієнти (50 рядків) "
            "та замовлення (200 рядків) із зовнішнім ключем foreign_key."
        ),
        "checks": {"format": "sql", "min_tables": 2, "generators": ["foreign_key"]},
    },
    {
        "id": "uk_03_rel_mn_unique",
        "lang": "uk",
        "prompt": (
            "Реляційна JSONL схема для інтернет-магазину: orders, products "
            "та M:N таблиця order_items з unique_together."
        ),
        "checks": {
            "format": "jsonl",
            "min_tables": 3,
            "generators": ["foreign_key"],
            "unique_together": True,
        },
    },
    {
        "id": "uk_04_acyclic_tree",
        "lang": "uk",
        "prompt": (
            "Таблиця категорій у TSV з ациклічним зовнішнім ключем parent_id "
            "на саму себе (acyclic: true)."
        ),
        "checks": {"format": "tsv", "generators": ["foreign_key"], "acyclic": True},
    },
    {
        "id": "uk_05_timeseries_iot",
        "lang": "uk",
        "prompt": (
            "Телеметрія датчиків у форматі Parquet з монотонним datetime "
            "(poisson_monotonic), часовим рядом timeseries та кореляцією."
        ),
        "checks": {
            "format": "parquet",
            "generators": ["datetime", "timeseries"],
            "correlations": True,
        },
    },
    {
        "id": "uk_06_correlations",
        "lang": "uk",
        "prompt": (
            "Медична таблиця у JSONL з корельованими числовими полями height, weight та bmi."
        ),
        "checks": {"format": "jsonl", "correlations": True},
    },
    {
        "id": "uk_07_condition_on",
        "lang": "uk",
        "prompt": (
            "Датасет зарплат у CSV, де salary використовує condition_on "
            "залежно від ролі (junior, middle, senior)."
        ),
        "checks": {"format": "csv", "condition_on": True},
    },
    {
        "id": "uk_08_nested_nosql",
        "lang": "uk",
        "prompt": (
            "Вкладені NoSQL документи у JSONL з ObjectId, вкладеним об'єктом "
            "profile (object), масивом тегів (array) та one_of."
        ),
        "checks": {"format": "jsonl", "generators": ["objectid", "object", "array", "one_of"]},
    },
    {
        "id": "uk_09_net_security",
        "lang": "uk",
        "prompt": "Логи безпеки у JSONL з полями ipv4, url, semver та log_line.",
        "checks": {"format": "jsonl", "semantic_types": ["ipv4", "url", "semver"]},
    },
    {
        "id": "uk_10_anomalies_splits",
        "lang": "uk",
        "prompt": (
            "ML-датасет для скорингу у JSONL з MAR пропусками (null_condition), "
            "викидами та розбиттям train/validation/test 80/10/10."
        ),
        "checks": {"format": "jsonl", "null_condition": True, "splits": True},
    },
    {
        "id": "uk_11_mixture_weibull",
        "lang": "uk",
        "prompt": "Датасет відмов обладнання у Arrow з розподілами weibull та mixture.",
        "checks": {"format": "arrow", "generators": ["weibull", "mixture"]},
    },
    {
        "id": "uk_12_csv_options",
        "lang": "uk",
        "prompt": (
            "Експорт CSV з роздільником ';' і BOM у csv_options для 100 записів "
            "з regex або mask кодом."
        ),
        "checks": {"format": "csv", "csv_options": True},
    },
    {
        "id": "uk_13_custom_text",
        "lang": "uk",
        "prompt": (
            "Формат custom_text з шаблоном custom_template '{id} -> {status}' для 50 записів."
        ),
        "checks": {"format": "custom_text", "custom_template": True},
    },
    {
        "id": "uk_14_graph_jsonl",
        "lang": "uk",
        "prompt": (
            "Графовий експорт у форматі graph_jsonl з graph_options та UUID ідентифікаторами."
        ),
        "checks": {"format": "graph_jsonl", "generators": ["uuid"], "graph_options": True},
    },
    {
        "id": "uk_15_redis_cache",
        "lang": "uk",
        "prompt": "Кеш користувачів у форматі redis_resp з redis_options.",
        "checks": {"format": "redis_resp", "redis_options": True},
    },
    {
        "id": "uk_16_sft_messages",
        "lang": "uk",
        "prompt": (
            "Процедурний LoRA датасет (rule_packs, профіль messages) "
            "для підтримки клієнтів з розбиттям 80/10/10."
        ),
        "checks": {
            "format": "jsonl",
            "rule_packs": True,
            "profile": "messages",
            "splits": True,
        },
    },
    {
        "id": "uk_17_sft_react",
        "lang": "uk",
        "prompt": (
            "Створи процедурний датасет виклику інструментів (qwen-react) "
            "з інструментом check_delivery та аргументом tracking_id."
        ),
        "checks": {"format": "jsonl", "rule_packs": True, "profile": "qwen-react"},
    },
    {
        "id": "uk_18_dpo_pairs",
        "lang": "uk",
        "prompt": (
            "Процедурний DPO датасет (профіль dpo) з chosen і rejected "
            "відповідями для навчання асистента."
        ),
        "checks": {"format": "jsonl", "rule_packs": True, "profile": "dpo"},
    },
    {
        "id": "uk_19_alpaca_uk",
        "lang": "uk",
        "prompt": (
            "Інструкційний датасет у форматі alpaca через rule_packs на 15 сімейств запитів."
        ),
        "checks": {"format": "jsonl", "rule_packs": True, "profile": "alpaca"},
    },
    {
        "id": "uk_20_pretraining",
        "lang": "uk",
        "prompt": (
            "Процедурний корпус pretraining (профіль pretraining) "
            "через rule_packs для донавчання моделі."
        ),
        "checks": {"format": "jsonl", "rule_packs": True, "profile": "pretraining"},
    },
]


def evaluate(
    base_url: str,
    model: str,
    *,
    api_key: str = "",
    retries: int = 2,
    limit: int | None = None,
    timeout: float = 90.0,
) -> dict[str, Any]:
    cases = BENCHMARK_PROMPTS[:limit] if limit else list(BENCHMARK_PROMPTS)
    assistant = ConfigAssistant(
        base_url=base_url, model=model, api_key=api_key, timeout=timeout
    )

    parsed_ok = 0
    pass_at_1 = 0
    pass_at_repair = 0
    preview_ok = 0
    req_passed = 0
    req_total = 0
    details: list[dict[str, Any]] = []
    started = time.perf_counter()

    for case in cases:
        t0 = time.perf_counter()
        # First measure pass@1 with retries=0
        c_parsed = False
        c_norm_1 = False
        c_norm_rep = False
        c_prev = False
        c_req = 0.0
        err_msg = ""
        final_cfg: dict[str, Any] | None = None

        try:
            res1 = assistant.generate_config(case["prompt"], options={"retries": 0})
            final_cfg = res1["config"]
            c_parsed = True
            c_norm_1 = True
            c_norm_rep = True
            DataGenerator(final_cfg).preview(2)
            c_prev = True
        except ConfigError as err:
            c_parsed = True
            err_msg = str(err)
        except (ModelError, ValueError) as err:
            err_msg = str(err)

        if not c_norm_1 and retries > 0:
            try:
                res2 = assistant.generate_config(case["prompt"], options={"retries": retries})
                final_cfg = res2["config"]
                c_parsed = True
                c_norm_rep = True
                DataGenerator(normalize_config(final_cfg)).preview(2)
                c_prev = True
                err_msg = ""
            except (ConfigError, ModelError, ValueError) as err:
                err_msg = str(err)

        if final_cfg is not None:
            p, tot = _check_requirements(final_cfg, case["checks"])
            req_passed += p
            req_total += tot
            c_req = round(100.0 * p / tot, 1)
        else:
            _, tot = _check_requirements({}, case["checks"])
            req_total += tot

        parsed_ok += int(c_parsed)
        pass_at_1 += int(c_norm_1)
        pass_at_repair += int(c_norm_rep)
        preview_ok += int(c_prev)
        details.append(
            {
                "id": case["id"],
                "lang": case["lang"],
                "parsed": c_parsed,
                "pass_at_1": c_norm_1,
                "pass_at_repair": c_norm_rep,
                "preview_ok": c_prev,
                "requirement_coverage_pct": c_req,
                "seconds": round(time.perf_counter() - t0, 2),
                "error": err_msg[:240],
            }
        )

    n = max(1, len(cases))
    return {
        "model": model,
        "base_url": base_url,
        "cases": len(cases),
        "elapsed_seconds": round(time.perf_counter() - started, 2),
        "json_parse_pct": round(100.0 * parsed_ok / n, 1),
        "normalize_pass_at_1_pct": round(100.0 * pass_at_1 / n, 1),
        "normalize_pass_at_repair_pct": round(100.0 * pass_at_repair / n, 1),
        "preview_pass_pct": round(100.0 * preview_ok / n, 1),
        "requirement_coverage_pct": round(100.0 * req_passed / max(1, req_total), 1),
        "details": details,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run the 40-prompt EN & UK Zero-Data ConfigAssistant benchmark."
    )
    parser.add_argument(
        "--base-url", default="http://127.0.0.1:8080/v1", help="OpenAI-compatible base URL"
    )
    parser.add_argument("--model", default="bonsai-8b", help="Model name/alias")
    parser.add_argument("--api-key", default="", help="Optional Bearer token")
    parser.add_argument("--retries", type=int, default=2, help="Repair retries for pass@repair")
    parser.add_argument(
        "--limit", type=int, default=None, help="Optional max number of prompts"
    )
    parser.add_argument(
        "--timeout", type=float, default=90.0, help="Per-request timeout seconds"
    )
    parser.add_argument(
        "--out", type=Path, default=None, help="Optional path to save JSON report"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate benchmark suite structure without calling an LLM endpoint",
    )
    args = parser.parse_args(argv)

    if args.dry_run:
        en_n = sum(1 for c in BENCHMARK_PROMPTS if c["lang"] == "en")
        uk_n = sum(1 for c in BENCHMARK_PROMPTS if c["lang"] == "uk")
        print(json.dumps({"total": len(BENCHMARK_PROMPTS), "en": en_n, "uk": uk_n}, indent=2))
        return 0

    report = evaluate(
        args.base_url,
        args.model,
        api_key=args.api_key,
        retries=args.retries,
        limit=args.limit,
        timeout=args.timeout,
    )
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(
            json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
    summary = {k: v for k, v in report.items() if k != "details"}
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
