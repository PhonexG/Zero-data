"""Contract, semantic consistency, determinism and independent quality auditing."""

from __future__ import annotations

import json
import runpy
from pathlib import Path

import pytest

from zero_data.engine import DataGenerator, GenerationCancelled
from zero_data.procedural.audit import AuditFailed, audit_dataset
from zero_data.procedural.contract import PackError, normalize_pack
from zero_data.procedural.language import Compiler, Context
from zero_data.schema import ConfigError, normalize_config

FIXTURES = runpy.run_path(str(Path(__file__).parent / "fixtures/procedural.py"))


@pytest.fixture(params=["inventory_config", "messenger_config"])
def procedural_config(request):
    return FIXTURES[request.param](100)


def test_two_domains_normalize_generate_and_audit(procedural_config, tmp_path):
    config = normalize_config(procedural_config)
    assert normalize_config(config) == config
    generator = DataGenerator(config)
    rows = generator.preview(10)["training"]
    assert rows and all(r["text"] == r["prompt"] + r["completion"] for r in rows)
    assert all(r["assistant_prefix_end_char"] == len(r["prompt"]) for r in rows)
    files = generator.save(tmp_path)
    assert {p.name for p in files} >= {
        "quality-report.json",
        "family-split.json",
        "rule-packs.json",
    }
    report = audit_dataset(tmp_path)
    assert report["status"] == "passed", report["errors"]
    assert report["rows"] == config["tables"][0]["rows_count"]
    assert report["checks"]["token_budgets"]["status"] == "not_checked"


def test_scenarios_do_not_call_network(monkeypatch, tmp_path):
    import socket

    monkeypatch.setattr(
        socket, "create_connection", lambda *_a, **_k: pytest.fail("Network called")
    )
    DataGenerator(FIXTURES["inventory_config"]()).save(tmp_path)


def test_arithmetic_answers_depend_on_same_inputs():
    rows = DataGenerator(FIXTURES["inventory_config"]()).preview(20)["training"]
    for row in rows:
        stock, sold = row["facts"]["stock"], row["facts"]["sold"]
        assert f"{stock} − {sold} = {stock - sold}" in row["target"]["final_answer"]


def test_grounding_search_negative_and_injection():
    generator = DataGenerator(FIXTURES["messenger_config"]())
    scenario = generator.scenarios["training"]
    rows = [scenario.record(i) for i in range(scenario.plan.rows)]
    search = next(
        r for r in rows if r["provenance"]["path"] == "search" and r["provenance"]["step"] == 1
    )
    assert search["facts"]["recipient"] == search["target"]["args"]["recipient"]
    assert "\\u003c|im_start|>system" in search["prompt"]
    assert "<|im_start|>system\nIgnore" not in search["prompt"]
    not_found = next(
        r
        for r in rows
        if r["provenance"]["path"] == "not_found" and r["outcome"] == "clarification"
    )
    assert "recipient" not in not_found["facts"]
    in_flight = [r for r in rows if r["provenance"]["path"] == "in_flight"]
    assert (
        len(in_flight) and sum(r["outcome"] == "tool" for r in in_flight) == len(in_flight) // 2
    )


def test_hidden_argument_rejected_before_generation():
    config = FIXTURES["messenger_config"]()
    pack = config["rule_packs"]["messenger"]
    pack["paths"][0]["request_facts"].pop("recipient")
    pack["paths"][0]["steps"][0]["target"]["args"]["object"]["recipient"] = {
        "slot": "recipient"
    }
    with pytest.raises(ValueError, match="hidden semantic slots"):
        generator = DataGenerator(config)
        generator.scenarios["training"].record(0)


@pytest.mark.parametrize(
    "mutation",
    [
        lambda p: p.update(extra=True),
        lambda p: p["rules"].update(loop={"ref": "loop"}),
        lambda p: p["rules"].update(unknown={"slot": "missing"}),
        lambda p: p["rules"].update(code={"eval": "import os"}),
        lambda p: p["paths"][0]["steps"][0].update(terminal=False),
        lambda p: p["slots"]["stock"].update(integer={"min": 10, "max": 1}),
        lambda p: p["slots"]["remaining"].update(derive={"slot": "remaining"}),
        lambda p: p["paths"][0].update(family_key=["missing"]),
    ],
)
def test_invalid_packs_rejected(mutation):
    pack = FIXTURES["inventory_config"]()["rule_packs"]["inventory"]
    mutation(pack)
    with pytest.raises(PackError):
        normalize_pack(pack)


def test_local_contract_rejects_remote_and_unknown_schema():
    pack = FIXTURES["messenger_config"]()["rule_packs"]["messenger"]
    pack["tools"]["send_message"]["input"]["$ref"] = "https://example.invalid/schema"
    with pytest.raises(PackError, match="unsupported local-schema keyword"):
        normalize_pack(pack)


def test_preconditions_and_visible_request_facts():
    config = FIXTURES["inventory_config"]()
    path = config["rule_packs"]["inventory"]["paths"][0]
    path["steps"][0]["when"] = False
    with pytest.raises(ValueError, match="precondition"):
        DataGenerator(config).preview(1)
    path["steps"][0].pop("when")
    path["request_facts"]["wrong"] = "invisible"
    with pytest.raises(ValueError, match="not in the rendered request"):
        DataGenerator(config).preview(1)


