"""Versioned rule-pack validation, without HTTP, filesystem access or model calls."""

from __future__ import annotations

import copy
import math
import re
from typing import Any

import orjson

from zero_data.procedural.json_schema import matches_type, validate_schema
from zero_data.procedural.language import Compiler, _literal, dependencies

NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}\Z")
SLOT_TYPES = {"string", "integer", "number", "boolean", "object", "array", "null"}
PACK_KEYS = {
    "version",
    "name",
    "description",
    "slots",
    "rules",
    "paths",
    "tools",
    "profile",
    "quality",
    "provenance",
    "constraints",
    "max_attempts",
    "max_depth",
}
SLOT_KEYS = {
    "type",
    "value",
    "choices",
    "weights",
    "integer",
    "identifier",
    "derive",
    "condition_on",
    "description",
}
PATH_KEYS = {
    "id",
    "family",
    "family_key",
    "bucket",
    "variant_type",
    "weight",
    "request",
    "request_facts",
    "memory",
    "initial",
    "steps",
}
STEP_KEYS = {
    "id",
    "when",
    "target",
    "thought",
    "observation",
    "reveal",
    "effects",
    "terminal",
    "selection",
    "assertions",
    "rejected",
}
PROFILE_KEYS = {
    "kind",
    "system",
    "assistant_prefix",
    "completion_suffix",
    "completion",
    "output_schema",
    "field_names",
    "tools_text",
    "split_names",
    "escape_chatml",
    "escape_html",
}
QUALITY_KEYS = {
    "strict",
    "unique_payloads",
    "unique_masked_payloads",
    "payload_args",
    "max_chars",
    "memory_max_chars",
    "context_tokens",
    "memory_tokens",
    "require_tokenizer",
    "ranges",
    "max_errors",
    "list_positions",
    "identity_args",
    "min_thought_chars",
    "min_distinct_1",
    "min_distinct_2",
    "min_distinct_3",
    "max_shortcut_mi",
    "check_not_found_grounding",
}


class PackError(ValueError):
    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__("; ".join(errors))


def _keys(raw: dict, allowed: set[str], where: str, errors: list[str]) -> None:
    for key in raw:
        if not isinstance(key, str) or key not in allowed:
            errors.append(f"{where}.{key}: unknown setting")


def _name(value: Any) -> bool:
    return isinstance(value, str) and NAME.fullmatch(value) is not None


def _map(value: Any, where: str, errors: list[str], limit: int = 128) -> dict:
    if not isinstance(value, dict) or len(value) > limit or any(not _name(k) for k in value):
        errors.append(f"{where}: expected at most {limit} identifier-named entries")
        return {}
    return value


def _int(value: Any, low: int, high: int) -> bool:
    return type(value) is int and low <= value <= high


