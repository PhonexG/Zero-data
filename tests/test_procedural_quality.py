"""Adversarial semantics, finite diversity and configurable output profiles."""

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


@pytest.mark.parametrize("output", ["thought", "final_answer", "clarification"])
def test_hidden_values_cannot_leak_in_terminal_text(output):
    config = FIXTURES["inventory_config"]()
    pack = config["rule_packs"]["inventory"]
    pack["slots"]["secret"] = {"type": "string", "identifier": {"length": 12}}
    step = pack["paths"][0]["steps"][0]
    if output == "thought":
        step["thought"] = {"slot": "secret"}
    else:
        step["target"] = {output: {"slot": "secret"}}
    with pytest.raises(ValueError, match="hidden semantic slots"):
        DataGenerator(config).scenarios["training"].record(0)


def test_unselected_hidden_branch_does_not_cause_false_telepathy():
    config = FIXTURES["inventory_config"]()
    pack = config["rule_packs"]["inventory"]
    pack["slots"]["secret"] = {"type": "string", "identifier": {"length": 12}}
    pack["paths"][0]["steps"][0]["target"]["final_answer"] = {
        "if": True,
        "then": {"ref": "answer"},
        "else": {"slot": "secret"},
    }
    assert DataGenerator(config).scenarios["training"].record(0)["outcome"] == "final_answer"


def test_fact_containment_rejects_identifier_and_number_substrings():
    from zero_data.procedural.runtime import contains_fact

    assert not contains_fact("@user1234", "@user123")
    assert not contains_fact("120", 12)
    assert contains_fact("Recipient: @user123.", "@user123")
    assert contains_fact("Sold 12 units.", 12)


def test_constraints_and_state_invariants_fail_closed():
    config = FIXTURES["inventory_config"]()
    config["rule_packs"]["inventory"]["constraints"] = [False]
    with pytest.raises(ValueError, match="incompatible semantic slots"):
        DataGenerator(config).preview(1)
    config = FIXTURES["messenger_config"]()
    config["rule_packs"]["messenger"]["paths"][0]["steps"][0]["assertions"] = [False]
    with pytest.raises(ValueError, match="invariant"):
        DataGenerator(config).scenarios["training"].record(0)


@pytest.mark.parametrize(
    "mutation",
    [
        lambda p: (
            p["rules"].update(late={"fact": "unavailable"})
            or p["paths"][0]["steps"][0].update(thought={"ref": "late"})
        ),
        lambda p: p["paths"][0].update(initial=[]),
        lambda p: p["paths"][0]["steps"][0].update(effects={"not_initialized": True}),
        lambda p: p["profile"].update(field_names={"completion": "id"}),
        lambda p: p["profile"].update(split_names={"validation": "train"}),
        lambda p: p["tools"]["send_message"]["input"].update(properties=[]),
        lambda p: p["profile"].update(tools_text='[{"name":"different","input_schema":{}}]'),
    ],
)
def test_invalid_contexts_raise_contract_errors(mutation):
    pack = FIXTURES["messenger_config"]()["rule_packs"]["messenger"]
    mutation(pack)
    with pytest.raises(PackError):
        normalize_pack(pack)


def test_exponential_reference_expansion_has_a_work_limit():
    names = {f"r{i}" for i in range(20)}
    compiler = Compiler(set(), names)
    rules = {"r0": compiler.compile("")}
    for index in range(1, 20):
        rules[f"r{index}"] = compiler.compile({"concat": [{"ref": f"r{index - 1}"}] * 2})
    with pytest.raises(ValueError, match="evaluation work"):
        rules["r19"].evaluate(Context({}, rules, random.Random(42)))


def test_variants_are_distinct_and_fail_on_exhaustion():
    config = FIXTURES["inventory_config"](10)
    config["tables"][0]["scenario"]["variants"] = 2
    scenario = DataGenerator(config).scenarios["training"]
    assert scenario.record(0)["request"] != scenario.record(1)["request"]
    config["tables"][0]["scenario"]["variants"] = 3
    with pytest.raises(ValueError, match="compositional capacity"):
        DataGenerator(config).scenarios["training"].record(2)


def test_custom_renderer_schema_field_names_and_split_alias(tmp_path):
    config = FIXTURES["inventory_config"](20)
    profile = config["rule_packs"]["inventory"]["profile"]
    profile.update(
        kind="prompt_completion",
        completion={
            "object": {"result": {"get": {"meta": "target"}, "path": ["final_answer"]}}
        },
        output_schema={
            "type": "object",
            "properties": {"result": {"type": "string"}},
            "required": ["result"],
            "additionalProperties": False,
        },
        field_names={"completion": "complete"},
        split_names={"validation": "val"},
    )
    generator = DataGenerator(config)
    row = generator.preview(2)["training"][0]
    assert "completion" not in row
    assert json.loads(row["complete"])["result"] == row["target"]["final_answer"]
    generator.save(tmp_path)
    assert (tmp_path / "training.val.jsonl").exists()
    assert audit_dataset(tmp_path)["status"] == "passed"


