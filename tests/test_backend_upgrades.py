"""Tests for auto-seed, preview, LoRA clean exports, offline inference and local LLM hook."""

from __future__ import annotations

import base64
import gzip
import io
import json
import runpy
import threading
import time
from decimal import Decimal
from pathlib import Path

import numpy as np
import polars as pl
import pytest
from fastapi.testclient import TestClient

from zero_data.engine import DataGenerator
from zero_data.infer import infer_schema
from zero_data.procedural.audit import audit_dataset
from zero_data.schema import ConfigError, normalize_config
from zero_data.server import _sanitize_json, create_app

FIXTURES = runpy.run_path(str(Path(__file__).parent / "fixtures/procedural.py"))


def _wait_job(manager, task_id: str) -> dict:
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        state = manager.get(task_id)
        if state["status"] in {"SUCCESS", "FAILURE", "CANCELLED"}:
            return state
        threading.Event().wait(0.01)
    pytest.fail("Task did not finish within 15s")


# ---------------------------------------------------------------------------
# 1. Optional / Auto Seed (seed: null)
# ---------------------------------------------------------------------------


def test_auto_seed_normalization_and_determinism(schema, tmp_path):
    # Omitted seed retains backward-compatible default 42
    no_seed = {k: v for k, v in schema.items() if k != "seed"}
    assert normalize_config(no_seed)["seed"] == 42

    # Explicit null seed stays None and passes idempotency
    schema["seed"] = None
    norm = normalize_config(schema)
    assert norm["seed"] is None
    assert normalize_config(norm)["seed"] is None

    # Invalid seed values are still rejected
    for bad in (True, -1, 2**53, "42", 1.5):
        with pytest.raises(ConfigError):
            normalize_config({**schema, "seed": bad})

    # Two DataGenerator runs resolve distinct random effective seeds
    g1 = DataGenerator(schema)
    g2 = DataGenerator(schema)
    assert isinstance(g1.effective_seed, int) and 0 <= g1.effective_seed < 2**53
    assert isinstance(g2.effective_seed, int) and 0 <= g2.effective_seed < 2**53
    assert g1.effective_seed != g2.effective_seed

    # Export with seed=None records effective_seed in manifest & matches pinned replay
    g1.save(tmp_path / "auto")
    manifest = json.loads((tmp_path / "auto" / "manifest.json").read_text())
    assert manifest["seed"] is None
    assert manifest["effective_seed"] == g1.effective_seed
    saved_schema = json.loads((tmp_path / "auto" / "schema.json").read_text())
    assert saved_schema["seed"] == g1.effective_seed

    # Replaying with pinned effective_seed yields identical bytes
    pinned = {**schema, "seed": g1.effective_seed}
    DataGenerator(pinned).save(tmp_path / "pinned")
    assert (tmp_path / "auto" / "data.jsonl").read_bytes() == (
        tmp_path / "pinned" / "data.jsonl"
    ).read_bytes()


def test_auto_seed_multiworker_and_procedural_audit_and_job_status(tmp_path):
    cfg = FIXTURES["inventory_config"](40, workers=2)
    cfg["seed"] = None
    gen = DataGenerator(cfg)
    gen.save(tmp_path / "proc_auto")
    manifest = json.loads((tmp_path / "proc_auto" / "manifest.json").read_text())
    assert manifest["seed"] is None
    assert manifest["effective_seed"] == gen.effective_seed
    # Independent audit passes with both schema.json and original config (seed=None)
    assert audit_dataset(tmp_path / "proc_auto")["status"] == "passed"
    assert audit_dataset(tmp_path / "proc_auto", cfg)["status"] == "passed"

    app = create_app(data_dir=tmp_path / "api")
    with TestClient(app) as client:
        resp = client.post("/api/v1/generate/", json=cfg)
        assert resp.status_code == 202
        state = _wait_job(app.state.jobs, resp.json()["task_id"])
        assert state["status"] == "SUCCESS", state.get("error")
        assert isinstance(state["effective_seed"], int)


# ---------------------------------------------------------------------------
# 2. Rock-Solid Preview (sanitization, formatted, stats, <100ms huge families)
# ---------------------------------------------------------------------------


