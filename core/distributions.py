r"""
Statistical Distribution Sampling Engine.
Generates numeric, categorical, temporal, text, and identifier fields with support for quantile mapping.

Notes:
[1] Uses SciPy PPF (percent point function) for quantile mapping $F^{-1}(U)$.
[2] Clamps min/max bounds and formats numeric precision.
[3] Vectorized numpy execution for high performance.
[4] Unified Token Bank for semantic string generation without external dependencies.
"""

from datetime import datetime
from typing import Any

import numpy as np
from scipy import stats

# Reusable compact token bank for semantic text synthesis
GEO_DIRECTORY = {
    "Kyiv": "Ukraine",
    "Lviv": "Ukraine",
    "Odesa": "Ukraine",
    "Dnipro": "Ukraine",
    "Kharkiv": "Ukraine",
    "New York": "United States",
    "San Francisco": "United States",
    "Austin": "United States",
    "Chicago": "United States",
    "Seattle": "United States",
    "London": "United Kingdom",
    "Manchester": "United Kingdom",
    "Edinburgh": "United Kingdom",
    "Berlin": "Germany",
    "Munich": "Germany",
    "Frankfurt": "Germany",
    "Hamburg": "Germany",
    "Paris": "France",
    "Lyon": "France",
    "Marseille": "France",
    "Toronto": "Canada",
    "Vancouver": "Canada",
    "Montreal": "Canada",
    "Warsaw": "Poland",
    "Krakow": "Poland",
    "Wroclaw": "Poland",
    "Tokyo": "Japan",
    "Osaka": "Japan",
    "Kyoto": "Japan",
    "Sydney": "Australia",
    "Melbourne": "Australia",
    "Brisbane": "Australia",
    "Amsterdam": "Netherlands",
    "Rotterdam": "Netherlands",
    "Dublin": "Ireland",
    "Cork": "Ireland",
    "Seoul": "South Korea",
    "Busan": "South Korea",
    "Singapore": "Singapore",
}

TOKEN_BANK = {
    "words": [
        "quantum",
        "vertex",
        "horizon",
        "nexus",
        "pulse",
        "stream",
        "core",
        "apex",
        "dynamic",
        "prime",
        "beacon",
        "vector",
        "matrix",
        "catalyst",
        "echo",
        "stride",
        "summit",
        "vanguard",
        "orbit",
        "flow",
        "crest",
        "spark",
        "synergy",
        "zenith",
        "fusion",
        "velocity",
        "spectrum",
        "alpha",
        "omega",
        "haven",
        "ridge",
        "signal",
        "stellar",
        "voyage",
        "insight",
        "atlas",
        "ember",
        "radiance",
        "solaris",
        "titan",
    ],
    "domains": [
        "gmail.com",
        "yahoo.com",
        "outlook.com",
        "proton.me",
        "corp.net",
        "enterprise.org",
    ],
    "cities": list(GEO_DIRECTORY.keys()),
    "countries": sorted(list(set(GEO_DIRECTORY.values()))),
    "statuses": [
        "active",
        "pending",
        "completed",
        "suspended",
        "archived",
        "draft",
        "failed",
    ],
    "company_suffixes": [
        "Inc",
        "LLC",
        "Group",
        "Solutions",
        "Technologies",
        "Global",
        "Ventures",
    ],
    "products": [
        "Wireless Noise-Canceling Headphones",
        "Mechanical Gaming Keyboard",
        "Ultra-HD 4K Curved Monitor",
        "Ergonomic Mesh Office Chair",
        "Stainless Steel Insulated Bottle",
        "Smart Fitness Tracker Watch",
        "Leather Travel Laptop Backpack",
        "Bluetooth Waterproof Speaker",
        "Fast Wireless Charging Pad",
        "Professional Espresso Machine",
        "Running Athletic Sneakers",
        "USB-C Multi-Port Hub Adapter",
        "Ceramic Pour-Over Coffee Dripper",
        "Organic Aromatherapy Diffuser",
        "Compact Portable Power Bank",
        "Noise-Isolating Studio Earbuds",
        "Adjustable Aluminum Laptop Stand",
        "Premium Hardcover Notebook",
        "Smart LED Desk Lamp",
        "High-Speed External SSD 1TB",
    ],
    "categories": [
        "Electronics & Gadgets",
        "Computers & Accessories",
        "Office & Workspace",
        "Sports & Fitness",
        "Home & Kitchen",
        "Travel & Luggage",
        "Audio & Video",
        "Health & Wellness",
    ],
}


def format_numeric_output(
    values: np.ndarray,
    field_type: str,
    params: dict[str, Any] | None = None,
) -> np.ndarray:
    """Clamps numeric bounds and enforces precision using clean match/case [2]."""
    params = params or {}
    min_val = params.get("min")
    max_val = params.get("max")

    if min_val is not None:
        values = np.maximum(values, float(min_val))
    if max_val is not None:
        values = np.minimum(values, float(max_val))

    precision = params.get("precision")

    match field_type:
        case "integer" | "int":
            return np.round(values).astype(int)
        case "decimal":
            dec_precision = int(precision) if precision is not None else 2
            return np.round(values, dec_precision)
        case "float" | "number" if precision is not None:
            return np.round(values, int(precision))
        case _:
            return values