@pytest.mark.parametrize("fixture", ["inventory_config", "messenger_config"])
def test_structured_assistant_matches_completion_and_complete_history(fixture):
    generator = DataGenerator(FIXTURES[fixture](100))
    scenario = generator.scenarios["training"]
    suffix = (
        "<|im_end|>\n"
        if fixture == "messenger_config"
        else scenario.runtime.pack["profile"]["completion_suffix"]
    )
    for index in range(scenario.plan.rows):
        row = scenario.record(index)
        content = row["completion"][: -len(suffix)] if suffix else row["completion"]
        assert row["messages"][-1] == {"role": "assistant", "content": content}
        assert len(row["messages"]) == 3 + 2 * len(row["history"])
        if fixture == "messenger_config":
            target = json.loads(content)
            assert all(
                target[key] == row["target"].get(key) for key in target if key != "thought"
            )


def test_audit_checks_message_target_agreement_independently_of_replay(monkeypatch, tmp_path):
    import zero_data.procedural.runtime as runtime

    original = runtime.render

    def broken_renderer(*args, **kwargs):
        result = original(*args, **kwargs)
        result["messages"][-1]["content"] = result["messages"][-2]["content"]
        return result

    monkeypatch.setattr(runtime, "render", broken_renderer)
    with pytest.raises(AuditFailed, match="Structured messages disagree"):
        DataGenerator(FIXTURES["messenger_config"](100)).save(tmp_path)
    assert not list(tmp_path.iterdir())


def test_list_selection_requires_visible_match_and_all_positions(tmp_path):
    generator = DataGenerator(FIXTURES["messenger_config"](100))
    generator.save(tmp_path)
    report = audit_dataset(tmp_path)
    assert set(report["metrics"]["by_table"]["training"]["list_positions"]["5"]) == {
        "0",
        "1",
        "2",
        "3",
        "4",
    }
    config = FIXTURES["messenger_config"]()
    path = next(p for p in config["rule_packs"]["messenger"]["paths"] if p["id"] == "search")
    path["steps"][0]["selection"]["match"] = {"order": "wrong-order"}
    scenario = DataGenerator(config).scenarios["training"]
    index = next(
        s.start
        for s in scenario.plan.segments
        if scenario.plan.groups[s.group].name == "resolved_action"
    )
    with pytest.raises(ValueError, match="uniquely ground"):
        scenario.record(index)


def test_payload_and_cross_split_leakage_block_publication(tmp_path):
    config = FIXTURES["messenger_config"](100)
    pack = config["rule_packs"]["messenger"]
    pack["quality"]["unique_payloads"] = True
    for path in pack["paths"]:
        if "payload" in path.get("request_facts", {}):
            path["request_facts"]["payload"] = "same constrained payload"
            path["request"] = {"concat": [path["request"], " same constrained payload"]}
    with pytest.raises(AuditFailed, match="payload"):
        DataGenerator(config).save(tmp_path / "payloads")
    assert not list((tmp_path / "payloads").iterdir())
    config = FIXTURES["inventory_config"](10)
    path = config["rule_packs"]["inventory"]["paths"][0]
    path.update(request="Give the fixed result.", request_facts={})
    path["steps"][0]["target"] = {"final_answer": "Fixed result."}
    with pytest.raises(AuditFailed, match="leakage|duplicate"):
        DataGenerator(config).save(tmp_path / "leakage")


def test_messenger_pilot_has_authored_balances_and_even_train(tmp_path):
    generator = DataGenerator(FIXTURES["messenger_pilot_config"]())
    assert generator.scenarios["training"].plan.split_rows == {
        "train": 1152,
        "validation": 144,
        "test": 144,
    }
    generator.save(tmp_path)
    report = audit_dataset(tmp_path)
    assert report["status"] == "passed", report["errors"]
    assert 0.35 <= report["metrics"]["empty_memory_fraction"] <= 0.45
    assert 0.75 <= report["metrics"]["nonliteral_fraction"] <= 0.85


@pytest.mark.parametrize(
    ("quantity", "expected"),
    [
        (1, "одиниця"),
        (2, "одиниці"),
        (5, "одиниць"),
        (11, "одиниць"),
        (14, "одиниць"),
        (21, "одиниця"),
        (63, "одиниці"),
        (111, "одиниць"),
    ],
)
def test_authored_ukrainian_number_agreement(quantity, expected):
    compiler = Compiler({"quantity"}, set())
    node = compiler.compile(FIXTURES["ukrainian_units"]({"slot": "quantity"}))
    assert node.evaluate(Context({"quantity": quantity}, {}, random.Random(42))) == expected


