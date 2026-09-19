import argparse
import json
from pathlib import Path
import sys
import uuid
import numpy as np
import pandas as pd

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
    def __init__(self, config_path: Path | str | None = None):
        self.config_path = self._resolve_config_path(config_path)
        self.config = self._load_config()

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
    def generate_normal_distribution(
        rows_count: int,
        field_type: str,
        params: dict | None = None,
    ) -> np.ndarray:
        params = params or {}
        mean = float(params.get("mean", 0.0))
        std_dev = float(params.get("std_dev", 1.0))
        min_val = params.get("min")
        max_val = params.get("max")

        values = np.random.normal(loc=mean, scale=std_dev, size=rows_count)

        if min_val is not None:
            values = np.maximum(values, float(min_val))
        if max_val is not None:
            values = np.minimum(values, float(max_val))

        if field_type == "integer":
            return np.round(values).astype(int)
        elif field_type == "decimal":
            precision = int(params.get("precision", 2))
            return np.round(values, precision)
        elif field_type == "float":
            precision = params.get("precision")
            if precision is not None:
                return np.round(values, int(precision))
            return values

        return values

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

    def generate_field(self, field: dict, rows_count: int):
        generator_name = field.get("generator")
        field_type = field.get("type", "string")
        params = field.get("params", {})

        if generator_name == "unique_id":
            return self.generate_uuid(rows_count)
        elif generator_name == "random_name_dict":
            return self.generate_random_name_dict(rows_count, params)
        elif generator_name == "normal_distribution":
            return self.generate_normal_distribution(rows_count, field_type, params)
        elif generator_name == "weighted_choice":
            return self.generate_weighted_choice(rows_count, params)
        elif generator_name == "faker":
            return self.generate_faker_data(rows_count, params)
        else:
            raise NotImplementedError(
                f"Generator '{generator_name}' not supported for field '{field.get('name')}'."
            )

    def generate_chunk(self, chunk_size: int) -> pd.DataFrame:
        fields = self.config.get("fields", [])
        data = {}
        for field in fields:
            field_name = field.get("name")
            if field_name:
                data[field_name] = self.generate_field(field, chunk_size)
        return pd.DataFrame(data)

    def save(self, output_dir: Path | str | None = None, chunk_size: int = 50000) -> Path:
        table_name = self.config.get("table_name", "data")
        total_rows = int(self.config.get("rows_count", 10000))

        if output_dir:
            out_dir = Path(output_dir)
        else:
            project_root = Path(__file__).resolve().parent.parent
            out_dir = project_root / "output"

        out_dir.mkdir(parents=True, exist_ok=True)
        output_file = out_dir / f"{table_name}.csv"

        if output_file.exists():
            output_file.unlink()

        rows_generated = 0
        is_first_chunk = True

        while rows_generated < total_rows:
            current_chunk_size = min(chunk_size, total_rows - rows_generated)
            df = self.generate_chunk(current_chunk_size)
            df.to_csv(output_file, mode="a", index=False, header=is_first_chunk)

            rows_generated += current_chunk_size
            is_first_chunk = False

        return output_file


def run(config_path: Path | str | None = None, output_dir: Path | str | None = None) -> Path:
    generator = DataGenerator(config_path=config_path)
    output_file = generator.save(output_dir=output_dir)
    print(f"Generated {generator.config.get('rows_count', 0)} rows -> {output_file}")
    return output_file


def generate_mvp_data():
    return run()


def main():
    parser = argparse.ArgumentParser(description="Zero Data Generator")
    parser.add_argument("config", nargs="?", default=None, help="Path to config JSON")
    parser.add_argument("-o", "--output-dir", default=None, help="Output directory")

    args = parser.parse_args()
    try:
        run(config_path=args.config, output_dir=args.output_dir)
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()