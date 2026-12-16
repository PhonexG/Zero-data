"""Column-oriented generation; row dictionaries exist only for previews and model fields."""

from __future__ import annotations

import copy
import math
import secrets
import string
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np

from zero_data.generators import (
    anomalies,
    cholesky_factor,
    key_values,
    marginals,
    numeric,
    stable_seed,
    text_values,
    timeseries_values,
)
from zero_data.schema import DISTRIBUTIONS, normalize_config


class GenerationCancelled(Exception):
    """Cooperative cancellation at a batch boundary."""


def object_column(values: list[Any]) -> np.ndarray:
    """Keep nested JSON and mixed primitives in a one-dimensional object array."""
    result = np.empty(len(values), dtype=object)
    result[:] = values
    return result


def rows_from_columns(columns: dict[str, np.ndarray]) -> list[dict]:
    """Materialize bounded rows only when the consumer genuinely needs documents."""
    names = list(columns)
    return [
        dict(zip(names, row, strict=True))
        for row in zip(*(v.tolist() for v in columns.values()), strict=True)
    ]


def _format_utc_timestamps(times_sec: np.ndarray) -> np.ndarray:
    """Vectorized ISO-8601 UTC timestamp formatting via NumPy datetime64[us]."""
    us = np.rint(times_sec * 1_000_000.0).astype(np.int64).view("datetime64[us]")
    return np.datetime_as_string(us, unit="us", timezone="UTC")


def _nested_values(
    spec: dict, count: int, indices: np.ndarray, rng: np.random.Generator, seed: int
) -> list[Any]:
    """Generate nested NoSQL document values (object, array, one_of, or leaf)."""
    kind = spec.get("type", "string")
    gen = spec.get("generator", "text" if kind == "string" else "uniform")
    params = spec.get("params", {})
    if count == 0:
        return []
    if gen == "object":
        sub_cols = {
            sub["name"]: _nested_values(
                sub, count, indices, rng, stable_seed(seed, sub["name"])
            )
            for sub in params["fields"]
        }
        names = list(sub_cols)
        return [
            dict(zip(names, row, strict=True))
            for row in zip(*(sub_cols[n] for n in names), strict=True)
        ]
    if gen == "array":
        lo, hi = params.get("min_items", 1), params.get("max_items", 5)
        ldist = params.get("length_distribution", "uniform")
        if ldist == "poisson":
            lengths = np.clip(rng.poisson(params.get("lam", (lo + hi) / 2 or 1), count), lo, hi)
        elif ldist == "geometric":
            lengths = np.clip(rng.geometric(params.get("p", 0.5), count) - 1 + lo, lo, hi)
        else:
            lengths = rng.integers(lo, hi + 1, count)
        total = int(lengths.sum())
        flat_idx = np.arange(total, dtype=np.int64)
        items = _nested_values(params["item"], total, flat_idx, rng, stable_seed(seed, "item"))
        out: list[list[Any]] = []
        pos = 0
        for ln in lengths.tolist():
            out.append(items[pos : pos + ln])
            pos += ln
        return out
    if gen == "one_of":
        variants = params["variants"]
        w = params.get("weights")
        probs = np.asarray(w, dtype=float) / sum(w) if w else None
        sel = rng.choice(len(variants), count, p=probs)
        out_poly: list[Any] = [None] * count
        for vi, var in enumerate(variants):
            pos_idx = np.flatnonzero(sel == vi)
            if len(pos_idx):
                vals = _nested_values(
                    var, len(pos_idx), indices[pos_idx], rng, stable_seed(seed, f"v{vi}")
                )
                for p_i, val in zip(pos_idx.tolist(), vals, strict=True):
                    out_poly[p_i] = val
        return out_poly

    leaf = {"name": spec.get("name", "item"), "type": kind, "generator": gen, "params": params}
    if gen in {"sequence", "uuid", "objectid", "hash"}:
        return key_values(leaf, indices, seed).tolist()
    if gen in DISTRIBUTIONS:
        return numeric(leaf, count, rng, None).tolist()
    if gen == "timeseries":
        return timeseries_values(leaf, indices, rng).tolist()
    if gen == "constant":
        return [params["value"]] * count
    if gen == "boolean":
        return (rng.random(count) < params.get("true_probability", 0.5)).tolist()
    if gen == "choice":
        choices = params["choices"]
        w = np.array(params["weights"], float) if "weights" in params else None
        if w is not None:
            w /= w.sum()
        sel = rng.choice(len(choices), count, p=w)
        return [choices[i] for i in sel.tolist()]
    if gen == "datetime":
        start = datetime.fromisoformat(params.get("start", "2020-01-01"))
        end = datetime.fromisoformat(params.get("end", "2030-01-01"))
        start = start.replace(tzinfo=UTC) if start.tzinfo is None else start
        end = end.replace(tzinfo=UTC) if end.tzinfo is None else end
        times = rng.uniform(start.timestamp(), end.timestamp(), count)
        return _format_utc_timestamps(times).tolist()
    return text_values(leaf, indices, rng).tolist()


