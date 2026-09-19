r"""
Statistical Distribution Sampling Engine.
Generates numeric fields via direct sampling or Copula quantile mapping.

Notes:
[1] Uses SciPy PPF (percent point function) for quantile mapping $F^{-1}(U)$.
[2] Clamps min/max bounds and formats numeric precision.
"""

from typing import Any
import numpy as np
from scipy import stats


def _format_numeric_output(
    values: np.ndarray,
    field_type: str,
    params: dict[str, Any] | None = None,
) -> np.ndarray:
    """Clamps numeric bounds and enforces precision [2]."""
    params = params or {}
    min_val = params.get("min")
    max_val = params.get("max")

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


class DistributionSampler:
    """Vectorized statistical distribution samplers."""

    @staticmethod
    def normal(
        rows_count: int,
        field_type: str,
        params: dict[str, Any] | None = None,
        u: np.ndarray | None = None,
    ) -> np.ndarray:
        """Gaussian Normal distribution."""
        params = params or {}
        mean = float(params.get("mean", 0.0))
        std_dev = float(params.get("std_dev", 1.0))

        # Quantile mapping if Copula uniform marginals provided [1]
        if u is not None:
            values = stats.norm.ppf(np.clip(u, 1e-6, 1 - 1e-6), loc=mean, scale=std_dev)
        else:
            values = np.random.normal(loc=mean, scale=std_dev, size=rows_count)

        return _format_numeric_output(values, field_type, params)

    @staticmethod
    def uniform(
        rows_count: int,
        field_type: str,
        params: dict[str, Any] | None = None,
        u: np.ndarray | None = None,
    ) -> np.ndarray:
        """Continuous uniform distribution."""
        params = params or {}
        min_val = float(params.get("min", 0.0))
        max_val = float(params.get("max", 1.0))
        scale = max_val - min_val

        if u is not None:
            values = min_val + scale * u
        else:
            values = np.random.uniform(low=min_val, high=max_val, size=rows_count)

        return _format_numeric_output(values, field_type, params)

    @staticmethod
    def lognormal(
        rows_count: int,
        field_type: str,
        params: dict[str, Any] | None = None,
        u: np.ndarray | None = None,
    ) -> np.ndarray:
        """Log-Normal distribution for right-skewed amounts (prices, revenue, salaries)."""
        params = params or {}
        mean = float(params.get("mean", 0.0))
        std_dev = float(params.get("std_dev", 1.0))

        if u is not None:
            values = stats.lognorm.ppf(np.clip(u, 1e-6, 1 - 1e-6), s=std_dev, scale=np.exp(mean))
        else:
            values = np.random.lognormal(mean=mean, sigma=std_dev, size=rows_count)

        return _format_numeric_output(values, field_type, params)

    @staticmethod
    def exponential(
        rows_count: int,
        field_type: str,
        params: dict[str, Any] | None = None,
        u: np.ndarray | None = None,
    ) -> np.ndarray:
        """Exponential distribution for intervals and wait times."""
        params = params or {}
        scale = float(params.get("scale", 1.0))
        if "rate" in params:
            scale = 1.0 / float(params["rate"])

        if u is not None:
            values = stats.expon.ppf(np.clip(u, 1e-6, 1 - 1e-6), scale=scale)
        else:
            values = np.random.exponential(scale=scale, size=rows_count)

        return _format_numeric_output(values, field_type, params)

    @staticmethod
    def poisson(
        rows_count: int,
        field_type: str = "integer",
        params: dict[str, Any] | None = None,
        u: np.ndarray | None = None,
    ) -> np.ndarray:
        """Poisson distribution for discrete event counts."""
        params = params or {}
        lam = float(params.get("lam", params.get("lambda", 1.0)))

        if u is not None:
            values = stats.poisson.ppf(np.clip(u, 1e-6, 1 - 1e-6), mu=lam)
        else:
            values = np.random.poisson(lam=lam, size=rows_count)

        return _format_numeric_output(values, "integer", params)

    @staticmethod
    def beta(
        rows_count: int,
        field_type: str,
        params: dict[str, Any] | None = None,
        u: np.ndarray | None = None,
    ) -> np.ndarray:
        """Beta distribution for bounded ratios and ratings."""
        params = params or {}
        alpha = float(params.get("alpha", 2.0))
        beta = float(params.get("beta", 5.0))
        scale = float(params.get("scale", 1.0))
        loc = float(params.get("loc", 0.0))

        if u is not None:
            values = stats.beta.ppf(np.clip(u, 1e-6, 1 - 1e-6), a=alpha, b=beta, loc=loc, scale=scale)
        else:
            values = stats.beta.rvs(a=alpha, b=beta, loc=loc, scale=scale, size=rows_count)

        return _format_numeric_output(values, field_type, params)
