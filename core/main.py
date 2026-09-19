"""
Zero Data Generator: Core Mathematical Engine & CLI.
Vectorized data generator supporting multi-table DAGs, correlations, and anomalies.

Notes:
[1] Streams chunks to CSV in append mode to keep RAM usage constant.
[2] Enforces referential integrity by caching parent PKs in memory.
[3] Samples null and outlier masks on orthogonal index subsets.
"""

import argparse
import json
from pathlib import Path
import sys
import uuid
import numpy as np
import pandas as pd

try:
    from core.relations import DependencyResolver, PrimaryKeyRegistry
    from core.distributions import DistributionSampler
    from core.correlations import CopulaEngine
    from core.rag import RecipeRetriever
    from core.schema import SchemaValidator
    from core.ai_operator import AIOperator
except ImportError:
    from relations import DependencyResolver, PrimaryKeyRegistry
    from distributions import DistributionSampler
    from correlations import CopulaEngine
    from rag import RecipeRetriever
    from schema import SchemaValidator
    from ai_operator import AIOperator

try:
    from faker import Faker
    _FAKER_INSTANCE = Faker()
except ImportError:
    _FAKER_INSTANCE = None

DEFAULT_FIRST_NAMES = [
    "Alexander", "Anna", "Andrew", "Ashley", "Anthony", "Amanda", "Arthur", "Alice",
    "Benjamin", "Barbara", "Brian", "Betty", "Brandon", "Beverly", "Bruce", "Brenda",
    "Christopher", "Catherine", "Charles", "Carol", "Christian", "Christina", "Carl", "Cynthia",
    "David", "Daniel", "Diana", "Donna", "Dennis", "Deborah", "Douglas", "Danielle",
    "Edward", "Elizabeth", "Eric", "Emily", "Ethan", "Evelyn", "Eugene", "Emma",
    "Frank", "Frances", "George", "Gloria", "Gregory", "Grace", "Gerald", "Gary",
    "Henry", "Helen", "Harold", "Hannah", "Heather", "Harry", "Howard", "Hazel",
    "Ian", "Isabella", "Jack", "Jessica", "James", "Jennifer", "John", "Julia",
    "Joseph", "Joan", "Joshua", "Judith", "Justin", "Joyce", "Jordan", "Jacqueline",
    "Kevin", "Karen", "Keith", "Kathleen", "Kenneth", "Katherine", "Kyle", "Kelly",
    "Lucas", "Laura", "Lawrence", "Linda", "Louis", "Lisa", "Logan", "Lauren",
    "Michael", "Mary", "Matthew", "Margaret", "Mark", "Melissa", "Mason", "Michelle",
    "Nicholas", "Nancy", "Nathan", "Nicole", "Noah", "Natalie", "Neil", "Naomi",
    "Oliver", "Olivia", "Patrick", "Patricia", "Peter", "Pamela", "Paul", "Paula",
    "Richard", "Rachel", "Robert", "Rebecca", "Raymond", "Ruth", "Ronald", "Rose",
    "Samuel", "Sarah", "Stephen", "Susan", "Steven", "Stephanie", "Scott", "Sandra",
    "Thomas", "Teresa", "Timothy", "Tara", "Tyler", "Tiffany", "Terry", "Tamara",
    "Victor", "Victoria", "Vincent", "Virginia", "William", "Wendy", "Walter", "Whitney",
    "Zachary", "Zoe"
]

DEFAULT_LAST_NAMES = [
    "Smith", "Johnson", "Williams", "Brown", "Jones", "Garcia", "Miller", "Davis",
    "Rodriguez", "Martinez", "Hernandez", "Lopez", "Gonzalez", "Wilson", "Anderson", "Thomas",
    "Taylor", "Moore", "Jackson", "Martin", "Lee", "Perez", "Thompson", "White",
    "Harris", "Sanchez", "Clark", "Ramirez", "Lewis", "Robinson", "Walker", "Young",
    "Allen", "King", "Wright", "Scott", "Torres", "Nguyen", "Hill", "Flores",
    "Green", "Adams", "Nelson", "Baker", "Hall", "Rivera", "Campbell", "Mitchell",
    "Carter", "Roberts", "Gomez", "Phillips", "Evans", "Turner", "Diaz", "Parker",
    "Cruz", "Edwards", "Collins", "Reyes", "Stewart", "Morris", "Morales", "Murphy",
    "Cook", "Rogers", "Gutierrez", "Ortiz", "Morgan", "Cooper", "Peterson", "Bailey",
    "Reed", "Kelly", "Howard", "Ramos", "Kim", "Cox", "Ward", "Richardson",
    "Watson", "Brooks", "Chavez", "Wood", "James", "Bennett", "Gray", "Mendoza",
    "Ruiz", "Hughes", "Price", "Alvarez", "Castillo", "Sanders", "Patel", "Myers",
    "Long", "Ross", "Foster", "Jimenez", "Powell", "Jenkins", "Perry", "Russell",
    "Sullivan", "Bell", "Coleman", "Butler", "Henderson", "Barnes", "Gonzales", "Fisher",
    "Vasquez", "Simmons", "Romero", "Jordan", "Patterson", "Alexander", "Hamilton", "Graham",
    "Reynolds", "Griffin", "Wallace", "More", "West", "Cole", "Hayes", "Bryant",
    "Herrera", "Gibson", "Ellis", "Tran", "Medina", "Aguilar", "Stevens", "Murray",
    "Ford", "Castro", "Marshall", "Owens", "Harrison", "Fernandez", "McDonald", "Woods"
]


