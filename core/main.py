r"""
Zero Data Generator: Core Mathematical Engine & CLI.
Vectorized data generator supporting multi-table DAGs, correlations, anomalies, and streaming CSV/NoSQL generation.

Notes:
[1] Streams chunks to CSV in append mode to keep RAM usage constant.
[2] Enforces referential integrity by caching parent PKs in memory.
[3] Samples null and outlier masks on orthogonal index subsets.
[4] Uses Python 3.10+ match/case pattern matching instead of elif or lambdas.
[5] Generates ready-to-use NoSQL MongoDB database dump (.json + import script).
[6] Resolves export format directly from settings.json config for web UI/API workflows.
"""

import argparse
import asyncio
import hashlib
import json
import multiprocessing
import os
from pathlib import Path
import shutil
import struct
import sys
import time
import zipfile
from collections.abc import AsyncGenerator, Callable, Generator
from concurrent.futures import ProcessPoolExecutor, as_completed
from typing import Any

import numpy as np
import pandas as pd

try:
    from core.ai_operator import AIOperator
    from core.correlations import CopulaEngine
    from core.distributions import (
        DistributionSampler,
        TextSampler,
        format_numeric_output,
    )
    from core.rag import RecipeRetriever
    from core.relations import DependencyResolver, PrimaryKeyRegistry
    from core.schema import SchemaValidator
    from core.augmenter import DatasetAugmenter
    from core.validator import StatisticalValidator
except ImportError:
    from ai_operator import AIOperator
    from augmenter import DatasetAugmenter
    from validator import StatisticalValidator
    from correlations import CopulaEngine
    from distributions import (
        DistributionSampler,
        TextSampler,
        format_numeric_output,
    )
    from rag import RecipeRetriever
    from relations import DependencyResolver, PrimaryKeyRegistry
    from schema import SchemaValidator

DEFAULT_FIRST_NAMES = [
    "Alexander", "Anna", "Andrew", "Ashley", "Anthony", "Amanda", "Arthur", "Alice",
    "Benjamin", "Barbara", "Brian", "Betty", "Brandon", "Beverly", "Bruce", "Brenda",
    "Christopher", "Catherine", "Charles", "Carol", "Christian", "Christina", "Carl",
    "Cynthia", "David", "Daniel", "Diana", "Donna", "Dennis", "Deborah", "Douglas",
    "Danielle", "Edward", "Elizabeth", "Eric", "Emily", "Ethan", "Evelyn", "Eugene",
    "Emma", "Frank", "Frances", "George", "Gloria", "Gregory", "Grace", "Gerald",
    "Gary", "Henry", "Helen", "Harold", "Hannah", "Heather", "Harry", "Howard",
    "Hazel", "Ian", "Isabella", "Jack", "Jessica", "James", "Jennifer", "John",
    "Julia", "Joseph", "Joan", "Joshua", "Judith", "Justin", "Joyce", "Jordan",
    "Jacqueline", "Kevin", "Karen", "Keith", "Kathleen", "Kenneth", "Katherine",
    "Kyle", "Kelly", "Lucas", "Laura", "Lawrence", "Linda", "Louis", "Lisa",
    "Logan", "Lauren", "Michael", "Mary", "Matthew", "Margaret", "Mark", "Melissa",
    "Mason", "Michelle", "Nicholas", "Nancy", "Nathan", "Nicole", "Noah", "Natalie",
    "Neil", "Naomi", "Oliver", "Olivia", "Patrick", "Patricia", "Peter", "Pamela",
    "Paul", "Paula", "Richard", "Rachel", "Robert", "Rebecca", "Raymond", "Ruth",
    "Ronald", "Rose", "Samuel", "Sarah", "Stephen", "Susan", "Steven", "Stephanie",
    "Scott", "Sandra", "Thomas", "Teresa", "Timothy", "Tara", "Tyler", "Tiffany",
    "Terry", "Tamara", "Victor", "Victoria", "Vincent", "Virginia", "William",
    "Wendy", "Walter", "Whitney", "Zachary", "Zoe",
]

DEFAULT_LAST_NAMES = [
    "Smith", "Johnson", "Williams", "Brown", "Jones", "Garcia", "Miller", "Davis",
    "Rodriguez", "Martinez", "Hernandez", "Lopez", "Gonzalez", "Wilson", "Anderson",
    "Thomas", "Taylor", "Moore", "Jackson", "Martin", "Lee", "Perez", "Thompson",
    "White", "Harris", "Sanchez", "Clark", "Ramirez", "Lewis", "Robinson", "Walker",
    "Young", "Allen", "King", "Wright", "Scott", "Torres", "Nguyen", "Hill",
    "Flores", "Green", "Adams", "Nelson", "Baker", "Hall", "Rivera", "Campbell",
    "Mitchell", "Carter", "Roberts", "Gomez", "Phillips", "Evans", "Turner", "Diaz",
    "Parker", "Cruz", "Edwards", "Collins", "Reyes", "Stewart", "Morris", "Morales",
    "Murphy", "Cook", "Rogers", "Gutierrez", "Ortiz", "Morgan", "Cooper", "Peterson",
    "Bailey", "Reed", "Kelly", "Howard", "Ramos", "Kim", "Cox", "Ward",
    "Richardson", "Watson", "Brooks", "Chavez", "Wood", "James", "Bennett", "Gray",
    "Mendoza", "Ruiz", "Hughes", "Price", "Alvarez", "Castillo", "Sanders", "Patel",
    "Myers", "Long", "Ross", "Foster", "Jimenez", "Powell", "Jenkins", "Perry",
    "Russell", "Sullivan", "Bell", "Coleman", "Butler", "Henderson", "Barnes",
    "Gonzales", "Fisher", "Vasquez", "Simmons", "Romero", "Jordan", "Patterson",
    "Alexander", "Hamilton", "Graham", "Reynolds", "Griffin", "Wallace", "More",
    "West", "Cole", "Hayes", "Bryant", "Herrera", "Gibson", "Ellis", "Tran",
    "Medina", "Aguilar", "Stevens", "Murray", "Ford", "Castro", "Marshall", "Owens",
    "Harrison", "Fernandez", "McDonald", "Woods",
]

