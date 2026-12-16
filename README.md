# Zero-Data

**Synthetic tables and coherent training scenarios. Your semantics, your rules.**

Flutter for **Web and Linux**, with a local Python engine. Generate numbers, dates and related tables through fast column batches; generate text and LoRA/SFT records through authored, versioned JSON rule packs. The procedural mode runs offline on CPU, with no LLM, embeddings, model weights, downloads or API calls.

No bundled dictionaries, phrase banks, datasets or domain presets. No database server, Redis, Celery or Django is required. The existing optional model/document-retrieval feature remains separate; it is never a procedural fallback.

## Choose by purpose

| Destination | Output | When to choose it |
| --- | --- | --- |
| Tables & statistics | **CSV** | Excel, pandas, R, mathematical/statistical analysis |
| LLM & ML datasets | **JSONL**, or JSON arrays | Stream training records and preserve nested messages/objects |
| PostgreSQL | **SQL + COPY** | Create related tables and bulk-load them with `psql` |
| MongoDB | **BSON** | Binary document streams with native ObjectIds, UUIDs and dates |

The format controls storage, **not the meaning or quality of the data**. All **13 export formats** are supported (`csv`, `tsv`, `parquet`, `arrow`, `json`, `jsonl`, `bson`, `sql`, `sqlite`, `graph_jsonl`, `cypher`, `redis_resp`, `custom_text`). Procedural generation follows **authored semantics → grammar → complete trajectories → actual-file audit → export**. It does not infer domain knowledge from an arbitrary prose prompt or prove usefulness for LoRA without training/evaluation. Author-supplied literals and grammatical forms are rules, not automatically learned language.

## What is included

- **15 statistical distributions**, explained by behaviour: around an average, equal coverage, event counts, lifetimes, probabilities, heavy tails and more.
- Typed slots and derived values, compositional/weighted grammar, explicit Unicode forms, guarded state changes, local tool JSON Schemas, negative outcomes and untrusted observations.
- Separate visible facts and hidden simulation state; requests, targets, history and payloads come from the same semantic plan. New domains require JSON authoring, not Python/Dart branches.
- Whole-family splits, exact family quotas, finite-capacity errors and deterministic scenario records across worker, chunk and shard changes.
- Disk-backed exact duplicate/leakage checks, semantic replay and saved snapshots/provenance. Strict scenario publication requires JSONL; token budgets require your explicitly supplied local tokenizer.
- Authored choices, names/forms, templates/lookups, masks, alphabets and reserved contacts. Random word groups require explicit `words` and are stress-test data, not coherent prose. Old vocabulary-dependent configurations fail with a migration message.
- Deterministic keys, foreign keys, templates, lookup mappings, numeric correlations, nulls and outliers.
- **Visible automatic/manual workers**, bounded column batches, native batch encoding and independent file shards. Workers write their own files; row dictionaries do not travel through a central writer.
- Separate file downloads by default; optional ZIP, gzip and train/validation/test splits.
- Guided rule-pack import/export and expert JSON, complete-trajectory preview, grounding details, quality reports, measured benchmarks, generation/audit progress, cancellation and export history.
- Optional OpenAI-compatible model calls and local lexical document retrieval. Credentials stay on the backend.

### Measured, not promised

A reviewed synthetic messenger pilot contains **1,152 train / 144 validation / 144 test** records in 330 disjoint families. Its mandatory audit passed, with 41.67% empty memory, 82.35% nonliteral grounded identities and 510/510 distinct action payloads. This is a small authored contract demonstration, not a live MCP-synchronized production dataset.

Generation, buffered writing and replay audit are measured separately. The older fast CSV numbers do **not** measure SFT quality or procedural throughput. Exact model-token budgets and downstream LoRA quality remain unverified. See [performance measurements and limitations](docs/03-architecture/performance.md).

## Quick start (1-click launch)

From the repository root:

```sh
# 1-click Linux Desktop app (auto-starts local Python backend sidecar):
./zero-data

# 1-click Web UI + API server at http://127.0.0.1:8000:
./zero-data web

# Install desktop application menu shortcut (~/.local/share/applications):
./zero-data install
```

Or directly via Nix flakes:

```sh
nix run .#desktop
nix run .#web
```

Or with Docker (multi-stage build bundles Flutter Web + Python runtime):

```sh
ZDG_API_TOKEN=change-me docker compose -f deploy/docker/docker-compose.yml up --build
```

Manual build commands:

```sh
# Build the Web client. Artifacts go into .cache/flutter-build/.
nix develop --command python scripts/workspace.py web
nix develop .#backend --command python -m zero_data.server

# Build & package Linux Desktop bundle (dist/zero-data-linux-x64.tar.gz):
nix develop --command bash scripts/package_linux.sh
```