class DataGenerator:
    """Core generator executing math sampling, DAG resolution, and disk streaming."""

    def __init__(
        self,
        config: dict | None = None,
        config_path: Path | str | None = None,
    ):
        if config is not None:
            self.config = config
            self.config_path = None
        else:
            self.config_path = self._resolve_config_path(config_path)
            self.config = self._load_config()

        SchemaValidator.assert_valid(self.config)
        self.tables = self._normalize_tables(self.config)
        self.registry = PrimaryKeyRegistry()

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
        """Orders tables using DAG topological sort [2]."""
        if "tables" in config and isinstance(config["tables"], list):
            tables = config["tables"]
        else:
            tables = [
                {
                    "name": config.get("table_name", "data"),
                    "rows_count": int(config.get("rows_count", 10000)),
                    "fields": config.get("fields", []),
                    "correlations": config.get("correlations"),
                }
            ]
        return DependencyResolver.resolve_order(tables)

    @staticmethod
    def generate_uuid(rows_count: int) -> list[str]:
        return [str(uuid.uuid4()) for _ in range(rows_count)]

    @staticmethod
    def generate_random_name_dict(rows_count: int, params: dict | None = None) -> np.ndarray:
        params = params or {}
        first_names = params.get("first_names", DEFAULT_FIRST_NAMES)
        last_names = params.get("last_names", DEFAULT_LAST_NAMES)
        full_names_list = params.get("names")

        if full_names_list:
            return np.random.choice(full_names_list, size=rows_count)

        firsts = np.random.choice(first_names, size=rows_count)
        lasts = np.random.choice(last_names, size=rows_count)
        return np.char.add(np.char.add(firsts, " "), lasts)

    @staticmethod
    def generate_weighted_choice(rows_count: int, params: dict | None = None) -> np.ndarray:
        if not params:
            raise ValueError("Parameters for 'weighted_choice' cannot be empty.")

        options = list(params.keys())
        raw_weights = np.array(list(params.values()), dtype=float)
        total_weight = raw_weights.sum()

        if total_weight <= 0:
            raise ValueError("Sum of weights must be greater than 0.")

        probabilities = raw_weights / total_weight
        return np.random.choice(options, size=rows_count, p=probabilities)

    @staticmethod
    def generate_faker_data(rows_count: int, params: dict | None = None) -> list:
        if _FAKER_INSTANCE is None:
            raise ImportError("Package 'faker' is not installed.")
        params = params or {}
        provider = params.get("provider", "name")
        func = getattr(_FAKER_INSTANCE, provider, _FAKER_INSTANCE.name)
        return [func() for _ in range(rows_count)]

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
            raise ValueError("foreign_key generator requires 'parent_table' parameter.")

        return self.registry.sample_keys(
            parent_table=parent_table,
            parent_field=parent_field,
            count=rows_count,
            distribution=distribution,
            unique=unique,
            distribution_params=dist_params,
        )

    @staticmethod
    def _generate_numeric_outliers(
        count: int,
        field_type: str,
        params: dict,
        edge_cases: dict,
        sample_data: np.ndarray,
    ) -> np.ndarray:
        outlier_min = edge_cases.get("outlier_min")
        outlier_max = edge_cases.get("outlier_max")

        if outlier_min is not None and outlier_max is not None:
            outliers = np.random.uniform(float(outlier_min), float(outlier_max), size=count)
        elif outlier_max is not None:
            outliers = np.random.uniform(float(outlier_max) * 0.5, float(outlier_max), size=count)
        elif outlier_min is not None:
            outliers = np.random.uniform(float(outlier_min), float(outlier_min) * 1.5, size=count)
        else:
            mean = params.get("mean")
            std_dev = params.get("std_dev")

            if mean is None:
                mean = float(np.mean(sample_data)) if len(sample_data) > 0 else 0.0
            else:
                mean = float(mean)

            if std_dev is None:
                std_dev = float(np.std(sample_data)) if len(sample_data) > 0 else 1.0
            else:
                std_dev = float(std_dev)

            scale = std_dev if std_dev > 0 else (abs(mean) if mean != 0 else 10.0)
            multiplier = np.random.uniform(5.0, 10.0, size=count)

            min_val = params.get("min")
            max_val = params.get("max")
            side = edge_cases.get("outlier_side")

            if side == "positive":
                base = float(max_val) if max_val is not None else mean
                outliers = base + multiplier * scale
            elif side == "negative":
                base = float(min_val) if min_val is not None else mean
                outliers = base - multiplier * scale
            elif min_val is not None and float(min_val) >= 0:
                base = float(max_val) if max_val is not None else mean
                outliers = base + multiplier * scale
            else:
                directions = np.random.choice([1.0, -1.0], size=count)
                outliers = mean + directions * multiplier * scale

        if field_type == "integer":
            return np.round(outliers).astype(int)
        elif field_type == "decimal":
            precision = int(params.get("precision", 2))
            return np.round(outliers, precision)
        elif field_type == "float":
            precision = params.get("precision")
            if precision is not None:
                return np.round(outliers, int(precision))

        return outliers

    @classmethod
    def apply_edge_cases(
        cls,
        data: np.ndarray | list,
        field: dict,
        rows_count: int,
    ) -> pd.Series:
        """Injects nulls and numerical outliers on orthogonal masks [3]."""
        edge_cases = field.get("edge_cases") or {}
        null_prob = float(edge_cases.get("null_probability", 0.0) or 0.0)
        outlier_prob = float(edge_cases.get("outlier_probability", 0.0) or 0.0)

        null_prob = max(0.0, min(1.0, null_prob))
        outlier_prob = max(0.0, min(1.0, outlier_prob))

        field_type = field.get("type", "string")
        is_numeric = field_type in ("integer", "decimal", "float")

        if not isinstance(data, np.ndarray):
            data = np.array(data)

        if null_prob == 0.0 and (not is_numeric or outlier_prob == 0.0):
            if field_type == "integer":
                return pd.Series(data, dtype="int64")
            return pd.Series(data)

        # Sample nulls mask
        null_mask = (
            np.random.random(size=rows_count) < null_prob
            if null_prob > 0.0
            else np.zeros(rows_count, dtype=bool)
        )

        # Sample outliers mask on non-null rows [3]
        if is_numeric and outlier_prob > 0.0:
            eligible_indices = np.where(~null_mask)[0]
            if len(eligible_indices) > 0:
                outlier_submask = np.random.random(size=len(eligible_indices)) < outlier_prob
                outlier_indices = eligible_indices[outlier_submask]
                outlier_count = len(outlier_indices)

                if outlier_count > 0:
                    params = field.get("params", {})
                    outliers = cls._generate_numeric_outliers(
                        count=outlier_count,
                        field_type=field_type,
                        params=params,
                        edge_cases=edge_cases,
                        sample_data=data,
                    )
                    data = data.copy()
                    data[outlier_indices] = outliers

        # Apply nulls using nullable types (Int64 avoids int -> float cast)
        if null_prob > 0.0:
            if field_type == "integer":
                series = pd.Series(data, dtype="Int64")
                series[null_mask] = pd.NA
            elif field_type in ("decimal", "float"):
                series = pd.Series(data, dtype=float)
                series[null_mask] = np.nan
            else:
                series = pd.Series(data, dtype=object)
                series[null_mask] = None
            return series

        if field_type == "integer":
            return pd.Series(data, dtype="int64")
        return pd.Series(data)

    def generate_field(
        self,
        field: dict,
        rows_count: int,
        u: np.ndarray | None = None,
    ) -> pd.Series:
        generator_name = field.get("generator")
        field_type = field.get("type", "string")
        params = field.get("params", {})

        if generator_name == "unique_id":
            data = self.generate_uuid(rows_count)
        elif generator_name == "random_name_dict":
            data = self.generate_random_name_dict(rows_count, params)
        elif generator_name == "normal_distribution":
            data = DistributionSampler.normal(rows_count, field_type, params, u=u)
        elif generator_name == "uniform_distribution":
            data = DistributionSampler.uniform(rows_count, field_type, params, u=u)
        elif generator_name == "lognormal_distribution":
            data = DistributionSampler.lognormal(rows_count, field_type, params, u=u)
        elif generator_name == "exponential_distribution":
            data = DistributionSampler.exponential(rows_count, field_type, params, u=u)
        elif generator_name == "poisson_distribution":
            data = DistributionSampler.poisson(rows_count, field_type, params, u=u)
        elif generator_name == "beta_distribution":
            data = DistributionSampler.beta(rows_count, field_type, params, u=u)
        elif generator_name == "weighted_choice":
            data = self.generate_weighted_choice(rows_count, params)
        elif generator_name == "faker":
            data = self.generate_faker_data(rows_count, params)
        elif generator_name == "foreign_key":
            data = self.generate_foreign_key(rows_count, params)
        else:
            raise NotImplementedError(
                f"Generator '{generator_name}' not supported for field '{field.get('name')}'."
            )

        return self.apply_edge_cases(data, field, rows_count)

    def generate_chunk(self, table: dict, chunk_size: int) -> pd.DataFrame:
        table_name = table.get("name", "data")
        fields = table.get("fields", [])
        correlations_config = table.get("correlations") or self.config.get("correlations")
        available_field_names = [f.get("name") for f in fields if f.get("name")]

        marginals = CopulaEngine.generate_correlated_marginals(
            rows_count=chunk_size,
            correlations_config=correlations_config,
            available_fields=available_field_names,
        )

        data = {}
        for field in fields:
            field_name = field.get("name")
            if not field_name:
                continue
            u = marginals.get(field_name)
            series = self.generate_field(field, chunk_size, u=u)
            data[field_name] = series

            is_primary = field.get("primary_key") or (
                field.get("generator") == "unique_id" and "primary_key" not in field
            )
            if is_primary:
                self.registry.register_keys(table_name, field_name, series.values)

        return pd.DataFrame(data)

    def generate_dataset(self) -> tuple[str, pd.DataFrame]:
        first_table = self.tables[0]
        table_name = first_table.get("name", "data")
        total_rows = int(first_table.get("rows_count", 1000))
        return table_name, self.generate_chunk(first_table, total_rows)

    def save(self, output_dir: Path | str | None = None, chunk_size: int = 50000) -> list[Path]:
        """Streams tables to CSV in chunks [1]."""
        if output_dir:
            out_dir = Path(output_dir)
        else:
            project_root = Path(__file__).resolve().parent.parent
            out_dir = project_root / "output"

        out_dir.mkdir(parents=True, exist_ok=True)
        saved_files = []

        for table in self.tables:
            table_name = table.get("name", "data")
            total_rows = int(table.get("rows_count", 10000))
            output_file = out_dir / f"{table_name}.csv"

            if output_file.exists():
                output_file.unlink()

            rows_generated = 0
            is_first_chunk = True

            while rows_generated < total_rows:
                current_chunk_size = min(chunk_size, total_rows - rows_generated)
                df = self.generate_chunk(table, current_chunk_size)
                df.to_csv(output_file, mode="a", index=False, header=is_first_chunk)

                rows_generated += current_chunk_size
                is_first_chunk = False

            saved_files.append(output_file)

        return saved_files