def test_messenger_requests_quote_the_actual_payload_without_language_artifacts():
    generator = DataGenerator(FIXTURES["messenger_pilot_config"]())
    scenario = generator.scenarios["training"]
    for index in range(scenario.plan.rows):
        row = scenario.record(index)
        assert row["request"] == row["request"].strip()
        assert ".»." not in row["request"]
        if row["outcome"] == "tool" and row["target"]["tool"] == "send_message":
            payload = row["target"]["args"]["text"]
            assert f"«{payload}»" in row["request"]
            assert "2026-11-" in payload


def test_large_cartesian_space_varies_leading_identity_dimensions():
    generator = DataGenerator(FIXTURES["messenger_pilot_config"]())
    scenario = generator.scenarios["training"]
    handles = {
        scenario.record(index)["target"]["args"]["recipient"]
        for index in range(scenario.plan.rows)
        if scenario.record(index)["outcome"] == "tool"
        and scenario.record(index)["target"]["tool"] == "send_message"
    }
    assert len({value[:4] for value in handles}) > 100
    assert len({value[1] for value in handles}) > 20


def test_documented_json_schema_is_executable_and_audited(tmp_path):
    doc_path = Path(__file__).parents[1] / "docs/03-architecture/procedural.md"
    if not doc_path.exists():
        doc_path = Path(__file__).parents[1] / "docs/procedural.md"
    documentation = doc_path.read_text()
    config = json.loads(documentation.split("```json\n", 1)[1].split("```", 1)[0])
    generator = DataGenerator(config)
    generator.save(tmp_path)
    assert generator.quality_report["status"] == "passed"
    assert generator.quality_report["metrics"]["audit_index_bytes"] > 0


def test_json_schema_nested_boolean_and_number_equality():
    from zero_data.procedural.json_schema import value_errors

    assert value_errors({"flag": True}, {"const": {"flag": 1}})
    assert not value_errors({"value": 1.0}, {"const": {"value": 1}})


def test_each_table_uses_its_own_authored_ranges(tmp_path):
    config = FIXTURES["inventory_config"](20)
    other = FIXTURES["inventory_config"](20)["rule_packs"]["inventory"]
    other["name"] = "inventory_with_memory"
    other["rules"]["request"] = {
        "concat": ["Second independent contract. ", other["rules"]["request"]]
    }
    other["paths"][0]["memory"] = {"stock": {"slot": "stock"}}
    other["quality"]["ranges"] = {"empty_memory": [0, 0]}
    config["rule_packs"]["inventory"]["quality"]["ranges"] = {"empty_memory": [1, 1]}
    config["rule_packs"]["other"] = other
    config["tables"].append(
        {"name": "other_training", "scenario": {"pack": "other", "families": 20}}
    )
    generator = DataGenerator(config)
    generator.save(tmp_path)
    assert generator.quality_report["status"] == "passed"


def test_snapshot_drift_and_duplicate_json_keys_are_not_hidden(tmp_path):
    DataGenerator(FIXTURES["inventory_config"](20)).save(tmp_path)
    (tmp_path / "rule-packs.json").write_text("{}")
    report = audit_dataset(tmp_path)
    assert report["checks"]["snapshots"]["status"] == "failed"
    path = tmp_path / "training.train.jsonl"
    lines = path.read_text().splitlines()
    lines[0] = '{"id":"duplicated",' + lines[0][1:]
    path.write_text("\n".join(lines) + "\n")
    assert "duplicate JSON key" in str(audit_dataset(tmp_path)["errors"])


@pytest.mark.parametrize("format", ["csv", "json", "sql", "bson"])
def test_other_formats_require_explicit_non_strict_mode(format, tmp_path):
    config = FIXTURES["inventory_config"](10)
    config["format"] = format
    if format == "sql":
        config.pop("splits")
    with pytest.raises(ValueError, match="strict actual-file"):
        DataGenerator(config)
    config["rule_packs"]["inventory"]["quality"]["strict"] = False
    generator = DataGenerator(config)
    generator.save(tmp_path)
    assert generator.quality_report["status"] == "not_checked"


def test_qwen_thought_length_and_no_hidden_dictionaries(schema):
    config = FIXTURES["messenger_config"]()
    config["rule_packs"]["messenger"]["paths"][0]["steps"][0]["thought"] = "x" * 513
    with pytest.raises(ValueError, match="512"):
        DataGenerator(config).scenarios["training"].record(0)
    schema["tables"][0]["fields"] = [
        {"name": "city", "generator": "text", "params": {"semantic_type": "city"}}
    ]
    with pytest.raises(ValueError, match="built-in labels were removed"):
        DataGenerator(schema)
    schema["tables"][0]["fields"] = [{"name": "text", "generator": "text"}]
    rows = DataGenerator(schema).preview(3)["data"]
    assert len(rows) == 3
    assert all(isinstance(row["text"], str) and row["text"].strip() for row in rows)
