import copy
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from zero_data.ai import (
    AIOperator,
    ConfigAssistant,
    DocumentStore,
    ModelError,
    _parse_json,
    build_system_prompt,
)
from zero_data.schema import DISTRIBUTIONS, GENERATORS, ConfigError


def test_documents_persist_deduplicate_and_search(tmp_path):
    store = DocumentStore(tmp_path)
    first = store.add("Інструкція", "Синтетичні дані генеруються українською мовою.")
    other = store.add("Інше", "Weather temperature forecasts and rain.")
    assert store.add("Інструкція", "Синтетичні дані генеруються українською мовою.") == first
    assert len(store.list()) == 2
    matches = store.search("синтетичних даних українською")
    assert matches and matches[0]["source_id"] == first["id"]
    assert not store.search("українською", source_ids=[other["id"]])
    matches[0]["text"] = "mutated"
    assert store.search("українською")[0]["text"] != "mutated"
    assert DocumentStore(tmp_path).list() == store.list()
    assert store.delete(first["id"])
    assert not store.delete(first["id"])
    assert not store.search("синтетичних")
    with pytest.raises(ValueError, match="no longer exists"):
        store.search("дані", source_ids=[first["id"]])


def test_structural_chunking_and_bm25_ranking(tmp_path):
    store = DocumentStore(tmp_path)
    store.add(
        "Guide",
        "# Overview\nGeneral intro about datasets.\n\n"
        "# Procedural\nUse rule_packs and scenario tables for grounded SFT trajectories.\n\n"
        "# Exports\nCSV and Parquet formats.",
    )
    matches = store.search("rule_packs scenario SFT trajectories")
    assert matches
    assert "# Procedural" in matches[0]["text"]
    assert "rule_packs" in matches[0]["text"]


@pytest.mark.parametrize(
    "name,text",
    [("", "text"), ("bad\nname", "text"), ("name", ""), ("name", "x" * 500001)],
)
def test_document_limits(tmp_path, name, text):
    with pytest.raises(ValueError):
        DocumentStore(tmp_path).add(name, text)


def test_corrupt_documents_are_ignored(tmp_path):
    (tmp_path / ("a" * 24 + ".json")).write_text('{"id":"wrong"}')
    (tmp_path / ("b" * 24 + ".json")).write_text("not JSON")
    assert DocumentStore(tmp_path).list() == []


@pytest.mark.parametrize("text", ["NaN", "Infinity", "-Infinity", "``json\n{}", ""])
def test_invalid_completion_json(text):
    with pytest.raises(ValueError):
        _parse_json(text)


def test_markdown_wrapped_json():
    assert _parse_json('```json\n{"rows": []}\n```') == {"rows": []}


def test_system_prompt_is_synced_with_contract():
    prompt = build_system_prompt(max_rows=5000)
    for gen in GENERATORS:
        assert gen in prompt
    for dist in DISTRIBUTIONS:
        assert dist in prompt
    for key in (
        "rule_packs",
        "scenario",
        "grammar",
        "correlations",
        "splits",
        "global_anomalies",
    ):
        assert key in prompt
    assert "NEVER emit generator='llm'" in prompt
    assert "5000" in prompt


def test_schema_planning_retries_and_preserves_rag(schema, tmp_path, monkeypatch):
    store = DocumentStore(tmp_path)
    source = store.add("Правила", "Згенеруй синтетичні відповіді українською мовою.")
    operator = ConfigAssistant(store=store)
    outputs = iter([{"tables": []}, copy.deepcopy(schema)])
    calls = []

    def complete(messages, options):
        calls.append(copy.deepcopy(messages))
        return next(outputs)

    monkeypatch.setattr(operator, "_complete", complete)
    result = operator.generate_config(
        "Відповіді українською", options={"source_ids": [source["id"]], "temperature": 0.6}
    )
    assert result["source"] == "llm" and len(calls) == 2
    assert result["config"]["llm"]["temperature"] == 0.6
    assert result["config"]["llm"]["source_ids"] == [source["id"]]
    assert result["references"][0]["source_id"] == source["id"]
    assert "references" in json.loads(calls[0][1]["content"])
    assert "Previous output was invalid" in calls[1][-1]["content"]


def test_planner_rejects_unsafe_or_invalid_schema(schema, monkeypatch):
    operator = AIOperator()
    schema["api_key"] = "test-only-placeholder"
    monkeypatch.setattr(operator, "_complete", lambda *_: schema)
    with pytest.raises(ConfigError, match="unknown setting"):
        operator.generate_config("Generate rows", options={"retries": 0})


def test_rag_can_be_disabled(tmp_path, monkeypatch):
    operator = AIOperator(store=DocumentStore(tmp_path))
    monkeypatch.setattr(operator.store, "search", lambda *_a, **_kw: pytest.fail("RAG called"))
    assert operator._context("query", {"use_rag": False}) == []


def test_openai_compatible_http_contract_and_json_mode_fallback():
    observed = []
    fail_first_json_mode = True

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/v1/models":
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"data": []}')
                return
            self.send_response(404)
            self.end_headers()

        def do_POST(self):
            nonlocal fail_first_json_mode
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            observed.append((self.path, body))
            if fail_first_json_mode and "response_format" in body:
                fail_first_json_mode = False
                self.send_response(400)
                self.end_headers()
                return
            payload = json.dumps(
                {"choices": [{"message": {"content": '{"rows": []}'}}]}
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        operator = ConfigAssistant(
            base_url=f"http://127.0.0.1:{server.server_port}/v1", model="test-model", timeout=5
        )
        assert operator.check_status() == {
            "configured": True,
            "reachable": True,
            "model": "test-model",
        }
        assert operator._complete([{"role": "user", "content": "test"}], {}) == {"rows": []}
        assert observed[0][0] == "/v1/chat/completions"
        assert observed[0][1]["response_format"] == {"type": "json_object"}
        assert "response_format" not in observed[1][1]
        assert not operator._supports_json_mode
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_check_status_unconfigured():
    assert ConfigAssistant().check_status() == {
        "configured": False,
        "reachable": False,
        "model": "",
    }


def test_model_requires_explicit_backend_configuration():
    with pytest.raises(ModelError, match="Configure"):
        AIOperator()._complete([], {})