class TextSampler:
    @staticmethod
    def sample_geo_pairs(
        rows_count: int,
        mismatch_probability: float = 0.0,
    ) -> tuple[np.ndarray, np.ndarray]:
        """
        Samples semantically consistent (City, Country) pairs by default.
        Injects controlled geographic mismatch anomalies if mismatch_probability > 0.
        """
        city_names = np.array(list(GEO_DIRECTORY.keys()))
        country_names = np.array(list(set(GEO_DIRECTORY.values())))
        
        # 1. Randomly sample cities
        sampled_cities = np.random.choice(city_names, size=rows_count)
        # 2. Derive corresponding valid country
        sampled_countries = np.array([GEO_DIRECTORY[c] for c in sampled_cities], dtype=object)

        # 3. Controlled geographic anomaly injection
        if mismatch_probability > 0.0:
            mismatch_count = int(rows_count * mismatch_probability)
            if mismatch_count > 0:
                indices = np.random.choice(rows_count, size=mismatch_count, replace=False)
                for idx in indices:
                    valid_country = sampled_countries[idx]
                    other_countries = [c for c in country_names if c != valid_country]
                    sampled_countries[idx] = np.random.choice(other_countries)

        return sampled_cities, sampled_countries

    """Vectorized semantic text sampler using pattern rules and match/case dispatch."""

    @staticmethod
    def semantic_text(rows_count: int, semantic_type: str = "general") -> np.ndarray:
        """Synthesizes realistic string values from token patterns."""
        words = TOKEN_BANK["words"]
        n = rows_count

        match semantic_type:
            case "email":
                domains = TOKEN_BANK["domains"]
                w1 = np.random.choice(words, size=n)
                w2 = np.random.choice(words, size=n)
                nums = np.random.randint(10, 99, size=n)
                doms = np.random.choice(domains, size=n)
                return np.array(
                    [f"{w1[i]}.{w2[i]}{nums[i]}@{doms[i]}" for i in range(n)],
                    dtype=object,
                )

            case "phone":
                areas = np.random.randint(200, 999, size=n)
                mids = np.random.randint(200, 999, size=n)
                ends = np.random.randint(1000, 9999, size=n)
                return np.array(
                    [f"+1 ({areas[i]}) {mids[i]}-{ends[i]}" for i in range(n)],
                    dtype=object,
                )

            case "city":
                return np.random.choice(TOKEN_BANK["cities"], size=n)

            case "country":
                return np.random.choice(TOKEN_BANK["countries"], size=n)

            case "status":
                return np.random.choice(TOKEN_BANK["statuses"], size=n)

            case "company":
                suffixes = TOKEN_BANK["company_suffixes"]
                selected_words = np.random.choice(words, size=n)
                selected_suffixes = np.random.choice(suffixes, size=n)
                return np.array(
                    [
                        f"{selected_words[i].capitalize()} {selected_suffixes[i]}"
                        for i in range(n)
                    ],
                    dtype=object,
                )

            case "product" | "item" | "goods":
                return np.random.choice(TOKEN_BANK["products"], size=n)

            case "category" | "department":
                return np.random.choice(TOKEN_BANK["categories"], size=n)

            case "sentence":
                return np.array(
                    [
                        " ".join(
                            np.random.choice(words, size=np.random.randint(4, 9))
                        ).capitalize()
                        + "."
                        for _ in range(n)
                    ],
                    dtype=object,
                )

            case _:
                w1 = np.random.choice(words, size=n)
                w2 = np.random.choice(words, size=n)
                return np.array(
                    [f"{w1[i].capitalize()}_{w2[i]}" for i in range(n)], dtype=object
                )

    @staticmethod
    def infer_semantic_type(field_name: str) -> str:
        """Infers the most appropriate text pattern based on substring matching."""
        name = field_name.lower()
        keyword_map = {
            ("email", "mail"): "email",
            ("phone", "tel", "mobile"): "phone",
            ("city", "town"): "city",
            ("country", "nation"): "country",
            ("company", "org", "firm"): "company",
            ("status", "state", "stage"): "status",
            ("product", "item", "goods", "sku", "device", "model"): "product",
            ("category", "department", "dept", "genre", "tag"): "category",
            ("desc", "comment", "note", "text", "body", "bio", "title"): "sentence",
        }

        for keys, stype in keyword_map.items():
            if any(k in name for k in keys):
                return stype

        return "general"


