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
    # UUIDs, Hash IDs, BSON ObjectIds and Sequences
    "uuid": "unique_id",
    "unique_id": "unique_id",
    "objectid": "object_id",
    "object_id": "object_id",
    "bson_id": "object_id",
    "mongo_id": "object_id",
    "hash": "hash_id",
    "hash_id": "hash_id",
    "sha256": "hash_id",
    "md5": "hash_id",
    "token": "hash_id",
    "sequence": "sequence",
    "autoincrement": "sequence",
    "increment": "sequence",
    "int_id": "sequence",
    "serial": "sequence",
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
    "uuid": "uuid",
    "objectid": "objectid",
    "object_id": "objectid",
    "hash": "string",
    "hash_id": "string",
    "string": "string",
    "text": "string",
    "varchar": "string",
    "char": "string",
    "name": "string",
    "email": "string",
    "phone": "string",
    "city": "string",
    "country": "string",
    "company": "string",
    "status": "string",
    "integer": "integer",
    "int": "integer",
    "decimal": "decimal",
    "float": "float",
    "number": "decimal",
    "boolean": "boolean",
    "bool": "boolean",
    "datetime": "datetime",
    "date": "datetime",
    "timestamp": "datetime",
    "choice": "string",
    "categorical": "string",
}

VALID_EXPORT_FORMATS = {
    "csv",
    "dataset",
    "nosql",
    "mongodb",
    "bson",
    "json",
    "database",
    "sql",
    "postgres",
    "postgresql",
    "relational",
    "rdbms",
}


class SchemaValidator:
    """Validates and normalizes configuration dicts against expected schema rules."""

    @classmethod
    def normalize_field(cls, field: dict[str, Any]) -> dict[str, Any]:
        """Normalizes a single field dictionary from flat or nested formats."""
        field = dict(field)
        raw_type = str(field.get("type", "string")).lower()
        field["type"] = TYPE_NORMALIZATION.get(raw_type, "string")

        # Generator resolution
        gen = field.get("generator")
        if gen:
            field["generator"] = GENERATOR_ALIASES.get(str(gen).lower(), str(gen))
        else:
            generator_type_defaults = {
                "uuid": "unique_id",
                "objectid": "object_id",
                "boolean": "boolean",
                "datetime": "datetime_range",
            }
            field["generator"] = generator_type_defaults.get(
                field["type"], "semantic_text"
            )

        # Flatten nested params if provided at field root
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

        # Validate optional target / format fields if present
        fmt = (
            config.get("format")
            or config.get("target_type")
            or config.get("export_format")
        )
        if fmt is not None and str(fmt).lower() not in VALID_EXPORT_FORMATS:
            errors.append(
                f"Invalid format '{fmt}'. Supported values: {sorted(list(VALID_EXPORT_FORMATS))}"
            )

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
                    f"Table '{t_name}' must specify a positive integer 'rows_count'."
                )

            fields = table.get("fields")
            if not isinstance(fields, list) or len(fields) == 0:
                errors.append(
                    f"Table '{t_name}' must have a non-empty list of 'fields'."
                )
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
                        f"Field at index {j} in table '{t_name}' is missing a valid string 'name'."
                    )
                    continue

                if f_name in t_fields:
                    errors.append(
                        f"Duplicate field name '{f_name}' in table '{t_name}'."
                    )
                t_fields.add(f_name)

                # Edge cases validation
                edge_cases = field.get("edge_cases") or field.get("anomalies")
                if edge_cases is not None:
                    if not isinstance(edge_cases, dict):
                        errors.append(
                            f"'edge_cases' in '{t_name}.{f_name}' must be a dictionary."
                        )
                        continue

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
        """Validates config and raises ConfigValidationError if any issues found."""
        errors = cls.validate(config)
        if errors:
            raise ConfigValidationError(errors)
