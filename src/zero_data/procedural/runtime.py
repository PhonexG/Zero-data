"""Compiled offline realization of typed semantics and complete grounded trajectories."""

from __future__ import annotations

import copy
import hashlib
import random
import re
from collections import OrderedDict
from typing import Any

import orjson

from zero_data.generators import stable_seed
from zero_data.procedural.contract import normalize_pack
from zero_data.procedural.json_schema import json_equal, matches_type, value_errors
from zero_data.procedural.language import Compiler, Context, Node, dependencies
from zero_data.procedural.plan import Address, ScenarioPlan, capacity, finite_value
from zero_data.procedural.renderer import completion_object, export_record, render


def _copy_if_mutable(value: Any) -> Any:
    return copy.deepcopy(value) if isinstance(value, (dict, list)) else value


def _hash(*parts: Any) -> str:
    return hashlib.sha256(orjson.dumps(parts)).hexdigest()[:32]


def contains_fact(content: Any, value: Any) -> bool:
    if json_equal(content, value):
        return True
    if (
        isinstance(content, str)
        and isinstance(value, (str, int, float))
        and type(value) is not bool
    ):
        text = str(value)
        if not text:
            return False
        left = r"(?<!\w)" if text[0].isalnum() or text[0] == "_" else ""
        right = r"(?!\w)" if text[-1].isalnum() or text[-1] == "_" else ""
        return re.search(left + re.escape(text) + right, content) is not None
    if isinstance(content, dict):
        return any(contains_fact(v, value) for v in content.values())
    if isinstance(content, list):
        return any(contains_fact(v, value) for v in content)
    return False