def run(
    config: dict | None = None,
    config_path: Path | str | None = None,
    output_dir: Path | str | None = None,
) -> list[Path]:
    generator = DataGenerator(config=config, config_path=config_path)
    output_files = generator.save(output_dir=output_dir)
    for table, file_path in zip(generator.tables, output_files):
        print(f"Generated {table.get('rows_count', 0)} rows -> {file_path}")
    return output_files


def generate_mvp_data():
    return run()


def main():
    parser = argparse.ArgumentParser(description="Zero Data Generator")
    parser.add_argument("config", nargs="?", default=None, help="Path to config JSON")
    parser.add_argument("-o", "--output-dir", default=None, help="Output directory")
    parser.add_argument("--recipe", default=None, help="Run directly from domain recipe")
    parser.add_argument("--search", default=None, help="Search domain recipes using RAG retriever")
    parser.add_argument("--list-recipes", action="store_true", help="List all available domain recipes")
    parser.add_argument("--prompt", default=None, help="Natural language prompt for AI Operator")
    parser.add_argument("--dry-run", action="store_true", help="Output generated config without writing CSVs")

    args = parser.parse_args()

    retriever = RecipeRetriever()

    if args.list_recipes:
        print("Available Domain Recipes:")
        for r in retriever.list_domains():
            print(f"  - {r['domain']}: {r['title']} ({r['tables_count']} tables) - {r['description']}")
        return

    if args.search:
        matches = retriever.search(args.search, top_k=3)
        print(f"RAG search results for: '{args.search}'")
        for recipe, score in matches:
            print(f"  [{score:.3f}] {recipe.get('domain')} - {recipe.get('title')}: {recipe.get('description')}")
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
        run(config=config_dict, config_path=args.config, output_dir=args.output_dir)
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
