"""
Relational Graph & Dependency Resolution Module.
Resolves table generation order and enforces referential integrity.

Notes:
[1] Kahn's algorithm resolves DAG order and detects cyclic dependencies.
[2] Foreign keys support uniform, unique (1:1), and power-law (Pareto 80/20) sampling.
"""

from collections import defaultdict, deque
from typing import Any
import numpy as np


class DependencyResolver:
    """Resolves table execution order via topological sort."""

    @staticmethod
    def resolve_order(tables: list[dict[str, Any]]) -> list[dict[str, Any]]:
        table_map = {t.get("name"): t for t in tables if t.get("name")}
        adj = defaultdict(set)
        in_degree = defaultdict(int)

        for name in table_map:
            in_degree[name] = 0

        # Build adjacency graph from foreign_key definitions
        for table in tables:
            child_name = table.get("name")
            fields = table.get("fields", [])
            for field in fields:
                if field.get("generator") == "foreign_key":
                    params = field.get("params", {})
                    parent_name = params.get("parent_table")
                    if not parent_name:
                        raise ValueError(
                            f"Field '{field.get('name')}' in table '{child_name}' missing 'parent_table'."
                        )
                    if parent_name not in table_map:
                        raise ValueError(
                            f"Parent table '{parent_name}' referenced by '{child_name}' does not exist."
                        )
                    if parent_name != child_name and child_name not in adj[parent_name]:
                        adj[parent_name].add(child_name)
                        in_degree[child_name] += 1

        # Kahn's algorithm: start with root tables (in_degree == 0) [1]
        queue = deque([name for name, deg in in_degree.items() if deg == 0])
        ordered_names = []

        while queue:
            node = queue.popleft()
            ordered_names.append(node)
            for neighbor in adj[node]:
                in_degree[neighbor] -= 1
                if in_degree[neighbor] == 0:
                    queue.append(neighbor)

        # Detect cyclic dependencies
        if len(ordered_names) != len(table_map):
            unresolved = set(table_map.keys()) - set(ordered_names)
            raise ValueError(f"Cyclic dependency detected among tables: {unresolved}")

        return [table_map[name] for name in ordered_names]


class PrimaryKeyRegistry:
    """Stores parent primary keys and samples foreign keys."""

    def __init__(self):
        self._store: dict[str, dict[str, np.ndarray]] = defaultdict(dict)

    def register_keys(
        self, table_name: str, field_name: str, keys: np.ndarray | list[Any]
    ) -> None:
        """Saves generated primary keys in memory for child tables."""
        arr = np.asarray(keys)
        if field_name in self._store[table_name]:
            self._store[table_name][field_name] = np.concatenate(
                [self._store[table_name][field_name], arr]
            )
        else:
            self._store[table_name][field_name] = arr

    def get_keys(self, table_name: str, field_name: str) -> np.ndarray:
        if table_name not in self._store or field_name not in self._store[table_name]:
            raise KeyError(
                f"No keys found for table '{table_name}', field '{field_name}'."
            )
        return self._store[table_name][field_name]

    def sample_keys(
        self,
        parent_table: str,
        parent_field: str,
        count: int,
        distribution: str = "uniform",
        unique: bool = False,
        distribution_params: dict | None = None,
    ) -> np.ndarray:
        """Samples foreign keys from parent table [2]."""
        available_keys = self.get_keys(parent_table, parent_field)
        n_available = len(available_keys)

        if n_available == 0:
            raise ValueError(f"Parent table '{parent_table}' has no keys.")

        # 1-to-1 relationship without replacement
        if unique:
            if count > n_available:
                raise ValueError(
                    f"Cannot sample {count} unique keys from parent '{parent_table}' with only {n_available} keys."
                )
            return np.random.choice(available_keys, size=count, replace=False)

        distribution_params = distribution_params or {}

        # Power-law / Pareto cardinality
        if distribution in ("power_law", "zipf", "pareto"):
            alpha = float(distribution_params.get("alpha", 1.2))
            ranks = np.arange(1, n_available + 1)
            weights = 1.0 / np.power(ranks, alpha)
            probabilities = weights / np.sum(weights)
            return np.random.choice(
                available_keys, size=count, replace=True, p=probabilities
            )

        # Uniform sampling
        return np.random.choice(available_keys, size=count, replace=True)
