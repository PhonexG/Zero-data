# Architecture and function reference

This is a map for reading and changing the implementation without working through every line first. The project has one backend package and one Flutter client; the CLI and API share the same validation/generation path.

**Read next:** [schema/user guide](guide.md) · [procedural contract](procedural.md) · [performance model](performance.md).

## Design boundaries

```text
Flutter forms / schema JSON / CLI
            │
            ▼
schema.normalize_config ────────── reject invalid/unknown settings early
            │
            ▼
engine.DataGenerator
             ├── generators.* ───── offline column arrays, deterministic absolute keys
             ├── procedural.* ───── compiled semantic slots/grammar and bounded document paths
             └── ai.AIOperator ──── optional bounded row context + model completion
            │
            ▼
export.export_dataset
            ├── serial writer ──── small or model-filled table
            └── shard processes ── each generates, encodes and writes its own files
            │
            ▼
data shards + schema.json [+ procedural snapshots/plan/provenance]
             │
             ▼
procedural.audit ───────────────── actual-file semantic replay + exact disk indexes
             │
             ▼
manifest.json + quality-report.json [+ load.sql]
            │
            ▼
jobs.JobManager ────────────────── retain files OR optionally package ZIP
            │
            ▼
server file responses / Flutter streaming save
```

Dependencies point toward schema/engine, not toward HTTP or UI. The generation core does not need a database, running web server or installed Flutter. `engine.save` imports export lazily to keep preview-only use independent of writer setup.

### Why these changes

| Decision | Problem it avoids / tradeoff |
| --- | --- |
| `src/zero_data/` package | Standard setuptools src layout and one stable `zero_data` import / `zero-data` CLI boundary |
| Column arrays through the offline path | Avoids millions of Python row dictionaries, repeated primitive conversion and per-cell statistics loops |
| Native Polars CSV/flat JSON encoding | Moves bulk serialization into compiled code rather than calling Python once per row |
| BSON/orjson document fallback | Nested JSON/BSON need document semantics; bounded conversion is accepted here rather than falsely calling every path zero-copy |
| Independent shard writers | Removes a single central serializer/writer and large row payloads over process IPC |
| Small process messages | Parents receive file ownership, progress counts and part summaries, not datasets |
| Bounded outstanding work | Memory/task queues do not scale with a billion submitted rows |
| Stable absolute batch grid | Worker count and shard boundaries do not alter offline samples; crossing shard boundaries may regenerate an overlapping batch |
| `spawn`, not `fork` | Safer with native library state and a multithreaded API process; process startup is more expensive |
| One model worker per table | Keeps provider calls bounded/coherent; CPU parallelism does not solve token/latency limits |
| Separate files default | Avoids ZIP duplication and allows per-shard downloads; more files for consumers to manage |
| SQL loader + text COPY | Preserves dependency order/transaction ownership and handles newlines/control values safely |
| Unknown-key rejection | Avoids silently ignoring a parameter and returning a misleading dataset |
| Authored JSON rule packs | Adds domains without Python/Dart branches, model calls, hidden dictionaries or executable user code |
| Separate scenario document batches | Retains ordinary column performance instead of routing every table through a per-row semantic planner |
| Visible-fact tracing | Hidden semantic slots/state cannot authorize outputs; selected expression branches are checked at runtime |
| Compact family segments | Preplans complete contrasts/variants/steps without retaining one object per record |
| Exact SQLite audit | Bounded RAM, actual-file replay and collision-safe original-value indexes; serial audit costs additional disk/time |

The backend is deliberately local-first: an in-process queue with status files, not a broker/database-backed distributed scheduler. There is no resume protocol, distributed storage or multi-tenant identity system.

## Module map

