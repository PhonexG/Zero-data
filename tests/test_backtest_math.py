import unittest
import math
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
if str(PROJECT_ROOT / "core") not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT / "core"))

import pandas as pd
from core.main import DataGenerator
from core.schema import SchemaValidator
from core.ai_operator import AIOperator


class TestMathematicalBacktest(unittest.TestCase):
    def test_distribution_convergence(self):
        sample_size = 10000
        mean_target = 100.0
        std_target = 15.0

        config = {
            "tables": [
                {
                    "name": "dist_test",
                    "rows_count": sample_size,
                    "fields": [
                        {"name": "id", "type": "uuid", "generator": "unique_id", "primary_key": True},
                        {
                            "name": "val",
                            "type": "float",
                            "generator": "normal_distribution",
                            "params": {"mean": mean_target, "std_dev": std_target},
                        },
                    ],
                }
            ]
        }

        generator = DataGenerator(config=config)
        _, df = generator.generate_dataset()
        emp_mean = df["val"].mean()
        emp_std = df["val"].std()

        se = std_target / math.sqrt(sample_size)
        self.assertAlmostEqual(emp_mean, mean_target, delta=3 * se)
        self.assertAlmostEqual(emp_std, std_target, delta=0.75)

    def test_referential_integrity(self):
        config = {
            "tables": [
                {
                    "name": "users",
                    "rows_count": 50,
                    "fields": [
                        {"name": "user_id", "type": "uuid", "generator": "unique_id", "primary_key": True},
                    ],
                },
                {
                    "name": "orders",
                    "rows_count": 200,
                    "fields": [
                        {"name": "order_id", "type": "uuid", "generator": "unique_id", "primary_key": True},
                        {
                            "name": "user_fk",
                            "type": "uuid",
                            "generator": "foreign_key",
                            "params": {"parent_table": "users", "parent_field": "user_id"},
                        },
                    ],
                },
            ]
        }

        out_dir = Path("/tmp/zero_data_test_fk")
        generator = DataGenerator(config=config)
        files = generator.save(output_dir=out_dir)

        df_users = pd.read_csv(files[0])
        df_orders = pd.read_csv(files[1])

        user_ids = set(df_users["user_id"])
        order_user_fks = set(df_orders["user_fk"])

        self.assertTrue(order_user_fks.issubset(user_ids))
        self.assertGreater(len(order_user_fks), 0)

    def test_custom_ai_prompt(self):
        op = AIOperator()
        prompt = "Таблиця клієнтів з полями id, name, email, age, balance, 150 рядків"
        config = op.generate_config(prompt)
        errors = SchemaValidator.validate(config)
        self.assertEqual(errors, [])
        table = config["tables"][0]
        self.assertEqual(table["name"], "clients")
        field_names = [f["name"] for f in table["fields"]]
        self.assertIn("id", field_names)
        self.assertIn("name", field_names)
        self.assertIn("email", field_names)
        self.assertIn("age", field_names)
        self.assertIn("balance", field_names)


if __name__ == "__main__":
    unittest.main()
