# Zero-Data Documentation (`v2.0.0`)

Unified index of all documentation for the **Zero-Data** project (team **Data_Forge**): project management, requirements, technical architecture, and UML 2.5 / BPMN diagrams.

---

## 1. Project Management (`01-management/`)

| Document | Description |
| --- | --- |
| [Stakeholders, RACI, and Communication Plan](01-management/stakeholders-raci.md) | Stakeholder register, RACI matrix, Power/Interest Grid, and communication plan |
| [Risk Register](01-management/risk-register.md) | 5 categories, 15 risks with triggers, mitigation plans, and fallback plans for v2.0.0 |
| [Roadmap](01-management/roadmap.md) | Actual v2.0.0 status, Done/Now/Next/Later stages, and milestones M1–M8 |

---

## 2. Requirements & Analysis (`02-requirements/`)

| Document | Description |
| --- | --- |
| [Requirements Classification](02-requirements/requirements.md) | Business, stakeholder, functional, non-functional, transition requirements, and rules |
| [User Personas](02-requirements/personas.md) | Target user profiles (Pshono Oleksandrenko, Viktor Andriienko, Oleksii Melnyk) |
| [User Stories (BDD)](02-requirements/user-stories.md) | User stories and acceptance criteria (`Given / When / Then`) |
| [DoR & DoD](02-requirements/dor-dod.md) | Definition of Ready (INVEST) and Definition of Done (pytest, ruff, flutter analyze/test, CI) |
| [5 Whys (Root Cause Analysis)](02-requirements/5-whys.md) | Root cause analysis of synthetic data generation challenges and CAPA actions |

---

## 3. Architecture & Guides (`03-architecture/`)

| Document | Description |
| --- | --- |
| [User Guide](03-architecture/guide.md) | Setup, `./zero-data`, CLI, schema parameters, generators, export, and API |
| [Architecture & Module Reference](03-architecture/architecture.md) | Map of `src/zero_data/` (incl. `resources.py`, `exporters/`, `procedural/`) and `apps/zero_data/lib/` |
| [Procedural DSL Contract](03-architecture/procedural.md) | Full contract for rule packs, visibility, paths, 7 rendering profiles, and SQLite audit |
| [Procedural DSL Design](03-architecture/procedural-design.md) | Architectural decisions, guarantees, and explicit limitations of procedural mode |
| [Performance & Large Datasets](03-architecture/performance.md) | Reproducible benchmarks, workers vs shards, memory model, and limitations |

---

## 4. UML 2.5 & BPMN Diagrams (`04-diagrams/`)

| Diagram | Description |
| --- | --- |
| [Use Case Diagram](04-diagrams/use-case-diagram.svg) | Use cases (Tables and Scenarios DSL, `«include»`/`«extend»`) |
| [Class Diagram](04-diagrams/class-diagram.svg) | Classes and packages of `src/zero_data/` (`schema`, `engine`, `exporters`, `procedural`, `ai`, `jobs`, `server`) |
| [Component Diagram](04-diagrams/component-diagram.svg) | Component architecture: Flutter Web/Linux + FastAPI + Engine + Exporters + Procedural DSL |
| [Deployment Diagram](04-diagrams/deployment-diagram.svg) | Deployment: Linux Desktop sidecar (`./zero-data`), Web/Docker (`python:3.12-slim`), and Nix flake |
| [Sequence Diagram](04-diagrams/sequence-diagram.svg) | Generation sequence: Flutter UI → FastAPI → `JobManager` → `DataGenerator`/Exporter → SSE & download ticket |
| [Activity Diagram](04-diagrams/activity-diagram.svg) | End-to-end workflow for Tables and Scenarios DSL modes |
| [BPMN 2.0 Diagram](04-diagrams/bpmn-diagram.svg) | Business process of interaction between user, Flutter UI, FastAPI/`JobManager`, core engine, and optional `ConfigAssistant` |
| [Roadmap Diagram](04-diagrams/roadmap-diagram.svg) | Visual Now/Next/Later roadmap and milestones M1–M8 |