class DistributionSampler:
    """Vectorized statistical and domain-specific samplers."""

    @staticmethod
    def normal(
        rows_count: int,
        field_type: str = "float",
        params: dict[str, Any] | None = None,
        u: np.ndarray | None = None,
    ) -> np.ndarray:
        """Gaussian Normal distribution."""
        params = params or {}
        mean = float(params.get("mean", 0.0))
        std_dev = float(params.get("std_dev", 1.0))
        if std_dev <= 0:
            std_dev = 1.0

        if u is not None:
            values = stats.norm.ppf(np.clip(u, 1e-6, 1 - 1e-6), loc=mean, scale=std_dev)
        else:
            values = np.random.normal(loc=mean, scale=std_dev, size=rows_count)

        return format_numeric_output(values, field_type, params)

    @staticmethod
    def uniform(
        rows_count: int,
        field_type: str = "float",
        params: dict[str, Any] | None = None,
        u: np.ndarray | None = None,
    ) -> np.ndarray:
        """Continuous uniform distribution."""
        params = params or {}
        min_val = float(params.get("min", 0.0))
        max_val = float(params.get("max", 1.0))
        if max_val < min_val:
            min_val, max_val = max_val, min_val
        if max_val == min_val:
            max_val += 1.0
        scale = max_val - min_val

        if u is not None:
            values = min_val + scale * u
        else:
            values = np.random.uniform(low=min_val, high=max_val, size=rows_count)

        return format_numeric_output(values, field_type, params)

    @staticmethod
    def lognormal(
        rows_count: int,
        field_type: str = "decimal",
        params: dict[str, Any] | None = None,
        u: np.ndarray | None = None,
    ) -> np.ndarray:
        """Log-Normal distribution for right-skewed amounts (prices, revenue, salaries)."""
        params = params or {}
        mean = float(params.get("mean", 0.0))
        std_dev = float(params.get("std_dev", 1.0))
        if std_dev <= 0:
            std_dev = 1.0

        if u is not None:
            values = stats.lognorm.ppf(
                np.clip(u, 1e-6, 1 - 1e-6), s=std_dev, scale=np.exp(mean)
            )
        else:
            values = np.random.lognormal(mean=mean, sigma=std_dev, size=rows_count)

        return format_numeric_output(values, field_type, params)

    @staticmethod
    def exponential(
        rows_count: int,
        field_type: str = "float",
        params: dict[str, Any] | None = None,
        u: np.ndarray | None = None,
    ) -> np.ndarray:
        """Exponential distribution for intervals and wait times."""
        params = params or {}
        scale = float(params.get("scale", 1.0))
        if "rate" in params and float(params["rate"]) > 0:
            scale = 1.0 / float(params["rate"])
        if scale <= 0:
            scale = 1.0

        if u is not None:
            values = stats.expon.ppf(np.clip(u, 1e-6, 1 - 1e-6), scale=scale)
        else:
            values = np.random.exponential(scale=scale, size=rows_count)

        return format_numeric_output(values, field_type, params)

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
        if lam <= 0:
            lam = 1.0

        if u is not None:
            values = stats.poisson.ppf(np.clip(u, 1e-6, 1 - 1e-6), mu=lam)
        else:
            values = np.random.poisson(lam=lam, size=rows_count)

        return format_numeric_output(values, "integer", params)

    @staticmethod
    def beta(
        rows_count: int,
        field_type: str = "decimal",
        params: dict[str, Any] | None = None,
        u: np.ndarray | None = None,
    ) -> np.ndarray:
        """Beta distribution for bounded ratios and ratings."""
        params = params or {}
        alpha = float(params.get("alpha", 2.0))
        beta = float(params.get("beta", 5.0))
        scale = float(params.get("scale", 1.0))
        loc = float(params.get("loc", 0.0))
        if alpha <= 0:
            alpha = 1.0
        if beta <= 0:
            beta = 1.0

        if u is not None:
            values = stats.beta.ppf(
                np.clip(u, 1e-6, 1 - 1e-6), a=alpha, b=beta, loc=loc, scale=scale
            )
        else:
            values = stats.beta.rvs(
                a=alpha, b=beta, loc=loc, scale=scale, size=rows_count
            )

        return format_numeric_output(values, field_type, params)

    @staticmethod
    def boolean(
        rows_count: int,
        params: dict[str, Any] | None = None,
    ) -> np.ndarray:
        """Boolean distribution with custom true probability."""
        params = params or {}
        true_prob = float(params.get("true_probability", params.get("p", 0.5)))
        true_prob = max(0.0, min(1.0, true_prob))
        return np.random.random(size=rows_count) < true_prob

    @staticmethod
    def datetime_range(
        rows_count: int,
        params: dict[str, Any] | None = None,
    ) -> np.ndarray:
        """Generates random datetime strings between start and end."""
        params = params or {}
        start_str = str(params.get("start", "2023-01-01 00:00:00"))
        end_str = str(params.get("end", "2026-01-01 00:00:00"))
        fmt = str(params.get("format", "%Y-%m-%d %H:%M:%S"))

        try:
            start_dt = datetime.fromisoformat(start_str)
        except Exception:
            start_dt = datetime(2023, 1, 1)

        try:
            end_dt = datetime.fromisoformat(end_str)
        except Exception:
            end_dt = datetime(2026, 1, 1)

        start_ts = start_dt.timestamp()
        end_ts = end_dt.timestamp()
        if end_ts <= start_ts:
            end_ts = start_ts + 86400 * 365

        random_ts = np.random.uniform(start_ts, end_ts, size=rows_count)
        return np.array(
            [datetime.fromtimestamp(ts).strftime(fmt) for ts in random_ts], dtype=object
        )
