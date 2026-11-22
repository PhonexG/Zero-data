"""Compile a small JSON expression/grammar language into bounded reusable nodes."""

from __future__ import annotations

import bisect
import copy
import math
import operator
import random
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any

import orjson

META = {"index", "variant", "family_id", "scenario_id", "tools", "observation", "target"}
TRANSFORMS = {
    "lower",
    "upper",
    "title",
    "strip",
    "casefold",
    "nfc",
    "json",
    "translit",
    "slug",
    "replace",
    "slice",
    "inflect",
}
ARITHMETIC = {
    "add": operator.add,
    "sub": operator.sub,
    "mul": operator.mul,
    "div": operator.truediv,
    "floor_div": operator.floordiv,
    "mod": operator.mod,
}
COMPARE = {
    "eq": operator.eq,
    "ne": operator.ne,
    "lt": operator.lt,
    "le": operator.le,
    "gt": operator.gt,
    "ge": operator.ge,
    "in": lambda a, b: a in b,
}
OPS = set(ARITHMETIC) | set(COMPARE) | {"and", "or", "not", "length"}


@dataclass
class Context:
    slots: dict
    rules: dict[str, Node]
    rng: random.Random
    facts: dict = field(default_factory=dict)
    state: dict = field(default_factory=dict)
    meta: dict = field(default_factory=dict)
    decisions: dict = field(default_factory=dict)
    remaining_work: int = 100_000
    rule_depths: dict[str, int] = field(default_factory=dict)
    max_depth: int = 8
    variation: int | None = None
    variation_seed: int = 0
    occurrences: dict = field(default_factory=dict)
    reads: list[tuple[str, str]] | None = None

    def select(self, node: Node, weights: tuple[float, ...], binding: str | None) -> int:
        """Enumerate active surface decisions, with weighted starting positions.

        Within one family, variants walk a mixed-radix space instead of repeatedly
        sampling the same paraphrase. Weights bias the starting position across
        families; they are not per-variant quotas. Bound decisions consume one digit.
        """
        if binding and binding in self.decisions:
            return self.decisions[binding]
        if self.variation is None:
            draw = self.rng.random()
        else:
            from zero_data.generators import stable_seed

            occurrence = self.occurrences.get(node.identity, 0)
            self.occurrences[node.identity] = occurrence + 1
            draw = random.Random(
                stable_seed(self.variation_seed, node.identity, occurrence)
            ).random()
        index = min(len(weights) - 1, bisect.bisect_right(weights, draw * weights[-1]))
        if self.variation is not None:
            positive = [i for i, w in enumerate(weights) if w > (weights[i - 1] if i else 0)]
            base = positive.index(index)
            index = positive[(base + self.variation) % len(positive)]
            self.variation //= len(positive)
        if binding:
            self.decisions[binding] = index
        return index