def normalize_pack(raw: Any, where: str = "rule_pack") -> dict:
    errors: list[str] = []
    if not isinstance(raw, dict):
        raise PackError([f"{where}: expected a rule-pack object"])
    try:
        pack = copy.deepcopy(raw)
        if len(orjson.dumps(pack)) > 1_500_000:
            raise PackError([f"{where}: rule pack exceeds 1.5 MB"])
    except (RecursionError, TypeError, OverflowError):
        raise PackError([f"{where}: invalid JSON or excessive nesting"]) from None
    _keys(pack, PACK_KEYS, where, errors)
    if type(pack.setdefault("version", 1)) is not int or pack["version"] != 1:
        errors.append(f"{where}.version: expected 1")
    if not _name(pack.get("name")):
        errors.append(f"{where}.name: expected an ASCII identifier")
    if "description" in pack and (
        not isinstance(pack["description"], str) or len(pack["description"]) > 8000
    ):
        errors.append(f"{where}.description: expected text up to 8000 characters")
    if not _int(pack.setdefault("max_attempts", 1), 1, 128):
        errors.append(f"{where}.max_attempts: expected integer in [1, 128]")
    if not _int(pack.setdefault("max_depth", 8), 1, 16):
        errors.append(f"{where}.max_depth: expected integer in [1, 16]")
    slots = _map(pack.setdefault("slots", {}), f"{where}.slots", errors)
    rules = _map(pack.setdefault("rules", {}), f"{where}.rules", errors, 256)
    slot_derived = {}
    for name, slot in slots.items():
        path = f"{where}.slots.{name}"
        if not isinstance(slot, dict):
            errors.append(f"{path}: expected a typed slot")
            continue
        _keys(slot, SLOT_KEYS, path, errors)
        for key in ("value", "choices"):
            if key in slot:
                try:
                    _literal(slot[key], f"{path}.{key}")
                except ValueError as error:
                    errors.append(str(error))
        kind = slot.get("type")
        if not isinstance(kind, str) or kind not in SLOT_TYPES:
            errors.append(f"{path}.type: unsupported slot type")
            continue
        sources = set(slot) & {"value", "choices", "integer", "identifier", "derive"}
        if len(sources) != 1:
            errors.append(f"{path}: choose exactly one producer")
            continue
        if "value" in slot and not matches_type(slot["value"], kind):
            errors.append(f"{path}.value: does not match slot type")
        if "choices" in slot:
            values = slot["choices"]
            if (
                not isinstance(values, list)
                or not 1 <= len(values) <= 1000
                or any(not matches_type(v, kind) for v in values)
            ):
                errors.append(f"{path}.choices: expected 1–1000 correctly typed values")
            else:
                identities = [orjson.dumps(v, option=orjson.OPT_SORT_KEYS) for v in values]
                if len(set(identities)) != len(identities):
                    errors.append(f"{path}.choices: duplicate values reduce semantic capacity")
            weights = slot.get("weights")
            if weights is not None and (
                not isinstance(weights, list)
                or not isinstance(values, list)
                or len(weights) != len(values)
                or any(
                    type(w) not in (int, float) or not math.isfinite(w) or w < 0
                    for w in weights
                )
                or not math.isfinite(sum(weights))
                or sum(weights) <= 0
            ):
                errors.append(
                    f"{path}.weights: expected finite nonnegative choice weights "
                    "with positive sum"
                )
        elif "weights" in slot:
            errors.append(f"{path}.weights: only choices support weights")
        if "integer" in slot:
            bounds = slot["integer"]
            if (
                not isinstance(bounds, dict)
                or set(bounds) != {"min", "max"}
                or kind != "integer"
                or not all(_int(bounds.get(k), -(2**62), 2**62) for k in ("min", "max"))
                or bounds["min"] > bounds["max"]
            ):
                errors.append(
                    f"{path}.integer: integer producer needs signed 62-bit min <= max"
                )
        if "identifier" in slot:
            ident = slot["identifier"]
            if not isinstance(ident, dict) or kind != "string":
                errors.append(f"{path}.identifier: requires string type and settings object")
            else:
                _keys(
                    ident,
                    {"alphabet", "length", "prefix", "suffix"},
                    f"{path}.identifier",
                    errors,
                )
                alphabet = ident.setdefault("alphabet", "abcdefghijklmnopqrstuvwxyz0123456789")
                if (
                    not isinstance(alphabet, str)
                    or not 2 <= len(alphabet) <= 128
                    or len(set(alphabet)) != len(alphabet)
                    or any(c.isspace() or ord(c) < 32 for c in alphabet)
                ):
                    errors.append(
                        f"{path}.identifier.alphabet: expected "
                        "2–128 distinct non-control characters"
                    )
                if not _int(ident.setdefault("length", 8), 1, 32):
                    errors.append(f"{path}.identifier.length: expected 1–32")
                for key in ("prefix", "suffix"):
                    if not isinstance(ident.setdefault(key, ""), str) or len(ident[key]) > 128:
                        errors.append(f"{path}.identifier.{key}: expected short text")
        if "derive" in slot:
            slot_derived[name] = slot["derive"]
        if "condition_on" in slot:
            cond = slot["condition_on"]
            if (
                not isinstance(cond, dict)
                or not {"slot", "cases"} <= set(cond)
                or not isinstance(cond.get("slot"), str)
                or cond["slot"] not in slots
                or cond["slot"] == name
                or not isinstance(cond.get("cases"), dict)
                or not cond["cases"]
            ):
                errors.append(
                    f"{path}.condition_on: expected slot reference and nonempty cases"
                )
            elif "derive" in slot or "value" in slot:
                errors.append(
                    f"{path}.condition_on: only choices/integer/identifier "
                    "slots support condition_on"
                )

    paths = pack.setdefault("paths", [])
    if not isinstance(paths, list) or len(paths) > 128:
        errors.append(f"{where}.paths: expected at most 128 bounded paths")
        paths = []
    state_names: set[str] = set()
    for path in paths:
        if isinstance(path, dict) and isinstance(path.get("initial", {}), dict):
            state_names.update(path.get("initial", {}))
    if any(not isinstance(k, str) for k in state_names):
        errors.append(f"{where}.paths.initial: state names must be identifiers")
    compiler = Compiler(set(slots), set(rules), state_names)
    compiled_rules = {}

    def compile_node(raw_node: Any, location: str):
        try:
            return compiler.compile(raw_node, location)
        except (ValueError, TypeError, OverflowError) as error:
            errors.append(
                str(error)
                if isinstance(error, ValueError)
                else f"{location}: invalid expression"
            )
            return None

    def node_dependencies(node, kind):
        return (
            dependencies(node, compiled_rules, kind)
            if len(compiled_rules) == len(rules)
            else set(getattr(node, kind))
        )

    def check_context(node, location, facts, states, metas):
        if not node:
            return
        for kind, allowed in (("facts", facts), ("states", states), ("metas", metas)):
            missing = node_dependencies(node, kind) - set(allowed)
            if missing:
                errors.append(
                    f"{location}: unavailable {kind} references ({', '.join(sorted(missing))})"
                )

    for name, rule in rules.items():
        node = compile_node(rule, f"{where}.rules.{name}")
        if node:
            compiled_rules[name] = node
    if len(compiled_rules) == len(rules):
        _check_rule_recursion(compiled_rules, f"{where}.rules", errors)
    derived_nodes = {}
    for name, expression in slot_derived.items():
        node = compile_node(expression, f"{where}.slots.{name}.derive")
        if node:
            derived_nodes[name] = node
            if node.facts or node.states or node.metas:
                errors.append(
                    f"{where}.slots.{name}.derive: semantic slots cannot depend on step context"
                )
    if len(compiled_rules) == len(rules):
        derived_graph = {
            name: dependencies(node, compiled_rules) & set(slot_derived)
            for name, node in derived_nodes.items()
        }
        _acyclic(derived_graph, f"{where}.slots", errors)
        for name, node in derived_nodes.items():
            if any(
                dependencies(node, compiled_rules, kind)
                for kind in ("facts", "states", "metas")
            ):
                errors.append(
                    f"{where}.slots.{name}.derive: rule dependencies cannot use step context"
                )

    constraints = pack.setdefault("constraints", [])
    if not isinstance(constraints, list) or len(constraints) > 64:
        errors.append(f"{where}.constraints: expected at most 64 semantic predicates")
    else:
        for i, expression in enumerate(constraints):
            node = compile_node(expression, f"{where}.constraints[{i}]")
            check_context(node, f"{where}.constraints[{i}]", set(), set(), set())

    tools = _map(pack.setdefault("tools", {}), f"{where}.tools", errors, 64)
    for name, tool in tools.items():
        location = f"{where}.tools.{name}"
        if not isinstance(tool, dict):
            errors.append(f"{location}: expected a local contract object")
            continue
        _keys(tool, {"input", "observation", "description", "grounded_args"}, location, errors)
        if "description" in tool and (
            not isinstance(tool["description"], str) or len(tool["description"]) > 8000
        ):
            errors.append(f"{location}.description: expected bounded text")
        if "input" not in tool:
            errors.append(f"{location}.input: required")
        else:
            validate_schema(tool["input"], f"{location}.input", errors)
        if "observation" in tool:
            validate_schema(tool["observation"], f"{location}.observation", errors)
        grounded = tool.setdefault("grounded_args", [])
        if not isinstance(grounded, list) or any(not isinstance(k, str) for k in grounded):
            errors.append(f"{location}.grounded_args: expected argument names")
        elif isinstance(tool.get("input"), dict) and isinstance(
            tool["input"].get("properties"), dict
        ):
            if any(key not in tool["input"]["properties"] for key in grounded):
                errors.append(f"{location}.grounded_args: name declared input properties")

    seen_paths: set[str] = set()
    groups = {}
    for index, path in enumerate(paths):
        location = f"{where}.paths[{index}]"
        if not isinstance(path, dict):
            errors.append(f"{location}: expected a path object")
            continue
        _keys(path, PATH_KEYS, location, errors)
        for key in ("id", "family", "bucket"):
            if not _name(path.get(key)):
                errors.append(f"{location}.{key}: expected an identifier")
        if isinstance(path.get("id"), str):
            if path["id"] in seen_paths:
                errors.append(f"{location}.id: duplicate path")
            seen_paths.add(path["id"])
        family_key = path.get("family_key")
        if (
            not isinstance(family_key, list)
            or not family_key
            or any(
                not isinstance(k, str)
                or k not in slots
                or not isinstance(slots.get(k), dict)
                or "derive" in slots.get(k, {})
                or "value" in slots.get(k, {})
                or "weights" in slots.get(k, {})
                for k in family_key
            )
            or len(set(family_key)) != len(family_key)
        ):
            errors.append(
                f"{location}.family_key: name distinct finite nonconstant "
                "input slots without weights"
            )
        if (
            type(path.setdefault("weight", 1)) not in (int, float)
            or not math.isfinite(path["weight"])
            or path["weight"] <= 0
        ):
            errors.append(f"{location}.weight: expected a finite positive family weight")
        if not _name(path.setdefault("variant_type", "compositional")):
            errors.append(f"{location}.variant_type: expected an identifier")
        group = path.get("family")
        if isinstance(group, str):
            identity = (family_key, path["weight"])
            if group in groups and groups[group] != identity:
                errors.append(
                    f"{location}.family: related paths must share family_key and weight"
                )
            groups[group] = identity
        request = compile_node(path.get("request"), f"{location}.request")
        if "request" not in path:
            errors.append(f"{location}.request: required")
        visible: set[str] = set()
        for key in ("request_facts", "memory", "initial"):
            values = _map(path.setdefault(key, {}), f"{location}.{key}", errors)
            for name, expression in values.items():
                node = compile_node(expression, f"{location}.{key}.{name}")
                check_context(
                    node,
                    f"{location}.{key}.{name}",
                    set(),
                    set(),
                    {"index", "variant", "family_id", "scenario_id", "tools"},
                )
            if key != "initial":
                visible.update(values)
        local_states = (
            set(path.get("initial", {})) if isinstance(path.get("initial"), dict) else set()
        )
        initial_metas = {"index", "variant", "family_id", "scenario_id", "tools"}
        check_context(request, f"{location}.request", visible, local_states, initial_metas)
        steps = path.get("steps")
        if not isinstance(steps, list) or not 1 <= len(steps) <= 32:
            errors.append(f"{location}.steps: expected 1–32 assistant steps")
            continue
        seen_steps: set[str] = set()
        for step_index, step in enumerate(steps):
            step_location = f"{location}.steps[{step_index}]"
            if not isinstance(step, dict):
                errors.append(f"{step_location}: expected a step object")
                continue
            _keys(step, STEP_KEYS, step_location, errors)
            if not _name(step.get("id")) or step.get("id") in seen_steps:
                errors.append(f"{step_location}.id: expected a unique identifier")
            else:
                seen_steps.add(step["id"])
            terminal = step.setdefault("terminal", step_index == len(steps) - 1)
            if type(terminal) is not bool or terminal != (step_index == len(steps) - 1):
                errors.append(f"{step_location}.terminal: only the last step must be terminal")
            target = step.get("target")
            if not isinstance(target, dict) or set(target) not in (
                {"tool", "args"},
                {"final_answer"},
                {"clarification"},
            ):
                errors.append(
                    f"{step_location}.target: exactly tool+args, final_answer or clarification"
                )
            else:
                if terminal and "tool" in target or not terminal and "tool" not in target:
                    errors.append(
                        f"{step_location}.target: tool steps continue; "
                        "final/clarification steps terminate"
                    )
                for key, expression in target.items():
                    node = compile_node(expression, f"{step_location}.target.{key}")
                    check_context(
                        node,
                        f"{step_location}.target.{key}",
                        visible,
                        local_states,
                        initial_metas,
                    )
                if isinstance(target.get("tool"), str) and target["tool"] not in tools:
                    errors.append(f"{step_location}.target.tool: missing local contract")
            for key in ("when", "thought", "observation", "rejected"):
                if key in step:
                    if key == "rejected" and not terminal:
                        errors.append(
                            f"{step_location}.rejected: only allowed on terminal steps"
                        )
                    node = compile_node(step[key], f"{step_location}.{key}")
                    check_context(
                        node,
                        f"{step_location}.{key}",
                        visible,
                        local_states,
                        initial_metas | ({"target"} if key == "observation" else set()),
                    )
                    if (
                        key == "when"
                        and node
                        and node.kind == "literal"
                        and node.data is not True
                    ):
                        errors.append(
                            f"{step_location}.when: unreachable precondition; "
                            "constant guard must be true"
                        )
            if not terminal and "observation" not in step:
                errors.append(
                    f"{step_location}.observation: every tool call requires a realistic result"
                )
            if terminal and ("observation" in step or step.get("reveal")):
                errors.append(
                    f"{step_location}: terminal outputs cannot "
                    "fabricate a following observation"
                )
            for key in ("effects", "reveal"):
                values = _map(step.setdefault(key, {}), f"{step_location}.{key}", errors)
                for name, expression in values.items():
                    node = compile_node(expression, f"{step_location}.{key}.{name}")
                    if key == "effects" and name not in local_states:
                        errors.append(
                            f"{step_location}.effects.{name}: "
                            "initialize state before changing it"
                        )
                    check_context(
                        node,
                        f"{step_location}.{key}.{name}",
                        visible,
                        local_states,
                        initial_metas | ({"target", "observation"} if not terminal else set()),
                    )
                    if key == "effects":
                        origin = (
                            path["initial"].get(name)
                            if isinstance(path.get("initial"), dict)
                            else None
                        )
                        if isinstance(origin, (str, int, float, bool)) or origin is None:
                            if (
                                node
                                and node.kind == "literal"
                                and type(node.data) is not type(origin)
                            ):
                                errors.append(
                                    f"{step_location}.effects.{name}: state type changes"
                                )
            assertions = step.setdefault("assertions", [])
            if not isinstance(assertions, list) or len(assertions) > 32:
                errors.append(
                    f"{step_location}.assertions: expected at most 32 state/result predicates"
                )
            else:
                for i, expression in enumerate(assertions):
                    node = compile_node(expression, f"{step_location}.assertions[{i}]")
                    revealed = (
                        set(step["reveal"]) if isinstance(step.get("reveal"), dict) else set()
                    )
                    check_context(
                        node,
                        f"{step_location}.assertions[{i}]",
                        visible | revealed,
                        local_states,
                        initial_metas
                        | ({"target", "observation"} if not terminal else {"target"}),
                    )
            if isinstance(step.get("reveal"), dict):
                visible.update(step["reveal"])
            selection = step.get("selection")
            if selection is not None:
                if not isinstance(selection, dict) or set(selection) != {
                    "items",
                    "identity",
                    "fact",
                    "match",
                }:
                    errors.append(
                        f"{step_location}.selection: expected items, identity, "
                        "fact and visible match criteria"
                    )
                elif (
                    not isinstance(selection["fact"], str)
                    or not isinstance(step.get("reveal"), dict)
                    or selection["fact"] not in step["reveal"]
                ):
                    errors.append(
                        f"{step_location}.selection.fact: must be revealed from this list"
                    )
                else:
                    for key in ("items", "identity"):
                        if (
                            not isinstance(selection[key], list)
                            or not 1 <= len(selection[key]) <= 16
                            or any(not isinstance(k, str) for k in selection[key])
                        ):
                            errors.append(
                                f"{step_location}.selection.{key}: "
                                "expected named attribute path"
                            )
                    match = _map(selection["match"], f"{step_location}.selection.match", errors)
                    if not match:
                        errors.append(
                            f"{step_location}.selection.match: "
                            "at least one visible discriminator is required"
                        )
                    for name, expression in match.items():
                        node = compile_node(
                            expression, f"{step_location}.selection.match.{name}"
                        )
                        revealed = (
                            set(step["reveal"])
                            if isinstance(step.get("reveal"), dict)
                            else set()
                        )
                        check_context(
                            node,
                            f"{step_location}.selection.match.{name}",
                            visible - revealed,
                            set(),
                            set(),
                        )
                        if node and node_dependencies(node, "slots"):
                            errors.append(
                                f"{step_location}.selection.match.{name}: "
                                "match from visible facts, not hidden slots"
                            )

    profile = pack.setdefault("profile", {})
    if not isinstance(profile, dict):
        errors.append(f"{where}.profile: expected an output profile")
    else:
        _keys(profile, PROFILE_KEYS, f"{where}.profile", errors)
        if profile.setdefault("kind", "messages") not in (
            "messages",
            "prompt_completion",
            "qwen-react",
            "pretraining",
            "alpaca",
            "sharegpt",
            "dpo",
        ):
            errors.append(
                f"{where}.profile.kind: expected messages, prompt_completion, qwen-react, "
                "pretraining, alpaca, sharegpt or dpo"
            )
        for esc_key, esc_def in (("escape_chatml", True), ("escape_html", False)):
            if type(profile.setdefault(esc_key, esc_def)) is not bool:
                errors.append(f"{where}.profile.{esc_key}: expected a boolean")
        node = compile_node(profile.setdefault("system", ""), f"{where}.profile.system")
        if node and (node.slots or node.facts or node.states or node.metas - {"tools"}):
            errors.append(
                f"{where}.profile.system: only static text/rules and meta.tools are permitted"
            )
        if (
            node
            and len(compiled_rules) == len(rules)
            and (
                dependencies(node, compiled_rules)
                or dependencies(node, compiled_rules, "facts")
                or dependencies(node, compiled_rules, "states")
                or dependencies(node, compiled_rules, "metas") - {"tools"}
            )
        ):
            errors.append(f"{where}.profile.system: referenced rules must also be static")
        for key in ("assistant_prefix", "completion_suffix"):
            if not isinstance(profile.setdefault(key, ""), str) or len(profile[key]) > 8000:
                errors.append(f"{where}.profile.{key}: expected text up to 8000 characters")
        if "tools_text" in profile and (
            not isinstance(profile["tools_text"], str) or len(profile["tools_text"]) > 100_000
        ):
            errors.append(
                f"{where}.profile.tools_text: expected a bounded local descriptor snapshot"
            )
        elif "tools_text" in profile:
            try:
                descriptors = orjson.loads(profile["tools_text"])
                if not isinstance(descriptors, list) or len(descriptors) != len(tools):
                    raise ValueError()
                observed = {}
                for descriptor in descriptors:
                    if not isinstance(descriptor, dict) or descriptor.get("name") in observed:
                        raise ValueError()
                    schema = descriptor.get(
                        "input_schema",
                        descriptor.get("inputSchema", descriptor.get("parameters")),
                    )
                    observed[descriptor["name"]] = schema
                if observed != {
                    name: tool.get("input")
                    for name, tool in tools.items()
                    if isinstance(tool, dict)
                }:
                    raise ValueError()
            except (ValueError, KeyError, TypeError):
                errors.append(
                    f"{where}.profile.tools_text: local descriptor names/input schemas "
                    "drift from tools contracts"
                )
        if "completion" in profile:
            if profile.get("kind") == "qwen-react":
                errors.append(
                    f"{where}.profile.completion: qwen-react has a fixed five-key renderer"
                )
            node = compile_node(profile["completion"], f"{where}.profile.completion")
            if node and (node_dependencies(node, "slots") or node_dependencies(node, "states")):
                errors.append(
                    f"{where}.profile.completion: use visible facts or meta.target, "
                    "not hidden slots/state"
                )
            check_context(
                node,
                f"{where}.profile.completion",
                node_dependencies(node, "facts") if node else set(),
                set(),
                {"target", "tools"},
            )
        if "output_schema" in profile:
            validate_schema(profile["output_schema"], f"{where}.profile.output_schema", errors)
        names = profile.setdefault("field_names", {})
        if not isinstance(names, dict) or any(
            k not in {"prompt", "completion", "messages"} or not _name(v)
            for k, v in names.items()
        ):
            errors.append(
                f"{where}.profile.field_names: rename prompt, completion "
                "or messages with identifiers"
            )
        else:
            from zero_data.procedural.plan import RECORD_FIELDS

            final_names = [names.get(k, k) for k in RECORD_FIELDS]
            if len(set(final_names)) != len(final_names):
                errors.append(
                    f"{where}.profile.field_names: output field names must remain distinct"
                )

        split_names = profile.setdefault("split_names", {})
        if not isinstance(split_names, dict) or any(
            k not in {"train", "validation", "test"} or not _name(v)
            for k, v in split_names.items()
        ):
            errors.append(
                f"{where}.profile.split_names: rename logical train/validation/test "
                "with identifiers"
            )
        elif len({split_names.get(k, k) for k in ("all", "train", "validation", "test")}) != 4:
            errors.append(f"{where}.profile.split_names: split names must remain distinct")

    quality = pack.setdefault("quality", {})
    if not isinstance(quality, dict):
        errors.append(f"{where}.quality: expected audit settings")
    else:
        _keys(quality, QUALITY_KEYS, f"{where}.quality", errors)
        for key, default in (
            ("strict", True),
            ("unique_payloads", False),
            ("unique_masked_payloads", False),
            ("require_tokenizer", False),
            ("check_not_found_grounding", False),
        ):
            if type(quality.setdefault(key, default)) is not bool:
                errors.append(f"{where}.quality.{key}: expected a boolean")
        for key, default, low, high in (
            ("max_chars", 32000, 1, 100000),
            ("memory_max_chars", 2000, 1, 32000),
            ("context_tokens", 4096, 1, 1_000_000),
            ("memory_tokens", 64, 1, 100000),
            ("max_errors", 50, 1, 1000),
            ("min_thought_chars", 0, 0, 512),
        ):
            if not _int(quality.setdefault(key, default), low, high):
                errors.append(f"{where}.quality.{key}: expected integer in [{low}, {high}]")
        for frac_key in (
            "min_distinct_1",
            "min_distinct_2",
            "min_distinct_3",
            "max_shortcut_mi",
        ):
            if frac_key in quality:
                fv = quality[frac_key]
                if type(fv) not in (int, float) or not math.isfinite(fv) or not 0 <= fv <= 1:
                    errors.append(f"{where}.quality.{frac_key}: expected fraction in [0, 1]")
        payloads = quality.setdefault("payload_args", [])
        if (
            not isinstance(payloads, list)
            or any(not isinstance(k, str) for k in payloads)
            or quality.get("unique_payloads")
            and not payloads
        ):
            errors.append(
                f"{where}.quality.payload_args: name payload arguments for uniqueness auditing"
            )
        identity_args = quality.setdefault("identity_args", [])
        if not isinstance(identity_args, list) or any(
            not isinstance(k, str) for k in identity_args
        ):
            errors.append(
                f"{where}.quality.identity_args: name grounded identity arguments "
                "for nonliteral metrics"
            )
        ranges = quality.setdefault("ranges", {})
        if not isinstance(ranges, dict) or set(ranges) - {"empty_memory", "nonliteral"}:
            errors.append(
                f"{where}.quality.ranges: supported metrics are empty_memory and nonliteral"
            )
        else:
            for metric, bounds in ranges.items():
                if (
                    not isinstance(bounds, list)
                    or len(bounds) != 2
                    or any(type(v) not in (int, float) or not 0 <= v <= 1 for v in bounds)
                    or bounds[0] > bounds[1]
                ):
                    errors.append(
                        f"{where}.quality.ranges.{metric}: expected [min, max] fractions"
                    )
        if quality.setdefault("list_positions", "report") not in {"report", "all"}:
            errors.append(f"{where}.quality.list_positions: expected report or all")
    provenance = pack.setdefault("provenance", {})
    if not isinstance(provenance, dict) or len(provenance) > 32:
        errors.append(
            f"{where}.provenance: expected a small user-provided local snapshot description"
        )
    else:
        try:
            _literal(provenance, f"{where}.provenance")
        except ValueError as error:
            errors.append(str(error))
    if errors:
        raise PackError(errors[:128])
    return pack


