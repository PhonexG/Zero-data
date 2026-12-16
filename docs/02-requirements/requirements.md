# Requirements Classification (`Zero-Data v2.0.0`)

Consolidated requirements specification for the **Zero-Data** project (team **Data_Forge**), updated to match the actual **v2.0.0** architecture: Python `>=3.11` (`src/zero_data/`), FastAPI, `JobManager`, NumPy/SciPy/Polars, 13 exporters, procedural DSL (`procedural/`), optional `ConfigAssistant`, Flutter Web/Linux client (`apps/zero_data/`), `./zero-data` launcher, Nix flake, and Docker.

---

## 1. Business Requirements

- **BR-1 (Zero-Data / Zero-PII):** Provide generation of realistic synthetic relational tables and training scenarios "from zero" based on mathematical rules and versioned JSON rule packs—without training on confidential production databases and without using `Faker`.
- **BR-2 (Performance & Scalability):** Deliver high-throughput streaming generation of large tabular datasets through vectorized computations (NumPy/SciPy), native serialization (Polars/orjson), and parallel `spawn` shards, avoiding row-by-row Python loops on standard columns.
- **BR-3 (Resilience Testing / Chaos Engineering):** Provide controlled anomaly injection (missing values via `null_probability`, extreme outliers via `outlier_probability`) and boundary scenarios for testing parsers, databases, and models.
- **BR-4 (SFT/LoRA/ReAct/DPO Training Scenarios):** Provide deterministic generation of consistent multi-step trajectories via the procedural DSL (`procedural/`) with separation of visible facts from hidden state and mandatory disk-level auditing of saved files.

---

## 2. Stakeholder Requirements

- **SR-1 (Analysts & Mathematicians):** Support for 15 statistical distributions (Normal, Lognormal, Uniform, Exponential, Poisson, Beta, Pareto, etc.), Gaussian copulas for correlations between numeric fields, and deterministic keys.
- **SR-2 (DevOps & Performance Engineers):** Stable, bounded RAM consumption when generating millions of rows, transparent execution plan (`execution_plan`), cgroup v1/v2 support (`resources.py`), and reproducible launch via `./zero-data`, Nix, or Docker.
- **SR-3 (API & Flutter UI Users):** No HTTP timeouts on long-running jobs, live progress via SSE, isolated artifact storage per task, and an intuitive visual builder for **Tables** and **Scenarios (DSL)** modes.

---

## 3. System Requirements

### 3.1. Functional Requirements

- **FR-1 (Vectorized Tabular Core):** `DataGenerator` (`engine.py`) and `generators.py` generate columns vectorially via NumPy/SciPy with deterministic keys (`stable_seed` on BLAKE2b + `mix64` SplitMix64), Gaussian copulas (`marginals`), and without storing primary keys in memory.
- **FR-2 (Schema & Rule Pack Validation):** `schema.normalize_config` and `procedural.contract.normalize_pack` validate 9 field types, 33 generators, 18 text patterns, 13 formats, correlation matrices (symmetry, unit diagonal, PSD), and dependency graphs before generation starts.
- **FR-3 (13 Export Formats):** `exporters/` supports writing `csv`, `tsv`, `parquet`, `arrow`, `json`, `jsonl`, `bson`, `sql` (DDL + COPY/INSERT + `load.sql`), `sqlite`, `graph_jsonl`, `cypher`, `redis_resp`, and `custom_text`, with splits (`train`/`validation`/`test`), gzip, and ZIP64 support.
- **FR-4 (Anomalies):** `generators.anomalies` injects controlled nulls (`null_probability`) and outliers (`outlier_probability`) outside the clean interval, while protecting primary keys.
- **FR-5 (Procedural DSL & Audit):** `procedural/` compiles bounded JSON expressions (`language.py`), builds family-disjoint plans (`plan.py`), executes trajectories (`runtime.py`), renders 7 profiles (`messages`, `prompt_completion`, `qwen-react`, `pretraining`, `alpaca`, `sharegpt`, `dpo`), and runs mandatory SQLite auditing on saved JSONL files (`audit_dataset`).
- **FR-6 (REST API & Async Tasks):** FastAPI (`server.py`) exposes `/api/v1/health/`, `/api/v1/schema/validate/`, `/api/v1/rule-packs/validate/`, `/api/v1/preview/`, `/api/v1/benchmark/`, `/api/v1/generate/`, `/api/v1/tasks/{id}/` (+ `/events/` SSE, `/quality/`, `/cancel/`), `/api/v1/download-ticket/{id}/`, `/api/v1/download/{id}/`, `/api/v1/files/{id}/{name}/`, and `/api/v1/sources/`.
- **FR-7 (Flutter Client & CLI):** `apps/zero_data/` (Web and Linux Desktop) provides a **Tables** vs **Scenarios (DSL)** switcher, sticky action bar, preview, benchmark, and `en`/`uk` localization; CLI `python -m zero_data` supports `--validate`, `--plan`, `--preview`, generation, and `--audit`.
- **FR-8 (Optional LLM Assistant):** `ConfigAssistant` (`ai.py`) and `DocumentStore` (local BM25/TF-IDF search over 250-word chunks) optionally assist with config authoring via an OpenAI-compatible API (`ZDG_LLM_*`), containing no hidden dictionaries and never acting as a fallback for procedural mode.