| File | Responsibility | Should not own |
| --- | --- | --- |
| `src/zero_data/schema.py` | Public keys/types, normalization, rule-pack/scenario integration and graph validation | Generation, files, HTTP or model credentials |
| `src/zero_data/generators.py` | Pure offline sampling, explicit text inputs and anomaly transforms | Queue, domain dictionaries or provider calls |
| `src/zero_data/engine.py` | Column generation, grammar/scenario dispatch, foreign keys/templates, optional model filling | HTTP routes or archive retention |
| `src/zero_data/export.py` | Planning, shard writing/provenance, strict audit integration, rollback, manifest/SQL loader/timings | Task-history persistence |
| `src/zero_data/exporters/` | Pluggable format registry (`get_exporter`, `columns_to_frame`) and 13 writers (`tabular.py`, `json_exporter.py`, `sql.py`, `bson_exporter.py`, `specialized.py`) | Job queue or schema validation |
| `src/zero_data/resources.py` | Zero-config CPU/cgroup v1 & v2 detection, worker planning, `CPUGovernor` (95–99% target) and coordination | HTTP routes or sampling math |
| `src/zero_data/procedural/contract.py` | Pack keys/types, expression context/graph checks, local schemas, profile/quality validation | Filesystem, HTTP, real actions |
| `src/zero_data/procedural/language.py` | Bounded JSON compiler/evaluator and variation/access tracing | Arbitrary code, linguistic knowledge or network |
| `src/zero_data/procedural/plan.py` | Finite semantic producers, whole-family quotas/splits and index addressing | Row materialization or semantic-equivalence claims |
| `src/zero_data/procedural/runtime.py` | Typed slots, facts/state, complete guarded trajectories and grounded targets | Real tools or renderer-specific domain logic |
| `src/zero_data/procedural/renderer.py` | Independent messages/prompt/Qwen profiles, aliases and escaped frames | Choosing task semantics |
| `src/zero_data/procedural/json_schema.py` | Explicit bounded local JSON Schema subset | Remote reference resolution or arbitrary regex execution |
| `src/zero_data/procedural/audit.py` | Saved-file replay, independent output invariants, disk indexes, coverage/token reports | Linguistic/LoRA certification |
| `src/zero_data/ai.py` | Separate optional model calls, output validation, local lexical retrieval | Procedural fallback or credentials in schemas |
| `src/zero_data/jobs.py` | Queue/state, generation/audit progress, cancellation, retention and ZIP | Sampling algorithms |
| `src/zero_data/server.py` | Request/auth limits, pack/schema/quality routes and compiled Web serving | Duplicated sampler/export implementations |
| `src/zero_data/__main__.py` | CLI validation, plan, full preview, generation and independent audit | Extra databases or frontend processes |
| `apps/zero_data/lib/main.dart` | App/workflow state, validation, preview, documents, jobs/files/quality | Statistical algorithms |
| `apps/zero_data/lib/procedural_editor.dart` | Guided/expert pack authoring/import/export, path/grounding preview and quality view | Runtime domain presets or semantic generation |
| `apps/zero_data/lib/dataset_editor.dart` | Purpose cards, columns, workers/shards and scenario audit-cost notes | Speed guarantees |
| `apps/zero_data/lib/field_editor.dart` | Guided parameters, grammar bindings and distribution sketch | Actual sampling or token verification |
| `apps/zero_data/lib/catalog.dart` | UI descriptions/default controls mapped to generator IDs | Bundled language/domain data |
| `apps/zero_data/lib/design.dart` | Theme, panels/notices and formatting | Runtime state or HTTP |
| `apps/zero_data/lib/editors.dart` | Empty scaffolds, reference-safe renames and dialogs | Procedural execution |
| `apps/zero_data/lib/visual_editors.dart` | Visual `_CorrelationsDialog` (with live Cholesky PSD check), `AnomaliesEditor`, `SplitsEditor` and `ErDiagram` | Backend sampling or HTTP |
| `apps/zero_data/lib/l10n.dart` | Bilingual `en`/`uk` localization helper (`AppLang`, `tr`, `setAppLang`) | Runtime state or API calls |
| `apps/zero_data/lib/platform_io.dart`, `apps/zero_data/lib/platform_web.dart` | Conditional platform drafts, language preferences, dirty-unload guard and Web hash routing | Schema mutation |
| `apps/zero_data/lib/api.dart` | API contract, in-memory token, pack saving and safe errors | Provider credentials or persistent token storage |
| `apps/zero_data/lib/save_web.dart`, `apps/zero_data/lib/save_io.dart` | Conditional platform file saves | Schema mutation |