@dataclass(frozen=True)
class Node:
    kind: str
    data: Any = None
    children: tuple[Node, ...] = ()
    slots: frozenset[str] = frozenset()
    rules: frozenset[str] = frozenset()
    facts: frozenset[str] = frozenset()
    states: frozenset[str] = frozenset()
    metas: frozenset[str] = frozenset()
    identity: str = ""

    def evaluate(self, context: Context) -> Any:
        context.remaining_work -= 1
        if context.remaining_work < 0:
            raise ValueError("grammar: evaluation work exceeds 100000 nodes per realization")
        kind, data, children = self.kind, self.data, self.children
        if kind == "literal":
            return data
        if kind in {"slot", "fact", "state", "meta"}:
            source = {
                "slot": context.slots,
                "fact": context.facts,
                "state": context.state,
                "meta": context.meta,
            }[kind]
            if data not in source:
                raise ValueError(f"{kind}.{data}: unavailable at this scenario step")
            if context.reads is not None:
                context.reads.append((kind, data))
            return source[data]
        if kind == "ref":
            rule_name, node_limit = data if isinstance(data, tuple) else (data, None)
            limit = (
                min(context.max_depth, node_limit)
                if node_limit is not None
                else context.max_depth
            )
            current = context.rule_depths.get(rule_name, 0)
            if current >= limit:
                if children:
                    return children[0].evaluate(context)
                raise ValueError("grammar: recursion depth exceeded")
            context.rule_depths[rule_name] = current + 1
            try:
                return context.rules[rule_name].evaluate(context)
            finally:
                context.rule_depths[rule_name] = current
        if kind == "markov":
            start_state, min_tok, max_tok, sep, state_specs = data
            target_len = context.rng.randint(min_tok, max_tok)
            state = start_state
            tokens: list[str] = []
            for _ in range(target_len):
                spec = state_specs.get(state)
                if not spec:
                    break
                cum_weights, entries = spec
                draw = context.rng.random() * cum_weights[-1]
                idx = min(len(cum_weights) - 1, bisect.bisect_right(cum_weights, draw))
                child_idx, next_state = entries[idx]
                tok = str(children[child_idx].evaluate(context))
                tokens.append(tok)
                if next_state is not None:
                    state = next_state
                elif tok in state_specs:
                    state = tok
                else:
                    state = start_state
            return sep.join(tokens)
        if kind == "stratified_list":
            min_items, max_items, n_distractors = data
            target_val = children[0].evaluate(context)
            pos_val = children[1].evaluate(context)
            if type(pos_val) is not int:
                raise ValueError("stratified_list.position: expected integer")
            distractor_vals = [c.evaluate(context) for c in children[2 : 2 + n_distractors]]
            hi = min(max_items, len(distractor_vals) + 1)
            lo = min(min_items, hi)
            k = lo if lo == hi else context.rng.randint(lo, hi)
            picked = context.rng.sample(distractor_vals, k - 1)
            context.rng.shuffle(picked)
            insert_at = pos_val % k
            picked.insert(insert_at, target_val)
            return picked
        if kind == "perturb":
            mode, prob = data
            val = children[0].evaluate(context)
            if not isinstance(val, str) or not val or context.rng.random() >= prob:
                return val
            if mode == "case":
                return val[0].swapcase() + val[1:]
            if mode == "typo" and len(val) >= 3:
                i = context.rng.randint(0, len(val) - 2)
                return val[:i] + val[i + 1] + val[i] + val[i + 2 :]
            if mode == "punct":
                return val[:-1] if val.endswith(".") else val + "."
            if mode == "spacing":
                return val.replace(", ", ",") if ", " in val else val + " "
            return val
        if kind == "concat":
            values = [child.evaluate(context) for child in children]
            if any(isinstance(v, (dict, list)) or v is None for v in values):
                raise ValueError(
                    "concat: use an explicit json/get transform for objects or null"
                )
            result = "".join(str(v) for v in values)
            if len(result) > 100_000:
                raise ValueError("grammar: rendered text exceeds 100000 characters")
            return result
        if kind == "choose":
            cumulative, binding = data
            index = context.select(self, cumulative, binding)
            return children[index].evaluate(context)
        if kind == "optional":
            index = context.select(self, (1 - data, 1.0), None)
            return children[0].evaluate(context) if index else ""
        if kind == "if":
            test = children[0].evaluate(context)
            if type(test) is not bool:
                raise ValueError("if: condition must evaluate to boolean")
            return children[1 if test else 2].evaluate(context)
        if kind == "object":
            return {
                key: child.evaluate(context) for key, child in zip(data, children, strict=True)
            }
        if kind == "array":
            return [child.evaluate(context) for child in children]
        if kind in {"rotate", "shuffle"}:
            values = children[0].evaluate(context)
            if not isinstance(values, list) or len(values) > 128:
                raise ValueError(f"{kind}: expected an array of at most 128 values")
            values = list(values)
            if kind == "shuffle":
                context.rng.shuffle(values)
                return values
            offset = children[1].evaluate(context)
            if type(offset) is not int:
                raise ValueError("rotate.offset: expected integer")
            offset = offset % len(values) if values else 0
            return values[offset:] + values[:offset]
        if kind == "get":
            result = children[0].evaluate(context)
            try:
                for key in data:
                    if isinstance(result, list) and type(key) is not int:
                        raise KeyError(key)
                    if not isinstance(result, (list, dict)):
                        raise KeyError(key)
                    result = result[key]
            except (KeyError, IndexError, TypeError):
                raise ValueError(
                    "get: attribute is missing or has an incompatible type"
                ) from None
            return result
        if kind == "transform":
            t_name, t_extra = data if isinstance(data, tuple) else (data, None)
            value = children[0].evaluate(context)
            if t_name == "json":
                return orjson.dumps(value).decode()
            if not isinstance(value, str):
                raise ValueError(f"transform.{t_name}: requires a string")
            if t_name == "nfc":
                return unicodedata.normalize("NFC", value)
            if t_name == "translit":
                from zero_data.generators import transliterate_uk

                return transliterate_uk(value)
            if t_name == "slug":
                from zero_data.generators import transliterate_uk

                return re.sub(r"[^a-z0-9]+", "-", transliterate_uk(value).lower()).strip("-")
            if t_name == "replace":
                old_s, new_s = t_extra
                return value.replace(old_s, new_s)
            if t_name == "slice":
                s_idx, e_idx = t_extra
                return value[s_idx:e_idx]
            if t_name == "inflect":
                case_val = children[1].evaluate(context)
                return t_extra.get(value, {}).get(str(case_val), value)
            return getattr(value, t_name)()
        if kind == "op":
            values = [child.evaluate(context) for child in children]
            try:
                if data in ARITHMETIC:
                    if any(type(v) not in (int, float) for v in values):
                        raise TypeError()
                    result = ARITHMETIC[data](*values)
                    if not math.isfinite(result) or not -(2**63) <= result < 2**63:
                        raise ValueError()
                    return result
                if data in COMPARE:
                    if data in {"eq", "ne"}:
                        from zero_data.procedural.json_schema import json_equal

                        equal = json_equal(*values)
                        return equal if data == "eq" else not equal
                    return COMPARE[data](*values)
                if data == "length":
                    return len(values[0])
                if any(type(v) is not bool for v in values):
                    raise TypeError()
                return (
                    not values[0]
                    if data == "not"
                    else all(values)
                    if data == "and"
                    else any(values)
                )
            except (TypeError, ValueError, ZeroDivisionError, OverflowError):
                raise ValueError(
                    f"op.{data}: incompatible values or numeric overflow"
                ) from None
        raise ValueError(f"Unsupported compiled node: {kind}")


