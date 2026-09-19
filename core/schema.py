"""
Schema Validation & Error Feedback Module.
Enforces config syntax, generator compatibility, foreign key references, and probability ranges.

Notes:
[1] Collects all errors into a list for automated LLM self-correction.
[2] Validates foreign keys and correlation matrix consistency.
"""

from typing import Any


class ConfigValidationError(ValueError):
    """Raised when a data generator configuration fails schema validation."""

    def __init__(self, errors: list[str]):
        self.errors = errors
        message = "Configuration validation failed with the following errors:\n" + "\n".join(
            f"  - {e}" for e in errors
        )
        super().__init__(message)


VALID_GENERATORS = {
    "unique_id",
    "random_name_dict",
    "normal_distribution",
    "uniform_distribution",
    "lognormal_distribution",
    "exponential_distribution",
    "poisson_distribution",
    "beta_distribution",
    "weighted_choice",
    "faker",
    "foreign_key",
}

VALID_TYPES = {"string", "integer", "decimal", "float", "uuid", "boolean"}


class SchemaValidator:
    """Validates configuration dictionaries before execution."""

    @staticmethod
    def validate(config: dict[str, Any]) -> list[str]:
        """Validates configuration structure and returns list of error descriptions [1]."""
        errors: list[str] = []

        if not isinstance(config, dict):
            return ["Root configuration must be a JSON object."]

        tables = config.get("tables")
        if tables is not None:
            if not isinstance(tables, list) or len(tables) == 0:
                errors.append("'tables' must be a non-empty list of table specifications.")
                return errors
        else:
            fields = config.get("fields")
            if not isinstance(fields, list) or len(fields) == 0:
                errors.append("Configuration must contain either 'tables' or 'fields'.")
                return errors
            tables = [
                {
                    "name": config.get("table_name", "data"),
                    "rows_count": config.get("rows_count", 1000),
                    "fields": fields,
                    "correlations": config.get("correlations"),
                }
            ]

        table_names = set()
        table_fields_map: dict[str, set[str]] = {}

        # Pass 1: Tables and fields
        for i, table in enumerate(tables):
            if not isinstance(table, dict):
                errors.append(f"Table at index {i} must be a dictionary.")
                continue

            t_name = table.get("name")
            if not t_name or not isinstance(t_name, str):
                errors.append(f"Table at index {i} is missing a valid string 'name'.")
                continue

            if t_name in table_names:
                errors.append(f"Duplicate table name '{t_name}'.")
            table_names.add(t_name)

            rows_count = table.get("rows_count")
            if rows_count is None or not isinstance(rows_count, int) or rows_count <= 0:
                errors.append(f"Table '{t_name}' must specify an integer 'rows_count' > 0.")

            fields = table.get("fields")
            if not isinstance(fields, list) or len(fields) == 0:
                errors.append(f"Table '{t_name}' must have a non-empty 'fields' list.")
                continue

            t_fields = set()
            for j, field in enumerate(fields):
                if not isinstance(field, dict):
                    errors.append(f"Field at index {j} in table '{t_name}' must be a dictionary.")
                    continue

                f_name = field.get("name")
                if not f_name or not isinstance(f_name, str):
                    errors.append(f"Field at index {j} in table '{t_name}' is missing a valid 'name'.")
                    continue

                if f_name in t_fields:
                    errors.append(f"Duplicate field name '{f_name}' in table '{t_name}'.")
                t_fields.add(f_name)

                gen = field.get("generator")
                if gen not in VALID_GENERATORS:
                    errors.append(
                        f"Field '{t_name}.{f_name}' has unsupported generator '{gen}'. "
                        f"Valid options: {sorted(VALID_GENERATORS)}"
                    )

                f_type = field.get("type", "string")
                if f_type not in VALID_TYPES:
                    errors.append(
                        f"Field '{t_name}.{f_name}' has unknown type '{f_type}'. "
                        f"Valid options: {sorted(VALID_TYPES)}"
                    )

                # Anomaly probabilities boundary checks [0.0, 1.0]
                edge_cases = field.get("edge_cases")
                if edge_cases:
                    if not isinstance(edge_cases, dict):
                        errors.append(f"'edge_cases' in '{t_name}.{f_name}' must be a dictionary.")
                    else:
                        null_p = edge_cases.get("null_probability")
                        if null_p is not None and (not isinstance(null_p, (int, float)) or not (0.0 <= null_p <= 1.0)):
                            errors.append(f"'null_probability' in '{t_name}.{f_name}' must be between 0.0 and 1.0.")

                        outlier_p = edge_cases.get("outlier_probability")
                        if outlier_p is not None and (not isinstance(outlier_p, (int, float)) or not (0.0 <= outlier_p <= 1.0)):
                            errors.append(f"'outlier_probability' in '{t_name}.{f_name}' must be between 0.0 and 1.0.")

            table_fields_map[t_name] = t_fields

        # Pass 2: Foreign keys and correlations [2]
        for table in tables:
            t_name = table.get("name")
            fields = table.get("fields", [])

            for field in fields:
                if field.get("generator") == "foreign_key":
                    params = field.get("params", {})
                    parent_table = params.get("parent_table")
                    parent_field = params.get("parent_field", "id")

                    if not parent_table:
                        errors.append(f"Foreign key '{t_name}.{field.get('name')}' is missing 'parent_table'.")
                    elif parent_table not in table_names:
                        errors.append(
                            f"Foreign key '{t_name}.{field.get('name')}' references nonexistent table '{parent_table}'."
                        )
                    elif parent_field not in table_fields_map.get(parent_table, set()):
                        errors.append(
                            f"Foreign key '{t_name}.{field.get('name')}' references nonexistent field '{parent_table}.{parent_field}'."
                        )

            corrs = table.get("correlations")
            if corrs:
                t_fields = table_fields_map.get(t_name, set())
                pairs = corrs if isinstance(corrs, list) else corrs.get("pairs", [])
                for pair in pairs:
                    f1 = pair.get("field1") or pair.get("fields", [None, None])[0]
                    f2 = pair.get("field2") or pair.get("fields", [None, None])[1]
                    coeff = pair.get("coefficient", pair.get("corr"))

                    if f1 and f1 not in t_fields:
                        errors.append(f"Correlation in table '{t_name}' references nonexistent field '{f1}'.")
                    if f2 and f2 not in t_fields:
                        errors.append(f"Correlation in table '{t_name}' references nonexistent field '{f2}'.")
                    if coeff is not None and (not isinstance(coeff, (int, float)) or not (-1.0 <= coeff <= 1.0)):
                        errors.append(f"Correlation coefficient between '{f1}' and '{f2}' must be in [-1.0, 1.0].")

        return errors

    @classmethod
    def assert_valid(cls, config: dict[str, Any]) -> None:
        """Raises ConfigValidationError if any validation check fails."""
        errors = cls.validate(config)
        if errors:
            raise ConfigValidationError(errors)