`apps/zero_data/web/` and `apps/zero_data/linux/` are required platform scaffolding for one app. Generated artifacts are ignored. `apps/zero_data/build` forwards to `../../.cache/flutter-build`; no duplicate source tree or compatibility wrappers remain.

## Backend function reference

### `schema.py`

The constants `TYPES`, `NUMERIC`, `KEYS`, `DISTRIBUTIONS`, `TEXT_PATTERNS`, `FORMATS`, `GENERATORS` and the `*_KEYS` sets define the supported contract. `PARAM_KEYS` is per-generator allowed configuration. Change these alongside implementation/UI/docs/checks.

| Symbol | Input / output and reason |
| --- | --- |
| `ConfigError` | Holds a list of safe path/reason messages; one validation run can report several failures |
| `_number` | Finite plain Python int/float; excludes bool and overflowed enormous ints |
| `_integer` | Strict integer/range check, excluding bool |
| `_unknown` | Accumulates non-string/unknown-key errors; prevents ignored settings |
| `_json_value` | Recursive JSON primitive/type/finite/integer/depth check for supported encoders |
| `valid_value` | Shared type validator for constants, choices, lookup outputs and model completions |
| `_rates` | Validates null/outlier probabilities and controls; preserves only validated input, not silently coerced rates |
| `_field` | Deep-copies one field, chooses defaults, checks compatibility/parameters/key/anomalies and earlier-field references |
| `_correlations` | Validates pair/matrix fields, symmetry, unit diagonal, range and positive semidefiniteness |
| `normalize_config` | Deep-copies config, validates packs/grammar/scenario-derived fields, total rows, foreign keys, splits/file count and separate model options; returns ordered tables |
| `normalize_llm` | Applies/validates only model batching/retrieval controls; rejects endpoints and keys |
| `has_llm` | Detects model-filled fields; planning alone is not a generated-field dependency |

Do not bypass `normalize_config` at public boundaries. Native encoder errors are too late and less actionable. Correlation checks import NumPy only when a matrix actually needs eigenvalue validation.

### `generators.py`

| Symbol | Responsibility / invariants |
| --- | --- |
| `stable_seed` | BLAKE2b hash of JSON identity parts; stable across Python hash randomization |
| `mix64` | Vectorized SplitMix64 bijective integer mixing; uint64 overflow is intentional |
| `key_values` | Reconstructs sequence/UUID/ObjectId/hash from seed and absolute index, so foreign keys do not need parent data resident in memory |
| `numeric` | Direct NumPy RNG sampling, or SciPy inverse-CDF mapping from supplied copula quantiles; clips/rounds and rejects non-finite/overflow results |
| `marginals` | Builds latent Gaussian correlation samples and converts them to marginal quantiles; stabilizes nearly singular matrices |
| `anomalies` | Merges global/field rules, protects primary keys, injects outliers outside clean clipping, then nulls |
| `_mask` | Generates per-symbol random columns and joins them into pattern strings; supports escape characters |
| `text_values` | Explicit choices/name components/words, reserved contacts, masks and characters; no hidden vocabulary fallback; random word groups are stress tests |

Stateless keys are separate from chunk-local random distributions. A sequence/ObjectId/UUID can be reconstructed at an arbitrary index without generating all preceding rows. Hash truncation remains probabilistic, not a formal unique-key guarantee.

### `engine.py`