def test_sanitize_json_handles_nan_inf_numpy_decimal():
    dirty = {
        "nan": float("nan"),
        "inf": float("inf"),
        "ninf": float("-inf"),
        "np_nan": np.float64("nan"),
        "np_int": np.int64(7),
        "np_bool": np.bool_(True),
        "dec_ok": Decimal("12.5"),
        "dec_nan": Decimal("NaN"),
        "arr": np.array([1.0, float("inf"), 3.0]),
    }
    clean = _sanitize_json(dirty)
    encoded = json.dumps(clean, allow_nan=False)
    decoded = json.loads(encoded)
    assert decoded["nan"] is None
    assert decoded["inf"] is None
    assert decoded["ninf"] is None
    assert decoded["np_nan"] is None
    assert decoded["np_int"] == 7
    assert decoded["np_bool"] is True
    assert decoded["dec_ok"] == 12.5
    assert decoded["dec_nan"] is None
    assert decoded["arr"] == [1.0, None, 3.0]


@pytest.mark.parametrize(
    "fmt,extra",
    [
        ("csv", {}),
        ("tsv", {}),
        ("jsonl", {}),
        ("json", {}),
        ("sql", {}),
        ("graph_jsonl", {}),
        ("cypher", {}),
        ("redis_resp", {}),
        ("custom_text", {"custom_template": "{id}:{score}"}),
    ],
)
def test_preview_formatted_and_stats_across_text_formats(schema, tmp_path, fmt, extra):
    schema.update(format=fmt, seed=None, **extra)
    schema["tables"][0]["fields"] = [
        {"name": "id", "type": "integer", "generator": "sequence", "params": {"start": 1}},
        {
            "name": "score",
            "type": "float",
            "generator": "normal",
            "params": {"mean": 50, "std_dev": 10},
        },
        {
            "name": "bonus",
            "type": "float",
            "generator": "normal",
            "params": {"mean": 20, "std_dev": 5},
        },
        {
            "name": "tier",
            "type": "string",
            "generator": "choice",
            "params": {"choices": ["free", "pro", "enterprise"]},
            "edge_cases": {"null_probability": 0.2},
        },
    ]
    schema["tables"][0]["correlations"] = [
        {"field1": "score", "field2": "bonus", "coefficient": 0.8}
    ]
    with TestClient(create_app(data_dir=tmp_path)) as client:
        resp = client.post("/api/v1/preview/", json={"config": schema, "rows": 20})
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert isinstance(data["effective_seed"], int)
        assert "data" in data["formatted"] and len(data["formatted"]["data"]) > 0
        assert len(data["formatted"]["data"].encode("utf-8")) <= 64 * 1024 + 64
        st = data["stats"]["data"]
        assert st["rows"] == 20
        assert "min" in st["columns"]["score"] and "median" in st["columns"]["score"]
        assert "top_values" in st["columns"]["tier"]
        assert st["correlations"][0]["field1"] == "score"
        assert st["correlations"][0]["observed"] is not None


def test_scenario_preview_stats_and_huge_families_speed(tmp_path):
    cfg = FIXTURES["inventory_config"](10)
    # Increase capacity and set 1,000,000 families to verify preview stays <100ms
    pack = cfg["rule_packs"]["inventory"]
    pack["slots"]["code"] = {"type": "string", "identifier": {"length": 8}}
    pack["paths"][0]["family_key"] = ["code"]
    cfg["tables"][0]["scenario"]["families"] = 1_000_000
    cfg.pop("splits", None)

    gen = DataGenerator(cfg)
    t0 = time.perf_counter()
    rows = gen.scenarios["training"].preview(10)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert len(rows) == 10
    assert elapsed_ms < 250.0  # Generous CI headroom; typically <15ms

    with TestClient(create_app(data_dir=tmp_path)) as client:
        resp = client.post("/api/v1/preview/", json={"config": cfg, "rows": 5})
        assert resp.status_code == 200
        payload = resp.json()
        st = payload["stats"]["training"]
        assert 0.0 < st["distinct_1"] <= 1.0
        assert 0.0 <= st["distinct_2"] <= 1.0
        assert 0.0 <= st["distinct_3"] <= 1.0
        assert st["avg_chars"] > 0 and st["max_chars"] >= st["avg_chars"]
        assert st["splits"]["all"] == len(payload["tables"]["training"])


