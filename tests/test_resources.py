"""Tests for zero-config resource planner, CPU governor, Auto sharding and single-file merge."""

from __future__ import annotations

import pytest

from zero_data.engine import DataGenerator
from zero_data.export import execution_plan
from zero_data.resources import CPUGovernor, detect_resources, plan_workers, recommend_workers
from zero_data.schema import normalize_config


def test_detect_resources_and_worker_planner(monkeypatch):
    res = detect_resources()
    assert res["logical_cpus"] >= 1
    assert res["physical_cores"] >= 1
    assert res["available_memory_bytes"] >= 256 * 1024 * 1024

    # High CPU + plenty of RAM should not be artificially capped at 8.
    monkeypatch.setattr(
        "zero_data.resources.detect_resources",
        lambda: {
            "logical_cpus": 16,
            "physical_cores": 8,
            "available_memory_bytes": 32 * 1024**3,
            "available_memory_mib": 32 * 1024,
        },
    )
    assert recommend_workers() == 16

    # Small datasets stay single-process in auto mode, while explicit requests are honored.
    assert plan_workers(0, 8, total_rows=1000, procedural=False) == 1
    assert plan_workers(0, 8, total_rows=50, procedural=True) == 1
    assert plan_workers(0, 8, total_rows=100_000, procedural=False) == 8
    assert plan_workers(4, 8, total_rows=1000, procedural=False) == 4


def test_cpu_governor_pi_corridor():
    gov = CPUGovernor()
    gov._active = True
    assert gov.step(80.0) == 0.0
    assert gov.snapshot()["status"] == "ramping"
    assert gov.step(97.0) == 0.0
    assert gov.snapshot()["status"] == "target"
    r1 = gov.step(100.0)
    assert r1 > 0.0
    assert gov.snapshot()["status"] == "throttling"
    r2 = gov.step(100.0)
    assert r2 > r1
    r3 = gov.step(85.0)
    assert r3 < r2


def test_auto_rows_per_file_sharding(schema):
    schema["rows_per_file"] = 0
    schema["tables"][0]["rows_count"] = 60_000
    config = normalize_config(schema)
    assert config["rows_per_file"] == 0
    plan = execution_plan(config)
    assert plan["tables"][0]["parts"] >= 1


@pytest.mark.parametrize("fmt", ["csv", "jsonl", "json", "sql", "bson"])
@pytest.mark.parametrize("compressed", [False, True])
def test_single_file_parallel_merge_matches_serial(schema, tmp_path, fmt, compressed):
    schema.update(format=fmt, gzip=compressed, rows_per_file=1_000_000)
    schema["tables"][0]["rows_count"] = 250

    serial_cfg = {**schema, "workers": 1}
    parallel_cfg = {**schema, "workers": 2}
    DataGenerator(serial_cfg).save(tmp_path / "serial")
    DataGenerator(parallel_cfg).save(tmp_path / "parallel")

    ext = f"{fmt}.gz" if compressed else fmt
    serial_bytes = (tmp_path / "serial" / f"data.{ext}").read_bytes()
    parallel_bytes = (tmp_path / "parallel" / f"data.{ext}").read_bytes()
    if compressed:
        import gzip

        assert gzip.decompress(serial_bytes) == gzip.decompress(parallel_bytes)
    else:
        assert serial_bytes == parallel_bytes
    if fmt == "sql":
        assert (tmp_path / "serial" / "load.sql").read_text() == (
            tmp_path / "parallel" / "load.sql"
        ).read_text()
    assert not list((tmp_path / "parallel").glob(".tmp-*"))
