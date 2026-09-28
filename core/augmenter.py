"""
Dataset Augmentation & Edge Case Enrichment Engine.
Augments existing tabular datasets with statistical anomalies, edge cases, and synthetic row expansion.

Notes:
[1] Reads existing CSV/JSON datasets, infers column properties, and injects controlled anomalies.
[2] Supports row augmentation (synthesizing additional rows preserving or warping marginals).
[3] Supports column edge-case stress testing (null bursts, extreme outliers, boundary violation).
"""

from pathlib import Path
from typing import Any
import numpy as np
import pandas as pd


class DatasetAugmenter:
    """Augments existing datasets with statistical edge cases and synthetic rows."""

    def __init__(self, data: pd.DataFrame | Path | str):
        if isinstance(data, (Path, str)):
            path = Path(data)
            if not path.is_file():
                raise FileNotFoundError(f"Dataset file not found: {path}")
            if path.suffix.lower() == ".json":
                try:
                    self.df = pd.read_json(path, lines=True)
                except ValueError:
                    self.df = pd.read_json(path)
            else:
                self.df = pd.read_csv(path)
        elif isinstance(data, pd.DataFrame):
            self.df = data.copy()
        else:
            raise TypeError("Data must be a pandas DataFrame or file path string/Path.")

    def inject_edge_cases(
        self,
        column: str,
        null_probability: float = 0.0,
        outlier_probability: float = 0.0,
        outlier_multiplier: float = 5.0,
        outlier_side: str = "both",
    ) -> pd.DataFrame:
        """Injects nulls and extreme numeric outliers into a specified column."""
        if column not in self.df.columns:
            raise KeyError(f"Column '{column}' not found in dataset.")

        n = len(self.df)
        if n == 0:
            return self.df

        col_data = self.df[column].copy()
        is_numeric = pd.api.types.is_numeric_dtype(col_data)

        # Step 1: Null injection
        if null_probability > 0.0:
            null_mask = np.random.random(size=n) < min(1.0, max(0.0, null_probability))
            if is_numeric:
                if pd.api.types.is_integer_dtype(col_data):
                    col_data = col_data.astype("Int64")
                    col_data[null_mask] = pd.NA
                else:
                    col_data = col_data.astype(float)
                    col_data[null_mask] = np.nan
            else:
                col_data = col_data.astype(object)
                col_data[null_mask] = None

        # Step 2: Outlier injection on non-null numeric entries
        if is_numeric and outlier_probability > 0.0:
            valid_indices = col_data.dropna().index.values
            if len(valid_indices) > 0:
                submask = np.random.random(size=len(valid_indices)) < min(1.0, outlier_probability)
                outlier_idx = valid_indices[submask]
                count = len(outlier_idx)

                if count > 0:
                    clean_vals = col_data.loc[valid_indices].astype(float).values
                    mean = float(np.mean(clean_vals))
                    std = float(np.std(clean_vals)) or (abs(mean) * 0.1 or 1.0)
                    scale = std * outlier_multiplier

                    match outlier_side:
                        case "positive":
                            outliers = mean + np.random.uniform(scale, scale * 2.0, size=count)
                        case "negative":
                            outliers = mean - np.random.uniform(scale, scale * 2.0, size=count)
                        case _:
                            directions = np.random.choice([1.0, -1.0], size=count)
                            outliers = mean + directions * np.random.uniform(scale, scale * 2.0, size=count)

                    if pd.api.types.is_integer_dtype(self.df[column]):
                        col_data.loc[outlier_idx] = np.round(outliers).astype(int)
                    else:
                        col_data.loc[outlier_idx] = np.round(outliers, 2)

        self.df[column] = col_data
        return self.df

    def append_synthetic_rows(
        self,
        rows_to_add: int,
        config: dict[str, Any] | None = None,
    ) -> pd.DataFrame:
        """Appends synthetic rows conforming to inferred or specified column generators."""
        if rows_to_add <= 0:
            return self.df

        if config:
            try:
                from core.main import DataGenerator
            except ImportError:
                from main import DataGenerator
            gen = DataGenerator(config=config)
            _, synthetic_df = gen.generate_dataset()
            synthetic_df = synthetic_df.head(rows_to_add)
            self.df = pd.concat([self.df, synthetic_df], ignore_index=True)
            return self.df

        # Fallback: Resample existing rows with parametric jitter for numeric columns
        sampled = self.df.sample(n=rows_to_add, replace=True).reset_index(drop=True)
        for col in self.df.columns:
            if pd.api.types.is_numeric_dtype(self.df[col]):
                std = float(self.df[col].std()) or 1.0
                jitter = np.random.normal(0, std * 0.05, size=rows_to_add)
                sampled[col] = sampled[col] + jitter
                if pd.api.types.is_integer_dtype(self.df[col]):
                    sampled[col] = np.round(sampled[col]).astype(int)
                else:
                    sampled[col] = np.round(sampled[col], 2)

        self.df = pd.concat([self.df, sampled], ignore_index=True)
        return self.df

    def save(self, output_path: Path | str) -> Path:
        """Saves augmented dataset to CSV or JSON based on file extension."""
        path = Path(output_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.suffix.lower() == ".json":
            self.df.to_json(path, orient="records", lines=True)
        else:
            self.df.to_csv(path, index=False)
        return path