The Linux Desktop app automatically launches the local Python backend as a child sidecar process on a free `127.0.0.1` port with an ephemeral token and shuts it down cleanly on exit (set `ZDG_NO_SIDECAR=1` to connect to an external backend instead). The Web client uses its current origin by default and streams downloads natively via one-time backend download tickets.

**Tables:** destination → columns → worker/file plan → preview → generate. **Training scenarios:** contract/profile → entities/facts → grammar → bounded paths → coverage/splits → preview/audit → generate.

### Reproduce an authored example

The fixture below is transparent test authoring, never a runtime preset. Output paths must be new/empty:

```sh
nix develop .#backend --command python tests/fixtures/procedural.py --domain messenger --pilot --output /tmp/opencode/my-sft.schema.json
nix develop .#backend --command python -m zero_data /tmp/opencode/my-sft.schema.json --preview 100
nix develop .#backend --command python -m zero_data /tmp/opencode/my-sft.schema.json -o /tmp/opencode/my-sft
nix develop .#backend --command python scripts/audit.py /tmp/opencode/my-sft
```

For Flutter pack import, export the same fixture with `--pack-only`, then use **Import rule pack**. For your own domain, start with the [complete JSON contract and authoring example](docs/03-architecture/procedural.md), not a hidden text bank.

Other operating systems, Web development, Docker and direct CLI usage: [user guide](docs/03-architecture/guide.md#running-the-project).

## Documentation map

See [docs/README.md](docs/README.md) for the full documentation index (management, requirements, architecture and UML 2.5 diagrams).

| Document | What it answers |
| --- | --- |
| [User guide](docs/03-architecture/guide.md) | Setup, export semantics, complete schema parameters, generator choices, examples, API and troubleshooting |
| [Procedural contract](docs/03-architecture/procedural.md) | Full rule-pack DSL, slots/visibility, paths, renderers, quotas, examples and actual-file audit |
| [Procedural design](docs/03-architecture/procedural-design.md) | Design decisions, guarantees and explicit limitations |
| [Architecture & function reference](docs/03-architecture/architecture.md) | Which module/function owns what, data flow, design rationale and how to extend it |
| [Performance & large datasets](docs/03-architecture/performance.md) | Reproducible benchmarks, workers vs shards, memory model, disk sizing and billion-row limitations |

## Clean repository structure

```text
src/zero_data/       schema, samplers, engine, exports, jobs, API, CLI, optional model/retrieval
  procedural/        rule-pack compiler, plans, runtime, renderers, JSON Schema and disk audit
tests/               Python regression suites and transparent authored fixtures
scripts/             workspace.py, benchmark.py, benchmark_procedural.py, audit.py
apps/zero_data/      Flutter lib/, standard test/, web/ and linux/ platform sources
docs/                usage, procedural contract, architecture and performance
.cache/             ignored build/linter artifacts
.zero-data/         ignored runtime documents and exports
```

Nix shells disable Python bytecode generation. Pytest does not create a cache; Ruff uses `.cache/ruff`. Flutter's required `.dart_tool` and generated platform files are ignored. `apps/zero_data/build` forwards to `../../.cache/flutter-build` without global Flutter configuration changes. The helper refuses unrelated symlinks or conflicting build trees.

## Verification

```sh
nix develop --command python scripts/workspace.py check
```

CI runs backend checks on Python 3.11–3.13, Flutter analysis/widget tests, Web/Linux builds and a container build. Nix provides its pinned development environment separately. Checks use mock model responses and isolated documents, never your provider credentials.

```sh
# Optional: remove known generated caches/builds, never datasets or credentials.
nix develop .#backend --command python scripts/workspace.py clean
```

## Model settings & safety

Configure `ZDG_LLM_BASE_URL` and `ZDG_LLM_MODEL` only when using a model. The optional provider key is `ZDG_LLM_API_KEY`. See [deploy/docker/.env.example](deploy/docker/.env.example) and [model/retrieval guidance](docs/03-architecture/guide.md#models-and-document-retrieval).

Regular Python startup reads the process environment; **it does not automatically load `.env`**. Docker Compose reads `.env` for substitution. Keep actual credentials out of schemas and source control. Model previews can cost money and send retrieved document fragments to your provider.

Leave the backend on loopback by default. Remote binding requires `ZDG_API_TOKEN`; use HTTPS and explicit allowed origins for remote deployments. This is a local-first tool, not a multi-tenant identity/permission system.

## License

[LICENSE](LICENSE) is the custom **Zero-Data Non-Commercial Source License v1.0**, not an OSI-approved open-source license. Commercial use, including commercial model training, requires separate written permission. The current text has a bracketed copyright-holder entry and an empty `Project:` line; these have not been filled or legally changed here. Generated datasets are not automatically assigned to the licensor or relicensed merely because the software produced them. Third-party rights still apply.