class Compiler:
    def __init__(self, slots: set[str], rules: set[str], states: set[str] | None = None):
        self.slot_names, self.rule_names, self.state_names = slots, rules, states or set()
        self.count = 0
        self.bindings: dict[str, bytes] = {}

    def compile(self, raw: Any, where: str = "expression", depth: int = 0) -> Node:
        self.count += 1
        if depth > 32 or self.count > 20_000:
            raise ValueError(f"{where}: expression complexity exceeds bounded limits")
        if raw is None or type(raw) in (str, bool, int, float):
            if isinstance(raw, str) and len(raw) > 32_000:
                raise ValueError(f"{where}: literal exceeds 32000 characters")
            if type(raw) in (int, float) and (
                not math.isfinite(raw) or not -(2**63) <= raw < 2**63
            ):
                raise ValueError(f"{where}: invalid numeric literal")
            return Node("literal", raw)
        if not isinstance(raw, dict) or not raw:
            raise ValueError(f"{where}: use a primitive or explicit JSON expression node")

        def child(value: Any, path: str) -> Node:
            return self.compile(value, f"{where}.{path}", depth + 1)

        def keys(allowed: set[str]) -> None:
            extra = set(raw) - allowed
            if extra:
                raise ValueError(
                    f"{where}: unknown expression keys "
                    f"{', '.join(sorted(str(k) for k in extra))}"
                )

        kind, data, children = "", None, ()
        if "ref" in raw:
            keys({"ref", "max_depth", "fallback"})
            rule_name = raw["ref"]
            if not isinstance(rule_name, str) or rule_name not in self.rule_names:
                raise ValueError(f"{where}.ref: unknown reference {rule_name}")
            node_limit = raw.get("max_depth")
            if node_limit is not None and (
                type(node_limit) is not int or not 1 <= node_limit <= 32
            ):
                raise ValueError(f"{where}.max_depth: expected integer in [1, 32]")
            fb_children: tuple[Node, ...] = ()
            if "fallback" in raw:
                fb_children = (child(raw["fallback"], "fallback"),)
            deps = {
                key: frozenset().union(*(getattr(c, key) for c in fb_children))
                for key in ("slots", "rules", "facts", "states", "metas")
            }
            deps["rules"] = deps["rules"] | frozenset({rule_name})
            return Node("ref", (rule_name, node_limit), fb_children, **deps, identity=where)
        for name in ("literal", "slot", "fact", "state", "meta"):
            if name in raw:
                keys({name})
                data = raw[name]
                if name == "literal":
                    # Validate JSON literals by bounded recursive compilation, not by execution.
                    _literal(data, where, depth)
                    return Node("literal", copy.deepcopy(data))
                if not isinstance(data, str):
                    raise ValueError(f"{where}.{name}: expected a name")
                known = {
                    "slot": self.slot_names,
                    "state": self.state_names,
                    "meta": META,
                }
                if name in known and data not in known[name]:
                    raise ValueError(f"{where}.{name}: unknown reference {data}")
                return Node(
                    name,
                    data,
                    **{
                        {
                            "slot": "slots",
                            "fact": "facts",
                            "state": "states",
                            "meta": "metas",
                        }[name]: frozenset({data})
                    },
                )
        if "form" in raw:
            keys({"form"})
            form = raw["form"]
            if (
                not isinstance(form, dict)
                or set(form) != {"slot", "case"}
                or not isinstance(form["case"], str)
            ):
                raise ValueError(f"{where}.form: expected slot and explicitly authored case")
            base = child({"slot": form["slot"]}, "form")
            return Node("get", [form["case"]], (base,), slots=base.slots)
        if "concat" in raw or "array" in raw:
            kind = "concat" if "concat" in raw else "array"
            keys({kind})
            values = raw[kind]
            if not isinstance(values, list) or len(values) > 128:
                raise ValueError(f"{where}.{kind}: expected at most 128 nodes")
            children = tuple(child(value, f"{kind}[{i}]") for i, value in enumerate(values))
        elif "rotate" in raw or "shuffle" in raw:
            kind = "rotate" if "rotate" in raw else "shuffle"
            keys({kind, "offset"} if kind == "rotate" else {kind})
            children = (child(raw[kind], kind),)
            if kind == "rotate":
                children += (child(raw.get("offset", 0), "offset"),)
        elif "object" in raw:
            kind = "object"
            keys({kind})
            values = raw[kind]
            if (
                not isinstance(values, dict)
                or len(values) > 128
                or any(not isinstance(k, str) for k in values)
            ):
                raise ValueError(f"{where}.object: expected up to 128 named nodes")
            data = tuple(values)
            children = tuple(child(v, f"object.{k}") for k, v in values.items())
        elif "choose" in raw:
            kind = "choose"
            keys({kind, "weights", "bind"})
            choices = raw[kind]
            if not isinstance(choices, list) or not 1 <= len(choices) <= 128:
                raise ValueError(f"{where}.choose: expected 1–128 alternatives")
            weights = raw.get("weights", [1] * len(choices))
            if (
                not isinstance(weights, list)
                or len(weights) != len(choices)
                or any(
                    type(w) not in (int, float) or not math.isfinite(w) or w < 0
                    for w in weights
                )
                or not math.isfinite(sum(weights))
                or sum(weights) <= 0
            ):
                raise ValueError(
                    f"{where}.weights: one finite nonnegative weight per choice, positive sum"
                )
            cumulative, total = [], 0.0
            for weight in weights:
                total += weight
                cumulative.append(total)
            binding = raw.get("bind")
            if binding is not None:
                if not isinstance(binding, str) or not 1 <= len(binding) <= 64:
                    raise ValueError(f"{where}.bind: expected a short decision name")
                signature = orjson.dumps(
                    {"choose": choices, "weights": weights}, option=orjson.OPT_SORT_KEYS
                )
                if binding in self.bindings and self.bindings[binding] != signature:
                    raise ValueError(
                        f"{where}.bind: reused decision has different alternatives"
                    )
                self.bindings[binding] = signature
            data = (tuple(cumulative), binding)
            children = tuple(child(value, f"choose[{i}]") for i, value in enumerate(choices))
        elif "optional" in raw:
            kind = "optional"
            keys({kind, "probability"})
            data = raw.get("probability", 0.5)
            if type(data) not in (int, float) or not 0 <= data <= 1:
                raise ValueError(f"{where}.probability: expected a probability in [0, 1]")
            children = (child(raw[kind], kind),)
        elif "if" in raw:
            kind = "if"
            keys({"if", "then", "else"})
            if not {"then", "else"} <= set(raw):
                raise ValueError(f"{where}: conditional requires then and else")
            children = tuple(child(raw[key], key) for key in ("if", "then", "else"))
        elif "get" in raw:
            kind = "get"
            keys({kind, "path"})
            data = raw.get("path")
            if (
                not isinstance(data, list)
                or not 1 <= len(data) <= 16
                or any(
                    not isinstance(k, str) and not (type(k) is int and 0 <= k <= 100_000)
                    for k in data
                )
            ):
                raise ValueError(
                    f"{where}.path: expected 1–16 attribute names/nonnegative indexes"
                )
            children = (child(raw[kind], kind),)
        elif "markov" in raw:
            kind = "markov"
            keys({"markov"})
            spec = raw["markov"]
            if not isinstance(spec, dict):
                raise ValueError(f"{where}.markov: expected an object")
            extra_m = set(spec) - {
                "transitions",
                "start",
                "min_tokens",
                "max_tokens",
                "separator",
            }
            if extra_m:
                raise ValueError(f"{where}.markov: unknown keys {', '.join(sorted(extra_m))}")
            trans = spec.get("transitions")
            if not isinstance(trans, dict) or not trans or len(trans) > 128:
                raise ValueError(f"{where}.markov.transitions: expected 1–128 states")
            start_state = spec.get("start", "__start__")
            if not isinstance(start_state, str) or start_state not in trans:
                raise ValueError(
                    f"{where}.markov.start: must name an existing transition state"
                )
            min_tok = spec.get("min_tokens", 3)
            max_tok = spec.get("max_tokens", 12)
            if (
                type(min_tok) is not int
                or type(max_tok) is not int
                or not 1 <= min_tok <= max_tok <= 64
            ):
                raise ValueError(
                    f"{where}.markov: expected 1 <= min_tokens <= max_tokens <= 64"
                )
            sep = spec.get("separator", " ")
            if not isinstance(sep, str) or len(sep) > 16:
                raise ValueError(f"{where}.markov.separator: expected short string")
            compiled_children: list[Node] = []
            state_specs: dict[
                str, tuple[tuple[float, ...], tuple[tuple[int, str | None], ...]]
            ] = {}
            for st_name, edges in trans.items():
                if not isinstance(st_name, str) or not isinstance(edges, list) or not edges:
                    raise ValueError(
                        f"{where}.markov.transitions.{st_name}: expected nonempty edge list"
                    )
                cum: list[float] = []
                entries: list[tuple[int, str | None]] = []
                total_w = 0.0
                for ei, edge in enumerate(edges):
                    if not isinstance(edge, list) or len(edge) not in (2, 3):
                        raise ValueError(
                            f"{where}.markov.transitions.{st_name}[{ei}]: "
                            "expected [expr, weight[, next]]"
                        )
                    tok_expr, w = edge[0], edge[1]
                    nxt_st = edge[2] if len(edge) == 3 else None
                    if type(w) not in (int, float) or not math.isfinite(w) or w <= 0:
                        raise ValueError(
                            f"{where}.markov: edge weights must be positive finite numbers"
                        )
                    if nxt_st is not None and not isinstance(nxt_st, str):
                        raise ValueError(f"{where}.markov: next state must be a string")
                    c_idx = len(compiled_children)
                    compiled_children.append(child(tok_expr, f"markov.{st_name}[{ei}]"))
                    total_w += float(w)
                    cum.append(total_w)
                    entries.append((c_idx, nxt_st))
                state_specs[st_name] = (tuple(cum), tuple(entries))
            children = tuple(compiled_children)
            data = (start_state, min_tok, max_tok, sep, state_specs)
        elif "stratified_list" in raw:
            kind = "stratified_list"
            keys({"stratified_list"})
            spec = raw["stratified_list"]
            if not isinstance(spec, dict) or not {"target", "distractors", "position"} <= set(
                spec
            ):
                raise ValueError(
                    f"{where}.stratified_list: expected target, distractors and position"
                )
            extra_s = set(spec) - {
                "target",
                "distractors",
                "position",
                "min_items",
                "max_items",
            }
            if extra_s:
                raise ValueError(
                    f"{where}.stratified_list: unknown keys {', '.join(sorted(extra_s))}"
                )
            distractors = spec["distractors"]
            if not isinstance(distractors, list) or not 1 <= len(distractors) <= 64:
                raise ValueError(f"{where}.stratified_list.distractors: expected 1–64 items")
            min_i = spec.get("min_items", 4)
            max_i = spec.get("max_items", 8)
            if (
                type(min_i) is not int
                or type(max_i) is not int
                or not 2 <= min_i <= max_i <= 64
            ):
                raise ValueError(
                    f"{where}.stratified_list: expected 2 <= min_items <= max_items <= 64"
                )
            children = (
                child(spec["target"], "stratified_list.target"),
                child(spec["position"], "stratified_list.position"),
                *(
                    child(d, f"stratified_list.distractors[{i}]")
                    for i, d in enumerate(distractors)
                ),
            )
            data = (min_i, max_i, len(distractors))
        elif "perturb" in raw:
            kind = "perturb"
            keys({"perturb", "mode", "probability"})
            mode = raw.get("mode", "case")
            if mode not in {"case", "typo", "punct", "spacing"}:
                raise ValueError(f"{where}.mode: expected case, typo, punct or spacing")
            prob = raw.get("probability", 0.25)
            if type(prob) not in (int, float) or not 0 <= prob <= 1:
                raise ValueError(f"{where}.probability: expected a number in [0, 1]")
            children = (child(raw["perturb"], "perturb"),)
            data = (mode, float(prob))
        elif "transform" in raw:
            kind = "transform"
            t_name = raw["transform"]
            if not isinstance(t_name, str) or t_name not in TRANSFORMS or "value" not in raw:
                raise ValueError(f"{where}.transform: unsupported transform or missing value")
            if t_name == "replace":
                keys({kind, "value", "old", "new"})
                if not isinstance(raw.get("old"), str) or not isinstance(raw.get("new"), str):
                    raise ValueError(
                        f"{where}.transform.replace: expected string 'old' and 'new'"
                    )
                data = (t_name, (raw["old"], raw["new"]))
                children = (child(raw["value"], "value"),)
            elif t_name == "slice":
                keys({kind, "value", "start", "end"})
                s_idx, e_idx = raw.get("start"), raw.get("end")
                if (s_idx is not None and type(s_idx) is not int) or (
                    e_idx is not None and type(e_idx) is not int
                ):
                    raise ValueError(
                        f"{where}.transform.slice: start/end must be integers or null"
                    )
                data = (t_name, (s_idx, e_idx))
                children = (child(raw["value"], "value"),)
            elif t_name == "inflect":
                keys({kind, "value", "table", "case"})
                tbl = raw.get("table")
                if (
                    not isinstance(tbl, dict)
                    or not tbl
                    or any(
                        not isinstance(k, str)
                        or not isinstance(v, dict)
                        or any(
                            not isinstance(ck, str) or not isinstance(cv, str)
                            for ck, cv in v.items()
                        )
                        for k, v in tbl.items()
                    )
                ):
                    raise ValueError(
                        f"{where}.transform.inflect: expected {{base: {{case: form}}}} table"
                    )
                if "case" not in raw:
                    raise ValueError(f"{where}.transform.inflect: 'case' is required")
                data = (t_name, tbl)
                children = (child(raw["value"], "value"), child(raw["case"], "case"))
            else:
                keys({kind, "value"})
                data = t_name
                children = (child(raw["value"], "value"),)
        elif "op" in raw:
            kind = "op"
            keys({kind, "values"})
            data, values = raw[kind], raw.get("values")
            if not isinstance(data, str) or data not in OPS or not isinstance(values, list):
                raise ValueError(f"{where}.op: unsupported operator or missing values")
            if len(values) != (1 if data in {"not", "length"} else 2) and not (
                data in {"and", "or"} and 1 <= len(values) <= 32
            ):
                raise ValueError(f"{where}.values: incompatible operator arity")
            children = tuple(child(v, f"values[{i}]") for i, v in enumerate(values))
        else:
            raise ValueError(
                f"{where}: unknown expression node; arbitrary code is not supported"
            )
        dependencies = {
            key: frozenset().union(*(getattr(c, key) for c in children))
            for key in ("slots", "rules", "facts", "states", "metas")
        }
        return Node(kind, data, children, **dependencies, identity=where)


def _literal(value: Any, where: str, depth: int = 0) -> None:
    if depth > 32:
        raise ValueError(f"{where}: literal nesting exceeds 32")
    if value is None or type(value) in (str, bool):
        if isinstance(value, str) and len(value) > 32_000:
            raise ValueError(f"{where}: literal text exceeds 32000 characters")
        return
    if type(value) in (int, float):
        if not math.isfinite(value) or not -(2**63) <= value < 2**63:
            raise ValueError(f"{where}: invalid JSON number")
        return
    children = (
        value.values()
        if isinstance(value, dict)
        else value
        if isinstance(value, list)
        else None
    )
    if (
        children is None
        or len(value) > 1000
        or isinstance(value, dict)
        and any(not isinstance(k, str) for k in value)
    ):
        raise ValueError(f"{where}: unsupported or oversized JSON literal")
    for item in children:
        _literal(item, where, depth + 1)


def dependencies(node: Node, rules: dict[str, Node], kind: str = "slots") -> set[str]:
    result = set(getattr(node, kind))
    pending, seen = list(node.rules), set()
    while pending:
        name = pending.pop()
        if name not in seen:
            seen.add(name)
            result.update(getattr(rules[name], kind))
            pending.extend(rules[name].rules - seen)
    return result
