# Zero-Data (`Data_Forge`) Roadmap — v2.0.0

---

## 1. Project Overview

| Parameter | Value |
| --- | --- |
| **Project** | Zero-Data (`v2.0.0`) |
| **Sponsor / Department** | Department of Artificial Intelligence Systems (AI), Lviv Polytechnic National University |
| **PM / BA / DevOps** | Oleksandr Oleksandrovych Honcharuk |
| **Team (`Data_Forge`)** | Denys Yuzych (Solution Architect / Dev), Taras Kapliuk (Backend & API / QA), Oleksandr Lupii (Frontend / QA) |
| **Advisors / Stakeholders** | Nataliia Ivanivna Boiko, Petro Andriiovych Telishevskyi |
| **Related Materials** | [stakeholders-raci.md](stakeholders-raci.md), [risk-register.md](risk-register.md), [roadmap-diagram.svg](../04-diagrams/roadmap-diagram.svg) |

---

## 2. Product Goal & Problem Statement

Engineering, QA, analytics, and ML teams need large volumes of realistic synthetic data and training scenarios without touching production databases containing PII (GDPR, PCI-DSS, HIPAA). Traditional row-by-row libraries (`Faker`) are slow at millions of records, while ML/GAN approaches require real datasets for training and substantial compute resources.

**Zero-Data v2.0.0** generates relational tables and procedural scenarios completely offline on CPU ("from zero"):
- **Tabular Mode:** vectorized NumPy/SciPy arrays, Gaussian copulas, deterministic keys (BLAKE2b + SplitMix64), controlled anomalies, and **13 export formats** via parallel `spawn` shards.
- **Procedural DSL (`procedural/`):** versioned JSON rule packs for generating consistent training trajectories (SFT/LoRA/ReAct/DPO) with mandatory disk-level SQLite auditing.

---

## 3. Current Implementation Status (`v2.0.0`)

Unlike the early v0.9 prototype (Django + Celery + Redis + Vite), **v2.0.0** is completely re-architected as a **local-first** system with no external brokers or databases:

- **Backend (`src/zero_data/`, Python `>=3.11`):**
  - **FastAPI (`server.py`):** loopback-only by default (`127.0.0.1:8000`), `ZDG_API_TOKEN` bearer auth for remote access, `2.2 MB` body limit, SSE progress stream, single-use download tickets, static serving of Flutter Web.
  - **Core & Schema (`schema.py`, `generators.py`, `engine.py`):** 9 field types, 33 generators (4 key, 15 distributions, 14 other), 18 text patterns, Gaussian copulas, anomalies (nulls/outliers).
  - **13 Exporters (`export.py`, `exporters/`):** `csv`, `tsv`, `parquet`, `arrow`, `json`, `jsonl`, `bson`, `sql`, `sqlite`, `graph_jsonl`, `cypher`, `redis_resp`, `custom_text`.
  - **Background Jobs & Resources (`jobs.py`, `resources.py`):** `JobManager` with an internal thread pool, atomic `status.json`, ZIP64, TTL cleanup; `ResourceController` and `CPUGovernor` with cgroup v1/v2 support.
  - **Procedural DSL (`procedural/`):** compiler (`language.py`), leak-free planning (`plan.py`), runtime (`runtime.py`), 7 rendering profiles (`renderer.py`: `messages`, `prompt_completion`, `qwen-react`, `pretraining`, `alpaca`, `sharegpt`, `dpo`), local JSON Schema (`json_schema.py`), disk-level SQLite audit (`audit.py`).
  - **Optional LLM (`ai.py`):** `ConfigAssistant` (`AIOperator`) + local BM25/TF-IDF `DocumentStore` for configuration hints (never used as a fallback for procedural mode).