| Symbol | Responsibility / callers |
| --- | --- |
| `GenerationCancelled` | Shared cooperative cancellation signal for exporters/jobs |
| `object_column` | Constructs a 1-D object array without NumPy expanding nested lists into dimensions |
| `rows_from_columns` | Materializes bounded dictionaries only for document consumers (preview/models/BSON/nested JSON/INSERT) |
| `DataGenerator.__init__` | Normalizes config, builds lookups and compiles packs/scenario runtimes once; stores optional operator, source IDs, execution/quality/timings |
| `DataGenerator._field` | One column: keys/numerics/explicit text, dates, relationships, templates/lookups or grammar with earlier-column bindings |
| `generate_columns` | Ordinary ordered arrays remain fast; scenario tables use bounded document realizations; optional model completion is a separate path |
| `generate_chunk` | Preview/compatibility adapter returning independent row dictionaries; not the large-export fast path |
| `preview` | Ordinary bounded rows or complete category/split scenario trajectories; never deliberately cuts a path |
| `save` | Delegates to the one exporter, with progress/cancellation callbacks |

`generate_columns` is the central performance boundary. Do not insert per-row primitive conversion here for ordinary numeric/text columns. If a new generator must reference earlier data, pass columns rather than force every previous field into a row dictionary.

### `procedural/`

| Symbol | Responsibility / invariant |
| --- | --- |
| `contract.normalize_pack`, `PackError` | Strict versioned authoring contract with safe path/reason errors and graph/context validation |
| `language.Compiler.compile`, `Node.evaluate` | One bounded compiled node graph; typed safe operations, no code/imports/real tools |
| `language.Context.select` | Weighted starting decisions and mixed-radix surface enumeration, shared bindings and active-branch tracing |
| `language.dependencies` | Transitive rule dependencies for slots/facts/state/metadata |
| `plan.capacity`, `finite_value` | Indexable finite typed producers; capacity is explicit, not an infinite-uniqueness claim |
| `plan.allocation`, `ScenarioPlan` | Largest-remainder family/group/split counts, train multiples and compact segments |
| `ScenarioPlan.address`, `key_values`, `summary` | Absolute record → whole-family path/variant/step; compact snapshot/provenance |
| `runtime.PackRuntime` | Normalized hash, compiled rules/derived slots/system/output and typed semantic initialization |
| `PackRuntime.grammar` | One string realization with explicit bindings and stable absolute index |
| `runtime.contains_fact` | Boundary-aware visible-value containment; not semantic NLP |
| `runtime.ScenarioRuntime._trajectory` | Complete path: request/memory → guarded target → observation/reveal/effects/assertions → terminal |
| `ScenarioRuntime._evaluate`, `_visible_expression`, `_target` | Runtime reads and hidden-dependency rejection; schema/grounding checks |
| `ScenarioRuntime.record`, `preview` | Bounded LRU trajectory cache, absolute records and full-path category/split samples |
| `renderer.render`, `completion_content` | Profiles from one canonical target/history; fixed Qwen order/prefix, untrusted-frame escaping |
| `renderer.canonical_record`, `export_record` | Reversible declared field/split aliases |
| `json_schema.validate_schema`, `value_errors`, `json_equal` | Bounded explicit schema subset; unsupported keywords fail, bool differs from number |
| `audit.audit_dataset`, `AuditFailed` | Reopen actual JSONL/snapshots, compare replay, check independent output agreement, exact SQLite identities/trajectory ranges and coverage |
| `audit._tokenizer` | Only explicitly supplied local tokenizer JSON; unavailable exact budget is `not_checked` or required failure |

Domain logic lives in authored JSON, not `if messenger` branches. Paths are finite
linear guarded trajectories; branching means separate related paths. Constraints are
verified against realized values, not solved by a general theorem prover. Hidden audit
provenance must not accidentally become model input. See [the contract](procedural.md)
for all keys, visibility boundaries and what exact replay cannot prove.