class PackRuntime:
    def __init__(self, pack: dict, seed: int):
        self.pack, self.seed = normalize_pack(pack), seed
        canonical = orjson.dumps(self.pack, option=orjson.OPT_SORT_KEYS)
        self.digest = hashlib.sha256(canonical).hexdigest()
        states = {key for path in self.pack["paths"] for key in path["initial"]}
        self.compiler = Compiler(set(self.pack["slots"]), set(self.pack["rules"]), states)
        self.rules = {
            name: self.compiler.compile(expression, f"rules.{name}")
            for name, expression in self.pack["rules"].items()
        }
        self.derived = {
            name: self.compiler.compile(slot["derive"], f"slots.{name}.derive")
            for name, slot in self.pack["slots"].items()
            if "derive" in slot
        }
        pending = set(self.derived)
        self.derived_order = []
        while pending:
            ready = sorted(
                name
                for name in pending
                if not (dependencies(self.derived[name], self.rules) & pending)
            )
            if not ready:
                raise ValueError("derived slots: cyclic semantic dependency")
            self.derived_order.extend(ready)
            pending.difference_update(ready)
        self.system_node = self.compiler.compile(
            self.pack["profile"]["system"], "profile.system"
        )
        self.system = self.system_node.evaluate(
            Context({}, self.rules, random.Random(seed), meta={"tools": self.tools_text()})
        )
        if not isinstance(self.system, str):
            raise ValueError("profile.system: must render text")
        self.output_node = (
            self.compiler.compile(self.pack["profile"]["completion"], "profile.completion")
            if "completion" in self.pack["profile"]
            else None
        )
        self.constraints = [
            self.compiler.compile(v, f"constraints[{i}]")
            for i, v in enumerate(self.pack["constraints"])
        ]

    def tools_text(self) -> str:
        if "tools_text" in self.pack["profile"]:
            return self.pack["profile"]["tools_text"]
        return orjson.dumps(
            [
                {
                    "name": name,
                    "input_schema": tool["input"],
                    **({"description": tool["description"]} if "description" in tool else {}),
                }
                for name, tool in self.pack["tools"].items()
            ]
        ).decode()

    def slots(self, identity: Any, bindings: dict | None = None) -> dict:
        if bindings and (set(bindings) - set(self.pack["slots"])):
            raise ValueError("grammar.bindings: unknown slot")
        max_attempts = self.pack.get("max_attempts", 1)
        max_depth = self.pack.get("max_depth", 8)
        non_derived = [
            (name, slot) for name, slot in self.pack["slots"].items() if "derive" not in slot
        ]
        ordered_slots = sorted(
            non_derived, key=lambda item: 1 if "condition_on" in item[1] else 0
        )
        last_failed_index = 0
        for attempt in range(max_attempts):
            seed_parts = (
                (self.seed, self.digest, "semantics", identity)
                if attempt == 0
                else (self.seed, self.digest, "semantics", identity, attempt)
            )
            rng = random.Random(stable_seed(*seed_parts))
            result = {k: _copy_if_mutable(v) for k, v in (bindings or {}).items()}
            for name, slot in ordered_slots:
                if name in result:
                    if not matches_type(result[name], slot["type"]):
                        raise ValueError(f"bindings.{name}: incompatible slot type")
                    continue
                eff = slot
                if "condition_on" in slot:
                    cond = slot["condition_on"]
                    ref_val = str(result.get(cond["slot"], ""))
                    ov = cond["cases"].get(ref_val, cond.get("default"))
                    if ov:
                        eff = {**slot, **ov}
                if "weights" in eff:
                    result[name] = _copy_if_mutable(
                        rng.choices(eff["choices"], eff["weights"], k=1)[0]
                    )
                else:
                    result[name] = _copy_if_mutable(
                        finite_value(eff, rng.randrange(capacity(eff)))
                    )
            context = Context(result, self.rules, rng, max_depth=max_depth)
            for name in self.derived_order:
                if name not in result:
                    result[name] = self.derived[name].evaluate(context)
                if not matches_type(result[name], self.pack["slots"][name]["type"]):
                    raise ValueError(
                        f"slots.{name}.derive: result does not match declared type"
                    )
            failed = False
            for index, node in enumerate(self.constraints):
                if node.evaluate(context) is not True:
                    last_failed_index = index
                    failed = True
                    break
            if not failed:
                return result
        raise ValueError(
            f"constraints[{last_failed_index}]: incompatible semantic slots; "
            "narrow producers/family keys (no unbounded rejection sampling)"
        )

    def grammar(self, rule: str, index: int, bindings: dict | None = None) -> str:
        if rule not in self.rules:
            raise ValueError("grammar.rule: unknown rule")
        context = Context(
            self.slots(index, bindings),
            self.rules,
            random.Random(stable_seed(self.seed, self.digest, "grammar", index)),
            max_depth=self.pack.get("max_depth", 8),
            meta={"index": index, "variant": 0},
        )
        value = self.rules[rule].evaluate(context)
        if not isinstance(value, str) or len(value) > self.pack["quality"]["max_chars"]:
            raise ValueError("grammar: rule must render bounded text")
        return value

    def semantic_inputs(self, node: Node) -> set[str]:
        used = dependencies(node, self.rules)
        pending = list(used)
        while pending:
            name = pending.pop()
            if name in self.derived:
                added = dependencies(self.derived[name], self.rules) - used
                used.update(added)
                pending.extend(added)
        return used


