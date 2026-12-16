"""Stage 4 tests: PCFG, Markov DSL, stratified lists, profiles and anti-template audit."""

from __future__ import annotations

import json
import random
import runpy
from pathlib import Path

import pytest

from zero_data.engine import DataGenerator
from zero_data.procedural.audit import AuditFailed, audit_dataset
from zero_data.procedural.contract import PackError, normalize_pack
from zero_data.procedural.language import Compiler, Context

FIXTURES = runpy.run_path(str(Path(__file__).parent / "fixtures/procedural.py"))


def _minimal_pack(**overrides) -> dict:
    pack = {
        "version": 1,
        "name": "stage4_pack",
        "slots": {
            "topic": {"type": "string", "choices": ["Kyiv", "Lviv", "Odesa"]},
            "idx": {"type": "integer", "integer": {"min": 0, "max": 9}},
        },
        "rules": {
            "req": {"concat": ["Topic: ", {"slot": "topic"}, " #", {"slot": "idx"}]},
            "ans": {"concat": ["Handled ", {"fact": "topic"}, "."]},
        },
        "paths": [
            {
                "id": "p1",
                "family": "main",
                "family_key": ["topic", "idx"],
                "bucket": "basic",
                "request": {"ref": "req"},
                "request_facts": {"topic": {"slot": "topic"}},
                "steps": [
                    {
                        "id": "s1",
                        "thought": "Перевіряю вхідні факти перед формуванням відповіді.",
                        "target": {"final_answer": {"ref": "ans"}},
                    }
                ],
            }
        ],
        "profile": {"kind": "messages", "system": "System"},
        "quality": {"strict": True},
    }
    pack.update(overrides)
    return pack


def test_pcfg_depth_bounded_recursion_and_unguarded_rejection():
    pack = _minimal_pack(
        max_depth=3,
        rules={
            "nested": {
                "concat": [
                    "(",
                    {"ref": "nested", "max_depth": 2, "fallback": "leaf"},
                    ")",
                ]
            },
            "req": {"concat": [{"ref": "nested"}, " ", {"slot": "topic"}]},
            "ans": {"concat": ["Ok ", {"fact": "topic"}]},
        },
    )
    cfg = {
        "project_name": "pcfg",
        "format": "jsonl",
        "rule_packs": {"p": pack},
        "tables": [{"name": "t", "scenario": {"pack": "p", "families": 5}}],
    }
    rows = DataGenerator(cfg).preview(5)["t"]
    assert all(r["request"].startswith("((leaf))") for r in rows)

    bad = _minimal_pack(rules={"loop": {"ref": "loop"}, "req": "x", "ans": "y"})
    with pytest.raises(PackError, match="unguarded"):
        normalize_pack(bad)


def test_markov_stratified_list_perturb_and_transforms():
    compiler = Compiler({"city", "case_id"}, set())
    ctx = Context({"city": "Київ", "case_id": "genitive"}, {}, random.Random(7))

    markov_node = compiler.compile(
        {
            "markov": {
                "transitions": {
                    "__start__": [["Hello", 1.0, "mid"]],
                    "mid": [[{"slot": "city"}, 1.0, "end"]],
                    "end": [["!", 1.0, "end"]],
                },
                "min_tokens": 3,
                "max_tokens": 3,
                "separator": " ",
            }
        }
    )
    assert markov_node.evaluate(ctx) == "Hello Київ !"

    sl_node = compiler.compile(
        {
            "stratified_list": {
                "target": "TARGET",
                "distractors": ["D1", "D2", "D3", "D4", "D5"],
                "position": 2,
                "min_items": 4,
                "max_items": 5,
            }
        }
    )
    lst = sl_node.evaluate(ctx)
    assert 4 <= len(lst) <= 5 and lst[2 % len(lst)] == "TARGET"

    p_node = compiler.compile({"perturb": "hello, world", "mode": "case", "probability": 1.0})
    assert p_node.evaluate(ctx) == "Hello, world"

    assert (
        compiler.compile({"transform": "translit", "value": {"slot": "city"}}).evaluate(ctx)
        == "Kyiv"
    )
    assert (
        compiler.compile({"transform": "slug", "value": "Київ Схід!"}).evaluate(ctx)
        == "kyiv-skhid"
    )
    assert (
        compiler.compile(
            {"transform": "replace", "value": "a-b", "old": "-", "new": "_"}
        ).evaluate(ctx)
        == "a_b"
    )
    assert (
        compiler.compile(
            {"transform": "slice", "value": "abcdef", "start": 1, "end": 4}
        ).evaluate(ctx)
        == "bcd"
    )
    inf_node = compiler.compile(
        {
            "transform": "inflect",
            "value": {"slot": "city"},
            "table": {"Київ": {"genitive": "Києва", "locative": "Києві"}},
            "case": {"slot": "case_id"},
        }
    )
    assert inf_node.evaluate(ctx) == "Києва"