def _worker_generate_csv_part(
    table: dict,
    part_idx: int,
    rows_count: int,
    row_offset: int,
    out_dir_str: str,
    config: dict,
    chunk_size: int = 50000,
    registered_keys: dict[str, Any] | None = None,
    nice_level: int = 10,
) -> tuple[int, str]:
    """
    Independent worker generating a deterministic chunk partition in bounded chunks.
    Ensures constant memory footprint O(chunk_size) and prevents CPU starvation / OOM crashes.
    """
    if hasattr(os, "nice") and nice_level:
        try:
            os.nice(nice_level)
        except OSError:
            pass

    generator = DataGenerator(config=config)
    if registered_keys:
        generator.registry._store = {t: dict(f) for t, f in registered_keys.items()}

    part_file = Path(out_dir_str) / f".{table.get('name', 'table')}_part_{part_idx}.tmp"
    rows_written = 0
    with open(part_file, "w", encoding="utf-8") as pf:
        while rows_written < rows_count:
            curr_c = min(chunk_size, rows_count - rows_written)
            df = generator.generate_chunk(
                table, curr_c, row_offset=row_offset + rows_written
            )
            df.to_csv(pf, index=False, header=False)
            rows_written += curr_c

    return part_idx, str(part_file)

class DataGenerator:
    """Core generator executing math sampling, DAG resolution, anomaly injection, and disk streaming."""

    def __init__(
        self,
        config: dict | None = None,
        config_path: Path | str | None = None,
    ):
        if config is not None:
            self.config = config
            self.config_path = None
        else:
            self.config_path = self._resolve_config_path(custom_path=config_path)
            self.config = self._load_config()

        SchemaValidator.assert_valid(self.config)
        self.global_anomalies = self.config.get("global_anomalies") or {}
        self.tables = self._normalize_tables(self.config)
        self.registry = PrimaryKeyRegistry()
        self._sequence_tracker: dict[str, int] = {}

    @staticmethod
    def _resolve_config_path(custom_path: Path | str | None) -> Path:
        if custom_path:
            p = Path(custom_path)
            if p.is_file():
                return p.resolve()
            raise FileNotFoundError(f"Config not found: {p}")

        candidates = [
            Path.cwd() / "settings.json",
            Path(__file__).resolve().parent.parent / "settings.json",
            Path("/app/settings.json"),
        ]

        for candidate in candidates:
            if candidate.is_file():
                return candidate.resolve()

        raise FileNotFoundError(f"settings.json not found in candidates: {candidates}")

    def _load_config(self) -> dict:
        with open(self.config_path, "r", encoding="utf-8") as f:
            return json.load(f)

    @staticmethod
    def _normalize_tables(config: dict) -> list[dict]:
        """Orders tables using DAG topological sort [2] and normalizes fields."""
        if "tables" in config and isinstance(config["tables"], list):
            tables = config["tables"]
        else:
            tables = [
                {
                    "name": config.get("table_name", "data"),
                    "rows_count": int(
                        config.get("rows_count", config.get("rows", 1000))
                    ),
                    "fields": config.get("fields", []),
                    "correlations": config.get("correlations"),
                }
            ]

        normalized_tables = []
        for t in tables:
            t_copy = dict(t)
            t_copy["rows_count"] = int(t.get("rows_count", t.get("rows", 1000)))
            raw_fields = t.get("fields", [])
            t_copy["fields"] = [SchemaValidator.normalize_field(f) for f in raw_fields]
            normalized_tables.append(t_copy)

        return DependencyResolver.resolve_order(normalized_tables)

    @staticmethod
    def generate_uuid(rows_count: int) -> list[str]:
        return [str(uuid.uuid4()) for _ in range(rows_count)]

    @staticmethod
    def generate_objectid(rows_count: int) -> list[str]:
        """Generates valid 24-character hexadecimal BSON ObjectIds (4B timestamp + 5B machine/pid + 3B counter)."""
        machine_pid = os.urandom(5)
        base_counter = int.from_bytes(os.urandom(3), byteorder="big")
        ids = []
        now = int(time.time())
        for i in range(rows_count):
            counter = (base_counter + i) & 0xFFFFFF
            raw_b = struct.pack(">I", now) + machine_pid + struct.pack(">I", counter)[1:]
            ids.append(raw_b.hex())
        return ids

    @staticmethod
    def generate_hash_id(rows_count: int, params: dict | None = None) -> list[str]:
        """Generates cryptographic or hex hash identifiers (SHA-256, MD5, or custom length)."""
        params = params or {}
        algo = str(params.get("algorithm", "sha256")).lower()
        length = params.get("length")
        prefix = params.get("prefix", "")
        hashes = []
        for _ in range(rows_count):
            token = f"{uuid.uuid4().hex}_{uuid.uuid4().hex}".encode("utf-8")
            match algo:
                case "md5":
                    h = hashlib.md5(token).hexdigest()
                case "sha1":
                    h = hashlib.sha1(token).hexdigest()
                case _:
                    h = hashlib.sha256(token).hexdigest()
            if length:
                h = h[: int(length)]
            hashes.append(f"{prefix}{h}")
        return hashes

    def generate_sequence(
        self, field: dict, rows_count: int, row_offset: int | None = None
    ) -> np.ndarray:
        """Generates sequential integer IDs (autoincrement) across chunks or parallel workers."""
        field_name = field.get("name", "id")
        params = field.get("params", {})
        start = int(params.get("start", 1))
        step = int(params.get("step", 1))
        if row_offset is not None:
            start_val = start + row_offset * step
            end_val = start_val + rows_count * step
            return np.arange(start_val, end_val, step, dtype=int)

        offset = self._sequence_tracker.get(field_name, 0)
        start_val = start + offset
        end_val = start_val + rows_count * step
        self._sequence_tracker[field_name] = offset + rows_count * step
        return np.arange(start_val, end_val, step, dtype=int)

    @staticmethod
    def generate_random_name_dict(
        rows_count: int, params: dict | None = None
    ) -> np.ndarray:
        params = params or {}
        first_names = params.get("first_names", DEFAULT_FIRST_NAMES)
        last_names = params.get("last_names", DEFAULT_LAST_NAMES)
        full_names_list = params.get("names")

        if full_names_list and len(full_names_list) > 0:
            return np.random.choice(full_names_list, size=rows_count)

        firsts = np.random.choice(first_names, size=rows_count)
        lasts = np.random.choice(last_names, size=rows_count)
        return np.char.add(np.char.add(firsts, " "), lasts)

    @staticmethod
    def generate_semantic_text(field: dict, rows_count: int) -> np.ndarray:
        """Generates contextual string values using the Token Bank without hardcoded functions."""
        params = field.get("params", {})
        if (
            "choices" in params
            and isinstance(params["choices"], list)
            and len(params["choices"]) > 0
        ):
            return np.random.choice(params["choices"], size=rows_count)

        raw_gen = str(field.get("generator", "")).lower()
        field_name = str(field.get("name", "")).lower()

        match raw_gen:
            case "semantic_text" | "text" | "string":
                semantic_type = TextSampler.infer_semantic_type(field_name)
            case _:
                semantic_type = raw_gen

        return TextSampler.semantic_text(rows_count, semantic_type=semantic_type)

    @staticmethod
    def generate_weighted_choice(
        rows_count: int, params: dict | None = None
    ) -> np.ndarray:
        if not params:
            return np.random.choice(["Active", "Inactive", "Pending"], size=rows_count)

        options = list(params.keys())
        try:
            raw_weights = np.array([float(params[k]) for k in options], dtype=float)
            total_weight = raw_weights.sum()
            probabilities = (raw_weights / total_weight) if total_weight > 0 else None
        except Exception:
            probabilities = None

        return np.random.choice(options, size=rows_count, p=probabilities)

    def generate_foreign_key(
        self,
        rows_count: int,
        params: dict | None = None,
    ) -> np.ndarray:
        """Samples foreign keys referencing parent table primary keys [2]."""
        params = params or {}
        parent_table = params.get("parent_table")
        parent_field = params.get("parent_field", "id")
        distribution = params.get("distribution", "uniform")
        unique = bool(params.get("unique", False))
        dist_params = params.get("distribution_params", {})

        if not parent_table:
            return np.array(self.generate_uuid(rows_count))

        return self.registry.sample_keys(
            parent_table=parent_table,
            parent_field=parent_field,
            count=rows_count,
            distribution=distribution,
            unique=unique,
            distribution_params=dist_params,
        )

    @classmethod
    def _generate_numeric_outliers(
        cls,
        count: int,
        field_type: str,
        params: dict,
        edge_cases: dict,
        sample_data: np.ndarray,
    ) -> np.ndarray:
        """Calculates realistic or extreme numerical outliers based on severity configuration."""
        outlier_min = edge_cases.get("outlier_min")
        outlier_max = edge_cases.get("outlier_max")

        if outlier_min is not None or outlier_max is not None:
            low = (
                float(outlier_min)
                if outlier_min is not None
                else float(outlier_max) * 0.7
            )
            high = (
                float(outlier_max)
                if outlier_max is not None
                else float(outlier_min) * 1.5
            )
            outliers = np.random.uniform(low, high, size=count)
        else:
            mean = float(
                params.get(
                    "mean", np.mean(sample_data) if len(sample_data) > 0 else 0.0
                )
            )
            std_dev = float(
                params.get(
                    "std_dev", np.std(sample_data) if len(sample_data) > 0 else 1.0
                )
            )
            scale = std_dev if std_dev > 0 else (abs(mean) if mean != 0 else 10.0)

            severity_key = str(
                edge_cases.get(
                    "severity", edge_cases.get("outlier_extremeness", "moderate")
                )
            ).lower()
            match severity_key:
                case "mild":
                    mult_min, mult_max = 3.0, 5.0
                case "extreme":
                    mult_min, mult_max = 8.0, 15.0
                case _:
                    mult_min, mult_max = 5.0, 8.0

            if edge_cases.get("outlier_factor") is not None:
                mult_min = float(edge_cases["outlier_factor"])
                mult_max = mult_min * 1.5

            multiplier = np.random.uniform(mult_min, mult_max, size=count)
            min_val = params.get("min")
            max_val = params.get("max")
            side = edge_cases.get("outlier_side", "both")

            match side:
                case "positive" | "positive_only":
                    base = float(max_val) if max_val is not None else mean
                    outliers = base + multiplier * scale
                case "negative" | "negative_only":
                    base = float(min_val) if min_val is not None else mean
                    outliers = base - multiplier * scale
                case _:
                    directions = np.random.choice([1.0, -1.0], size=count)
                    outliers = mean + directions * multiplier * scale

        return format_numeric_output(outliers, field_type, params)

    def apply_edge_cases(
        self,
        data: np.ndarray | list,
        field: dict,
        rows_count: int,
    ) -> pd.Series:
        """Injects nulls and numerical outliers based on field and global anomaly rules [3]."""
        edge_cases = dict(field.get("edge_cases") or field.get("anomalies") or {})

        if self.global_anomalies and self.global_anomalies.get("enabled", True):
            if (
                "null_probability" not in edge_cases
                and "global_null_rate" in self.global_anomalies
            ):
                edge_cases["null_probability"] = self.global_anomalies[
                    "global_null_rate"
                ]
            if (
                "outlier_probability" not in edge_cases
                and "global_outlier_rate" in self.global_anomalies
            ):
                edge_cases["outlier_probability"] = self.global_anomalies[
                    "global_outlier_rate"
                ]
            if "severity" not in edge_cases and "severity" in self.global_anomalies:
                edge_cases["severity"] = self.global_anomalies["severity"]

        null_prob = max(
            0.0, min(1.0, float(edge_cases.get("null_probability", 0.0) or 0.0))
        )
        outlier_prob = max(
            0.0, min(1.0, float(edge_cases.get("outlier_probability", 0.0) or 0.0))
        )

        field_type = field.get("type", "string")
        is_numeric = field_type in ("integer", "decimal", "float")

        if not isinstance(data, np.ndarray):
            data = np.array(data)

        if null_prob == 0.0 and (not is_numeric or outlier_prob == 0.0):
            return (
                pd.Series(data, dtype="int64")
                if field_type == "integer"
                else pd.Series(data)
            )

        null_mask = (
            np.random.random(size=rows_count) < null_prob
            if null_prob > 0.0
            else np.zeros(rows_count, dtype=bool)
        )

        if is_numeric and outlier_prob > 0.0:
            eligible_indices = np.where(~null_mask)[0]
            if len(eligible_indices) > 0:
                outlier_submask = (
                    np.random.random(size=len(eligible_indices)) < outlier_prob
                )
                outlier_indices = eligible_indices[outlier_submask]
                outlier_count = len(outlier_indices)

                if outlier_count > 0:
                    params = field.get("params", {})
                    outliers = self._generate_numeric_outliers(
                        count=outlier_count,
                        field_type=field_type,
                        params=params,
                        edge_cases=edge_cases,
                        sample_data=data,
                    )
                    data = data.copy()
                    data[outlier_indices] = outliers

        # Apply nulls using match/case pattern matching
        if null_prob > 0.0:
            match field_type:
                case "integer":
                    series = pd.Series(data, dtype="Int64")
                    series[null_mask] = pd.NA
                case "decimal" | "float":
                    series = pd.Series(data, dtype=float)
                    series[null_mask] = np.nan
                case _:
                    series = pd.Series(data, dtype=object)
                    series[null_mask] = None
            return series

        return (
            pd.Series(data, dtype="int64")
            if field_type == "integer"
            else pd.Series(data)
        )

    def generate_field(
        self,
        field: dict,
        rows_count: int,
        u: np.ndarray | None = None,
        row_offset: int | None = None,
    ) -> pd.Series:
        """Generates a column series using Python 3.10+ match/case."""
        generator_name = field.get("generator", "semantic_text")
        field_type = field.get("type", "string")
        params = field.get("params", {})

        match generator_name:
            case "unique_id":
                data = self.generate_uuid(rows_count)
            case "object_id" | "objectid" | "bson_id":
                data = self.generate_objectid(rows_count)
            case "hash_id":
                data = self.generate_hash_id(rows_count, params)
            case "sequence":
                data = self.generate_sequence(field, rows_count, row_offset=row_offset)
            case "random_name_dict":
                data = self.generate_random_name_dict(rows_count, params)
            case "normal_distribution":
                data = DistributionSampler.normal(rows_count, field_type, params, u=u)
            case "uniform_distribution":
                data = DistributionSampler.uniform(rows_count, field_type, params, u=u)
            case "lognormal_distribution":
                data = DistributionSampler.lognormal(
                    rows_count, field_type, params, u=u
                )
            case "exponential_distribution":
                data = DistributionSampler.exponential(
                    rows_count, field_type, params, u=u
                )
            case "poisson_distribution":
                data = DistributionSampler.poisson(rows_count, field_type, params, u=u)
            case "beta_distribution":
                data = DistributionSampler.beta(rows_count, field_type, params, u=u)
            case "boolean":
                data = DistributionSampler.boolean(rows_count, params)
            case "datetime_range":
                data = DistributionSampler.datetime_range(rows_count, params)
            case "weighted_choice":
                data = self.generate_weighted_choice(rows_count, params)
            case "foreign_key":
                data = self.generate_foreign_key(rows_count, params)
            case _:
                data = self.generate_semantic_text(field, rows_count)

        return self.apply_edge_cases(data, field, rows_count)

    def generate_chunk(
        self, table: dict, chunk_size: int, row_offset: int | None = None
    ) -> pd.DataFrame:
        """Generates a chunk of rows for a specific table with coherent geo pairs and correlated marginals."""
        table_name = table.get("name", "data")
        fields = table.get("fields", [])
        correlations_config = table.get("correlations") or self.config.get(
            "correlations"
        )
        available_field_names = [f.get("name") for f in fields if f.get("name")]

        marginals = CopulaEngine.generate_correlated_marginals(
            rows_count=chunk_size,
            correlations_config=correlations_config,
            available_fields=available_field_names,
        )

        # Detect coherent city / country fields in schema
        city_field = None
        country_field = None
        for f in fields:
            f_name_lower = str(f.get("name", "")).lower()
            f_gen = str(f.get("generator", "")).lower()
            if f_name_lower in ("city", "town") or f_gen == "city":
                if city_field is None:
                    city_field = f
            elif f_name_lower in ("country", "nation") or f_gen == "country":
                if country_field is None:
                    country_field = f

        geo_cities = None
        geo_countries = None
        if city_field and country_field:
            edge_cfg = country_field.get("edge_cases") or city_field.get("edge_cases") or {}
            mismatch_p = float(edge_cfg.get("mismatch_probability", 0.0))
            geo_cities, geo_countries = TextSampler.sample_geo_pairs(
                chunk_size, mismatch_probability=mismatch_p
            )

        data = {}
        for field in fields:
            field_name = field.get("name")
            if not field_name:
                continue

            if field is city_field and geo_cities is not None:
                series = self.apply_edge_cases(pd.Series(geo_cities), field, chunk_size)
            elif field is country_field and geo_countries is not None:
                series = self.apply_edge_cases(pd.Series(geo_countries), field, chunk_size)
            else:
                u = marginals.get(field_name)
                series = self.generate_field(field, chunk_size, u=u, row_offset=row_offset)

            data[field_name] = series

            is_primary = field.get("primary_key") or (
                field.get("generator") in ("unique_id", "sequence", "hash_id", "object_id", "objectid")
                and "primary_key" not in field
            )
            if is_primary:
                self.registry.register_keys(table_name, field_name, series.values)

        return pd.DataFrame(data)

    def generate_dataset(self) -> tuple[str, pd.DataFrame]:
        first_table = self.tables[0]
        table_name = first_table.get("name", "data")
        total_rows = int(first_table.get("rows_count", 1000))
        return table_name, self.generate_chunk(first_table, total_rows)

    @staticmethod
    def _resolve_safe_workers(
        workers: int | None = None, total_rows: int = 0
    ) -> int:
        """
        Safely resolves worker process count to prevent 100% CPU lockups and system crashes.
        - Celery / daemon processes: strictly 1 worker (avoids nested multiprocessing fork bombs).
        - Small / medium datasets (< 50,000 rows): 1 worker (sync chunk streaming is faster and zero-overhead).
        - Multi-worker: capped at min(4, max(1, os.cpu_count() - 1)) so CPU cores are never starved.
        """
        if workers is not None:
            if workers <= 1:
                return 1
            max_allowed = max(1, (os.cpu_count() or 1) - 1)
            return min(workers, max_allowed)

        # Celery worker or daemon process detection
        if (
            "celery" in sys.argv[0].lower()
            or os.environ.get("CELERY_BROKER_URL")
            or (hasattr(multiprocessing, "current_process") and multiprocessing.current_process().name != "MainProcess")
        ):
            return 1

        # Datasets under 50,000 rows generate in < 0.5s synchronously without process spawning overhead
        if total_rows < 50000:
            return 1

        cpu = os.cpu_count() or 1
        if cpu <= 2:
            return 1
        # Leave at least 1 core (and preferably half the cores) free for OS, desktop, and other tasks
        return max(1, min(4, cpu // 2, cpu - 1))

    def iter_chunks(
        self,
        table: dict,
        chunk_size: int = 50000,
        row_offset: int = 0,
    ) -> Generator[pd.DataFrame, None, None]:
        """Synchronous chunk generator yielding DataFrames one chunk at a time with constant RAM."""
        total_rows = int(table.get("rows_count", 1000))
        generated = 0
        while generated < total_rows:
            current_c = min(chunk_size, total_rows - generated)
            df = self.generate_chunk(table, current_c, row_offset=row_offset + generated)
            yield df
            generated += current_c

    async def iter_chunks_async(
        self,
        table: dict,
        chunk_size: int = 50000,
        row_offset: int = 0,
        throttle_pause: float = 0.0,
    ) -> AsyncGenerator[pd.DataFrame, None]:
        """
        Asynchronously yields chunk DataFrames without blocking the event loop.
        Cooperatively yields control back to the event loop between chunks.
        """
        total_rows = int(table.get("rows_count", 1000))
        generated = 0
        while generated < total_rows:
            current_c = min(chunk_size, total_rows - generated)
            df = await asyncio.to_thread(
                self.generate_chunk, table, current_c, row_offset + generated
            )
            yield df
            generated += current_c
            if throttle_pause > 0:
                await asyncio.sleep(throttle_pause)
            else:
                await asyncio.sleep(0)

    async def save_async(
        self,
        output_dir: Path | str | None = None,
        chunk_size: int = 50000,
        create_zip: bool = False,
        export_format: str | None = None,
        workers: int | None = 1,
        progress_callback: Callable[[int, int], None] | None = None,
        throttle_pause: float = 0.0,
    ) -> list[Path]:
        """
        Asynchronous wrapper executing save in a separate thread
        to maintain total event loop responsiveness and prevent freezing.
        """
        return await asyncio.to_thread(
            self.save,
            output_dir=output_dir,
            chunk_size=chunk_size,
            create_zip=create_zip,
            export_format=export_format,
            workers=workers,
            progress_callback=progress_callback,
            throttle_pause=throttle_pause,
        )

    def save_csv(
        self,
        output_dir: Path | str | None = None,
        chunk_size: int = 50000,
        create_zip: bool = False,
        workers: int | None = None,
        progress_callback: Callable[[int, int], None] | None = None,
        throttle_pause: float = 0.0,
    ) -> list[Path]:
        """
        Streams tables to CSV in chunks.
        Supports single-pass streaming with O(1) memory or controlled multi-core processing without freezing the OS.
        """
        out_dir = (
            Path(output_dir)
            if output_dir
            else Path(__file__).resolve().parent.parent / "output"
        )
        out_dir.mkdir(parents=True, exist_ok=True)
        saved_files = []

        for table in self.tables:
            table_name = table.get("name", "data")
            total_rows = int(table.get("rows_count", 1000))
            output_file = out_dir / f"{table_name}.csv"

            if output_file.exists():
                output_file.unlink()

            num_workers = self._resolve_safe_workers(workers, total_rows=total_rows)

            # For smaller datasets, single-worker requests, or Celery, stream directly with O(1) memory
            if num_workers <= 1:
                rows_generated = 0
                is_first_chunk = True
                while rows_generated < total_rows:
                    current_chunk_size = min(chunk_size, total_rows - rows_generated)
                    df = self.generate_chunk(table, current_chunk_size)
                    df.to_csv(output_file, mode="a", index=False, header=is_first_chunk)
                    rows_generated += current_chunk_size
                    is_first_chunk = False
                    if progress_callback:
                        progress_callback(rows_generated, total_rows)
                    if throttle_pause > 0:
                        time.sleep(throttle_pause)
            else:
                # Parallel generation: calculate partition ranges with deterministic offsets
                part_size = max(chunk_size, (total_rows + num_workers - 1) // num_workers)
                partitions = []
                offset = 0
                part_idx = 0
                while offset < total_rows:
                    c_size = min(part_size, total_rows - offset)
                    partitions.append((part_idx, c_size, offset))
                    offset += c_size
                    part_idx += 1

                # Generate header by writing schema column names first and register primary keys
                dummy_df = self.generate_chunk(table, min(chunk_size, total_rows), row_offset=0)
                dummy_df.iloc[0:0].to_csv(output_file, index=False)

                registered_keys = {t: dict(f) for t, f in self.registry._store.items()}
                part_results = {}
                tmp_files_to_clean = []

                try:
                    with ProcessPoolExecutor(max_workers=min(num_workers, len(partitions))) as executor:
                        futures = {
                            executor.submit(
                                _worker_generate_csv_part,
                                table,
                                p_idx,
                                p_rows,
                                p_off,
                                str(out_dir),
                                self.config,
                                chunk_size,
                                registered_keys,
                            ): p_idx
                            for p_idx, p_rows, p_off in partitions
                        }
                        for future in as_completed(futures):
                            p_idx, p_file = future.result()
                            part_results[p_idx] = p_file
                            tmp_files_to_clean.append(Path(p_file))

                    # Fast binary stream assembly via shutil.copyfileobj (zero CPU line-parsing overhead)
                    with open(output_file, "ab") as outfile:
                        for i in range(len(partitions)):
                            tmp_p = Path(part_results[i])
                            if tmp_p.exists():
                                with open(tmp_p, "rb") as infile:
                                    shutil.copyfileobj(infile, outfile, length=1024 * 1024)

                finally:
                    # Guarantee cleanup of all temporary partition files
                    for tmp_p in tmp_files_to_clean:
                        try:
                            if tmp_p.exists():
                                tmp_p.unlink()
                        except OSError:
                            pass

                if progress_callback:
                    progress_callback(total_rows, total_rows)

            saved_files.append(output_file)

        if create_zip and len(saved_files) > 1:
            zip_path = out_dir / f"{self.config.get('project_name', 'dataset')}.zip"
            with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zipf:
                for file_path in saved_files:
                    zipf.write(file_path, arcname=file_path.name)
            return [zip_path] + saved_files

        return saved_files

    @staticmethod
    def _format_bson_record(record: dict, fields: list[dict]) -> dict:
        """Converts raw record into MongoDB Canonical / Relaxed Extended JSON v2 format."""
        field_types = {f.get("name"): str(f.get("type", "string")).lower() for f in fields if f.get("name")}
        field_gens = {f.get("name"): str(f.get("generator", "")).lower() for f in fields if f.get("name")}
        
        bson_doc = {}
        for key, val in record.items():
            if val is None or pd.isna(val):
                bson_doc[key] = None
                continue
            
            f_type = field_types.get(key, "string")
            f_gen = field_gens.get(key, "")
            
            # 1. BSON ObjectId
            if key == "_id" or f_type in ("objectid", "object_id") or f_gen in ("object_id", "objectid", "bson_id"):
                val_str = str(val)
                # Ensure 24 hex characters for valid ObjectId
                if len(val_str) == 24 and all(c in "0123456789abcdefABCDEF" for c in val_str):
                    bson_doc[key] = {"$oid": val_str.lower()}
                else:
                    bson_doc[key] = val_str
            # 2. BSON ISODate
            elif f_type == "datetime" or "timestamp" in key.lower() or "_at" in key.lower():
                val_str = str(val)
                # Normalize space to ISO-8601 'T' and append 'Z' if missing
                iso_str = val_str.replace(" ", "T")
                if not iso_str.endswith("Z"):
                    iso_str += "Z"
                bson_doc[key] = {"$date": iso_str}
            # 3. BSON NumberLong for 64-bit integers
            elif f_type == "integer" and isinstance(val, (int, np.integer)):
                if abs(val) > 2147483647:
                    bson_doc[key] = {"$numberLong": str(val)}
                else:
                    bson_doc[key] = int(val)
            # 4. Standard scalar fields
            else:
                bson_doc[key] = val
        return bson_doc

    def save_nosql(
        self,
        output_dir: Path | str | None = None,
        chunk_size: int = 50000,
        create_zip: bool = True,
        progress_callback: Callable[[int, int], None] | None = None,
        throttle_pause: float = 0.0,
    ) -> list[Path]:
        """
        Generates ready-to-use NoSQL MongoDB collection dump files (.json)
        and an automated restore script (import.sh) [5].
        """
        out_dir = (
            Path(output_dir)
            if output_dir
            else Path(__file__).resolve().parent.parent / "output"
        )
        out_dir.mkdir(parents=True, exist_ok=True)
        db_name = self.config.get(
            "database_name", self.config.get("project_name", "nosql_db")
        )
        saved_files = []
        import_commands = [
            "#!/usr/bin/env bash",
            f"# MongoDB NoSQL Restore Script for database '{db_name}'",
            "set -e",
            "",
        ]

        for table in self.tables:
            table_name = table.get("name", "collection")
            total_rows = int(table.get("rows_count", 1000))
            output_file = out_dir / f"{table_name}.json"

            if output_file.exists():
                output_file.unlink()

            rows_generated = 0
            with open(output_file, "w", encoding="utf-8") as f:
                while rows_generated < total_rows:
                    current_chunk_size = min(chunk_size, total_rows - rows_generated)
                    df = self.generate_chunk(table, current_chunk_size)
                    records = df.replace({np.nan: None, pd.NA: None}).to_dict(
                        orient="records"
                    )
                    fields = table.get("fields", [])
                    for rec in records:
                        bson_doc = self._format_bson_record(rec, fields)
                        f.write(json.dumps(bson_doc, ensure_ascii=False) + "\n")
                    rows_generated += current_chunk_size
                    if progress_callback:
                        progress_callback(rows_generated, total_rows)
                    if throttle_pause > 0:
                        time.sleep(throttle_pause)

            saved_files.append(output_file)
            import_commands.append(
                f'mongoimport --uri="mongodb://localhost:27017" --db="{db_name}" --collection="{table_name}" --file="{table_name}.json"'
            )

        script_file = out_dir / "import.sh"
        script_file.write_text("\n".join(import_commands) + "\n", encoding="utf-8")
        script_file.chmod(0o755)
        saved_files.append(script_file)

        if create_zip:
            zip_path = out_dir / f"{db_name}_mongodb.zip"
            with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zipf:
                for file_path in saved_files:
                    zipf.write(file_path, arcname=file_path.name)
            return [zip_path] + saved_files

        return saved_files

    @staticmethod
    def _map_sql_type(field: dict) -> str:
        """Maps schema type to ANSI / PostgreSQL DDL type using match/case."""
        field_type = str(field.get("type", "string")).lower()
        match field_type:
            case "uuid":
                return "UUID"
            case "integer":
                return "BIGINT"
            case "decimal" | "float":
                return "NUMERIC(15, 2)"
            case "boolean":
                return "BOOLEAN"
            case "datetime":
                return "TIMESTAMP"
            case _:
                return "TEXT"

    @staticmethod
    def _format_sql_value(val: Any) -> str:
        """Formats scalar values for SQL INSERT statements using match/case."""
        if val is None or pd.isna(val):
            return "NULL"
        match val:
            case bool():
                return "TRUE" if val else "FALSE"
            case int() | np.integer():
                return str(val)
            case float() | np.floating():
                return str(val)
            case _:
                escaped = str(val).replace("'", "''")
                return f"'{escaped}'"

    def save_sql(
        self,
        output_dir: Path | str | None = None,
        chunk_size: int = 5000,
        create_zip: bool = True,
        progress_callback: Callable[[int, int], None] | None = None,
        throttle_pause: float = 0.0,
    ) -> list[Path]:
        """
        Generates ready-to-use Relational Database dump (dump.sql with DDL & DML)
        and an automated restore script (import_sql.sh).
        """
        out_dir = (
            Path(output_dir)
            if output_dir
            else Path(__file__).resolve().parent.parent / "output"
        )
        out_dir.mkdir(parents=True, exist_ok=True)
        db_name = self.config.get(
            "database_name", self.config.get("project_name", "relational_db")
        )
        saved_files = []
        dump_file = out_dir / f"{db_name}.sql"

        with open(dump_file, "w", encoding="utf-8") as f:
            f.write("-- Zero Data Generator: PostgreSQL / ANSI SQL Dump\n")
            f.write(f"-- Database: {db_name}\n\n")
            f.write("BEGIN;\n\n")

            # 1. DDL: Create tables in topological DAG order
            for table in self.tables:
                table_name = table.get("name", "table")
                fields = table.get("fields", [])
                cols_def = []
                fk_constraints = []

                for field in fields:
                    f_name = field.get("name")
                    f_sql_type = self._map_sql_type(field)
                    is_pk = bool(field.get("primary_key"))
                    col_str = f'    "{f_name}" {f_sql_type}'
                    if is_pk:
                        col_str += " PRIMARY KEY"
                    cols_def.append(col_str)

                    if field.get("generator") == "foreign_key":
                        params = field.get("params", {})
                        p_table = params.get("parent_table")
                        p_field = params.get("parent_field", "id")
                        if p_table:
                            fk_constraints.append(
                                f'    CONSTRAINT "fk_{table_name}_{f_name}" FOREIGN KEY ("{f_name}") REFERENCES "{p_table}" ("{p_field}") ON DELETE CASCADE'
                            )

                all_defs = cols_def + fk_constraints
                f.write(f'CREATE TABLE IF NOT EXISTS "{table_name}" (\n')
                f.write(",\n".join(all_defs))
                f.write("\n);\n\n")

            # 2. DML: Stream batch INSERT INTO in topological DAG order
            for table in self.tables:
                table_name = table.get("name", "table")
                fields = table.get("fields", [])
                col_names = [f.get("name") for f in fields if f.get("name")]
                cols_header = ", ".join(f'"{c}"' for c in col_names)
                total_rows = int(table.get("rows_count", 1000))

                rows_generated = 0
                while rows_generated < total_rows:
                    current_chunk_size = min(chunk_size, total_rows - rows_generated)
                    df = self.generate_chunk(table, current_chunk_size)
                    records = df.replace({np.nan: None, pd.NA: None}).to_dict(
                        orient="records"
                    )
                    if records:
                        f.write(f'INSERT INTO "{table_name}" ({cols_header}) VALUES\n')
                        row_strings = []
                        for rec in records:
                            val_strings = [
                                self._format_sql_value(rec.get(c)) for c in col_names
                            ]
                            row_strings.append(f"  ({', '.join(val_strings)})")
                        f.write(",\n".join(row_strings))
                        f.write(";\n\n")

                    rows_generated += current_chunk_size
                    if progress_callback:
                        progress_callback(rows_generated, total_rows)
                    if throttle_pause > 0:
                        time.sleep(throttle_pause)

            f.write("COMMIT;\n")

        saved_files.append(dump_file)

        # Generate import_sql.sh restore script for client
        script_file = out_dir / "import_sql.sh"
        script_lines = [
            "#!/usr/bin/env bash",
            f"# PostgreSQL Relational Database Restore Script for '{db_name}'",
            "set -e",
            "",
            f'DB_NAME="${{POSTGRES_DB:-{db_name}}}"',
            'DB_USER="${POSTGRES_USER:-postgres}"',
            'DB_HOST="${POSTGRES_HOST:-localhost}"',
            'DB_PORT="${POSTGRES_PORT:-5432}"',
            "",
            'echo "Checking database existence..."',
            'psql -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -tc "SELECT 1 FROM pg_database WHERE datname = '
            "$DB_NAME"
            '" | grep -q 1 || psql -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -c "CREATE DATABASE "$DB_NAME""',
            "",
            f'echo "Restoring {dump_file.name} into $DB_NAME..."',
            f'psql -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d "$DB_NAME" -f "{dump_file.name}"',
            'echo "Done! Relational database successfully restored."',
            "",
        ]
        script_file.write_text("\n".join(script_lines), encoding="utf-8")
        script_file.chmod(0o755)
        saved_files.append(script_file)

        if create_zip:
            zip_path = out_dir / f"{db_name}_sql.zip"
            with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zipf:
                for file_path in saved_files:
                    zipf.write(file_path, arcname=file_path.name)
            return [zip_path] + saved_files

        return saved_files

    def save(
        self,
        output_dir: Path | str | None = None,
        chunk_size: int = 50000,
        create_zip: bool = False,
        export_format: str | None = None,
        workers: int | None = None,
        progress_callback: Callable[[int, int], None] | None = None,
        throttle_pause: float = 0.0,
    ) -> list[Path]:
        """
        Unified save method supporting CSV, SQL, and NoSQL MongoDB database formats.
        Resolves format with priority: explicit argument -> config field ('format' / 'target_type') -> default 'csv'.
        """
        resolved_format = (
            export_format
            or self.config.get("format")
            or self.config.get("target_type")
            or self.config.get("export_format")
            or "csv"
        )

        match str(resolved_format).lower():
            case "nosql" | "json" | "mongodb":
                return self.save_nosql(
                    output_dir=output_dir,
                    chunk_size=chunk_size,
                    create_zip=True,
                    progress_callback=progress_callback,
                    throttle_pause=throttle_pause,
                )
            case (
                "sql" | "postgres" | "postgresql" | "relational" | "rdbms" | "database"
            ):
                return self.save_sql(
                    output_dir=output_dir,
                    chunk_size=min(chunk_size, 5000),
                    create_zip=True,
                    progress_callback=progress_callback,
                    throttle_pause=throttle_pause,
                )
            case _:
                return self.save_csv(
                    output_dir=output_dir,
                    chunk_size=chunk_size,
                    create_zip=create_zip,
                    workers=workers,
                    progress_callback=progress_callback,
                    throttle_pause=throttle_pause,
                )


def run(
    config: dict | None = None,
    config_path: Path | str | None = None,
    output_dir: Path | str | None = None,
    export_format: str | None = None,
    workers: int | None = None,
    progress_callback: Callable[[int, int], None] | None = None,
    throttle_pause: float = 0.0,
) -> list[Path]:
    generator = DataGenerator(config=config, config_path=config_path)
    output_files = generator.save(
        output_dir=output_dir,
        export_format=export_format,
        workers=workers,
        progress_callback=progress_callback,
        throttle_pause=throttle_pause,
    )
    for file_path in output_files:
        print(f"Generated -> {file_path}")
    return output_files


def generate_mvp_data():
    return run()


def main():
    parser = argparse.ArgumentParser(description="Zero Data Generator")
    parser.add_argument("config", nargs="?", default=None, help="Path to config JSON")
    parser.add_argument("-o", "--output-dir", default=None, help="Output directory")
    parser.add_argument(
        "--workers",
        "-w",
        type=int,
        default=None,
        help="Number of parallel CPU worker processes (defaults to safe auto-detection, capped to prevent CPU saturation)",
    )
    parser.add_argument(
        "--throttle",
        type=float,
        default=0.0,
        help="Optional pause in seconds between chunks to throttle CPU usage (e.g. 0.01)",
    )
    parser.add_argument(
        "--format",
        default=None,
        choices=[
            "csv",
            "nosql",
            "json",
            "mongodb",
            "database",
            "dataset",
            "sql",
            "postgres",
            "postgresql",
            "relational",
            "rdbms",
        ],
        help="Output format: csv/dataset or nosql/mongodb/database (defaults to config field if omitted)",
    )
    parser.add_argument(
        "--recipe", default=None, help="Run directly from domain recipe"
    )
    parser.add_argument(
        "--search", default=None, help="Search domain recipes using RAG retriever"
    )
    parser.add_argument(
        "--list-recipes", action="store_true", help="List all available domain recipes"
    )
    parser.add_argument(
        "--prompt", default=None, help="Natural language prompt for AI Operator"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Output generated config without writing CSVs",
    )
    parser.add_argument(
        "--augment",
        default=None,
        help="Path to existing dataset CSV/JSON to augment with rows or edge cases",
    )
    parser.add_argument(
        "--add-rows",
        type=int,
        default=0,
        help="Number of synthetic rows to append when augmenting existing dataset",
    )
    parser.add_argument(
        "--inject-column",
        default=None,
        help="Target column in existing dataset to inject edge cases into",
    )
    parser.add_argument(
        "--inject-outliers",
        type=float,
        default=0.0,
        help="Outlier probability to inject into target column (0.0 to 1.0)",
    )
    parser.add_argument(
        "--inject-nulls",
        type=float,
        default=0.0,
        help="Null probability to inject into target column (0.0 to 1.0)",
    )
    parser.add_argument(
        "--validate-ks",
        nargs=3,
        metavar=("FILE", "COLUMN", "DIST"),
        default=None,
        help="Run Kolmogorov-Smirnov goodness-of-fit test on file column against dist (normal, uniform, lognormal, expon)",
    )

    args = parser.parse_args()

    if args.augment:
        aug = DatasetAugmenter(args.augment)
        if args.add_rows > 0:
            aug.append_synthetic_rows(args.add_rows)
        if args.inject_column:
            aug.inject_edge_cases(
                column=args.inject_column,
                null_probability=args.inject_nulls,
                outlier_probability=args.inject_outliers,
            )
        out_target = (
            Path(args.output_dir or "output") / f"augmented_{Path(args.augment).name}"
        )
        saved_path = aug.save(out_target)
        print(f"Augmented dataset saved -> {saved_path}")
        return

    if args.validate_ks:
        file_path, col_name, dist_name = args.validate_ks
        df = (
            pd.read_json(file_path, lines=True)
            if file_path.endswith(".json")
            else pd.read_csv(file_path)
        )
        col_data = df[col_name].dropna().astype(float).values
        params = {
            "mean": float(np.mean(col_data)),
            "std_dev": float(np.std(col_data)),
            "min": float(np.min(col_data)),
            "max": float(np.max(col_data)),
            "scale": float(np.mean(col_data)),
        }
        res = StatisticalValidator.verify_kolmogorov_smirnov(
            col_data, dist_name, params
        )
        print(f"KS Test for {col_name} against {dist_name}:")
        print(f"  Statistic: {res['statistic']:.4f}")
        print(f"  P-value:   {res['p_value']:.4e}")
        print(f"  Result:    {'PASSED' if res['passed'] else 'REJECTED'}")
        return

    retriever = RecipeRetriever()

    if args.list_recipes:
        print("Available Domain Recipes:")
        for r in retriever.list_domains():
            print(
                f"  - {r['domain']}: {r['title']} ({r['tables_count']} tables) - {r['description']}"
            )
        return

    if args.search:
        matches = retriever.search(args.search, top_k=3)
        print(f"RAG search results for: '{args.search}'")
        for recipe, score in matches:
            print(
                f"  [{score:.3f}] {recipe.get('domain')} - {recipe.get('title')}: {recipe.get('description')}"
            )
        return

    config_dict = None

    if args.prompt:
        operator = AIOperator(retriever=retriever)
        config_dict = operator.generate_config(args.prompt)
        if args.dry_run:
            print(json.dumps(config_dict, indent=2))
            return

    elif args.recipe:
        config_dict = retriever.get_recipe(args.recipe)
        if not config_dict:
            print(f"Recipe '{args.recipe}' not found.", file=sys.stderr)
            sys.exit(1)

    try:
        run(
            config=config_dict,
            config_path=args.config,
            output_dir=args.output_dir,
            export_format=args.format,
            workers=args.workers,
            throttle_pause=args.throttle,
        )
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
