r"""
Multivariate Dependency & Copula Engine.
Generates correlated columns within tables using Gaussian Copulas.

Notes:
[1] Projects non-positive semi-definite matrices to valid correlation space via eigenvalue clipping.
[2] Cholesky decomposition transforms independent normals into correlated uniform marginals $U \in [0, 1]$.
"""

from typing import Any
import numpy as np
from scipy import stats


def ensure_positive_definite(matrix: np.ndarray, eps: float = 1e-4) -> np.ndarray:
    """Projects a symmetric matrix to nearest positive semi-definite correlation matrix [1]."""
    matrix = (matrix + matrix.T) / 2.0
    eigenvalues, eigenvectors = np.linalg.eigh(matrix)
    eigenvalues = np.maximum(eigenvalues, eps)
    projected = eigenvectors @ np.diag(eigenvalues) @ eigenvectors.T
    d = np.sqrt(np.diag(projected))
    projected = projected / np.outer(d, d)
    np.fill_diagonal(projected, 1.0)
    return projected


class CopulaEngine:
    """Gaussian Copula engine for multivariate uniform marginals."""

    @staticmethod
    def parse_correlation_structure(
        correlations_config: list[dict[str, Any]] | dict[str, Any],
        available_fields: list[str],
    ) -> tuple[list[str], np.ndarray]:
        # Explicit correlation matrix format
        if isinstance(correlations_config, dict) and "matrix" in correlations_config:
            fields = correlations_config.get("fields", [])
            raw_matrix = np.array(correlations_config.get("matrix"), dtype=float)
            if (
                len(fields) != raw_matrix.shape[0]
                or raw_matrix.shape[0] != raw_matrix.shape[1]
            ):
                raise ValueError(
                    "Correlation matrix dimensions must match number of specified fields."
                )
            corr_matrix = ensure_positive_definite(raw_matrix)
            return fields, corr_matrix

        # Pairwise correlation list format
        pairwise_list = (
            correlations_config
            if isinstance(correlations_config, list)
            else correlations_config.get("pairs", [])
        )
        fields_set = set()
        for item in pairwise_list:
            f1 = item.get("field1") or item.get("fields", [None, None])[0]
            f2 = item.get("field2") or item.get("fields", [None, None])[1]
            if f1 and f2:
                fields_set.add(f1)
                fields_set.add(f2)

        ordered_fields = [f for f in available_fields if f in fields_set]
        d = len(ordered_fields)
        if d < 2:
            return [], np.empty((0, 0))

        field_to_idx = {name: i for i, name in enumerate(ordered_fields)}
        corr_matrix = np.eye(d, dtype=float)

        for item in pairwise_list:
            f1 = item.get("field1") or item.get("fields", [None, None])[0]
            f2 = item.get("field2") or item.get("fields", [None, None])[1]
            coeff = float(item.get("coefficient", item.get("corr", 0.0)))
            if f1 in field_to_idx and f2 in field_to_idx:
                i = field_to_idx[f1]
                j = field_to_idx[f2]
                corr_matrix[i, j] = coeff
                corr_matrix[j, i] = coeff

        corr_matrix = ensure_positive_definite(corr_matrix)
        return ordered_fields, corr_matrix

    @classmethod
    def generate_correlated_marginals(
        cls,
        rows_count: int,
        correlations_config: list[dict[str, Any]] | dict[str, Any] | None,
        available_fields: list[str],
    ) -> dict[str, np.ndarray]:
        r"""Samples multivariate uniform quantiles $U \in [0, 1]^d$ [2]."""
        if not correlations_config:
            return {}

        fields, corr_matrix = cls.parse_correlation_structure(
            correlations_config, available_fields
        )
        if len(fields) < 2:
            return {}

        # Cholesky decomposition of correlation matrix
        try:
            L = np.linalg.cholesky(corr_matrix)
        except np.linalg.LinAlgError:
            corr_matrix = ensure_positive_definite(corr_matrix, eps=1e-3)
            L = np.linalg.cholesky(corr_matrix)

        # Correlate independent normals via L^T and convert to uniform marginals
        d = len(fields)
        Z_indep = np.random.normal(size=(rows_count, d))
        Z_corr = Z_indep @ L.T
        U = stats.norm.cdf(Z_corr)

        return {fields[i]: U[:, i] for i in range(d)}