- **Client (`apps/zero_data/`, Flutter Web & Linux Desktop):**
  - 14 Dart modules (`main.dart`, `dataset_editor.dart`, `field_editor.dart`, `procedural_editor.dart`, `visual_editors.dart`, `catalog.dart`, `api.dart`, `l10n.dart` en/uk, etc.).
  - Mode switcher **Tables** vs **Scenarios (DSL)**, sticky action bar, visual correlation editor with Cholesky PSD validation, automatic Python sidecar launch on Linux Desktop.
- **Launch & CI:**
  - `./zero-data` (`desktop`, `web`, `install`, `rebuild`), `flake.nix`, 2-stage `deploy/docker/Dockerfile` + `docker-compose.yml`, GitHub Actions CI (`ruff`, `pytest` on Python 3.11–3.13, `flutter format/analyze/test/build`, Docker build).

---

## 4. Product Development Stages (Done — Now — Next — Later)

| Dimension | **Done (v0.9 → v1.0)** | **Current — NOW (v2.0.0)** | **Next — NEXT** | **Future — LATER** |
| --- | --- | --- | --- | --- |
| **Main Milestone** | Core prototype, initial BA/UML artifacts, team formation | Local Python FastAPI backend + Flutter Web/Linux, 13 formats, Procedural DSL & audit | Documentation stabilization, domain JSON rule pack expansion, large-dataset stress testing | Optional bottleneck acceleration, extended connectors, and team scenarios |
| **Key Deliverables** | • Stakeholder Register, RACI, requirements, 3 personas, 5 Whys, User Stories, DoR/DoD<br>• Initial UML diagrams | • Migration from Django/Celery/Redis/Vite to `src/zero_data/` + `apps/zero_data/`<br>• 13 exporters and parallel `spawn` shards<br>• Procedural DSL + SQLite audit<br>• `./zero-data`, Nix flake, Docker, CI | • Updating all documentation and UML 2.5 diagrams for v2.0.0<br>• Publishing measured benchmarks for tables and scenarios<br>• Additional rule pack examples | • Integration tests with live PostgreSQL / MongoDB<br>• Exact tokenizer budget verification on target LLMs<br>• Researching alternative native accelerations as needed |

---

## 5. Project Milestones (M1–M8)

| ID | Milestone | Status | Scope & Key Artifacts |
| :---: | --- | :---: | --- |
| **M1** | Initiation & Stakeholders | **Done** | Stakeholder Register, RACI, Power/Interest Grid, Communication Plan |
| **M2** | Requirements, Personas & RCA | **Done** | Requirements classification, 3 personas (Pshono, Viktor, Oleksii), 5 Whys, User Stories, DoR/DoD |
| **M3** | Initial Architecture & Prototype | **Done** | Early prototype, baseline schemas, and generation experiments |
| **M4** | Transition to v2.0.0 Architecture | **Done** | Clean `src/zero_data/` (FastAPI, `JobManager`, 13 exporters) + Flutter Web/Linux |
| **M5** | Procedural DSL & Audit | **Done** | `procedural/` (compiler, plan, runtime, 7 renderers, SQLite `audit_dataset`), `./zero-data` |
| **M6** | Documentation & UML 2.5 Consolidation | **In Progress** | Unified `docs/` structure, up-to-date Markdown docs, 8 unified UML 2.5 / BPMN SVGs |
| **M7** | Extended Integration Scenarios | **Planned** | Live PostgreSQL/MongoDB integration runs, extended rule packs |
| **M8** | Scaling & LLM Pipeline Verification | **Forecast** | Exact tokenizer audits, extended benchmarks, and bottleneck optimization |

---

## 6. Link to Risk Register

Detailed risk analysis (5 categories, 15 risks) is maintained in [risk-register.md](risk-register.md). Key focus areas for v2.0.0: contract alignment between `schema.py` and Flutter `catalog.dart` (R1.1), enforcing semantic constraints in `procedural/` (R1.3), memory and `.zero-data/` disk space control (R2.1, R2.3), security of `ConfigAssistant` and access tokens (R3.1–R3.3), and green CI via `scripts/workspace.py check` (R5.1).
