"""
Statistical Goodness-of-Fit & Relational Verification Suite.
Validates synthetic data against specified probability distributions and relational integrity.

Notes:
[1] Continuous distributions (normal, uniform, lognormal, exponential) tested via Kolmogorov-Smirnov (KS) test.
[2] Verifies foreign key referential integrity (no broken parent references) and empirical anomaly rates.
"""

from typing import Any
import numpy as np
import pandas as pd
from scipy import stats


class StatisticalValidator:
    """Automated statistical test suite for generated datasets."""

    @staticmethod
    def verify_kolmogorov_smirnov(
        data: pd.Series | np.ndarray,
        distribution: str,
        params: dict[str, Any],
        alpha: float = 0.01,
    ) -> dict[str, Any]:
        """
        Runs two-sided Kolmogorov-Smirnov test against theoretical CDF [1].
        Returns test statistic, p-value, and boolean pass/fail status.
        """
        clean_data = pd.Series(data).dropna().astype(float).values
        if len(clean_data) < 30:
            return {"passed": True, "p_value": 1.0, "reason": "Sample size too small for KS"}

        match distribution:
            case "normal_distribution" | "normal":
                mean = float(params.get("mean", 0.0))
                std = float(params.get("std_dev", 1.0))
                cdf = stats.norm(loc=mean, scale=std).cdf
            case "uniform_distribution" | "uniform":
                low = float(params.get("min", 0.0))
                high = float(params.get("max", 1.0))
                cdf = stats.uniform(loc=low, scale=high - low).cdf
            case "lognormal_distribution" | "lognormal":
                mean = float(params.get("mean", 0.0))
                std = float(params.get("std_dev", 1.0))
                cdf = stats.lognorm(s=std, scale=np.exp(mean)).cdf
            case "exponential_distribution" | "exponential":
                scale = float(params.get("scale", 1.0))
                cdf = stats.expon(scale=scale).cdf
            case _:
                return {"passed": True, "p_value": 1.0, "reason": f"No KS test for {distribution}"}

        res = stats.kstest(clean_data, cdf)
        return {
            "statistic": float(res.statistic),
            "p_value": float(res.pvalue),
            "passed": bool(res.pvalue >= alpha),
        }

    @staticmethod
    def verify_foreign_key_integrity(
        parent_keys: set | list | np.ndarray,
        child_keys: pd.Series | list | np.ndarray,
        allow_nulls: bool = True,
    ) -> dict[str, Any]:
        """Verifies that all child foreign keys exist in registered parent keys [2]."""
        parent_set = set(parent_keys)
        child_series = pd.Series(child_keys)

        if allow_nulls:
            child_series = child_series.dropna()

        orphans = [k for k in child_series if k not in parent_set]
        orphan_count = len(orphans)
        total_count = len(child_series)

        return {
            "total_keys": total_count,
            "orphan_count": orphan_count,
            "passed": bool(orphan_count == 0),
            "orphan_rate": float(orphan_count / total_count) if total_count > 0 else 0.0,
        }

    @staticmethod
    def verify_anomaly_rate(
        series: pd.Series,
        expected_null_rate: float = 0.0,
        tolerance: float = 0.05,
    ) -> dict[str, Any]:
        """Verifies empirical null anomaly rate aligns with configured probability."""
        total = len(series)
        if total == 0:
            return {"passed": True, "empirical_rate": 0.0}

        null_count = int(series.isna().sum())
        empirical_rate = float(null_count / total)
        diff = abs(empirical_rate - expected_null_rate)

        return {
            "expected_rate": expected_null_rate,
            "empirical_rate": empirical_rate,
            "difference": diff,
            "passed": bool(diff <= tolerance),
        }
