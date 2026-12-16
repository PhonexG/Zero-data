"""Compact family-disjoint coverage plans and indexable finite semantic producers."""

from __future__ import annotations

import bisect
import math
import random
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any

from zero_data.generators import stable_seed
from zero_data.procedural.contract import PackError

SCENARIO_KEYS = {
    "pack",
    "families",
    "variants",
    "family_counts",
    "split_tolerance",
    "train_multiple",
}
RECORD_FIELDS = {
    "id": "string",
    "scenario_id": "string",
    "family_id": "string",
    "bucket": "string",
    "variant_type": "string",
    "outcome": "string",
    "prompt": "string",
    "completion": "string",
    "text": "string",
    "assistant_prefix_end_char": "integer",
    "target": "json",
    "split": "string",
    "request": "string",
    "facts": "json",
    "history": "json",
    "provenance": "json",
    "messages": "json",
}
PROFILE_EXTRA_FIELDS: dict[str, dict[str, str]] = {
    "alpaca": {"instruction": "string", "input": "string", "output": "string"},
    "sharegpt": {"conversations": "json"},
    "dpo": {"chosen": "string", "rejected": "string"},
}


def capacity(slot: dict) -> int:
    if "choices" in slot:
        return len(slot["choices"])
    if "integer" in slot:
        return slot["integer"]["max"] - slot["integer"]["min"] + 1
    if "identifier" in slot:
        p = slot["identifier"]
        return len(p["alphabet"]) ** p["length"]
    return 1


def finite_value(slot: dict, index: int) -> Any:
    if "choices" in slot:
        return slot["choices"][index]
    if "integer" in slot:
        return slot["integer"]["min"] + index
    if "identifier" in slot:
        p = slot["identifier"]
        chars = [p["alphabet"][0]] * p["length"]
        for offset in range(p["length"] - 1, -1, -1):
            index, digit = divmod(index, len(p["alphabet"]))
            chars[offset] = p["alphabet"][digit]
        return p["prefix"] + "".join(chars) + p["suffix"]
    return slot["value"]


def allocation(total: int, weights: list[float]) -> list[int]:
    exact = [total * w / sum(weights) for w in weights]
    counts = [math.floor(v) for v in exact]
    remainder = total - sum(counts)
    order = sorted(range(len(weights)), key=lambda i: (-(exact[i] - counts[i]), i))
    for index in order[:remainder]:
        counts[index] += 1
    return counts


@dataclass(frozen=True)
class Group:
    name: str
    paths: tuple[dict, ...]
    keys: tuple[str, ...]
    capacity: int
    families: int
    rows_per_family: int
    multiplier: int
    shift: int


@dataclass(frozen=True)
class Segment:
    start: int
    end: int
    group: int
    family_start: int
    families: int
    split: str


@dataclass(frozen=True)
class Address:
    group: Group
    family_index: int
    variant: int
    path: dict
    step: int
    split: str