### `export.py`

| Symbol | Responsibility / rationale |
| --- | --- |
| `cpu_capacity` | Affinity/process CPU count with common cgroup-v2 quota bound; not a physical-core guarantee |
| `_row_memory` | Conservative per-row working-data estimate, including text/nested JSON; soft guard rather than a hard RSS reservation |
| `batch_rows` | Memory-guarded column/document batches; scenarios use declared text/memory budgets, models use request size |
| `execution_plan` | Reports requested vs effective workers, source parts, actual batch sizes and serial reasons |
| `split_names` | Active nonzero split names, or unsplit `all` |
| `shard_name` | Stable table/split/part extension, optional gzip suffix; source partitions own files |
| `_split_masks` | Deterministic row mixing or stable group hashing; hashes distinct hashable groups once per batch |
| `_frame` | Converts ordered arrays to a typed Polars DataFrame; nested JSON becomes cell text for CSV/COPY only |
| `_sql_value` | SQL INSERT literals, including string quote escaping; COPY uses its own explicit text escaping |
| `BatchWriter.__init__` | Exclusive file creation and ownership notification; deterministic gzip, CSV/JSON/COPY prefix |
| `BatchWriter.write` | Bulk Polars CSV/flat JSON or bounded document batches; COPY escapes control characters, BSON converts declared native types, INSERT is batched |
| `BatchWriter._bson` | Encodes native ObjectId/standard UUID/date values and checks the MongoDB document limit |
| `BatchWriter.close` | Completes JSON array/COPY footer and closes gzip/raw streams even after a failure |
| `_write_part` | Generates/writes a source shard plus scenario provenance, split/null summaries and phase seconds; IPC contains no bulk records |
| `_worker_init` | Constructs one generator per spawned process and attaches cancellation/message channels |
| `_worker_part` | Process entry point for a shard; only returns a small summary |
| `_parts` | Serial/model path or bounded pool; consumes live small messages, waits for work, handles cancellation and drains queue feeders during shutdown |
| `_ddl` | PostgreSQL types/primary/foreign/unique constraints for the loader |
| `_write_metadata` | Exclusive metadata write with ownership tracking before serialization can fail |
| `export_dataset` | Empty-dir ownership, ordered shards/loader, schema/pack/family snapshots, mandatory JSONL audit, quality/phase timings and rollback of owned paths only |

Source shards can split an effective batch. `_write_part` regenerates the aligned batch and slices the owned range so samples remain independent of shard size. This costs extra generation at boundaries; align shard sizes to practical batch multiples if that matters. Model tables also use bounded batches but model output is not deterministic.

`_parts` submits no more than twice the active worker count. On failure/cancellation it signals running workers and waits for them to finish. A separate shutdown waiter allows the parent to keep consuming queue ownership messages; otherwise a child flushing a full queue feeder can deadlock with a parent waiting on child shutdown. Ownership messages matter for partial-file rollback, not just progress bars.

### `exporters/` and `resources.py`

| Symbol | Responsibility / rationale |
| --- | --- |
| `exporters.columns_to_frame` | Converts ordered NumPy column arrays into a typed Polars DataFrame (`Int64`, `Float64`, `Boolean`, `String`) |
| `exporters.get_exporter` | Registry mapping all 13 output formats (`csv`, `tsv`, `parquet`, `arrow`, `json`, `jsonl`, `bson`, `sql`, `sqlite`, `graph_jsonl`, `cypher`, `redis_resp`, `custom_text`) to writer classes |
| `resources.cpu_capacity` | Affinity- and cgroup v1/v2-aware logical CPU count |
| `resources.physical_core_count` | Detects physical CPU cores on Linux from `/proc/cpuinfo`, falling back to `cpu_capacity()` |
| `resources.CPUGovernor` | Targets 95–99% CPU utilization across parallel workers without starving the API process |

### `ai.py`

