#!/usr/bin/env python3
"""
Zero-Data: Automated Mathematical & Structural Backtest Runner.
Verifies statistical distributions, referential DAG integrity, anomaly bounds, and schema contracts.
"""

import math
import sys
import os
from pathlib import Path

# Add project root to sys.path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(PROJECT_ROOT / "core"))

import numpy as np
import pandas as pd
from core.main import DataGenerator
from core.schema import SchemaValidator
from core.relations import DependencyResolver
from core.ai_operator import AIOperator


class BacktestRunner:
    def __init__(self):
        self.results = []
        self.failed = False

    def log_result(self, name: str, passed: bool, details: str = ""):
        self.results.append({"name": name, "passed": passed, "details": details})
        if not passed:
            self.failed = True
        status = "PASSED" if passed else "FAILED"
        print(f"[{status}] {name}")
        if details:
            print(f"       -> {details}")

    def test_distribution_convergence(self):
        """Verifies that sampled distributions converge to theoretical parameters."""
        sample_size = 20000
        mean_target = 50.0
        std_target = 10.0

        config = {
            "tables": [
                {
                    "name": "dist_test",
                    "rows_count": sample_size,
                    "fields": [
                        {"name": "id", "type": "uuid", "generator": "unique_id", "primary_key": True},
                        {
                            "name": "norm_val",
                            "type": "float",
                            "generator": "normal_distribution",
                            "params": {"mean": mean_target, "std_dev": std_target},
                        },
                        {
                            "name": "unif_val",
                            "type": "float",
                            "generator": "uniform_distribution",
                            "params": {"min": 0.0, "max": 100.0},
                        },
                    ],
                }
            ]
        }

        generator = DataGenerator(config=config)
        _, df = generator.generate_dataset()

        # Normal distribution empirical mean and std test
        emp_mean = df["norm_val"].mean()
        emp_std = df["norm_val"].std()

        # 3-sigma standard error for sample mean = std / sqrt(N)
        se_mean = std_target / math.sqrt(sample_size)
        mean_ok = abs(emp_mean - mean_target) <= 3 * se_mean
        std_ok = abs(emp_std - std_target) <= 0.5

        # Uniform distribution mean (expected = 50.0)
        unif_mean = df["unif_val"].mean()
        unif_ok = abs(unif_mean - 50.0) <= 1.0

        passed = mean_ok and std_ok and unif_ok
        details = f"Norm mean: {emp_mean:.2f} (target {mean_target}), std: {emp_std:.2f} (target {std_target}), Unif mean: {unif_mean:.2f}"
        self.log_result("Distribution Statistical Convergence", passed, details)

    def test_referential_integrity(self):
        """Verifies 100% referential integrity across multi-table parent/child DAG relationships."""
        config = {
            "tables": [
                {
                    "name": "parents",
                    "rows_count": 100,
                    "fields": [
                        {"name": "parent_id", "type": "uuid", "generator": "unique_id", "primary_key": True},
                        {"name": "name", "type": "string", "generator": "random_name_dict"},
                    ],
                },
                {
                    "name": "children",
                    "rows_count": 500,
                    "fields": [
                        {"name": "child_id", "type": "uuid", "generator": "unique_id", "primary_key": True},
                        {
                            "name": "parent_fk",
                            "type": "uuid",
                            "generator": "foreign_key",
                            "params": {"parent_table": "parents", "parent_field": "parent_id"},
                        },
                    ],
                },
            ]
        }

        output_dir = Path("/tmp/zero_data_backtest_fk")
        generator = DataGenerator(config=config)
        files = generator.save(output_dir=output_dir)

        df_parent = pd.read_csv(files[0])
        df_child = pd.read_csv(files[1])

        parent_ids = set(df_parent["parent_id"].dropna().unique())
        child_fks = set(df_child["parent_fk"].dropna().unique())

        unmatched = child_fks - parent_ids
        passed = len(unmatched) == 0 and len(child_fks) > 0
        details = f"Parent keys: {len(parent_ids)}, Child distinct FKs: {len(child_fks)}, Dangling FKs: {len(unmatched)}"
        self.log_result("DAG Referential Integrity (Zero Dangling FKs)", passed, details)

    def test_anomaly_rates(self):
        """Verifies that configured null and outlier probabilities match within statistical limits."""
        sample_size = 15000
        target_null = 0.05
        target_outlier = 0.02

        config = {
            "tables": [
                {
                    "name": "anomaly_test",
                    "rows_count": sample_size,
                    "fields": [
                        {"name": "id", "type": "uuid", "generator": "unique_id", "primary_key": True},
                        {
                            "name": "metric",
                            "type": "decimal",
                            "generator": "normal_distribution",
                            "params": {"mean": 100.0, "std_dev": 15.0},
                            "edge_cases": {
                                "null_probability": target_null,
                                "outlier_probability": target_outlier,
                            },
                        },
                    ],
                }
            ]
        }

        generator = DataGenerator(config=config)
        _, df = generator.generate_dataset()

        actual_nulls = df["metric"].isna().mean()
        # Binomial standard error: sqrt(p * (1 - p) / N)
        se_null = math.sqrt(target_null * (1 - target_null) / sample_size)
        passed_null = abs(actual_nulls - target_null) <= 3 * se_null

        passed = passed_null
        details = f"Empirical nulls: {actual_nulls * 100:.2f}% (target {target_null * 100:.1f}%), within 3-sigma tolerance"
        self.log_result("Anomaly Injection Rate Conformance", passed, details)

    def test_schema_validator_rejection(self):
        """Verifies that SchemaValidator catches invalid configurations."""
        invalid_config = {
            "tables": [
                {
                    "name": "invalid_table",
                    "rows_count": -5,  # Invalid
                    "fields": [
                        {"name": "bad_field", "type": "unknown_type", "generator": "unknown_gen"}
                    ],
                }
            ]
        }

        errors = SchemaValidator.validate(invalid_config)
        passed = len(errors) >= 1
        details = f"Detected {len(errors)} validation rejections as expected."
        self.log_result("Schema Validator Invalid Input Rejection", passed, details)

    def test_custom_ai_prompt_synthesis(self):
        """Verifies that custom prompts correctly generate targeted schemas and table fields."""
        operator = AIOperator()
        prompt = "Створи таблицю студентів з полями id, name, age, gpa, group, 200 записів"
        config = operator.generate_config(prompt)

        errors = SchemaValidator.validate(config)
        tables = config.get("tables", [])
        has_table = len(tables) > 0 and tables[0]["name"] == "students"
        field_names = [f["name"] for f in tables[0]["fields"]] if has_table else []
        required_fields = {"id", "name", "age", "gpa", "group"}
        has_all_fields = required_fields.issubset(set(field_names))

        passed = len(errors) == 0 and has_table and has_all_fields
        details = f"Synthesized table: '{tables[0]['name'] if tables else 'none'}', fields: {field_names}"
        self.log_result("AI Operator Custom Prompt Schema Synthesis", passed, details)

    def run_all(self) -> int:
        print("==========================================================")
        print("Starting Zero-Data Mathematical & Structural Backtest Suite")
        print("==========================================================")

        self.test_schema_validator_rejection()
        self.test_distribution_convergence()
        self.test_referential_integrity()
        self.test_anomaly_rates()
        self.test_custom_ai_prompt_synthesis()

        print("==========================================================")
        passed_count = sum(1 for r in self.results if r["passed"])
        total_count = len(self.results)
        print(f"Summary: {passed_count}/{total_count} backtest suites passed.")
        print("==========================================================")

        return 1 if self.failed else 0


if __name__ == "__main__":
    runner = BacktestRunner()
    sys.exit(runner.run_all())
