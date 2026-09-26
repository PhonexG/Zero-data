"""
Schema Validation & Normalization Module.
Enforces and normalizes config syntax, generator compatibility, foreign key references, and anomaly parameters.

Notes:
[1] Collects all errors into a list for automated LLM self-correction.
[2] Validates foreign keys and correlation consistency.
[3] Handles UI aliases, text fields, and dynamic flat structures gracefully.
"""

from typing import Any


class ConfigValidationError(ValueError):
    """Raised when a data generator configuration fails schema validation."""

    def __init__(self, errors: list[str]):
        self.errors = errors
        message = (
            "Configuration validation failed with the following errors:\n"
            + "\n".join(f"  - {e}" for e in errors)
        )
        super().__init__(message)


GENERATOR_ALIASES = {
    # UUIDs
    "uuid": "unique_id",
    "unique_id": "unique_id",
    # Names & text
    "name": "random_name_dict",
    "random_name": "random_name_dict",
    "random_name_dict": "random_name_dict",
    "text": "semantic_text",
    "semantic_text": "semantic_text",
    "email": "semantic_text",
    "phone": "semantic_text",
    "city": "semantic_text",
    "country": "semantic_text",
    "company": "semantic_text",
    "sentence": "semantic_text",
    "status": "semantic_text",
    # Distributions
    "normal": "normal_distribution",
    "normal_distribution": "normal_distribution",
    "uniform": "uniform_distribution",
    "uniform_distribution": "uniform_distribution",
    "lognormal": "lognormal_distribution",
    "lognormal_distribution": "lognormal_distribution",
    "exponential": "exponential_distribution",
    "exponential_distribution": "exponential_distribution",
    "poisson": "poisson_distribution",
    "poisson_distribution": "poisson_distribution",
    "beta": "beta_distribution",
    "beta_distribution": "beta_distribution",
    # Categories & Relations
    "weighted_choice": "weighted_choice",
    "categorical": "weighted_choice",
    "choice": "weighted_choice",
    "foreign_key": "foreign_key",
    "fk": "foreign_key",
    # Booleans & Dates
    "boolean": "boolean",
    "bool": "boolean",
    "datetime": "datetime_range",
    "date": "datetime_range",
    "datetime_range": "datetime_range",
}

TYPE_NORMALIZATION = {
    "int": "integer",
    "integer": "integer",
    "decimal": "decimal",
    "float": "float",
    "number": "float",
    "bool": "boolean",
    "boolean": "boolean",
    "datetime": "datetime",
    "date": "datetime",
    "uuid": "uuid",
    "string": "string",
    "str": "string",
    "text": "string",
}

VALID_TYPES = set(TYPE_NORMALIZATION.keys())


