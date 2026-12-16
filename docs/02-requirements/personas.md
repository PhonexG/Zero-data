# User Personas (`Zero-Data v2.0.0`)

This document consolidates the three target user personas of the **Zero-Data** project formed during user research and maps how **v2.0.0** capabilities address their needs.

---

## 1. Pshono Oleksandrenko — Investigative Journalist / Data Journalist

| Attribute | Value |
| --- | --- |
| **Age / Status** | 34 years old, single |
| **City / Work Format** | Kharkiv, Ukraine; hybrid |
| **Key Quote** | *"I need realistic data with missing values and anomalies to train my team and verify workflows—without putting sources at risk."* |
| **Traits** | Pedantic, skeptical, attentive to anomalies, technically literate, independent, patient with routine |

### Background & Context
Has roughly 8 years of experience in investigative journalism and data work (public procurement, ownership registries, financial reports), trains the newsroom, and configures internal tools. Due to source protection and legal risks, cannot expose real databases during training or testing.

### Goals
- Create tables with specified distributions and value ranges.
- Avoid loading the entire dataset into RAM for hundreds of thousands / millions of records.
- Inject missing values (`null_probability`), outliers (`outlier_probability`), and other anomalies to test tools on "dirty" data.
- Use a configuration file and CLI (`python -m zero_data`) in trainings, demos, and automated checks without risking confidential data leaks.

### Pain Points
- Simple scripts and off-the-shelf libraries are not built for large volumes and require extra boilerplate code.
- AI is unsuitable where speed, exact parameter control, and predictability matter.

---

## 2. Viktor Andriienko — University Mathematics Professor

| Attribute | Value |
| --- | --- |
| **Age / Status** | 29 years old, single |
| **City** | Lviv, Ukraine |
| **Key Quote** | *"For validating mathematical models and running large-scale computational experiments, I need a reliable toolkit for rapid synthesis of datasets with specified stochastic properties—without wasting academic time on routine coding."* |

### Background & Context
Has years of experience in mathematical modeling, simulation analysis, and reliability testing of complex computational systems (FinTech, B2B SaaS). Teaches, conducts academic research, and runs large-scale computational experiments. Due to confidentiality, cannot use primary client data.

### Goals
- Generate samples with specified distribution laws (Normal, Poisson, Pareto, Beta, Exponential, etc.), fixed moments, correlations (Gaussian copulas), and interval bounds.
- Use streaming batch computations without exhausting RAM.
- Inject missing values, outliers, and test model behavior on boundary states.
- Integrate the generator via JSON config, CLI, or REST API into hypothesis verification, benchmarking, and CI/CD.

### Pain Points
- Publicly available packages are optimized for small lab tasks and require cumbersome wrappers at large scale.
- Generative models (LLMs) are non-deterministic, slow, and do not provide strict mathematical control over stochastic process parameters.

---

## 3. Oleksii Melnyk — Senior QA Automation / Performance Engineer

| Attribute | Value |
| --- | --- |
| **Age / Status** | 31 years old, married |
| **City / Work Format** | Kyiv, Ukraine; remote |
| **Key Quote** | *"I need to get a large dataset for testing quickly without spending hours generating it."* |
| **Traits** | Analytical, metrics-driven (p95, p99, throughput, RAM), creative at finding edge cases |

### Background & Context
Has roughly 7 years of experience in stress and load testing (FinTech, B2B SaaS): SQL query optimization, bottleneck hunting, environment tuning. Due to security and compliance requirements, has no access to real client dumps. Focuses on edge cases, race conditions, backend failure behavior, and invalid/boundary data.

### Goals
- Quickly produce large datasets (CSV, Parquet, SQL+COPY, SQLite, BSON, JSONL) with specified distributions and ranges.
- Avoid loading the entire dataset into memory (predictable RAM usage and parallel `spawn` shards).
- Inject nulls and extreme outliers for stress and fuzz testing.
- Integrate the generator into load testing and CI/CD via CLI (`python -m zero_data`) and FastAPI REST API.

### Pain Points
- Homegrown scripts hit OOM and speed degradation at millions of rows.
- LLM generators are too slow and unpredictable for load testing.

---

## Needs-to-Capabilities Matrix in `Zero-Data v2.0.0`

| Persona Need | Implementation in `v2.0.0` |
| --- | --- |
| Fast large datasets without OOM | Vectorized NumPy/SciPy batches (`generators.py`), memory-estimated `batch_rows`, parallel `spawn` shards (`export.py`) |
| Exact distributions & correlations | 15 distributions + Gaussian copulas (`marginals`), visual correlation editor with Cholesky PSD check |
| Boundary values & "dirty" data | `anomalies` (`null_probability`, `outlier_probability`), preserving `Int64` in Polars/Parquet/SQL |
| Deterministic keys & FKs | `stable_seed` (BLAKE2b) + `mix64` (SplitMix64) without caching PKs in RAM |
| Automation without heavy UI | CLI `python -m zero_data` (`--validate`, `--plan`, `--preview`, `--audit`) + FastAPI REST API (`/api/v1/generate/`) |
| Export to target DBs & ML formats | 13 exporters (`csv`, `parquet`, `arrow`, `sql` DDL+COPY, `sqlite`, `bson`, `jsonl`, `cypher`, `redis_resp`, etc.) |