class DataGenerator:
    def __init__(self, config: dict, *, max_rows: int = 1_000_000_000):
        self.config = normalize_config(config, max_rows=max_rows)
        self.effective_seed: int = (
            secrets.randbelow(2**53) if self.config["seed"] is None else self.config["seed"]
        )
        self.tables = self.config["tables"]
        self.table_map = {t["name"]: t for t in self.tables}
        self._cholesky = {t["name"]: cholesky_factor(t) for t in self.tables}
        self.execution: dict = {}
        self.quality_report: dict = {}
        self.measurements: dict = {}
        from zero_data.procedural.runtime import PackRuntime, ScenarioRuntime

        self.rule_packs = {
            name: PackRuntime(pack, self.effective_seed)
            for name, pack in self.config.get("rule_packs", {}).items()
        }
        self.scenarios = {
            table["name"]: ScenarioRuntime(
                self.rule_packs[table["scenario"]["pack"]],
                table["scenario"],
                self.config.get("splits"),
            )
            for table in self.tables
            if "scenario" in table
        }

    def _sample_unconditional(
        self,
        table: dict,
        field: dict,
        indices: np.ndarray,
        rng: np.random.Generator,
        u: np.ndarray | None,
        columns: dict[str, np.ndarray],
        seed: int,
    ) -> np.ndarray:
        count, generator, params = len(indices), field["generator"], field["params"]
        if generator in DISTRIBUTIONS:
            return numeric(field, count, rng, u)
        if generator == "timeseries":
            return timeseries_values(field, indices, rng)
        if generator == "choice":
            choices = params["choices"]
            weights = np.array(params["weights"], float) if "weights" in params else None
            if weights is not None:
                weights /= weights.sum()
            selection = rng.choice(len(choices), count, p=weights)
            if field["type"] == "json":
                return object_column([choices[i] for i in selection])
            return np.asarray(choices)[selection]
        if generator == "boolean":
            return rng.random(count) < params.get("true_probability", 0.5)
        if generator == "datetime":
            if "offset_from" in params:
                src = columns[params["offset_from"]]
                base_us = np.array(
                    [str(v).removesuffix("Z").removesuffix("+00:00") for v in src.tolist()],
                    dtype="datetime64[us]",
                )
                lo_s = float(params.get("offset_min_seconds", 0.0))
                hi_s = float(params.get("offset_max_seconds", 3600.0))
                if params.get("offset_distribution", "uniform") == "exponential":
                    span = max(hi_s - lo_s, 1.0)
                    deltas = np.clip(lo_s + rng.exponential(span / 3.0, count), lo_s, hi_s)
                else:
                    deltas = rng.uniform(lo_s, hi_s, count)
                shifted = base_us + np.rint(deltas * 1_000_000.0).astype("timedelta64[us]")
                return np.datetime_as_string(shifted, unit="us", timezone="UTC")
            start = datetime.fromisoformat(params.get("start", "2020-01-01"))
            end = datetime.fromisoformat(params.get("end", "2030-01-01"))
            start = start.replace(tzinfo=UTC) if start.tzinfo is None else start
            end = end.replace(tzinfo=UTC) if end.tzinfo is None else end
            if params.get("mode", "uniform") == "poisson_monotonic":
                rate_hr = float(params.get("rate_per_hour", 60.0))
                mean_dt = 3600.0 / rate_hr
                base_t = start.timestamp() + (int(indices[0]) * mean_dt if count else 0.0)
                deltas = rng.exponential(mean_dt, count)
                times = np.minimum(base_t + np.cumsum(deltas), end.timestamp())
            else:
                times = rng.uniform(start.timestamp(), end.timestamp(), count)
            return _format_utc_timestamps(times)
        raise ValueError(f"Unsupported conditional generator: {generator}")

    def _field(
        self,
        table: dict,
        field: dict,
        indices: np.ndarray,
        rng: np.random.Generator,
        u: np.ndarray | None,
        columns: dict[str, np.ndarray],
        paired_fk_indices: dict[str, np.ndarray] | None = None,
    ) -> np.ndarray:
        count, generator, params = len(indices), field["generator"], field["params"]
        seed = stable_seed(self.effective_seed, table["name"], field["name"])
        if generator in {"sequence", "uuid", "objectid", "hash"}:
            return key_values(field, indices, seed)
        if generator == "foreign_key":
            parent = self.table_map[params["parent_table"]]
            parent_field = next(
                f for f in parent["fields"] if f["name"] == params.get("parent_field", "id")
            )
            parent_seed = stable_seed(self.effective_seed, parent["name"], parent_field["name"])
            if paired_fk_indices and field["name"] in paired_fk_indices:
                parent_indices = paired_fk_indices[field["name"]]
                return key_values(parent_field, parent_indices, parent_seed)
            if params.get("acyclic"):
                p_idx = np.empty(count, dtype=np.int64)
                has_root = False
                for pos, row_idx in enumerate(indices.tolist()):
                    if row_idx <= 0:
                        p_idx[pos] = 0
                        has_root = True
                    else:
                        p_idx[pos] = int(rng.integers(0, row_idx))
                vals = key_values(parent_field, p_idx, parent_seed)
                if has_root:
                    obj = vals.astype(object)
                    obj[indices <= 0] = None
                    return obj
                return vals
            size = parent["rows_count"]
            if params.get("unique"):
                factor = stable_seed(seed, "factor") % size or 1
                while math.gcd(factor, size) != 1:
                    factor = (factor + 1) % size or 1
                parent_indices = (indices * factor + seed % size) % size
            else:
                fk_dist = params.get("distribution", "uniform")
                param = params.get("param")
                if fk_dist == "zipf":
                    parent_indices = (rng.zipf(param or 1.5, count) - 1) % size
                elif fk_dist == "pareto":
                    parent_indices = (
                        np.floor(rng.pareto(param or 2.0, count) * 10).astype(np.int64) % size
                    )
                elif fk_dist == "poisson":
                    parent_indices = rng.poisson(param or 5.0, count) % size
                else:
                    parent_indices = rng.integers(0, size, count)
            return key_values(parent_field, parent_indices, parent_seed)
        if generator == "constant":
            return object_column([params["value"]] * count)
        if generator in {"object", "array", "one_of"}:
            return object_column(
                _nested_values(
                    {"type": "json", "generator": generator, "params": params},
                    count,
                    indices,
                    rng,
                    seed,
                )
            )
        if "condition_on" in params:
            cond = params["condition_on"]
            src_vals = columns[cond["field"]].tolist()
            cases = cond["cases"]
            default_ov = cond.get("default", {})
            groups: dict[str, list[int]] = {}
            for pos, v in enumerate(src_vals):
                key = str(v) if str(v) in cases else "__default__"
                groups.setdefault(key, []).append(pos)
            out: np.ndarray | None = None
            for key, positions in groups.items():
                pos_arr = np.asarray(positions, dtype=np.int64)
                ov = cases[key] if key != "__default__" else default_ov
                merged_params = {k: v for k, v in params.items() if k != "condition_on"}
                merged_params.update(ov)
                sub_field = {**field, "params": merged_params}
                sub_u = u[pos_arr] if u is not None else None
                sub_cols = {k: v[pos_arr] for k, v in columns.items()}
                sub_res = self._sample_unconditional(
                    table, sub_field, indices[pos_arr], rng, sub_u, sub_cols, seed
                )
                if out is None:
                    out = np.empty(count, dtype=sub_res.dtype)
                elif out.dtype != sub_res.dtype:
                    out = out.astype(object)
                out[pos_arr] = sub_res
            return out if out is not None else np.empty(0)

        if generator in DISTRIBUTIONS or generator in {
            "timeseries",
            "choice",
            "boolean",
            "datetime",
        }:
            return self._sample_unconditional(table, field, indices, rng, u, columns, seed)
        if generator == "template":
            names = list(
                dict.fromkeys(
                    ref
                    for _, ref, _, _ in string.Formatter().parse(params["template"])
                    if ref and ref != "index"
                )
            )
            sources = [columns[name].tolist() for name in names]
            rows = zip(*sources, strict=True) if sources else (tuple() for _ in indices)
            return np.asarray(
                [
                    params["template"].format_map(
                        {**dict(zip(names, row, strict=True)), "index": int(index)}
                    )
                    for row, index in zip(rows, indices, strict=True)
                ]
            )
        if generator == "lookup":
            mapping = params["mapping"]
            return object_column(
                [
                    mapping.get(str(v), params.get("default"))
                    for v in columns[params["source_field"]].tolist()
                ]
            )
        if generator == "grammar":
            runtime = self.rule_packs[params["pack"]]
            bindings = params.get("bindings", {})
            return np.asarray(
                [
                    runtime.grammar(
                        params["rule"],
                        int(index),
                        {
                            slot: columns[source][i].item()
                            if isinstance(columns[source][i], np.generic)
                            else columns[source][i]
                            for slot, source in bindings.items()
                        },
                    )
                    for i, index in enumerate(indices)
                ]
            )
        return text_values(field, indices, rng, columns=columns)

    def _paired_fk_indices(
        table_self, table: dict, indices: np.ndarray
    ) -> dict[str, np.ndarray]:
        """Deterministically map row indices onto unique M:N foreign-key pairs."""
        pk_names = [f["name"] for f in table["fields"] if f["primary_key"]]
        groups = list(table.get("unique_together", []))
        if len(pk_names) >= 2:
            groups.append(pk_names)
        by_name = {f["name"]: f for f in table["fields"]}
        result: dict[str, np.ndarray] = {}
        for group in groups:
            if len(group) == 2 and all(
                by_name.get(fn, {}).get("generator") == "foreign_key" for fn in group
            ):
                fn1, fn2 = group
                if fn1 in result or fn2 in result:
                    continue
                size_a = table_self.table_map[by_name[fn1]["params"]["parent_table"]][
                    "rows_count"
                ]
                size_b = table_self.table_map[by_name[fn2]["params"]["parent_table"]][
                    "rows_count"
                ]
                cap = size_a * size_b
                seed = stable_seed(table_self.effective_seed, table["name"], fn1, fn2)
                mult = seed % cap or 1
                while math.gcd(mult, cap) != 1:
                    mult = (mult + 1) % cap or 1
                shift = stable_seed(seed, "shift") % cap
                pair_idx = (indices * mult + shift) % cap
                result[fn1] = pair_idx // size_b
                result[fn2] = pair_idx % size_b
        return result

    def generate_columns(
        self, table: dict, count: int, row_offset: int = 0
    ) -> dict[str, np.ndarray]:
        """Generate one bounded batch, preserving field order and absolute key indices."""
        if table["name"] in self.scenarios:
            rows = [
                self.scenarios[table["name"]].record(index, copy_record=False)
                for index in range(row_offset, row_offset + count)
            ]
            return {
                field["name"]: object_column([row[field["name"]] for row in rows])
                if field["type"] == "json"
                else np.asarray([row[field["name"]] for row in rows])
                for field in table["fields"]
            }
        indices = np.arange(row_offset, row_offset + count, dtype=np.int64)
        seed = stable_seed(self.effective_seed, table["name"], row_offset)
        quantiles = marginals(
            table, count, np.random.default_rng(seed), cached=self._cholesky.get(table["name"])
        )
        paired_fks = self._paired_fk_indices(table, indices)
        columns: dict[str, np.ndarray] = {}
        for field in table["fields"]:
            rng = np.random.default_rng(stable_seed(seed, field["name"]))
            values = self._field(
                table,
                field,
                indices,
                rng,
                quantiles.get(field["name"]),
                columns,
                paired_fk_indices=paired_fks,
            )
            columns[field["name"]] = anomalies(
                values, field, self.config["global_anomalies"], rng, columns=columns
            )
        return {
            field["name"]: columns.get(field["name"], np.empty(0)) for field in table["fields"]
        }

    def generate_chunk(self, table: dict, count: int, row_offset: int = 0) -> list[dict]:
        """Compatibility/preview adapter; large rule exports call generate_columns instead."""
        return copy.deepcopy(rows_from_columns(self.generate_columns(table, count, row_offset)))

    def preview(self, rows: int = 10) -> dict:
        return {
            t["name"]: self.scenarios[t["name"]].preview(rows)
            if t["name"] in self.scenarios
            else self.generate_chunk(t, min(rows, t["rows_count"]))
            for t in self.tables
        }

    def save(
        self,
        output_dir: str | Path,
        *,
        progress: Callable[[int, int], None] | None = None,
        cancelled: Callable[[], bool] | None = None,
        phase: Callable[[str], None] | None = None,
        audit_progress: Callable[[int, int], None] | None = None,
        yield_ratio: Any = None,
    ) -> list[Path]:
        """Stream files; ZIP packaging is an optional job-manager concern."""
        from zero_data.export import export_dataset

        return export_dataset(
            self,
            Path(output_dir),
            progress=progress,
            cancelled=cancelled,
            phase=phase,
            audit_progress=audit_progress,
            yield_ratio=yield_ratio,
        )