def test_conditional_slot_and_bounded_rejection_sampling():
    pack = _minimal_pack(
        max_attempts=32,
        slots={
            "a": {"type": "integer", "integer": {"min": 1, "max": 5}},
            "b": {
                "type": "integer",
                "integer": {"min": 1, "max": 5},
                "condition_on": {
                    "slot": "a",
                    "cases": {"1": {"integer": {"min": 4, "max": 5}}},
                },
            },
            "topic": {"type": "string", "choices": ["Kyiv", "Lviv"]},
        },
        constraints=[{"op": "gt", "values": [{"slot": "b"}, {"slot": "a"}]}],
        rules={
            "req": {"concat": [{"slot": "topic"}, " ", {"slot": "a"}, " vs ", {"slot": "b"}]},
            "ans": {"concat": ["Done ", {"fact": "topic"}]},
        },
        paths=[
            {
                "id": "p1",
                "family": "main",
                "family_key": ["topic"],
                "bucket": "basic",
                "request": {"ref": "req"},
                "request_facts": {"topic": {"slot": "topic"}},
                "steps": [{"id": "s1", "target": {"final_answer": {"ref": "ans"}}}],
            }
        ],
    )
    from zero_data.procedural.runtime import PackRuntime

    rt = PackRuntime(pack, 42)
    for i in range(10):
        s = rt.slots(i)
        assert s["b"] > s["a"]


@pytest.mark.parametrize("kind", ["pretraining", "alpaca", "sharegpt", "dpo"])
def test_renderer_profiles_and_memory_array_format(kind):
    pack = _minimal_pack()
    pack["profile"]["kind"] = kind
    if kind == "dpo":
        pack["paths"][0]["steps"][0]["rejected"] = "Bad rejected answer"
    cfg = {
        "project_name": f"prof_{kind}",
        "format": "jsonl",
        "rule_packs": {"p": pack},
        "tables": [{"name": "t", "scenario": {"pack": "p", "families": 4}}],
    }
    rows = DataGenerator(cfg).preview(4)["t"]
    assert rows
    # Empty memory must not pollute system prompt with "\nMemory: []".
    assert "Memory: []" not in rows[0]["messages"][0]["content"]
    if kind == "pretraining":
        assert rows[0]["prompt"] == "" and rows[0]["assistant_prefix_end_char"] == 0
    elif kind == "alpaca":
        obj = json.loads(rows[0]["prompt"])
        assert "Memory: []" not in obj["instruction"]
        assert rows[0]["instruction"] == "System"
        assert rows[0]["input"] == rows[0]["request"]
        assert rows[0]["output"] == rows[0]["completion"]
    elif kind == "sharegpt":
        obj = json.loads(rows[0]["prompt"])
        assert obj["conversations"][0]["from"] == "system"
        assert obj["conversations"][-1]["from"] == "gpt"
        assert rows[0]["conversations"] == obj["conversations"]
    elif kind == "dpo":
        assert rows[0]["chosen"] == rows[0]["completion"]
        assert rows[0]["rejected"] == "Bad rejected answer"

    # Non-empty memory IS appended cleanly to the system prompt.
    pack["paths"][0]["memory"] = {"topic": {"slot": "topic"}}
    rows_mem = DataGenerator(cfg).preview(2)["t"]
    assert "\nMemory: [" in rows_mem[0]["messages"][0]["content"]


def test_audit_gates_thought_diversity_shortcut_and_not_found(tmp_path):
    cfg = FIXTURES["messenger_config"](50)
    pack = cfg["rule_packs"]["messenger"]
    pack["quality"].update(
        min_thought_chars=15,
        unique_masked_payloads=False,
        min_distinct_1=0.04,
        max_shortcut_mi=0.95,
        check_not_found_grounding=True,
    )
    DataGenerator(cfg).save(tmp_path / "ok")
    report = audit_dataset(tmp_path / "ok")
    assert report["status"] == "passed", report["errors"]
    assert 0 < report["metrics"]["distinct_1"] <= 1.0
    assert 0 <= report["metrics"]["shortcut_mi"] <= 1.0

    # Fail min_thought_chars
    cfg_short = FIXTURES["messenger_config"](50)
    cfg_short["rule_packs"]["messenger"]["paths"][0]["steps"][0]["thought"] = "ok"
    cfg_short["rule_packs"]["messenger"]["quality"]["min_thought_chars"] = 20
    with pytest.raises(AuditFailed, match="min_thought_chars"):
        DataGenerator(cfg_short).save(tmp_path / "short")

    # Fail not_found hallucination gate
    cfg_halluc = FIXTURES["messenger_config"](50)
    nf_path = next(
        p for p in cfg_halluc["rule_packs"]["messenger"]["paths"] if p["id"] == "not_found"
    )
    nf_path["steps"][1]["target"] = {
        "clarification": {"concat": ["Не знайдено, можливо це ", {"slot": "recipient"}]}
    }
    # Even if recipient is hidden, slot check catches it first.
    with pytest.raises(ValueError):
        DataGenerator(cfg_halluc).save(tmp_path / "halluc")