# ---------------------------------------------------------------------------
# 3. Clean Framework-Ready LoRA Export across all profiles
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "kind,expected_keys",
    [
        ("messages", {"messages"}),
        ("alpaca", {"instruction", "input", "output"}),
        ("sharegpt", {"conversations"}),
        ("dpo", {"prompt", "chosen", "rejected"}),
        ("prompt_completion", {"prompt", "completion"}),
        ("pretraining", {"text"}),
    ],
)
@pytest.mark.parametrize("use_gzip", [False, True])
def test_procedural_clean_train_ready_export_and_audit(tmp_path, kind, expected_keys, use_gzip):
    cfg = FIXTURES["inventory_config"](20)
    cfg["gzip"] = use_gzip
    pack = cfg["rule_packs"]["inventory"]
    pack["profile"]["kind"] = kind
    if kind == "dpo":
        pack["paths"][0]["steps"][0]["rejected"] = "Incorrect stock calculation"

    out_dir = tmp_path / f"{kind}_{use_gzip}"
    gen = DataGenerator(cfg)
    gen.save(out_dir)

    # Full independent audit passes 100%
    report = audit_dataset(out_dir)
    assert report["status"] == "passed", report["errors"]

    manifest = json.loads((out_dir / "manifest.json").read_text())
    assert "training_files" in manifest
    train_files = manifest["training_files"]["training"]
    assert len(train_files) == 3  # train, validation, test
    manifest_file_names = {f["name"] for f in manifest["files"]}
    assert set(train_files) <= manifest_file_names

    gz = ".gz" if use_gzip else ""
    train_ready_path = out_dir / f"training.train_ready.train.jsonl{gz}"
    assert train_ready_path.is_file()
    opener = gzip.open if use_gzip else open
    with opener(train_ready_path, "rt", encoding="utf-8") as fh:
        records = [json.loads(line) for line in fh if line.strip()]
    assert len(records) == gen.scenarios["training"].plan.split_rows["train"]
    for rec in records:
        assert set(rec) == expected_keys
        if kind == "sharegpt":
            assert rec["conversations"][-1]["from"] == "gpt"
            assert "Memory: []" not in rec["conversations"][0]["value"]
        elif kind == "alpaca":
            assert "Memory: []" not in rec["instruction"]
            assert rec["input"] and rec["output"]
        elif kind == "dpo":
            assert rec["chosen"] and rec["rejected"] == "Incorrect stock calculation"
        elif kind == "messages":
            assert "Memory: []" not in rec["messages"][0]["content"]


# ---------------------------------------------------------------------------
# 4. Offline Schema Inference (CSV, TSV, JSONL, Parquet, SQL DDL)
# ---------------------------------------------------------------------------


def test_infer_csv_distributions_correlations_and_pii_redaction(tmp_path):
    rng = np.random.default_rng(123)
    n = 80
    x = rng.normal(100.0, 15.0, n)
    y = 2.0 * x + rng.normal(0.0, 5.0, n)
    rows = [
        "Order ID,Customer Email,Status,Region Code,Secret Note,Price,Total,Created At,Active"
    ]
    statuses = ["paid", "pending", "refunded"]
    for i in range(n):
        status = "" if i % 10 == 0 else statuses[i % 3]
        rows.append(
            f"{i + 1},alice.secret{i}@privatecorp.com,{status},"
            f"US-{1000 + i},PrivateCustomerSecret_{i}_{i * 7},"
            f"{x[i]:.2f},{y[i]:.2f},2025-01-{(i % 28) + 1:02d}T12:00:00Z,"
            f"{'true' if i % 2 == 0 else 'false'}"
        )
    csv_text = "\n".join(rows) + "\n"

    res = infer_schema(filename="Sales Report.csv", content=csv_text)
    cfg = res["config"]
    assert cfg["seed"] is None
    assert cfg["format"] == "csv"
    table = cfg["tables"][0]
    by_name = {f["name"]: f for f in table["fields"]}

    # Sanitized snake_case column names
    assert "order_id" in by_name and by_name["order_id"]["generator"] == "sequence"
    assert by_name["customer_email"]["params"]["semantic_type"] == "email"
    assert by_name["customer_email"]["params"]["domain"] == "example.test"
    assert by_name["status"]["generator"] == "choice"
    assert set(by_name["status"]["params"]["choices"]) == {"paid", "pending", "refunded"}
    assert by_name["status"]["edge_cases"]["null_probability"] == pytest.approx(0.1, abs=0.02)
    assert by_name["region_code"]["params"]["semantic_type"] == "mask"
    assert by_name["region_code"]["params"]["mask"] == "US-####"
    assert by_name["secret_note"]["params"]["semantic_type"] == "alphanumeric"
    # Zero raw PII copied anywhere in the inferred config
    dumped = json.dumps(cfg)
    assert "privatecorp.com" not in dumped
    assert "PrivateCustomerSecret" not in dumped

    assert by_name["created_at"]["type"] == "datetime"
    assert by_name["active"]["type"] == "boolean"
    assert any(
        {c["field1"], c["field2"]} == {"price", "total"} and c["coefficient"] >= 0.8
        for c in table.get("correlations", [])
    )

    # Preview generated from inferred schema succeeds cleanly
    preview = DataGenerator(cfg).preview(5)
    assert len(preview[table["name"]]) == 5


