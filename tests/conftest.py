"""Isolated fixtures: checks never access real models, credentials or user datasets."""

import pytest


@pytest.fixture(autouse=True)
def isolated_runtime(monkeypatch, tmp_path):
    # Tests never use the user's provider settings, credentials or stored documents.
    for key in (
        "ZDG_API_TOKEN",
        "ZDG_LLM_BASE_URL",
        "ZDG_LLM_MODEL",
        "ZDG_LLM_API_KEY",
        "ZDG_LLM_TIMEOUT",
        "ZDG_CORS_ORIGINS",
        "ZDG_WEB_DIR",
        "ZDG_TOKENIZER_FILE",
        "ZDG_AUDIT_TMP_DIR",
    ):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("ZDG_DATA_DIR", str(tmp_path / "runtime"))
    monkeypatch.setenv("ZDG_MAX_ROWS", "1000000")
    monkeypatch.setenv("ZDG_JOB_WORKERS", "1")
    monkeypatch.setenv("ZDG_MAX_PENDING_JOBS", "4")
    monkeypatch.setenv("ZDG_RETENTION_DAYS", "7")


@pytest.fixture
def schema():
    return {
        "version": 2,
        "project_name": "test_data",
        "seed": 42,
        "format": "jsonl",
        "chunk_size": 100,
        "tables": [
            {
                "name": "data",
                "rows_count": 250,
                "fields": [
                    {"name": "id", "type": "integer", "generator": "sequence"},
                    {
                        "name": "score",
                        "type": "float",
                        "generator": "normal",
                        "params": {"mean": 10, "std_dev": 2},
                    },
                    {
                        "name": "label",
                        "type": "string",
                        "generator": "choice",
                        "params": {"choices": ["a", "b"], "weights": [1, 3]},
                    },
                ],
            }
        ],
    }