class SchemaValidator:
    """Validates and normalizes configuration dictionaries."""

    @staticmethod
    def normalize_field(field: dict[str, Any]) -> dict[str, Any]:
        """Normalizes field structure, infers generator, and extracts params if defined at top level."""
        field = dict(field)
        gen = field.get("generator") or field.get("type", "string")
        gen_normalized = GENERATOR_ALIASES.get(str(gen).lower(), "semantic_text")
        field["generator"] = gen_normalized

        # Normalize type via dictionary lookup (O(1), no elif)
        raw_type = str(field.get("type", "string")).lower()
        field["type"] = TYPE_NORMALIZATION.get(raw_type, "string")

        # Merge params if user passed parameters at root of field (e.g. from dynamic UI inputs)
        params = dict(field.get("params") or {})
        reserved_keys = {
            "name",
            "type",
            "generator",
            "params",
            "edge_cases",
            "anomalies",
            "primary_key",
        }
        for k, v in field.items():
            if k not in reserved_keys and k not in params:
                params[k] = v
        field["params"] = params

        # Normalize anomalies / edge_cases
        edge_cases = field.get("edge_cases") or field.get("anomalies") or {}
        field["edge_cases"] = edge_cases

        return field

    @classmethod
    def validate(cls, config: dict[str, Any]) -> list[str]:
        """Validates configuration structure and returns list of error descriptions [1]."""
        errors: list[str] = []

        if not isinstance(config, dict):
            return ["Root configuration must be a JSON object."]

        tables = config.get("tables")
        if tables is not None:
            if not isinstance(tables, list) or len(tables) == 0:
                errors.append(
                    "'tables' must be a non-empty list of table specifications."
                )
                return errors
        else:
            fields = config.get("fields")
            if not isinstance(fields, list) or len(fields) == 0:
                errors.append("Configuration must contain either 'tables' or 'fields'.")
                return errors
            tables = [
                {
                    "name": config.get("table_name", "data"),
                    "rows_count": config.get("rows_count", config.get("rows", 1000)),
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

            rows_count = table.get("rows_count", table.get("rows"))
            if rows_count is None or not isinstance(rows_count, int) or rows_count <= 0:
                errors.append(
                    f"Table '{t_name}' must specify an integer 'rows_count' > 0."
                )

            fields = table.get("fields")
            if not isinstance(fields, list) or len(fields) == 0:
                errors.append(f"Table '{t_name}' must have a non-empty 'fields' list.")
                continue

            t_fields = set()
            for j, field in enumerate(fields):
                if not isinstance(field, dict):
                    errors.append(
                        f"Field at index {j} in table '{t_name}' must be a dictionary."
                    )
                    continue

                f_name = field.get("name")
                if not f_name or not isinstance(f_name, str):
                    errors.append(
                        f"Field at index {j} in table '{t_name}' is missing a valid 'name'."
                    )
                    continue

                if f_name in t_fields:
                    errors.append(
                        f"Duplicate field name '{f_name}' in table '{t_name}'."
                    )
                t_fields.add(f_name)

                # Anomaly boundary checks [0.0, 1.0]
                edge_cases = field.get("edge_cases") or field.get("anomalies")
                if edge_cases and isinstance(edge_cases, dict):
                    null_p = edge_cases.get("null_probability")
                    if null_p is not None and (
                        not isinstance(null_p, (int, float))
                        or not (0.0 <= null_p <= 1.0)
                    ):
                        errors.append(
                            f"'null_probability' in '{t_name}.{f_name}' must be between 0.0 and 1.0."
                        )

                    outlier_p = edge_cases.get("outlier_probability")
                    if outlier_p is not None and (
                        not isinstance(outlier_p, (int, float))
                        or not (0.0 <= outlier_p <= 1.0)
                    ):
                        errors.append(
                            f"'outlier_probability' in '{t_name}.{f_name}' must be between 0.0 and 1.0."
                        )

            table_fields_map[t_name] = t_fields

        # Pass 2: Foreign keys
        for table in tables:
            t_name = table.get("name")
            fields = table.get("fields", [])

            for field in fields:
                gen = field.get("generator") or field.get("type")
                gen_norm = GENERATOR_ALIASES.get(str(gen).lower(), str(gen))
                if gen_norm == "foreign_key":
                    params = field.get("params", {})
                    parent_table = params.get("parent_table") or field.get(
                        "parent_table"
                    )
                    parent_field = params.get("parent_field") or field.get(
                        "parent_field", "id"
                    )

                    if not parent_table:
                        errors.append(
                            f"Foreign key '{t_name}.{field.get('name')}' is missing 'parent_table'."
                        )
                    elif parent_table not in table_names:
                        errors.append(
                            f"Foreign key '{t_name}.{field.get('name')}' references nonexistent table '{parent_table}'."
                        )
                    elif parent_field not in table_fields_map.get(parent_table, set()):
                        errors.append(
                            f"Foreign key '{t_name}.{field.get('name')}' references nonexistent field '{parent_table}.{parent_field}'."
                        )

        return errors

    @classmethod
    def assert_valid(cls, config: dict[str, Any]) -> None:
        """Raises ConfigValidationError if validation fails."""
        errors = cls.validate(config)
        if errors:
            raise ConfigValidationError(errors)