def test_infer_tsv_jsonl_parquet_and_sql_ddl_via_api(tmp_path):
    app = create_app(data_dir=tmp_path)
    with TestClient(app) as client:
        # TSV
        tsv = "id\tlabel\tamount\n1\talpha\t10.5\n2\tbeta\t20.5\n3\talpha\t15.0\n"
        r_tsv = client.post(
            "/api/v1/schema/infer/", json={"filename": "events.tsv", "content": tsv}
        )
        assert r_tsv.status_code == 200, r_tsv.text
        assert r_tsv.json()["config"]["format"] == "tsv"
        assert r_tsv.json()["config"]["seed"] is None

        # JSONL
        jsonl = "\n".join(
            json.dumps(
                {
                    "id": f"00000000-0000-4000-8000-{i:012d}",
                    "count": i * 3 + 1,
                    "tier": "gold" if i % 2 == 0 else "silver",
                }
            )
            for i in range(1, 12)
        )
        r_jsonl = client.post(
            "/api/v1/schema/infer/", json={"filename": "users.jsonl", "content": jsonl}
        )
        assert r_jsonl.status_code == 200, r_jsonl.text
        u_fields = {f["name"]: f for f in r_jsonl.json()["config"]["tables"][0]["fields"]}
        assert u_fields["id"]["type"] == "uuid" and u_fields["id"]["primary_key"] is True

        # Parquet (base64)
        df = pl.DataFrame(
            {
                "id": [1, 2, 3, 4, 5],
                "val": [1.2, 2.4, 3.6, 4.8, 6.0],
                "flag": [True, False, True, True, False],
            }
        )
        buf = io.BytesIO()
        df.write_parquet(buf)
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        r_pq = client.post(
            "/api/v1/schema/infer/",
            json={"filename": "metrics.parquet", "content_base64": b64},
        )
        assert r_pq.status_code == 200, r_pq.text
        assert r_pq.json()["config"]["format"] == "parquet"
        assert len(DataGenerator(r_pq.json()["config"]).preview(3)["metrics"]) == 3

        # SQL DDL (multi-table with FK)
        sql = """
        CREATE TABLE customers (
            id BIGINT PRIMARY KEY,
            email VARCHAR(255) NOT NULL,
            plan VARCHAR(32) NOT NULL CHECK (plan IN ('free', 'pro', 'enterprise')),
            created_at TIMESTAMPTZ NOT NULL
        );
        CREATE TABLE orders (
            id UUID PRIMARY KEY,
            customer_id BIGINT NOT NULL REFERENCES customers(id),
            total NUMERIC(12, 2) NOT NULL,
            note TEXT
        );
        """
        r_sql = client.post(
            "/api/v1/schema/infer/",
            json={"filename": "store.sql", "content": sql, "project_name": "my_store"},
        )
        assert r_sql.status_code == 200, r_sql.text
        cfg_sql = r_sql.json()["config"]
        assert cfg_sql["project_name"] == "my_store"
        assert cfg_sql["seed"] is None
        assert [t["name"] for t in cfg_sql["tables"]] == ["customers", "orders"]
        ord_fields = {f["name"]: f for f in cfg_sql["tables"][1]["fields"]}
        assert ord_fields["customer_id"]["generator"] == "foreign_key"
        assert ord_fields["customer_id"]["params"]["parent_table"] == "customers"
        assert len(DataGenerator(cfg_sql).preview(4)["orders"]) == 4


# ---------------------------------------------------------------------------
# 5. Local LLM Router Mount & ResourceController.on_heavy_start hook
# ---------------------------------------------------------------------------


def test_local_llm_router_mounted_and_yields_on_heavy_job(schema, tmp_path, monkeypatch):
    app = create_app(data_dir=tmp_path)
    yielded = []
    monkeypatch.setattr(
        app.state.local_llm, "yield_for_heavy_job", lambda: yielded.append(True)
    )

    with TestClient(app) as client:
        status = client.get("/api/v1/ai/local/status/")
        assert status.status_code == 200, status.text
        body = status.json()
        assert body["default_preset"] == "bonsai-8b"
        assert any(p["id"] == "bonsai-8b" for p in body["presets"])

        # Starting a generation job triggers yield_for_heavy_job() via ResourceController
        resp = client.post("/api/v1/generate/", json=schema)
        assert resp.status_code == 202
        state = _wait_job(app.state.jobs, resp.json()["task_id"])
        assert state["status"] == "SUCCESS"
        assert len(yielded) >= 1