class ScenarioPlan:
    def __init__(self, pack: dict, settings: dict, seed: int, splits: dict | None = None):
        grouped: dict[str, list[dict]] = OrderedDict()
        for path in pack["paths"]:
            grouped.setdefault(path["family"], []).append(path)
        if not grouped:
            raise PackError(["scenario: the pack needs at least one complete path"])
        errors = []
        if not isinstance(settings, dict):
            raise PackError(["scenario: expected an object"])
        for key in settings:
            if key not in SCENARIO_KEYS:
                errors.append(f"scenario.{key}: unknown setting")
        families, variants = settings.get("families", 100), settings.get("variants", 1)
        for key, value, high in (
            ("families", families, 1_000_000_000),
            ("variants", variants, 1000),
            ("train_multiple", settings.get("train_multiple", 1), 10000),
        ):
            if type(value) is not int or not 1 <= value <= high:
                errors.append(f"scenario.{key}: expected integer in [1, {high}]")
        tolerance = settings.get("split_tolerance", 0.05)
        if type(tolerance) not in (int, float) or not 0 <= tolerance <= 1:
            errors.append("scenario.split_tolerance: expected fraction in [0, 1]")
        explicit = settings.get("family_counts")
        if explicit is not None and (
            not isinstance(explicit, dict)
            or set(explicit) != set(grouped)
            or any(type(n) is not int or n < 0 for n in explicit.values())
            or sum(explicit.values()) != families
        ):
            errors.append(
                "scenario.family_counts: one nonnegative count per family group, sum = families"
            )
        if splits and splits.get("group_by", "family_id") != "family_id":
            errors.append(
                "scenario: splits must use complete semantic families, not a row group"
            )
        if errors:
            raise PackError(errors)
        counts = (
            list(explicit.values())
            if explicit
            else allocation(families, [paths[0]["weight"] for paths in grouped.values()])
        )
        if explicit:
            counts = [explicit[name] for name in grouped]
        self.seed, self.variants, self.pack = seed, variants, pack
        self.groups: list[Group] = []
        self.segments: list[Segment] = []
        if splits is not None and (
            not isinstance(splits, dict)
            or any(
                type(splits.get(k, 0)) not in (int, float)
                or not math.isfinite(splits.get(k, 0))
                or not 0 <= splits.get(k, 0) <= 1
                for k in ("train", "validation", "test")
            )
            or abs(sum(splits.get(k, 0) for k in ("train", "validation", "test")) - 1) > 1e-8
        ):
            raise PackError(["scenario.splits: finite nonnegative fractions must sum to 1"])
        split_weights = (
            {k: splits.get(k, 0) for k in ("train", "validation", "test")}
            if splits
            else {"all": 1}
        )
        split_weights = {k: v for k, v in split_weights.items() if v > 0}
        self.split_rows = dict.fromkeys(split_weights, 0)
        self.split_families = dict.fromkeys(split_weights, 0)
        offset = 0
        for index, ((name, paths), count) in enumerate(
            zip(grouped.items(), counts, strict=True)
        ):
            keys = tuple(paths[0]["family_key"])
            size = math.prod(capacity(pack["slots"][key]) for key in keys)
            if count > size:
                raise PackError(
                    [
                        f"scenario.family_counts.{name}: {count} families "
                        f"exceed finite semantic capacity {size}"
                    ]
                )
            # A 64-bit hash modulo a huge Cartesian space leaves leading dimensions
            # almost constant. Expand the deterministic seed to the full finite range.
            multiplier = random.Random(
                stable_seed(seed, pack["name"], name, "permutation")
            ).randrange(1, max(size, 2))
            for _ in range(1024):
                if math.gcd(multiplier, size) == 1:
                    break
                multiplier = (multiplier + 1) % size or 1
            else:
                multiplier = 1  # Always a bijection; bound adversarial coprime searches.
            group = Group(
                name,
                tuple(paths),
                keys,
                size,
                count,
                variants * sum(len(p["steps"]) for p in paths),
                multiplier,
                random.Random(stable_seed(seed, pack["name"], name, "shift")).randrange(size),
            )
            self.groups.append(group)
            family_start = 0
            for split, split_count in zip(
                split_weights, allocation(count, list(split_weights.values())), strict=True
            ):
                rows = split_count * group.rows_per_family
                if rows:
                    self.segments.append(
                        Segment(offset, offset + rows, index, family_start, split_count, split)
                    )
                offset += rows
                family_start += split_count
                self.split_rows[split] += rows
                self.split_families[split] += split_count
        self.rows = offset
        self.ends = [segment.end for segment in self.segments]
        if not self.rows:
            raise PackError(["scenario: no records planned"])
        for split, weight in split_weights.items():
            if abs(self.split_rows[split] / self.rows - weight) > tolerance:
                raise PackError(
                    [
                        f"scenario: whole-family {split} row ratio exceeds split_tolerance; "
                        "add families or change explicit counts/tolerance"
                    ]
                )
        multiple = settings.get("train_multiple", 1)
        if self.split_rows.get("train", self.rows) % multiple:
            raise PackError(
                [
                    "scenario.train_multiple: whole-family train row count "
                    "is incompatible with requested multiple"
                ]
            )

    def address(self, index: int) -> Address:
        if not 0 <= index < self.rows:
            raise ValueError("scenario index outside planned records")
        segment = self.segments[bisect.bisect_right(self.ends, index)]
        group = self.groups[segment.group]
        family_offset, within = divmod(index - segment.start, group.rows_per_family)
        steps_per_variant = group.rows_per_family // self.variants
        variant, step = divmod(within, steps_per_variant)
        for path in group.paths:
            if step < len(path["steps"]):
                return Address(
                    group,
                    segment.family_start + family_offset,
                    variant,
                    path,
                    step,
                    segment.split,
                )
            step -= len(path["steps"])
        raise ValueError("Invalid compact scenario plan")

    def key_values(self, address: Address) -> dict:
        group = address.group
        identity = (address.family_index * group.multiplier + group.shift) % group.capacity
        result = {}
        for name in reversed(group.keys):
            identity, digit = divmod(identity, capacity(self.pack["slots"][name]))
            result[name] = finite_value(self.pack["slots"][name], digit)
        return result

    def summary(self) -> dict:
        return {
            "version": 1,
            "algorithm": "seeded-full-range-affine-v1",
            "seed": self.seed,
            "families": sum(g.families for g in self.groups),
            "variants": self.variants,
            "rows": self.rows,
            "split_rows": self.split_rows,
            "split_families": self.split_families,
            "groups": [
                {
                    "family": g.name,
                    "families": g.families,
                    "capacity": str(g.capacity),
                    "permutation": {
                        "multiplier": str(g.multiplier),
                        "shift": str(g.shift),
                    },
                    "family_key": list(g.keys),
                    "rows_per_family": g.rows_per_family,
                    "paths": [p["id"] for p in g.paths],
                }
                for g in self.groups
            ],
            "segments": [
                {
                    "start": s.start,
                    "end": s.end,
                    "family": self.groups[s.group].name,
                    "family_start": s.family_start,
                    "families": s.families,
                    "split": s.split,
                }
                for s in self.segments
            ],
            "notes": [
                "Weights allocate complete families, not probabilistic row quotas.",
                "Split ratios may differ by whole-family rounding and path length.",
                "family_key semantics are authored; "
                "exact leakage audit does not prove semantic independence.",
            ],
        }


def generated_fields(profile: dict | None = None) -> list[dict]:
    prof = profile or {}
    names = prof.get("field_names", {})
    kind = prof.get("kind", "messages")
    fields_spec = {**RECORD_FIELDS, **PROFILE_EXTRA_FIELDS.get(kind, {})}
    return [
        {
            "name": names.get(name, name),
            "type": ftype,
            "generator": "constant",
            "params": {
                "value": []
                if name == "conversations"
                else {}
                if ftype == "json"
                else 0
                if ftype == "integer"
                else ""
            },
            "primary_key": False,
            "edge_cases": {},
        }
        for name, ftype in fields_spec.items()
    ]