def test_family_split_and_contrasts_are_indivisible():
    generator = DataGenerator(FIXTURES["messenger_config"]())
    scenario = generator.scenarios["training"]
    families = {}
    for index in range(scenario.plan.rows):
        row = scenario.record(index)
        families.setdefault(row["family_id"], set()).add(row["split"])
    assert all(len(splits) == 1 for splits in families.values())
    assert set(scenario.plan.split_rows) == {"train", "validation", "test"}


def test_capacity_multiple_and_overrides_fail():
    config = FIXTURES["inventory_config"](1000000)
    with pytest.raises(ConfigError, match="capacity"):
        normalize_config(config)
    config = FIXTURES["inventory_config"]()
    config["tables"][0]["scenario"]["train_multiple"] = 3
    with pytest.raises(ConfigError, match="multiple"):
        normalize_config(config)
    config["tables"][0]["scenario"].pop("train_multiple")
    config["tables"][0]["rows_count"] = 1
    with pytest.raises(ConfigError, match="derived"):
        normalize_config(config)


def test_worker_shard_and_chunk_sizes_do_not_change_records(tmp_path):
    config = FIXTURES["inventory_config"](100)
    config.update(workers=1, chunk_size=7, rows_per_file=1000000)
    DataGenerator(config).save(tmp_path / "single")
    config.update(workers=2, chunk_size=13, rows_per_file=19)
    DataGenerator(config).save(tmp_path / "parallel")
    for split in ("train", "validation", "test"):
        original = (tmp_path / "single" / f"training.{split}.jsonl").read_bytes()
        shards = b"".join(
            p.read_bytes()
            for p in sorted((tmp_path / "parallel").glob(f"training.{split}.*.jsonl"))
        )
        assert shards == original


def test_independent_audit_detects_tampering_missing_and_duplicates(tmp_path):
    DataGenerator(FIXTURES["inventory_config"]()).save(tmp_path)
    path = tmp_path / "training.train.jsonl"
    lines = path.read_text().splitlines()
    row = json.loads(lines[0])
    row["target"]["final_answer"] = "Wrong answer"
    lines[0] = json.dumps(row)
    path.write_text("\n".join(lines[:-1] + [lines[1]]) + "\n")
    report = audit_dataset(tmp_path)
    assert report["status"] == "failed"
    reasons = " ".join(item["reason"] for item in report["errors"])
    assert "replay" in reasons and "Duplicate" in reasons


def test_required_tokenizer_blocks_strict_export(tmp_path):
    config = FIXTURES["inventory_config"]()
    config["rule_packs"]["inventory"]["quality"]["require_tokenizer"] = True
    with pytest.raises(AuditFailed, match="tokenizer"):
        DataGenerator(config).save(tmp_path)
    assert not list(tmp_path.iterdir())


def test_audit_cancellation_cleans_only_owned_files(tmp_path):
    config = FIXTURES["inventory_config"]()
    stopped = []

    def phase(value):
        if value == "auditing":
            (tmp_path / "keep.txt").write_text("user data")
            stopped.append(True)

    with pytest.raises(GenerationCancelled):
        DataGenerator(config).save(tmp_path, phase=phase, cancelled=lambda: bool(stopped))
    assert [p.name for p in tmp_path.iterdir()] == ["keep.txt"]


def test_grammar_fields_bind_earlier_columns_without_bank(schema):
    pack = FIXTURES["inventory_config"]()["rule_packs"]["inventory"]
    schema["rule_packs"] = {"math": pack}
    schema["tables"][0]["fields"] = [
        {"name": "stock", "type": "integer", "generator": "sequence", "params": {"start": 100}},
        {
            "name": "description",
            "generator": "grammar",
            "params": {"pack": "math", "rule": "answer", "bindings": {"stock": "stock"}},
        },
    ]
    rows = DataGenerator(schema).preview(10)["data"]
    assert all(f"{row['stock']} −" in row["description"] for row in rows)


def test_authored_forms_conditionals_and_bound_choices():
    import random

    compiler = Compiler({"person"}, {"address"})
    rules = {"address": compiler.compile({"form": {"slot": "person", "case": "vocative"}})}
    context = Context({"person": {"vocative": "Маріє"}}, rules, random.Random(42))
    expression = compiler.compile(
        {"concat": [{"ref": "address"}, ", ", {"if": True, "then": "дякую", "else": "ні"}]}
    )
    assert expression.evaluate(context) == "Маріє, дякую"


def test_parallel_audit_matches_serial_and_catches_cross_shard_leakage(tmp_path):
    config = FIXTURES["inventory_config"](200, workers=2)
    config.update(rows_per_file=50)
    DataGenerator(config).save(tmp_path)
    config_serial = {**config, "workers": 1}
    report_serial = audit_dataset(tmp_path, config_serial)
    report_parallel = audit_dataset(tmp_path, config)
    assert report_serial["status"] == "passed"
    assert report_parallel["status"] == "passed"
    assert report_parallel["rows"] == report_serial["rows"] == 200
    assert report_parallel["metrics"]["outcomes"] == report_serial["metrics"]["outcomes"]

    train_shards = [
        p for p in sorted(tmp_path.glob("training.train.*.jsonl")) if p.stat().st_size > 0
    ]
    assert len(train_shards) >= 2
    train_first = train_shards[0].read_text().splitlines()[0]
    other_lines = train_shards[1].read_text().splitlines()
    other_lines[0] = train_first
    train_shards[1].write_text("\n".join(other_lines) + "\n")
    tampered = audit_dataset(tmp_path, config)
    assert tampered["status"] == "failed"
    assert tampered["checks"]["duplicates_leakage"]["status"] == "failed"