| Symbol | Responsibility / rationale |
| --- | --- |
| `ModelError` | Safe provider error, without raw response bodies or credentials |
| `_tokens` | Unicode words/casefold plus lightweight Ukrainian stem tokens |
| `DocumentStore.__init__` | Loads valid bounded local source documents; ignores corrupt entries |
| `DocumentStore.list` | Metadata only, not source text |
| `DocumentStore.add` | Validates limits/name, hashes name+text for deduplication, atomically persists with restrictive permissions and invalidates the index |
| `DocumentStore.delete` | Removes one known source and invalidates the index |
| `DocumentStore._build_index` | Overlapping 250-word chunks with 210-word stride, TF-IDF weighting, unit-vector normalization |
| `DocumentStore.search` | Optional selected-source filter, missing-source detection, cosine scoring and stable ranked bounded copies |
| `_parse_json` | Accepts JSON or a surrounding code fence; rejects NaN/Infinity and malformed output |
| `AIOperator.__init__` | Server-only endpoint/model/key/timeout; environment fallback; no frontend schema secrets |
| `configured` | Endpoint and model both present |
| `_complete` | Validates HTTP(S) provider URL, sends OpenAI-compatible completion, bounds response bytes and translates errors safely |
| `_context` | Skips retrieval when disabled; searches selected documents and tracks used IDs |
| `generate_config` | Frames task/references, requests only documented schema keys, retries invalid plans, restores validated model controls and returns references |
| `fill_rows` | Requests coherent model fields for input rows, checks count/exact keys/types/limits, commits a batch atomically only after validation |

Document retrieval is intentionally a small local lexical implementation. It has no embedding dependency or background index service, but cannot match semantic similarity reliably without shared vocabulary. No fallback data is generated if a provider fails.

### `jobs.py`

| Symbol | Responsibility / reason |
| --- | --- |
| `QueueFull` | Explicit admission failure, mapped to HTTP 429 |
| `JobManager.__init__` | Validates job limits, starts bounded job executor/semaphore, recovers history, fails interrupted jobs and expires terminal results |
| `valid_id` | Canonical UUID task IDs; protects runtime traversal/recovery |
| `_persist` | Writes a restricted temporary status file then atomically replaces `status.json` |
| `_update` | Locked state mutation and timestamp/persistence |
| `list` | Latest 50 defensive-copy summaries; excludes huge per-file lists |
| `get` | Defensive full task copy |
| `submit` | Normalizes input, admits within capacity, assigns ID/state/execution plan, schedules one job; rolls back only the new task on failure |
| `_run` | Throttled generation/audit progress, rate/ETA, optional ZIP64, retained quality/timings and success only after checks/cleanup |
| `cancel` | Sets cooperative event; active task is not immediately deleted |
| `artifact` | Successful ZIP lookup |
| `artifact_file` | Successful retained file lookup, checked against metadata/basename/symlink constraints |
| `delete` | Removes terminal task/artifacts; refuses while cancellation/work cleanup is active |
| `cleanup` | Retention expiry for terminal jobs only |
| `close` | Signals active cancellations and waits for executor shutdown |

Job worker threads schedule **jobs**. Schema worker processes generate **shards within a job**. Those counts are different knobs, and their product determines resource pressure.

### `server.py` and CLI

`ApiRequest` forbids extras and uses strict Pydantic types. `PreviewRequest`, `BenchmarkRequest`, `PackRequest`, `ModelOptions`, `PromptRequest`, `DocumentRequest` bound request shapes. Dataset JSON uses `normalize_config`, not an incompatible second schema implementation.

