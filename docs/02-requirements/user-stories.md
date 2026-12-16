# User Stories and BDD Acceptance Criteria (`Zero-Data v2.0.0`)

Consolidated user stories in BDD format (`Given / When / Then`), updated to match the actual **v2.0.0** modules (`schema.normalize_config`, `generators.py`, `engine.DataGenerator`, `export.py`, `jobs.JobManager`, `server.py`, `procedural/`).

---

## US-1: Controlled Anomalies and Extreme Outliers in Numeric Samples

**Value Statement:**  
*As a Pen / Performance Engineer (Oleksii), I want to configure the rate of mathematical outliers and nulls in numeric columns via config so that I can fuzz database parsers and API safeguards without risking real data leaks.*

### Acceptance Criteria

1. **Generating extreme outliers in numeric columns**
   - **Given** a table configuration defines a numeric field `"balance"` of type `"integer"` or `"float"` with a normal distribution  
   - **And** anomaly parameters are specified for the field (`outlier_probability: 0.08`)  
   - **When** the core (`generators.numeric` + `generators.anomalies`) generates a data batch  
   - **Then** approximately 8% of values fall outside the clean distribution interval (extreme outliers)  
   - **And** the remaining ~92% of values stay within the specified distribution.

2. **Injecting nulls (`null_probability`) while preserving integer type**
   - **Given** a non-key integer field `"session_id"` (`type: "integer"`) has `null_probability: 0.15`  
   - **When** `exporters.columns_to_frame` builds a Polars DataFrame for export (CSV / Parquet / SQL)  
   - **Then** roughly 15% of records contain a missing value (`null`)  
   - **And** the column data type is preserved as `pl.Int64` (not `float`), preventing `.0` suffixes in integer exports.

3. **Blocking invalid anomaly probabilities at validation**
   - **Given** a user passes `outlier_probability: 1.5` or a negative value  
   - **When** the schema goes through `schema.normalize_config` (via CLI or `POST /api/v1/schema/validate/` / `/api/v1/generate/`)  
   - **Then** `ConfigError` halts execution before creating a task in `JobManager`  
   - **And** the API returns **HTTP 400 Bad Request** with the exact field path and error description.

---

## US-2: End-to-End Key Sequencing and Statistical Convergence Across Batches/Shards

**Value Statement:**  
*As a Mathematics Researcher (Viktor), I want a deterministic end-to-end key sequence regardless of worker/shard count and guaranteed statistical distribution accuracy so that scientific simulations are reproducible without duplicates or bias.*

### Acceptance Criteria

1. **Independence of deterministic keys from batch size and shard count**
   - **Given** the schema defines a sequential or hashed key for `"sample_id"` (`sequence` / `uuid` / `object_id` / `hash_id`)  
   - **When** generation runs for 120,000 rows with varying batch sizes or multiple `spawn` shards in `export_dataset`  
   - **Then** `generators.key_values` reconstructs values from a stable absolute index (`stable_seed` + `mix64`)  
   - **And** shard boundaries introduce neither gaps nor duplicates in the sequence.

2. **Statistical convergence of the normal distribution**
   - **Given** a numeric field `"experiment_metric"` uses the `normal` generator with specified `mean` and `std`  
   - **When** a sample of 100,000 rows is generated  
   - **Then** the empirical sample mean converges to the theoretical mean within statistical error ($3 \cdot \sigma / \sqrt{N}$) without boundary artifacts.

3. **Rejecting invalid generator parameters**
   - **Given** a user passes invalid parameters (e.g., zero/negative step or a non-PSD correlation matrix)  
   - **When** the configuration is checked via `schema.normalize_config`  
   - **Then** generation is not initialized, and the client receives **HTTP 400 Bad Request** with error details.

---

## US-3: Asynchronous Dataset Generation via FastAPI and `JobManager`

**Value Statement:**  
*As an ML / Backend Engineer, I want to submit JSON configurations via REST API and track generation progress in real time so that I can obtain large datasets without blocking the HTTP server.*

### Acceptance Criteria

1. **Task creation and authorization**
   - **Given** the FastAPI server (`server.py`) is running (on loopback `127.0.0.1` or with a valid `ZDG_API_TOKEN` for remote access)  
   - **And** a valid JSON schema (`<= 2.2 MB`) is sent in the request body  
   - **When** the client sends `POST /api/v1/generate/`  
   - **Then** `schema.normalize_config` validates the schema, `JobManager.submit` registers the task with a UUID `task_id` in the thread pool  
   - **And** the service returns task metadata, allowing the client to subscribe to `GET /api/v1/tasks/{id}/events/` (SSE) or poll `GET /api/v1/tasks/{id}/`.

2. **Batched export, resource control, and download**
   - **Given** `JobManager` executes the task via `DataGenerator.save` / `export.export_dataset`  
   - **When** the task finishes successfully (including mandatory auditing for scenarios)  
   - **Then** files in any of the 13 supported formats (or optional ZIP64) are available via `GET /api/v1/download/{id}/`, `GET /api/v1/files/{id}/{name}/`, or single-use `POST /api/v1/download-ticket/{id}/`  
   - **And** when the queue is full, `JobManager` returns **HTTP 429** (`QueueFull`), and on cancellation (`POST /api/v1/tasks/{id}/cancel/`), cleanly rolls back only the current task's files.

---

## US-4: Generation and Mandatory Auditing of Training Scenarios (Procedural DSL)

**Value Statement:**  
*As an AI / ML Engineer, I want to describe a domain in a versioned JSON rule pack and produce SFT/LoRA/ReAct/DPO datasets with guaranteed auditing and zero hidden-state leakage so that I can train models on reproducible synthetic trajectories.*

### Acceptance Criteria

1. **Compilation, family-disjoint splits, and rendering**
   - **Given** an author submits a valid rule pack in **Scenarios (DSL)** mode (via Flutter `ProceduralPanel` or CLI)  
   - **When** `procedural.contract.normalize_pack` and `procedural.plan.ScenarioPlan` build the plan  
   - **Then** trajectory families are split without overlap across `train`/`validation`/`test`, and `renderer.render` formats records in the selected profile (`messages`, `qwen-react`, `dpo`, etc.).

2. **Mandatory disk-level SQLite audit**
   - **Given** the scenario dataset is exported to JSONL shards  
   - **When** `procedural.audit.audit_dataset` opens the actual saved files  
   - **Then** replay consistency, absence of hidden-state leakage into visible model input, uniqueness, and coverage are verified  
   - **And** the task receives a success status and `quality-report.json` only after passing the audit.
