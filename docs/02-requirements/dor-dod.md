# Definition of Ready (DoR) and Definition of Done (DoD) (`Zero-Data v2.0.0`)

Unified criteria for task readiness (DoR) and change acceptance (DoD) for the **Data_Forge** team within the **v2.0.0** architecture (`src/zero_data/`, `apps/zero_data/`, `scripts/workspace.py`, `.github/workflows/ci.yml`).

---

## Definition of Ready (DoR) — Task Readiness for Development

| Principle (INVEST) | Criterion |
| --- | --- |
| **I — Independent** | The input/output data contract is fixed in a JSON schema (`schema.py` / `procedural/contract.py`) or API endpoint; the task can be developed and tested in isolation without being blocked by other PRs. |
| **N — Negotiable** | The business goal and expected behavior are defined without rigidly prescribing internal implementation details; engineering optimizations remain at the team's discretion. |
| **V — Valuable** | Specific user value is articulated: distribution accuracy, controlled anomalies, zero PII leakage, memory stability, or DSL trajectory quality. |
| **E — Estimable** | It is clear which layers the task touches (`schema`, `generators`, `exporters`, `procedural`, `jobs`/`server`, Flutter `apps/zero_data/lib/`) and which tests are required. |
| **S — Small** | The task is atomic, does not combine unrelated subtasks, and can be implemented by one developer in 1–3 days. |
| **T — Testable** | Verifiable acceptance criteria (BDD `Given / When / Then`), edge cases, and expected error codes (`ConfigError` / HTTP 400) are formulated. |

---

## Definition of Done (DoD) — Task Completion Criteria

1. **Functional Compliance:** All acceptance criteria (BDD) are met; validation of JSON schemas (`normalize_config`) and rule packs (`normalize_pack`) works properly and rejects unknown keys.
2. **Backend Tests & Code Quality:**
   - Relevant `pytest` suites pass (`tests/test_core.py`, `tests/test_ai.py`, `tests/test_api.py`, `tests/test_procedural.py`, `tests/test_procedural_quality.py`).
   - `ruff` linting and formatting pass with no critical issues.
3. **Frontend Tests & Build (if UI changed):**
   - `flutter format`, `flutter analyze`, and `flutter test` (`apps/zero_data/test/widget_test.dart`) pass.
   - Alignment between `apps/zero_data/lib/catalog.dart` and the `src/zero_data/schema.py` contract is preserved.
4. **Unified Workspace Check:** `python scripts/workspace.py check` succeeds (and `web` / `linux` or Docker image rebuilds if needed).
5. **Memory, Resources & Rollback:** Large datasets are processed in batches without unbounded RAM growth; task cancellation/failure in `JobManager` / `export_dataset` cleanly rolls back only its own owned files.
6. **Zero-PII & Security:** Verified absence of real personal data, hidden dictionaries, and secrets (`ZDG_LLM_API_KEY`, `ZDG_API_TOKEN`) in schemas, tests, and the repository.
7. **Documentation & Code Review:** Relevant documents in `docs/` (`architecture.md`, `guide.md`, `procedural.md`, etc.) are updated, code is reviewed by at least one team member, and GitHub Actions CI (`.github/workflows/ci.yml`) is green.