class ScenarioRuntime:
    def __init__(self, runtime: PackRuntime, settings: dict, splits: dict | None = None):
        self.runtime = runtime
        self.plan = ScenarioPlan(runtime.pack, settings, runtime.seed, splits)
        self.cache: OrderedDict[tuple, list[dict]] = OrderedDict()
        self.surfaces: OrderedDict[tuple, dict] = OrderedDict()
        self.paths = {}
        for path in runtime.pack["paths"]:
            expressions = {}
            for key in ("request", "request_facts", "memory", "initial"):
                expressions[key] = (
                    runtime.compiler.compile(path[key], f"paths.{path['id']}.{key}")
                    if key == "request"
                    else {
                        name: runtime.compiler.compile(
                            value, f"paths.{path['id']}.{key}.{name}"
                        )
                        for name, value in path[key].items()
                    }
                )
            expressions["steps"] = []
            for step in path["steps"]:
                expressions["steps"].append(
                    {
                        **step,
                        "target": {
                            name: runtime.compiler.compile(
                                value, f"paths.{path['id']}.steps.{step['id']}.target.{name}"
                            )
                            for name, value in step["target"].items()
                        },
                        "thought": runtime.compiler.compile(
                            step.get("thought", ""),
                            f"paths.{path['id']}.steps.{step['id']}.thought",
                        ),
                        "when": runtime.compiler.compile(
                            step.get("when", True),
                            f"paths.{path['id']}.steps.{step['id']}.when",
                        ),
                        "observation": runtime.compiler.compile(
                            step["observation"],
                            f"paths.{path['id']}.steps.{step['id']}.observation",
                        )
                        if "observation" in step
                        else None,
                        "reveal": {
                            name: runtime.compiler.compile(
                                value, f"paths.{path['id']}.steps.{step['id']}.reveal.{name}"
                            )
                            for name, value in step["reveal"].items()
                        },
                        "effects": {
                            name: runtime.compiler.compile(
                                value, f"paths.{path['id']}.steps.{step['id']}.effects.{name}"
                            )
                            for name, value in step["effects"].items()
                        },
                        "assertions": [
                            runtime.compiler.compile(
                                v, f"paths.{path['id']}.steps.{step['id']}.assertions[{i}]"
                            )
                            for i, v in enumerate(step["assertions"])
                        ],
                        "rejected": runtime.compiler.compile(
                            step["rejected"],
                            f"paths.{path['id']}.steps.{step['id']}.rejected",
                        )
                        if "rejected" in step
                        else None,
                    }
                )
            for compiled_step, source_step in zip(
                expressions["steps"], path["steps"], strict=True
            ):
                compiled_step["selection_match"] = {
                    name: runtime.compiler.compile(
                        v,
                        f"paths.{path['id']}.steps.{source_step['id']}.selection.match.{name}",
                    )
                    for name, v in source_step.get("selection", {}).get("match", {}).items()
                }
            self.paths[path["id"]] = expressions

    def _trajectory(self, address: Address) -> list[dict]:
        runtime, path = self.runtime, address.path
        family_id = f"{path['family']}-{address.family_index:010d}-{runtime.digest[:8]}"
        scenario_id = _hash(
            runtime.digest, runtime.seed, family_id, path["id"], address.variant
        )
        slots = runtime.slots(
            (path["family"], address.family_index), self.plan.key_values(address)
        )
        context = Context(
            slots,
            runtime.rules,
            random.Random(stable_seed(runtime.seed, runtime.digest, scenario_id)),
            max_depth=runtime.pack.get("max_depth", 8),
            meta={
                "index": address.family_index,
                "variant": address.variant,
                "family_id": family_id,
                "scenario_id": scenario_id,
                "tools": runtime.tools_text(),
            },
            variation=address.variant,
            variation_seed=stable_seed(
                runtime.seed, runtime.digest, family_id, path["id"], "surface"
            ),
        )
        compiled = self.paths[path["id"]]
        context.state.update(
            {name: node.evaluate(context) for name, node in compiled["initial"].items()}
        )
        state_types = {name: type(value) for name, value in context.state.items()}
        request_facts = {
            name: node.evaluate(context) for name, node in compiled["request_facts"].items()
        }
        memory = {name: node.evaluate(context) for name, node in compiled["memory"].items()}
        for name in request_facts.keys() & memory.keys():
            if not json_equal(request_facts[name], memory[name]):
                raise ValueError(
                    f"paths.{path['id']}: request and memory disagree on fact {name}"
                )
        context.facts.update(request_facts)
        context.facts.update(memory)
        request = compiled["request"].evaluate(context)
        if not isinstance(request, str) or not request:
            raise ValueError(f"paths.{path['id']}.request: must render nonempty text")
        for name, value in request_facts.items():
            if not contains_fact(request, value):
                raise ValueError(
                    f"paths.{path['id']}.request_facts.{name}: "
                    "fact is not in the rendered request"
                )
        context.meta["request"] = request
        origins = {name: "request" for name in request_facts} | {
            name: "memory" for name in memory
        }
        history, records = [], []
        quality = runtime.pack["quality"]
        if len(orjson.dumps(memory).decode()) > quality["memory_max_chars"]:
            raise ValueError("scenario.memory: exceeds character budget")
        for step_index, step in enumerate(compiled["steps"]):
            if step["when"].evaluate(context) is not True:
                raise ValueError(
                    f"paths.{path['id']}.steps.{step['id']}: transition precondition failed"
                )
            state_before = copy.deepcopy(context.state)
            visible = copy.deepcopy(context.facts)
            target, grounding = self._target(step, context)
            thought, reads = self._evaluate(step["thought"], context)
            if not isinstance(thought, str) or len(thought) > 512:
                raise ValueError("scenario.thought: expected text up to 512 characters")
            self._visible_expression("thought", reads, context)
            outcome = (
                "tool"
                if "tool" in target
                else "clarification"
                if "clarification" in target
                else "final_answer"
            )
            if outcome != "tool" and (
                not isinstance(target[outcome], str) or not target[outcome]
            ):
                raise ValueError(f"scenario.{outcome}: expected nonempty text")
            context.meta["target"] = target
            output = runtime.output_node.evaluate(context) if runtime.output_node else None
            if "output_schema" in runtime.pack["profile"]:
                output_value = (
                    output
                    if runtime.output_node
                    else completion_object(target, thought)
                    if runtime.pack["profile"]["kind"] == "qwen-react"
                    else target
                    if "tool" in target
                    else target[outcome]
                )
                errors = value_errors(
                    output_value, runtime.pack["profile"]["output_schema"], "profile.output"
                )
                if errors:
                    raise ValueError("; ".join(errors))
            rejected_val = None
            if step.get("rejected") is not None:
                rejected_val, rej_reads = self._evaluate(step["rejected"], context)
                self._visible_expression("rejected", rej_reads, context)
            rendered = render(
                runtime.pack["profile"],
                runtime.system,
                request,
                memory,
                history,
                target,
                thought,
                output,
                rejected=rejected_val,
            )
            if len(rendered["text"]) > quality["max_chars"]:
                raise ValueError(
                    "scenario.text: exceeds character budget; do not truncate a trajectory"
                )
            record = {
                "id": _hash(scenario_id, step_index),
                "scenario_id": scenario_id,
                "family_id": family_id,
                "bucket": path["bucket"],
                "variant_type": path["variant_type"],
                "outcome": outcome,
                **{
                    k: rendered[k]
                    for k in ("prompt", "completion", "text", "assistant_prefix_end_char")
                },
                **{
                    k: rendered[k]
                    for k in (
                        "instruction",
                        "input",
                        "output",
                        "conversations",
                        "chosen",
                        "rejected",
                    )
                    if k in rendered
                },
                "target": target,
                "split": address.split,
                "request": request,
                "facts": visible,
                "history": copy.deepcopy(history),
                "provenance": {
                    "pack_sha256": runtime.digest,
                    "group": path["family"],
                    "family_index": address.family_index,
                    "path": path["id"],
                    "variant": address.variant,
                    "step": step_index,
                    "steps": len(compiled["steps"]),
                    "state_before": state_before,
                    "fact_origins": dict(origins),
                    "memory": memory,
                    "grounding": grounding,
                    "nonliteral": any(
                        item["nonliteral"]
                        for key, item in grounding.items()
                        if not quality["identity_args"] or key in quality["identity_args"]
                    ),
                    "identity_grounded": bool(grounding)
                    if not quality["identity_args"]
                    else any(key in grounding for key in quality["identity_args"]),
                    "semantic_key": self.plan.key_values(address),
                },
                "messages": rendered["messages"],
            }
            records.append(record)
            if outcome == "tool":
                context.meta["target"] = target
                observation = step["observation"].evaluate(context)
                context.meta["observation"] = observation
                contract = runtime.pack["tools"][target["tool"]]
                if "observation" in contract:
                    errors = value_errors(observation, contract["observation"], "observation")
                    if errors:
                        raise ValueError("; ".join(errors))
                reveals = {
                    name: node.evaluate(context) for name, node in step["reveal"].items()
                }
                for name, value in reveals.items():
                    if not contains_fact(observation, value):
                        raise ValueError(
                            f"steps.{step['id']}.reveal.{name}: "
                            "fact is absent from actual observation"
                        )
                if step.get("selection"):
                    selection = step["selection"]
                    items = self._attribute(observation, selection["items"])
                    if not isinstance(items, list) or not items:
                        raise ValueError(
                            "selection.items: expected a nonempty observation list"
                        )
                    identity = reveals[selection["fact"]]
                    positions = [
                        i
                        for i, item in enumerate(items)
                        if json_equal(self._attribute(item, selection["identity"]), identity)
                    ]
                    if len(positions) != 1:
                        raise ValueError(
                            "selection: revealed identity must match exactly one observed item"
                        )
                    criteria = {
                        name: node.evaluate(context)
                        for name, node in step["selection_match"].items()
                    }
                    matches = [
                        i
                        for i, item in enumerate(items)
                        if all(
                            json_equal(self._attribute(item, [name]), value)
                            for name, value in criteria.items()
                        )
                    ]
                    if matches != positions:
                        raise ValueError(
                            "selection: visible criteria do not uniquely ground the "
                            "selected identity; clarify ambiguous/absent matches"
                        )
                    record["provenance"]["selection"] = {
                        "position": positions[0],
                        "items": len(items),
                        "fact": selection["fact"],
                    }
                history.append(
                    {
                        "target": target,
                        "thought": thought,
                        "observation": observation,
                        **({"output": output} if runtime.output_node else {}),
                    }
                )
                context.facts.update(reveals)
                origins.update({name: f"observation:{step_index}" for name in reveals})
            effects = {name: node.evaluate(context) for name, node in step["effects"].items()}
            for name, value in effects.items():
                if type(value) is not state_types.get(name):
                    raise ValueError(f"effects.{name}: state type changes")
            context.state.update(effects)
            for i, node in enumerate(step["assertions"]):
                if node.evaluate(context) is not True:
                    raise ValueError(
                        f"steps.{step['id']}.assertions[{i}]: "
                        "observation/state invariant failed"
                    )
            context.meta.pop("target", None)
            context.meta.pop("observation", None)
            record["provenance"]["state_after"] = copy.deepcopy(context.state)
        if context.variation:
            raise ValueError(
                f"paths.{path['id']}: surface variants exceed active compositional capacity; "
                "add meaningful alternatives instead of duplicate rows"
            )
        surfaces = _hash([(row["prompt"], row["completion"]) for row in records])
        surface_key = (path["family"], address.family_index, path["id"])
        previous = self.surfaces.setdefault(surface_key, {})
        for variant, values in previous.items():
            if variant != address.variant and values == surfaces:
                raise ValueError(
                    f"paths.{path['id']}: duplicate surface variant; "
                    "add distinct authored alternatives"
                )
        previous[address.variant] = surfaces
        self.surfaces.move_to_end(surface_key)
        while len(self.surfaces) > 8:
            self.surfaces.popitem(last=False)
        return records

    @staticmethod
    def _attribute(value, keys):
        try:
            for key in keys:
                value = value[key]
        except (TypeError, KeyError, IndexError):
            raise ValueError("selection: missing or incompatible observed attribute") from None
        return value

    @staticmethod
    def _evaluate(node: Node, context: Context):
        context.reads = []
        try:
            value = node.evaluate(context)
            return value, context.reads
        finally:
            context.reads = None

    def _visible_expression(self, label, reads, context):
        def visible_slot(name, seen):
            if any(contains_fact(v, context.slots[name]) for v in context.facts.values()):
                return True
            if name in seen or name not in self.runtime.derived:
                return False
            inputs = dependencies(self.runtime.derived[name], self.runtime.rules)
            return bool(inputs) and all(visible_slot(k, seen | {name}) for k in inputs)

        hidden = [
            name for kind, name in reads if kind == "slot" and not visible_slot(name, set())
        ]
        if hidden:
            names = ", ".join(sorted(set(hidden)))
            raise ValueError(f"{label}: depends on hidden semantic slots ({names})")
        if any(kind == "state" for kind, _name in reads):
            raise ValueError(
                f"{label}: hidden simulation state is not output evidence; reveal a fact first"
            )
        if any(kind == "meta" for kind, _name in reads):
            raise ValueError(
                f"{label}: metadata/index cannot fabricate visible training answers"
            )

    def _target(self, step: dict, context: Context) -> tuple[dict, dict]:
        if "tool" not in step["target"]:
            key, node = next(iter(step["target"].items()))
            value, reads = self._evaluate(node, context)
            self._visible_expression(key, reads, context)
            return {key: value}, {}
        tool, reads = self._evaluate(step["target"]["tool"], context)
        if reads:
            raise ValueError(
                "target.tool: contract selection must be authored, not observation-driven"
            )
        args_node = step["target"]["args"]
        arg_reads = {}
        if args_node.kind == "object":
            args = {}
            for key, node in zip(args_node.data, args_node.children, strict=True):
                args[key], arg_reads[key] = self._evaluate(node, context)
        else:
            args, reads = self._evaluate(args_node, context)
            if isinstance(args, dict):
                arg_reads = dict.fromkeys(args, reads)
        if (
            not isinstance(tool, str)
            or tool not in self.runtime.pack["tools"]
            or not isinstance(args, dict)
        ):
            raise ValueError("scenario.target: tool must exist and args must be an object")
        contract = self.runtime.pack["tools"][tool]
        errors = value_errors(args, contract["input"], "args")
        if errors:
            raise ValueError("; ".join(errors))
        grounding = {}
        for key in args:
            self._visible_expression(f"args.{key}", arg_reads[key], context)
        for key in contract["grounded_args"]:
            if key not in args:
                continue
            evidence = [
                name for name, value in context.facts.items() if contains_fact(value, args[key])
            ]
            used = [(kind, name) for kind, name in arg_reads[key] if kind in {"slot", "fact"}]
            if not evidence and not used:
                raise ValueError(
                    f"args.{key}: no visible evidence; clarify or search before acting"
                )
            grounding[key] = {
                "facts": evidence or [name for kind, name in used if kind == "fact"],
                "method": "visible_value" if evidence else "visible_computation",
                "nonliteral": isinstance(args[key], str)
                and not contains_fact(context.meta["request"], args[key]),
            }
        return {"tool": tool, "args": args}, grounding

    def record(self, index: int, *, copy_record: bool = True) -> dict:
        address = self.plan.address(index)
        key = (
            address.group.name,
            address.family_index,
            address.path["id"],
            address.variant,
            address.split,
        )
        if key not in self.cache:
            self.cache[key] = self._trajectory(address)
            while len(self.cache) > 8:
                self.cache.popitem(last=False)
        self.cache.move_to_end(key)
        result = (
            copy.deepcopy(self.cache[key][address.step])
            if copy_record
            else dict(self.cache[key][address.step])
        )
        if not copy_record:
            result["provenance"] = dict(result["provenance"])
        result["provenance"]["record_index"] = index
        return export_record(result, self.runtime.pack["profile"])

    def preview(self, rows: int) -> list[dict]:
        # Round-robin categories and splits; include full paths, not a cut-off turn.
        # Bound candidate scanning so huge family counts preview in <100ms.
        result: list[dict] = []
        maximum_steps = max(len(p["steps"]) for p in self.runtime.pack["paths"])
        target = max(rows, maximum_steps)
        max_candidates = max(rows * 8, 256)
        candidates: list[tuple[int, int, int, str, str]] = []
        max_fams = max((s.families for s in self.plan.segments), default=0)
        for fam_offset in range(max_fams):
            added_this_round = False
            for segment in self.plan.segments:
                if fam_offset >= segment.families:
                    continue
                group = self.plan.groups[segment.group]
                offset = segment.start + fam_offset * group.rows_per_family
                for path in group.paths:
                    length = len(path["steps"])
                    candidates.append((offset, length, fam_offset, path["id"], segment.split))
                    offset += length
                    added_this_round = True
                    if len(candidates) >= max_candidates:
                        break
                if len(candidates) >= max_candidates:
                    break
            if not added_this_round or len(candidates) >= max_candidates:
                break
            if sum(c[1] for c in candidates) >= target * 2:
                break
        # Group-major plan segments otherwise show train repeatedly before test.
        candidates.sort(key=lambda v: (v[2], v[3], v[4]))
        for start, length, _fam, _pid, _split in candidates:
            if result and len(result) + length > target:
                if len(result) >= target:
                    break
                continue
            result.extend(self.record(i) for i in range(start, start + length))
            if len(result) >= target:
                break
        return result