| Symbol / group | Responsibility |
| --- | --- |
| `create_app` | Creates local source/job managers, request limits, exception handlers, routes and optional compiled Web static mount |
| `lifespan` | Closes active jobs on app shutdown |
| `bounded_body` | Rejects declared/streamed POST bodies over 2.2 MB before unbounded buffering |
| `authorize` | Constant-time bearer-token check or loopback/Host restriction; explicit browser-origin checks |
| `make_generator` | Attaches configured model only when fields require it, otherwise offline generator |
| `config_error`, `request_error`, `model_error`, `value_error` | Safe status/path/reason mapping, not submitted secret/source echo |
| `health` | Contract capabilities, model readiness and CPU recommendation |
| `read_config` | Strict JSON parsing and schema normalization dependency |
| `validate`, `validate_pack`, `preview`, `prompt`, `benchmark`, `generate` | Pack/schema checks, full-path preview, separate optional model planning, temporary measured export/audit or queue admission |
| `task_quality` | Successful retained report; no pre-audit success claim |
| `list_tasks`, `task_or_404`, `task`, `cancel`, `delete_task` | Local task state access/lifecycle |
| `download`, `download_file` | FileResponse streaming of authorized successful artifacts |
| `sources`, `add_source`, `delete_source`, `search_sources` | Bounded local document contract |
| module launch block | Rejects insecure remote bind without token; starts one Uvicorn process without trusting proxy headers |
| `__main__.main` | CLI validation/plan/complete preview/save and supplied-schema actual-file audit; no HTTP server required |

Preview, planning and benchmark share one semaphore. This bounds interactive synchronous work but does not reserve global CPU against running queued generation jobs. A sample uses temporary files in the runtime directory and removes them afterward; it does not create a retained job.

## Flutter component and state reference

| Symbol / group | Responsibility |
| --- | --- |
| `ZeroDataApp`, `Workspace`, `_WorkspaceState` | Theme/root, schema/health/jobs/documents/preview state, revisions and navigation |
| `_run` | Single foreground action/error boundary; initial connection failures become inline guidance |
| `_connect`, `_schedulePoll`, `_refreshJobs` | Backend capabilities and active-job polling, cancellation on dispose |
| `_replaceSchema` | Replaces config and invalidates obsolete preview/sample estimates |
| `_importSchema`, `_editSchemaJson`, `_plan` | File import/full-contract editing/model planning, applying validated schema |
| `_showPreview`, `_runBenchmark`, `_generate` | Bounded samples, measured estimate and queue admission; large-run confirmation |
| `_addSource`, `_deleteSource`, `_searchSources` | User-controlled references and retrieval inspection |
| `_sidebar`, `_topbar`, `_dataset`, `_documents`, `_exports` | Responsive app shell with desktop sidebar/narrow navigation and focused workflow sections |
| `_previewTable` | Horizontal table with bounded visible cells; full value dialog on click |
| `_jobCard`, `_showFiles`, `_FilesDialog` | Phase/rate/ETA/artifact display, searchable list and per-file saving |
| `OutputGoal`, `OutputPicker` | Purpose-based exports plus format semantics, optional JSON array/SQL mode controls |
| `SchemaPanel` | Selected table, source rows, readable column behaviour/type summaries, field actions and correlations |
| `ExecutionPanel` | Visible auto/manual workers, source rows/file, delivery, estimated file count, memory/disk/browser notes and measured sample |
| `FieldEditor`, `editField` | Behaviour-first categories, human parameter labels, type-compatible choices, custom text controls and expert JSON escape hatch |
| `DistributionSketch`, `_ShapePainter` | Qualitative shape chart only; does not sample current parameters |
| `GeneratorInfo`, `generators`, `generatorInfo`, `typesFor` | IDs/plain-language descriptions/defaults/type compatibility; must stay aligned with backend |
| `textPatterns`, `typeLabels`, `fieldSummary` | Readable pattern/type/column vocabulary |
| `emptySchema`, `newTable` | Blank structure only; no domain presets |
| `cloneJson`, `renameTable`, `replaceField` | Independent updates and reference-aware visual names |
| generic edit/confirm/source/connection dialogs | Small focused inputs, bounded JSON/text, in-memory token configuration |
| `ZeroApi.configure`, `_request`, `call`, `validate`, `health`, `jobs`, `sources` | Consistent endpoint construction, private in-memory token, timeouts/safe errors and contract helpers |
| `ZeroApi.download`, `downloadFile`, `saveSchema`, `close` | Authorized artifact streams/platform saving and client cleanup |
| `ProceduralPanel`, `RulePackEditor`, `ExpressionEditor` | Pack import/export, guided/expert rules, finite slots, paths/contracts/quality, bounded undo/redo and lossless advanced JSON |
| `ScenarioPreview`, `QualityView` | Full records/visible grounding and honest mandatory/approximate/unperformed quality display |
| `save_web.saveDownload` | Blob-based one-file buffer with 256 MiB cap |
| `save_io.saveDownload` | Linux streaming temporary sibling + rename; cleanup on failure |
| `workspaceTheme`, `SectionCard`, `Eyebrow`, `InfoNote`, formatting helpers | Reusable design/number/byte/time display, not backend estimates |

