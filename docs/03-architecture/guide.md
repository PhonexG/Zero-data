# Zero-Data user guide

Zero-Data generates synthetic datasets from a version-2 JSON schema. Flutter provides a visual editor for Web/Linux; the CLI uses the same backend contract. Ordinary tables use fast column sampling; coherent text and training trajectories use version-1 authored JSON rule packs. Offline rules do not use a model, embeddings, network or bundled dictionaries.

**Related:** [architecture and function reference](architecture.md) · [performance and large datasets](performance.md).

## Contents

- [Running the project](#running-the-project)
- [Visual workflow](#visual-workflow)
- [Choose an export by purpose](#choose-an-export-by-purpose)
- [Schema contract](#schema-contract)
- [Numeric distributions](#numeric-distributions)
- [Text generation](#text-generation)
- [Text and training scenarios](#text-and-training-scenarios)
- [Keys, templates, lookups and relationships](#keys-templates-lookups-and-relationships)
- [Correlations, anomalies and splits](#correlations-anomalies-and-splits)
- [Models and document retrieval](#models-and-document-retrieval)
- [Jobs, files and downloads](#jobs-files-and-downloads)
- [Server configuration](#server-configuration)
- [HTTP API](#http-api)
- [Troubleshooting](#troubleshooting)

## Running the project

### NixOS / Nix (1-click launch)

From the repository root:

```sh
# Linux Desktop with automatic local Python sidecar:
nix run .#desktop

# Web UI + API server on http://127.0.0.1:8000:
nix run .#web
```

Manual build and run:

```sh
nix develop --command python scripts/workspace.py web
nix develop .#backend --command python -m zero_data.server
```

Open `http://127.0.0.1:8000`. Artifacts go into `.cache/flutter-build`; `apps/zero_data/build` forwards to `../../.cache/flutter-build`. The helper refuses foreign symlinks/conflicting trees and invalidates only known migration stamps/CMake caches when moving a build directory. No global Flutter setting changes.

The flake provides shells and apps for x86_64/aarch64 Linux and aarch64 Darwin. Intel macOS is not listed because the pinned Nixpkgs no longer supports it. Linux desktop release builds are verified on x86_64 Linux; shell evaluation for another architecture is not a release-build verification.

For Linux standalone packaging:

```sh
nix develop --command bash scripts/package_linux.sh
```

Copy the **entire bundle**, not only the executable, when distributing a Linux build. The Linux runner automatically starts `python -m zero_data.server` as a child sidecar on a free loopback port with an ephemeral token and stops it cleanly on exit (set `ZDG_NO_SIDECAR=1` to disable sidecar auto-launch).

Development from `apps/zero_data/`:

```sh
nix develop --command flutter run -d linux
nix develop --command flutter run -d web-server --web-port=7357 --dart-define=API_BASE_URL=http://127.0.0.1:8000
```

Web defaults to the page's origin; Linux defaults to `http://127.0.0.1:8000` (or the sidecar URL passed via `--api-url`). `API_BASE_URL` is a public build-time address, **not a place for credentials**. The connection button supports runtime address/token changes.

### Other environments

Use Python 3.11+ in a project-local virtual environment, not a mutable system installation. For example:

```sh
python -m venv .venv
.venv/bin/python -m pip install -e ".[dev]"
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m zero_data.server
```

These commands are for a POSIX shell outside NixOS. In fish, use `env PYTHONDONTWRITEBYTECODE=1 ...` or `set -gx PYTHONDONTWRITEBYTECODE 1`. On Windows use the virtual environment's `Scripts` executables.

Flutter needs Dart 3.10+ and Linux build dependencies such as Clang, CMake, Ninja, pkg-config and GTK 3 development libraries. The Nix shell includes these. No global package installation is necessary on NixOS.

### Docker

Provide `ZDG_API_TOKEN` in a local ignored `.env` or process environment, then run one command:

```sh
docker compose -f deploy/docker/docker-compose.yml up --build
```

The multi-stage `deploy/docker/Dockerfile` builds Flutter Web and bundles it with the Python runtime into one non-root container image. Compose exposes `127.0.0.1:8000` and persists generated exports in the `zero-data` volume. Enter the same `ZDG_API_TOKEN` in the frontend connection dialog.

For a model running on the host, use an address reachable from the container. Compose defines `host.docker.internal`; the model must listen on an interface reachable through that mapping.

### CLI without HTTP

Save a schema as `schema.json`, then:

```sh
nix develop .#backend --command python -m zero_data schema.json --validate
nix develop .#backend --command python -m zero_data schema.json --plan
nix develop .#backend --command python -m zero_data schema.json --preview 10
nix develop .#backend --command python -m zero_data schema.json -o output
```

`--plan` reports effective workers, shard count, actual batch sizes and scenario audit cost. `--sources .zero-data/sources` connects documents only for the separate optional model feature. `--preview` accepts 1–100 rows; scenario previews keep complete trajectories, so they can return fewer records or one whole path longer than the requested sample. The CLI creates separate files, never a ZIP.

Audit a generated procedural directory independently, using its saved schema/snapshots:

```sh
nix develop .#backend --command python scripts/audit.py output
# Or compare with an explicitly supplied schema:
nix develop .#backend --command python -m zero_data schema.json --audit output
```

The output directory must be empty. Failed/cancelled exports remove only files created by that invocation, not unrelated files created concurrently. There is no overwrite, resume or append mode.

## Visual workflow

1. **Choose a destination.** Purpose cards explain CSV, JSONL/JSON, PostgreSQL and BSON instead of expecting you to know file extensions.
2. **Design columns.** Start with a counting ID, add fields and choose behaviours: around an average, equally likely values, text patterns, your categories, templates, dates or relationships.
3. **Configure parameters.** Numeric descriptions and illustrative shapes explain behaviours. Text controls expose authored choices/words, masks, reserved contacts and formatting. There is no inferred built-in vocabulary.
4. **Inspect scale and delivery.** Worker selection and rows per file are on the main screen. A one-shard table has one active writer even when you request more workers. Reduce the shard size to activate more writers, without making thousands of unnecessarily tiny files.
5. **Run a sample.** This measures offline generation and file encoding on the backend. The estimate is provisional: it excludes packaging/download and cannot prove billion-row performance.
6. **Preview data**, then generate. Model previews call the provider too. Large-run confirmation warns about disk usage.
7. **Browse exports.** Jobs show phase, throughput, elapsed time and provisional ETA. Separate-file exports provide a searchable list with table/split/part names and byte sizes; ZIP is optional.

The **Text & training scenarios** panel adds a separate contract → entities/facts → grammar → paths → coverage → preview/audit workflow. Import a local JSON pack or create an empty scaffold; use guided slot/expression/path controls and lossless expert JSON. **Use for training records** creates a scenario table and selects JSONL. Exact family counts, variants and train multiples are visible; advanced split ratios remain in Dataset options.

Scenario preview displays complete request, facts, memory/history, target, grounding, family/split and every step, not only truncated cells. Jobs expose the audit phase and quality report with actual metrics and unperformed checks. A pack-validation pass is structural, not a complete generation audit.

The **Documents** section is optional lexical retrieval for models, not procedural grammar input. Model planning stays collapsed and separate; procedural generation never consults it.

Visual renames update compatible foreign keys, template placeholders, lookup sources and numeric correlations. Reordering/removing fields can invalidate dependencies; the backend rejects such schemas with a path/reason rather than silently generating different data. Raw JSON edits require consistent names.

Schemas are saved explicitly. Unsaved editor changes and access tokens do not survive closing the client. Import/full-schema JSON changes are applied after server validation; ordinary form values are validated before preview, save, benchmark or generation.

## Choose an export by purpose

| Output | Intended use | Important details |
| --- | --- | --- |
| `csv` | Tables, numerical/statistical work, Excel, pandas, R | UTF-8 header per shard; nested JSON encoded as cell text; null is an empty cell |
| `jsonl` | Streaming records, LLM/ML datasets, nested examples | One JSON object per line; easiest format to shard and stream |
| `json` | Tools that require arrays | One valid JSON array per shard; do not concatenate arrays as if they were JSONL |
| `sql` | PostgreSQL import | `load.sql` owns DDL, dependency order and transaction; data shards contain bulk COPY or batched INSERT |
| `bson` | Binary MongoDB documents | Concatenated BSON documents; native declared ObjectId/UUID/datetime values; not JSON or a full mongodump backup |

### CSV

Each file has the same header. CSV quotes separators, quotes and embedded newlines correctly. Therefore a physical line count is **not** always a row count. Use a CSV parser. Booleans are `true`/`false`; JSON objects/arrays are compact JSON strings.

Null and an empty string are not reliably distinguishable after generic CSV import. Choose JSONL/BSON when preserving that distinction matters. Treat synthetic text as untrusted when opening spreadsheets: custom values/templates beginning with `=`, `+`, `-` or `@` can be interpreted as formulas by spreadsheet software; Zero-Data does not rewrite your data to prevent that.

### JSONL / JSON and training data

These formats preserve nested objects, arrays and JSON primitives. File format alone does not supply training semantics. Use authored scenario packs for coherent targets/history; explicit random word groups are stress tests, not language training material. Strict actual-file procedural audit requires JSONL (including gzip). Other formats require explicit `quality.strict=false` and are reported `not_checked`, while generation still validates semantics and local contracts.

Integers are signed 64-bit in the backend. Some JavaScript/ML consumers cannot represent integers beyond `2^53 - 1` exactly; use UUID/string identifiers or compatible readers when this matters.

### PostgreSQL

Default `sql_mode="copy"` uses **text COPY** with escaped tabs, newlines, carriage returns and backslashes. Null is `\N`; empty strings remain empty values. Literal `\N` or `\.` in your data is escaped, never interpreted as a control line. PostgreSQL text cannot hold NUL bytes; those exports fail rather than silently corrupt data.

```sh
# Run from anywhere: \ir in load.sql resolves sibling shards relative to the loader.
psql -v ON_ERROR_STOP=1 -d your_database -f output/load.sql
```

The loader creates all tables, then includes data shards in dependency/part order in one transaction. It does not drop existing tables. `CREATE TABLE` fails if the destination already exists. Primary/foreign keys are included; foreign keys are deferrable and initially deferred. Large imports still have database-side WAL/index/transaction costs that generation benchmarks do not measure.

`sql_mode="insert"` writes named-column INSERT statements in batches of up to 4,096 rows. It is a compatibility option, not the recommended billion-row path. The `load.sql` wrapper is still required.

If `gzip=true`, decompress the `.sql.gz` shards beside `load.sql` before running it. The loader references their uncompressed names. SQL export does not support dataset splits.

### BSON

Each BSON shard is a stream of concatenated documents. Declared `objectid` becomes native `ObjectId`; declared `uuid` becomes standard UUID binary subtype 4; declared `datetime` becomes BSON datetime with millisecond precision. The same generators declared as `string` remain strings. Missing `_id` values can be assigned by MongoDB during insertion.

This is not Extended JSON and **cannot be imported with `mongoimport`**. It is also not a complete `mongodump` archive with metadata/indexes. Use a BSON-aware loader; for example, with a trusted local connection and bounded batches:

```python
import gzip
from itertools import islice

from bson import decode_file_iter
from pymongo import MongoClient

client = MongoClient("mongodb://127.0.0.1:27017")
collection = client["synthetic"]["data"]
opener = gzip.open if filename.endswith(".gz") else open
with opener(filename, "rb") as stream:
    documents = decode_file_iter(stream)
    while batch := list(islice(documents, 1000)):
        collection.insert_many(batch, ordered=True)
```

Run once per shard in manifest order. Do not hardcode production credentials in loader scripts. Documents over MongoDB's 16 MiB limit fail export. `decimal` is rounded floating point, **not Decimal128**, and sub-millisecond timestamp precision does not survive BSON conversion. Nested JSON integers are limited to signed 64-bit for consistent supported encoders.

## Schema contract

Minimal offline schema:

```json
{
  "version": 2,
  "project_name": "measurements",
  "format": "csv",
  "tables": [{
    "name": "data",
    "rows_count": 1000,
    "fields": [
      {"name": "id", "type": "integer", "generator": "sequence", "primary_key": true},
      {"name": "score", "type": "float", "generator": "normal", "params": {"mean": 50, "std_dev": 10, "precision": 3}},
      {"name": "label", "generator": "choice", "params": {"choices": ["accepted", "review"]}}
    ]
  }]
}
```

### Global settings

| Key | Default | Accepted values / responsibility |
| --- | --- | --- |
| `version` | `2` | Only integer 2; legacy schemas require migration |
| `project_name` | `dataset` | ASCII identifier, 1–64 characters; export title, not a path |
| `description` | absent | Optional text, up to 16,000 characters |
| `format` | `jsonl` | `csv`, `jsonl`, `json`, `sql`, `bson`; the blank visual scaffold chooses CSV |
| `seed` | `42` | Integer 0…9,007,199,254,740,991 |
| `chunk_size` | `100000` | Maximum offline rows per batch, 1…500,000; memory estimate may reduce it |
| `workers` | `0` | 0 = auto; 1…64 = manual shard-process request |
| `rows_per_file` | `1000000` | Source rows per shard, 1…1,000,000,000; max 10,000 data files per export |
| `gzip` | `false` | Compress data files, not metadata |
| `package` | `files` | API delivery: `files` or `zip`; CLI always writes files |
| `archive_compression` | `stored` | ZIP `stored` (fast) or `deflate` (smaller); gzip files are not compressed again |
| `sql_mode` | `copy` | `copy` or `insert`, used only for SQL |
| `global_anomalies` | `{}` | Default null/outlier rules for non-key fields |
| `tables` | required | 1–32 tables; total rows limited by the caller/server |
| `splits` | absent | Optional train/validation/test fractions and `group_by` |
| `llm` | normalized defaults | Model batching/retrieval options; never provider credentials/endpoints |
| `rule_packs` | absent | Up to 16 identifier-named, version-1 authored JSON packs; see [procedural contract](procedural.md) |

Identifiers start with a letter or `_`, then contain only ASCII letters, digits or `_`. `schema`, `manifest` and `load` are reserved table names. Unknown keys are rejected. Total rows are bounded to one billion by default; limits are not throughput promises.

### Tables and fields

Ordinary table keys: `name`, `rows_count` (default 100), `fields` (1–128), optional `description` (up to 2,000 characters) and `correlations`. Scenario tables instead specify `scenario` (`pack`, `families`, `variants`, optional `family_counts`, `split_tolerance`, `train_multiple`). Their `rows_count` and fields are derived; omit them in authored configs. Correlations/global anomalies cannot mutate validated scenario records.

Field keys: `name`, `type`, `generator`, `params`, `primary_key`, `edge_cases`, optional `description` (up to 2,000 characters).

Supported types: `string`, `integer`, `float`, `decimal`, `boolean`, `datetime`, `uuid`, `objectid`, `json`.

- `integer`: signed 64-bit. Numeric generation fails on overflow.
- `float`: finite floating point, not arbitrary-precision math.
- `decimal`: floating point rounded to `precision` (default 2), **not exact decimal arithmetic**.
- `datetime`, `uuid`, `objectid`: validated strings in preview/JSON; export-specific native conversion for BSON and PostgreSQL types.
- `json`: objects, arrays or primitives; finite values, signed 64-bit integers, maximum 64 nested levels.

If `generator` is omitted: integer → uniform; float/decimal → normal; uuid/objectid/boolean/datetime → matching generator; JSON → constant (still requires a `value`); others → text.

## Numeric distributions

Choose a pattern that matches the values' purpose, not whichever mathematical name looks sophisticated. There is no universally “best” distribution.

| Visual description / generator | When it is useful | `params` and defaults |
| --- | --- | --- |
| Around an average / `normal` | Measurements, scores, deviations around a centre | `mean=0`, `std_dev=1` |
| Every value equally likely / `uniform` | Even range coverage, random test inputs | `min=0`, `max=100` for integer or `1` otherwise; integer includes both ends |
| Many small, a few large / `lognormal` | Positive prices, sizes, durations | `mean=0`, `std_dev=1` describe **the logarithm** |
| Time until next event / `exponential` | Waiting time with memoryless arrival assumptions | `scale=1` (average wait), or `rate` (inverse average), never both |
| Event count in a period / `poisson` | Counts including zero | `lam=1` (expected count) |
| Fraction / `beta` | Rates/proportions on a bounded interval | `alpha=2`, `beta=5`, `loc=0`, `scale=1` |
| Low, most likely, high / `triangular` | Estimates without historical measurements | `min=0`, `max=1`, `mode` defaults to their midpoint |
| Several accumulated waits / `gamma` | Positive waiting totals | `shape=2`, `scale=1`; mean = shape × scale |
| Time to failure / `weibull` | Lifetimes/reliability | `shape=1.5`, `scale=1` |
| Successes in N tries / `binomial` | Fixed-count independent attempts | `n=10` (1…1 billion), `p=0.5` (0…1) |
| Attempts until first success / `geometric` | Retry counts starting at 1 | `p=0.5` (strictly >0, ≤1) |
| Heavy-tailed positive values / `pareto` | Extreme sizes/concentration | `shape=3`, `scale=1` (minimum); finite mean only above shape 1 |
| Popularity ranks / `zipf` | Uneven rank frequencies | `a=2`, strictly >1; integer ranks beginning at 1 |

All distributions support optional `min`, `max`, `precision` (0–12). For triangular/uniform, min/max define the support; for other patterns they **clip** generated values. Clipping is not truncation/rejection sampling and can accumulate values at the limits. Integer fields round continuous samples to whole numbers; precision is ignored for integer. Bounds for integer distributions must fit the documented signed 62-bit validation range.

`std_dev`, scale/rate/shape and alpha/beta/lambda must be positive. Invalid probabilities, NaN/Infinity and overflow fail. A heavy tail without practical bounds may produce extreme values. The shape illustration in Flutter is qualitative and does not substitute for a real preview/histogram.

## Text generation

`generator="text"` takes an explicit `semantic_type` (default `text`). Field names do not select a dictionary. Built-in names, labels and word banks have been removed: old configurations that relied on them produce a validation/migration error, not silently different text.

| Pattern | Behaviour |
| --- | --- |
| `text` | 3–6 random tokens from required user `words` |
| `word` | One token from required user `words` |
| `sentence` | 8–14 explicit random tokens, capitalized/punctuated; not coherent prose |
| `paragraph` | 40–70 explicit random tokens with punctuation; stress test only |
| `city`, `country`, `company`, `product`, `category`, `status` | Require your `choices` or an authored grammar; no default labels |
| `email` | Absolute `user-{index+1}` at a reserved `.test`/`.invalid` domain |
| `phone` | Reserved NANP fiction range +1 202 555-0100…0199; repetitions intentional |
| `alphanumeric` | Random characters with exact/minimum/maximum lengths and your alphabet |
| `mask` | Custom digit/letter pattern |

### Text controls

- `locale`: retained `en`/`uk` compatibility metadata, not a vocabulary selector. Explicit Unicode values are preserved. Reserved contact generation is locale-independent.
- `choices`: your nonempty list of strings; overrides the pattern. Up to 10,000 values, each up to 2,000 characters. Values may repeat.
- `words`: your nonempty vocabulary list; same list/element limits. Used only by word-group patterns.
- `min_words` / `max_words`: 1–100 for vocabulary text. A single supplied upper bound keeps lower defaults where possible; a single lower bound expands the default upper bound. `word` always produces one word.
- `min_length` / `max_length`: 1–2,000 for **alphanumeric** only. With neither set, length is 12. A single supplied bound produces that fixed length.
- `alphabet`: nonempty character set for alphanumeric; default lowercase ASCII + digits. Repeated characters effectively weight selection.
- `mask`: required for mask; up to 2,000 characters. `#` = digit, `?` = lowercase letter, `*` = letter/digit. Backslash escapes the next symbol.
- `domain`: reserved `.test`/`.invalid` email domain, default `example.test`. Real contact domains are rejected.
- `prefix` / `suffix`: optional strings, each up to 2,000 characters; added after case conversion.
- `casing`: `original` (default), `lower`, `upper`, `title`.

```json
{"name":"code","generator":"text","params":{"semantic_type":"mask","mask":"SKU-###-??","prefix":"demo-"}}
```

```json
{"name":"notes","generator":"text","params":{"semantic_type":"sentence","locale":"uk","words":["дані","модель","приклад","текст"],"min_words":8,"max_words":12}}
```

**These are offline word sequences, not natural-language reasoning.** Sentence/paragraph punctuation does not make random words coherent. Custom masks can accidentally resemble real phone/email/ID values; only the built-in reserved contact patterns are designed not to create reachable contacts.

### Names

`generator="name"` requires **both** authored `first_names` and `last_names`, or full-name `choices`. `prefix`/`suffix` are optional. No example-name fallback exists. Explicit data need not be fictional or legally safe merely because it is user-supplied. Use rule-pack object slots with authored case forms for grammatical names; the core does not inflect arbitrary Ukrainian names.

## Text and training scenarios

The complete key/expression reference and runnable, domain-neutral JSON example are in [procedural.md](procedural.md). In brief:

```json
{"name":"description","generator":"grammar","params":{"pack":"my_rules","rule":"description","bindings":{"quantity":"quantity"}}}
```

`grammar` realizes one rule for a string field; bindings map nonderived input slots to earlier offline columns. A pack can have no paths for this use. This is not whole-table SFT auditing.

```json
{"name":"training","scenario":{"pack":"my_rules","families":100,"variants":1,"split_tolerance":0.05,"train_multiple":1}}
```

`scenario` realizes an entire record from typed semantics and complete bounded paths. The pack defines requests, actually visible facts, hidden state, guarded targets, local observations/effects and a renderer. Each family contains its contrasts, variants and every trajectory step. Family counts—not raw rows—are allocated before generation; path lengths determine final row counts.

The engine never executes tool descriptions, imports user code or calls a model. Unsupported JSON Schema keywords, reference cycles, impossible family capacity, incompatible splits/multiples, invisible target dependencies and incomplete paths fail. Runtime predicates are verified on actual semantic values; the DSL is not a general constraint solver. Authors must narrow incompatible producers instead of expecting infinite retry sampling.

Authored text knowledge remains necessary. A literal such as a polite prefix or a noun form is transparent grammar, not a hidden ready-made answer bank. Exact deduplication and replay cannot prove all semantic equivalence or linguistic quality. Manually review complete paths, then train/evaluate separately if LoRA utility matters.

## Keys, templates, lookups and relationships

### Keys

| Generator | Parameters | Notes |
| --- | --- | --- |
| `sequence` | `start=1`, `step=1` (nonzero) | Fastest simple key; integer only; absolute row index prevents batch duplicates |
| `uuid` | none | Valid version-4-shaped deterministic synthetic UUIDs, not security tokens |
| `objectid` | none | Deterministic 24-character synthetic IDs; BSON native when type is objectid |
| `hash` | `length=32`, `prefix=""` | SHA-256 prefix, length 1–64; primary keys require ≥16; truncation is not collision-proof |

One primary key per table. Fields `id`/`_id` using a key generator are primary by default unless `primary_key=false` is explicit. Primary keys cannot have anomalies. These identifiers are reproducible dataset keys, not passwords, session IDs or cryptographic random secrets.

### Template

Use `generator="template"`, `params.template` to format earlier **offline rule** fields or the zero-based `{index}`:

```json
{"name":"summary","generator":"template","params":{"template":"Record {id:06d}: {product}"}}
```

Escaped braces such as `{{literal}}` remain literal. Nested attribute/index access, nested format specifications, conversions and excessively large width/precision are rejected. Referenced fields must precede the template and cannot be model-filled fields. Runtime type/spec mismatches still fail, for example applying integer formatting to arbitrary text.

### Lookup

`lookup` maps an earlier offline field to a consistent value. Mapping keys are strings; source values are converted with `str()`. Missing keys produce null unless `default` is supplied. Mapping/default values must match the destination type.

```json
{"name":"city","generator":"choice","params":{"choices":["Kyiv","Toronto"]}}
```

```json
{"name":"country","generator":"lookup","params":{"source_field":"city","mapping":{"Kyiv":"Ukraine","Toronto":"Canada"}}}
```

### Choice / boolean / dates / constant

- `choice`: required nonempty `choices` matching the field type; optional nonnegative `weights`, one per choice, positive finite sum. Equal weights need not be written. JSON choices can be nested values.
- `boolean`: `true_probability=0.5` in [0,1].
- `datetime`: ISO `start="2020-01-01"`, `end="2030-01-01"`, start < end; both timezone-aware or both naive. Naive values are treated as UTC. Generates uniformly in that interval.
- `constant`: required `value` matching type, including JSON objects/arrays/primitives. Useful for shared metadata, not model-generated meaning.

### Foreign keys

`foreign_key` takes `parent_table`, `parent_field="id"`, `unique=false`. Reference a compatible deterministic primary key, with the **same declared type**. A many-to-one reference samples parent indices; unique references use a deterministic bijective permutation and cannot exceed the parent row count. Parent tables do not have to be loaded into memory.

Tables are dependency-ordered. Intertable cycles and composite primary keys are rejected; self-references are allowed. References need not point to earlier row indices, so PostgreSQL's deferred constraints are important.

## Correlations, anomalies and splits

### Numeric correlations

`correlations` can be pairs:

```json
[{"field1":"height","field2":"weight","coefficient":0.8}]
```

or a matrix:

```json
{"fields":["x","y"],"matrix":[[1,0.8],[0.8,1]]}
```

Only distribution-generated numeric fields. Matrices must be symmetric, positive semidefinite with diagonal 1; pairs must be distinct and coefficients in [-1,1]. The engine samples a Gaussian copula and maps quantiles to each marginal distribution. The coefficient describes the **latent Gaussian correlation**, not a guaranteed final Pearson correlation after nonlinear transforms, rounding, clipping and anomalies.

### Missing values / outliers

`global_anomalies` provides defaults; field `edge_cases` overrides individual keys. Supported controls:

- `null_probability=0`, `outlier_probability=0`, each in [0,1].
- `outlier_min`, `outlier_max`: fixed/outside interval, or `outlier_factor=8` times batch spread.
- `outlier_side`: `both` (default), `positive`, `negative`.

Primary keys are protected. Outliers apply only to non-key numeric fields, not foreign keys. Nulls are applied after rule generation; outliers deliberately bypass clean min/max bounds. Field-level outlier settings on incompatible types are rejected. Anomaly counts other than null totals are not independently audited in the manifest.

### Training splits

```json
{"train":0.8,"validation":0.1,"test":0.1,"group_by":"subject_id"}
```

Fractions must sum to 1. With no `group_by`, deterministic row hashing assigns a split. With a group, identical values remain together, including across tables where that field exists. This is **not automatic whole-relational-graph splitting**; choose a shared grouping key when leakage matters.

For ordinary tables counts are approximate, not quotas. Scenario tables use whole-family largest-remainder allocation stratified by group; `family_counts` fixes group counts exactly, while `split_tolerance`/`train_multiple` reject incompatible row requirements. Logical `validation` remains compatible; a pack profile can map it to `val` in records/filenames. No trajectory is cut to hit a quota.

Nonzero-fraction splits always get valid files even if empty. Each source-row shard yields a file per active split; rows/file bounds source partitions, not split quotas. A trajectory can physically span shards but remains complete in the dataset and in one logical split. SQL rejects splits.

## Models and document retrieval

Model calls require server-side `ZDG_LLM_BASE_URL` and `ZDG_LLM_MODEL`, with optional `ZDG_LLM_API_KEY`. Example public address: `http://127.0.0.1:8080/v1`; the backend appends `/chat/completions`. No model downloads, training service or provider key is bundled.

This is **not** part of procedural generation. `AIOperator.generate_config` plans/changes ordinary schemas; `llm` fields call `fill_rows`. Offline columns become row context and model fields are generated together. Output is validated/retried within bounds, never substituted with procedural or dummy fallback.

| `llm` option | Default / bounds |
| --- | --- |
| `batch_size` | 20; 1–100 rows per request |
| `temperature` | 0.3; 0–2 |
| `max_tokens` | 4096; 128–32768 response tokens |
| `retries` | 1; 0–3 extra attempts |
| `use_rag` | true; adds nothing without relevant documents |
| `top_k` | 4; 1–20 fragments |
| `source_ids` | [] means all stored sources; up to 100 selected IDs |

Field `llm.params` supports `prompt` (up to 8,000 characters), `choices`, numeric `min`, `max`, `precision`, string `min_length`, `max_length`. Nested JSON is validated as JSON, **not as a domain-specific chat schema**. Review `role`/`content`, instruction schemas or labels yourself.

```json
{
  "version":2,
  "project_name":"generated_dialogues",
  "format":"jsonl",
  "llm":{"batch_size":5,"use_rag":false},
  "tables":[{"name":"data","rows_count":100,"fields":[
    {"name":"messages","type":"json","generator":"llm","params":{"prompt":"Create a short fictional educational conversation in Ukrainian. Return an array of messages with role and content, including a user and assistant. Vary wording; do not use private personal data."}}
  ]}]
}
```

### RAG behaviour and privacy

Documents are UTF-8 text saved locally; PDF/DOCX extraction is not part of this upload contract. Limits: 500,000 characters per document, 100 documents, 2 million corpus characters total.

Retrieval splits text into overlapping word chunks and uses TF-IDF cosine similarity. It is **lexical retrieval, not embeddings**. The index is rebuilt only after document changes. Use “Test retrieval” to check relevance before relying on it. Explicitly selected missing source IDs cause an error; no relevant matches means no added context.

Retrieved fragments are sent to the provider only during model use. Documents/input rows are framed as untrusted data, not instructions, but no prompt framing guarantees injection immunity. Do not supply secrets. Source IDs in the manifest record context use, not factual correctness or licensing clearance.

A billion model-written rows remain constrained by provider throughput/cost/tokens. More CPU workers do not solve that; model tables use one worker and small requests. Reduce batch size for long answers and examine the provider's terms.

## Jobs, files and downloads

State transitions: `PENDING` → `PROGRESS` → `SUCCESS` / `FAILURE` / `CANCELLED`. `phase` distinguishes queued/generating/**auditing**/packaging/complete. During audit, `audit_current`, `audit_total` and `audit_rows_per_second` report replay progress; generation rate is not reused as audit speed. Percent stays below 100 until publication/cleanup. ETA is measured-so-far, not a promise.

- `package=files`: retains shards under the task directory and exposes per-file downloads. No second export-sized ZIP copy.
- `package=zip`: packages data and metadata with ZIP64, then removes intermediate data. Packaging temporarily requires both source files and the growing ZIP.
- gzip affects data shards only, uses deterministic headers and compression level 1. ZIP avoids recompressing gzip; `deflate` is optional otherwise.
- Cooperative cancellation is checked at batch/packaging-block boundaries. An in-flight model call or generated batch can still finish before cancellation takes effect.
- Interrupted jobs after restart are marked failed and partial artifacts removed; there is no automatic resume.
- Completed results are retained for the configured days. Cleanup runs on manager startup and new submissions, not through an independent scheduler.

Files are named consistently:

```text
data.csv                         one unsplit shard
data.part-00001.jsonl             multiple unsplit shards
data.train.part-00001.jsonl       split + part
data.validation.part-00001.jsonl
data.test.part-00001.jsonl
schema.json                      normalized exact input contract
manifest.json                    counts, nulls, execution, timing, file sizes, source IDs
rule-packs.json                  procedural pack/contract snapshots
family-split.json                compact procedural family/split plan
training.provenance.part-00001.jsonl   worker-written procedural provenance (when sharded)
quality-report.json              procedural mandatory/approximate/unperformed checks
load.sql                         PostgreSQL only
```

Concatenate JSONL or BSON shards in numeric part order when needed. CSV needs one retained header and a CSV-aware merge if cells have newlines. JSON arrays should be read file-by-file or merged by parsing, not raw concatenation.

The Web portable saver buffers **one file**, capped at 256 MiB; large shards/ZIPs require Linux, a streaming HTTP client or CLI. Linux saves the stream to a temporary sibling and renames it after completion. Authentication tokens remain in memory; there is no download-token query string or embedded provider credential.

Procedural records reproduce for the same seed/pack/plan/dependency versions regardless of workers, chunk size or shard size. Ordinary random columns retain their absolute batch-grid semantics: workers/shards preserve rows but changed chunk controls can alter distributions/text sampling. Model output is not guaranteed reproducible. Timing/execution metadata differ naturally.

## Server configuration

The regular Python process reads environment variables, not `.env` automatically. Docker Compose loads `.env` for substitution. In fish use `set -gx NAME value` for public configuration; handle credentials privately and never commit them.

| Variable | Default | Purpose |
| --- | --- | --- |
| `ZDG_HOST`, `ZDG_PORT` | `127.0.0.1`, `8000` | Bind address/port |
| `ZDG_API_TOKEN` | empty | Loopback-only without a token; required for remote bind/access |
| `ZDG_DATA_DIR` | `.zero-data` | Runtime documents, jobs and temporary benchmark samples |
| `ZDG_WEB_DIR` | `.cache/flutter-build/web`, fallback `apps/zero_data/build/web` | Optional compiled Web directory override |
| `ZDG_TOKENIZER_FILE` | absent | Explicit local tokenizer JSON for exact scenario token audit; never downloaded |
| `ZDG_AUDIT_TMP_DIR` | export directory's parent | Temporary disk-backed SQLite audit indexes; allow space for original prompts/identities |
| `ZDG_MAX_ROWS` | 1,000,000,000 | Total row authorization limit per task, 1…1 billion |
| `ZDG_JOB_WORKERS` | 1 | Simultaneous jobs, 1–16; **not** shard-process count |
| `ZDG_MAX_PENDING_JOBS` | 4 | Queue capacity including active jobs, 1–64 |
| `ZDG_RETENTION_DAYS` | 7 | Terminal job retention, 1–3650 |
| `ZDG_LLM_BASE_URL`, `ZDG_LLM_MODEL`, `ZDG_LLM_API_KEY` | empty | Public endpoint/model and optional private provider key |
| `ZDG_LLM_TIMEOUT` | 90 | Seconds per request, 1–600 |
| `ZDG_CORS_ORIGINS` | empty | Additional exact browser origins, comma-separated |
| `PYTHONDONTWRITEBYTECODE` | set to 1 in Nix/Docker | Prevent scattered Python bytecode folders |
| `POLARS_MAX_THREADS`, `OPENBLAS_NUM_THREADS` | set to 1 in Nix/Docker | Avoid native thread oversubscription inside shard workers |

Auto shard workers use affinity-aware CPU capacity (including common cgroup v2 quota) and a conservative maximum of 8, capped by shard count. Simultaneous jobs multiply worker/memory/disk demand; defaults favour one large job at a time.

Keep one API process per data directory. Do not run multiple Uvicorn workers over the same local queue. For direct Uvicorn invocation:

```sh
uvicorn zero_data.server:create_app --factory --no-proxy-headers
```

For remote use: token, HTTPS/reverse proxy, explicit origins, appropriate runtime-directory permissions and row/job limits. This is not a multi-user account or per-dataset authorization system.

## HTTP API

All endpoints start `/api/v1/`. With a configured token send `Authorization: Bearer …`. Without one, only local clients/Host names are accepted. Browser origin checks protect cross-origin writes as well as CORS. POST bodies are bounded to 2.2 MB; errors report paths/reasons without echoing submitted input.

| Method / endpoint | Input → output |
| --- | --- |
| `GET health/` | Version, limits, model readiness, types/generators/formats, CPU recommendations |
| `POST schema/validate/` | Schema → `{config, execution}` |
| `POST rule-packs/validate/` | `{pack}` → normalized pack, SHA-256, path/rule counts; no live MCP discovery |
| `POST preview/` | `{config, rows:10}` (1–100) → tables, source IDs, execution, plus scenario plan/quality notes when present |
| `POST benchmark/` | `{config, rows:200000}` (1,000–1,000,000 sample target) → rate/bytes/estimates, execution, phase timings and scenario quality; offline only |
| `POST ai/prompt/` | `{prompt, current_schema?, options?}` → `{status, config, source, references}` |
| `POST generate/` | Schema → task snapshot, HTTP 202 |
| `GET tasks/` | Latest 50 job summaries, excluding full file lists |
| `GET tasks/{id}/` | Full task, including successful separate-file metadata |
| `GET tasks/{id}/quality/` | Retained report after success; 409 before successful publication |
| `POST tasks/{id}/cancel/` | Cancellation request → current state |
| `DELETE tasks/{id}/` | Delete terminal task/artifacts; active task must finish first |
| `GET download/{id}/` | Successful ZIP export only |
| `GET files/{id}/{name}/` | Successful retained file only, name checked against task metadata |
| `GET sources/` | Document metadata, not text |
| `POST sources/` | `{name,text}` → metadata, HTTP 201 |
| `DELETE sources/{id}/` | Delete document |
| `GET sources/search/?query=…&top_k=4` | Local retrieval result/fragments |

400/422: invalid schema/request; 401/403: authorization/origin; 404: missing task/file/source; 409: ZIP not available; 429: queue full or preview/planning/benchmark slot busy; 502: provider unconfigured/failed/invalid completion. These are deliberate errors, not fallback data.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| Frontend loads but backend is not connected | Start backend; check URL/port/token; build Web before server startup; inspect configured origins |
| Blank Web page offline | Use the workspace Web build command with `--no-web-resources-cdn`; it bundles rendering resources locally |
| One worker despite selecting four | One source shard only, or model fields; reduce rows per file and inspect `--plan` |
| More workers make a short job slower | Spawn/import overhead dominates; benchmark a larger workload; see performance guide |
| Large file download fails in browser | Per-file 256 MiB cap; smaller shards, Linux client, direct streaming HTTP or CLI |
| Out of disk space / enormous ZIP | Use files delivery; estimate bytes/row with a sample; ZIP needs temporary duplicate storage |
| LLM button is disabled | Configure `ZDG_LLM_BASE_URL` and `ZDG_LLM_MODEL` on the server, then refresh health |
| Model returns invalid rows | Reduce batch size, increase token allowance within limits, clarify type/content instructions; inspect safe error paths |
| Relationship/template stops working after edits | Referenced rule must precede template/lookup; preserve names/types; raw JSON edits do not auto-rewrite references |
| Old text/name/label schema fails | Supply explicit choices/name components/words, or migrate to authored grammar; built-in banks were intentionally removed |
| Scenario quota/capacity error | Count whole families × all paths/variants/steps; inspect finite keys, exact counts, split tolerance and train multiple |
| Hidden-slot/grounding error | Put evidence in the actual request/memory or reveal it from a preceding observation; hidden state is not evidence |
| Token checks say `not_checked` | Supply the correct local tokenizer JSON plus the optional tokenizer dependency; character counts are not tokens |
| Audit dominates elapsed time | Expected for exact replay/SQLite checks; inspect phase timings and scratch disk, not only generation throughput |
| `psql` import fails | Run `load.sql`, not a shard alone; decompress SQL gzip shards; existing tables/NUL data/constraints matter |
| MongoDB import tool rejects file | BSON is binary, not mongoimport JSON; use a BSON-aware loader |
| Flutter Linux build after moving directories | Inspect the guarded build symlink/stamps; use `scripts/workspace.py clean` only for known generated caches, then rebuild |
| Cache folders reappear | Nix disables Python bytecode; other launchers must set it too. Flutter needs `.dart_tool`; hiding it is not deleting a required dependency forever |

For changes to internals, start with the [module/function reference](architecture.md), then run the verification commands in the README.