### 3.2. Non-Functional Requirements

- **NFR-1 (Memory Control & Batching):** Generation and writing run in memory-bounded batches (`export.batch_rows` with `_row_memory` estimation), while parallel `spawn` shards return only small metadata/counters to the parent process without IPC row transfer.
- **NFR-2 (Isolation & Clean Rollback):** Each task's artifacts are stored in an isolated directory under a validated UUID `task_id` (`jobs.valid_id`); on failure or cancellation, only files created by the current export are deleted.
- **NFR-3 (Asynchrony & Cooperative Cancellation):** `JobManager` runs tasks in an internal bounded thread pool with atomic `status.json` persistence, streams live progress via SSE, and supports cooperative cancellation (`GenerationCancelled`).
- **NFR-4 (Secure by Default):** The server binds to `127.0.0.1`, requires `ZDG_API_TOKEN` for external binding, caps POST body size at `2.2 MB` (`bounded_body`), and uses single-use download tickets for Web.
- **NFR-5 (Explicit Error Handling):** Validation errors return structured JSON with **HTTP 400 / 422** (`ConfigError`, `PackError`) specifying the exact field path, without crashing the server (`HTTP 500`) and without echoing secrets.

---

## 4. Transition & Deployment Requirements

- **TR-1 (Single-Command Launch `./zero-data`):** Provide single-command launch for Linux Desktop (with automatic Python sidecar on an ephemeral port and `ZDG_API_TOKEN`) and Web mode via `./zero-data` / `./zero-data web`.
- **TR-2 (Nix Flake & Docker):** Provide a reproducible development and runtime environment via `flake.nix` (`devShells`, `apps.{desktop,web}`) and a two-stage `deploy/docker/Dockerfile` (`python:3.12-slim` + built Flutter Web on port `8000`).

---

## 5. Assumptions, Constraints, and Business Rules

### Assumptions
1. Vectorized NumPy/SciPy computations and native Polars export deliver significant speed and memory stability advantages over row-by-row generators or ML/GAN models.
2. Users describe their domain via JSON schemas and rule packs, and built-in validators (`normalize_config`, `normalize_pack`) catch errors before generation starts.

### Constraints
1. **No `Faker` or hardcoded domain banks:** the system contains no hidden dictionaries and never connects to real databases.
2. **Disk space:** large generations require free disk monitoring; `JobManager.cleanup()` automatically removes expired terminal tasks, and individual-shard mode avoids ZIP duplication.

### Business Rules
1. **Integer Type Preservation with Nulls:** `integer` fields containing `NaN`/`None` are exported as `pl.Int64` (rather than `float`), preserving type correctness for SQL/Parquet/CSV.
2. **Strict Confidentiality (Zero-PII):** the system neither collects nor transmits user personal data; LLM credentials (`ZDG_LLM_API_KEY`) are forbidden in JSON schemas and stored exclusively in server environment variables.