Fields are edited on temporary state; Apply/Save commits them. Changing the generator resets its parameters explicitly. Invalid full-schema JSON is not applied. Backend validation remains authoritative: UI constraints guide users but must not substitute for server-side validation.

## Verification and extension checklist

Backend suites: `tests/test_core.py` (sampling/exports/parallel cleanup/build guards), `tests/test_ai.py` (separate optional retrieval/model contract), `tests/test_api.py` (auth/queue/files/benchmark/procedural endpoints), `tests/test_procedural.py` and `tests/test_procedural_quality.py` (contract, grounding, replay, leakage, variants and adversarial semantics). `tests/conftest.py` isolates environment/documents. `tests/fixtures/procedural.py` authors two artificial domains and is never loaded by runtime defaults. Flutter tests live in standard `apps/zero_data/test/widget_test.dart`.

`scripts/benchmark.py` measures ordinary columns; `scripts/benchmark_procedural.py` separately measures compilation, serial generation-only, shard export/encoding/provenance, audit, bytes/digest and defined RSS. `scripts/audit.py` checks saved JSONL independently. `scripts/workspace.py` standardizes checks/Web/Linux and exact cache cleanup; its build guard refuses user symlinks/conflicts.

When `apps/zero_data/build` is first redirected, the helper invalidates only known Flutter stamps and the moved Linux CMake cache tree. Absolute/lexical stale paths can otherwise delete newly written AOT files through an alias. Existing Web/package metadata is preserved; repeated current builds do not clear it. The relative symlink accounts for the app's new depth; tests cover migration/refusal to touch unrelated paths.

PostgreSQL and compiled-browser checks require isolated integration environments and are separate from unit tests. BSON native stream decoding is covered without a live MongoDB server; it must not be confused with verified MongoDB import. Exact tokenizer checks and downstream LoRA training are also separate. Record actual post-edit results rather than reusing an earlier suite/build pass.

For a new distribution or text behaviour:

1. Add allowed ID/params and validation to `schema.py`.
2. Add NumPy sampler and optional correlated inverse CDF, or text implementation, in `generators.py`.
3. Add `catalog.dart` guidance/type defaults and guided controls in `field_editor.dart`; do not expose a bare unexplained mathematical label.
4. Check every export path, nested/null handling and model planner contract where relevant.
5. Add relevant tests in `tests/` / `apps/zero_data/test/`.
6. Update docs and run `scripts/workspace.py check` plus affected builds.

For new formats, add schema/UI capability, `BatchWriter` encoding/native semantics, footer/header handling, filenames/metadata and real round-trip checks. Preserve exclusive creation/ownership rollback. Never add bulk row payloads to worker IPC to simplify an encoder.

For a **new domain**, do not add a generator ID, Python branch, Dart preset or phrase
bank. Author a local JSON pack/contract/profile, verify semantic capacity and visibility,
preview every outcome/split, generate/audit and manually review the actual trajectories.