def _has_terminating_guard(node: Any) -> bool:
    """Return True if the node contains a branching/fallback construct that can terminate."""
    if node.kind in {"choose", "if", "optional", "markov"}:
        return True
    if node.kind == "ref" and node.children:
        return True
    return any(_has_terminating_guard(child) for child in node.children)


def _in_cycle(start: str, graph: dict[str, set[str]]) -> bool:
    seen: set[str] = set()
    stack = list(graph.get(start, ()))
    while stack:
        node = stack.pop()
        if node == start:
            return True
        if node not in seen:
            seen.add(node)
            stack.extend(graph.get(node, ()))
    return False


def _check_rule_recursion(
    compiled_rules: dict[str, Any], where: str, errors: list[str]
) -> None:
    """Allow depth-bounded recursive PCFG rules if cyclic rules have a terminating branch."""
    graph = {name: set(node.rules) for name, node in compiled_rules.items()}
    for name in graph:
        if _in_cycle(name, graph) and not _has_terminating_guard(compiled_rules[name]):
            errors.append(
                f"{where}.{name}: unguarded recursive rule cycle; add choose/if/fallback"
            )
            return


def _acyclic(graph: dict[str, set[str]], where: str, errors: list[str]) -> None:
    pending = {name: set(deps) for name, deps in graph.items()}
    while pending:
        ready = [name for name, deps in pending.items() if not deps]
        if not ready:
            errors.append(
                f"{where}: dependency/reference cycle; recursive rules are not supported"
            )
            return
        for name in ready:
            del pending[name]
        for deps in pending.values():
            deps.difference_update(ready)
