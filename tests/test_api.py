import io
import json
import runpy
import threading
import time
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from zero_data.ai import AIOperator, DocumentStore
from zero_data.engine import DataGenerator
from zero_data.jobs import JobManager, QueueFull


def make_app(tmp_path, **kwargs):
    from zero_data.server import create_app

    return create_app(data_dir=tmp_path, **kwargs)


def wait_for(manager, task_id):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        state = manager.get(task_id)
        if state["status"] in {"SUCCESS", "FAILURE", "CANCELLED"}:
            return state
        threading.Event().wait(0.01)
    pytest.fail("Task did not finish within 15 seconds")


def test_health_schema_preview_and_export(schema, tmp_path):
    app = make_app(tmp_path)
    with TestClient(app) as client:
        health = client.get("/api/v1/health/").json()
        assert health["version"] == 2 and not health["llm_configured"]
        assert "llm" not in health["generators"] and "json" in health["types"]
        response = client.post("/api/v1/schema/validate/", json=schema)
        assert response.status_code == 200 and response.json()["config"]["workers"] == 0
        assert "bson" in health["formats"] and "triangular" in health["distributions"]
        assert health["cpu_capacity"] >= 1
        preview = client.post("/api/v1/preview/", json={"config": schema, "rows": 3})
        assert preview.status_code == 200
        assert len(preview.json()["tables"]["data"]) == 3
        schema["package"] = "zip"
        response = client.post("/api/v1/generate/", json=schema)
        assert response.status_code == 202
        task_id = response.json()["task_id"]
        state = wait_for(app.state.jobs, task_id)
        assert state["status"] == "SUCCESS", state.get("error")
        download = client.get(f"/api/v1/download/{task_id}/")
        assert download.status_code == 200
        with zipfile.ZipFile(io.BytesIO(download.content)) as bundle:
            assert set(bundle.namelist()) == {"data.jsonl", "schema.json", "manifest.json"}
            assert len(bundle.read("data.jsonl").splitlines()) == 250
        assert not (tmp_path / "jobs" / task_id / "data").exists()
        assert client.get(f"/api/v1/tasks/{task_id}/").json()["percent"] == 100
        assert client.post(f"/api/v1/tasks/{task_id}/cancel/").status_code == 200
        assert client.delete(f"/api/v1/tasks/{task_id}/").status_code == 200
        assert client.get(f"/api/v1/download/{task_id}/").status_code == 404


def test_authentication_and_origins(tmp_path):
    app = make_app(tmp_path)
    with TestClient(app, client=("192.0.2.2", 12345)) as client:
        assert client.get("/api/v1/health/").status_code == 403
    app = make_app(tmp_path / "local")
    with TestClient(app, client=("127.0.0.1", 12345), base_url="http://127.0.0.1") as client:
        assert client.get("/api/v1/health/").status_code == 200
        assert (
            client.get("/api/v1/health/", headers={"host": "untrusted.invalid"}).status_code
            == 403
        )
        assert (
            client.get(
                "/api/v1/health/", headers={"origin": "https://untrusted.invalid"}
            ).status_code
            == 403
        )
        assert (
            client.get(
                "/api/v1/health/", headers={"origin": "http://localhost:7357"}
            ).status_code
            == 200
        )
    app = make_app(tmp_path / "remote", token="test-only-token")
    with TestClient(app, client=("192.0.2.2", 12345)) as client:
        assert client.get("/api/v1/health/").status_code == 401
        assert (
            client.get("/api/v1/health/", headers={"Authorization": "Bearer wrong"}).status_code
            == 401
        )
        assert (
            client.get(
                "/api/v1/health/", headers={"Authorization": "Bearer test-only-token"}
            ).status_code
            == 200
        )


@pytest.mark.parametrize("raw", ["not json", "[]", "null", '{"seed": NaN}'])
def test_invalid_json_returns_client_error(tmp_path, raw):
    with TestClient(make_app(tmp_path)) as client:
        response = client.post("/api/v1/schema/validate/", content=raw)
        assert response.status_code == 400


def test_compiled_web_override_preserves_api_routes(tmp_path, monkeypatch):
    web = tmp_path / "compiled-web"
    web.mkdir()
    (web / "index.html").write_text("<html><title>Zero-Data test</title></html>")
    (web / "flutter_bootstrap.js").write_text("window.zeroDataTest = true;")
    monkeypatch.setenv("ZDG_WEB_DIR", str(web))
    with TestClient(make_app(tmp_path / "runtime")) as client:
        assert client.get("/").status_code == 200
        assert "Zero-Data test" in client.get("/").text
        assert client.get("/flutter_bootstrap.js").status_code == 200
        assert client.get("/api/v1/health/").json()["version"] == 2


def test_schema_and_request_validation_never_echo_input(schema, tmp_path):
    with TestClient(make_app(tmp_path)) as client:
        schema["tables"][0]["fields"][0]["generator"] = {}
        response = client.post("/api/v1/schema/validate/", json=schema)
        assert response.status_code == 400
        response = client.post(
            "/api/v1/sources/", json={"name": "private-test-text", "text": 42}
        )
        assert response.status_code == 422 and "private-test-text" not in response.text
        response = client.post("/api/v1/preview/", content='{"config":{},"rows":NaN}')
        assert response.status_code == 422
        response = client.post("/api/v1/sources/", content=b"x" * 2200001)
        assert response.status_code == 413


def test_document_api(tmp_path):
    with TestClient(make_app(tmp_path)) as client:
        response = client.post(
            "/api/v1/sources/", json={"name": "Правила", "text": "Дані українською мовою"}
        )
        assert response.status_code == 201
        source_id = response.json()["id"]
        assert len(client.get("/api/v1/sources/").json()) == 1
        results = client.get("/api/v1/sources/search/", params={"query": "українською"}).json()
        assert results[0]["source_id"] == source_id
        assert (
            client.get(
                "/api/v1/sources/search/", params={"query": "", "top_k": 100}
            ).status_code
            == 422
        )
        assert client.delete(f"/api/v1/sources/{source_id}/").status_code == 200
        assert client.delete(f"/api/v1/sources/{source_id}/").status_code == 404


def test_unconfigured_llm_never_falls_back_to_dummy_data(schema, tmp_path):
    schema["tables"][0]["fields"] = [{"name": "answer", "generator": "llm"}]
    with TestClient(make_app(tmp_path)) as client:
        assert client.post("/api/v1/generate/", json=schema).status_code == 400
        assert client.post("/api/v1/preview/", json={"config": schema}).status_code == 400
        assert (
            client.post("/api/v1/ai/prompt/", json={"prompt": "Generate data"}).status_code
            == 502
        )
        assert client.get("/api/v1/tasks/").json() == []


def test_preview_and_planning_concurrency_is_bounded(schema, tmp_path, monkeypatch):
    started, release = threading.Event(), threading.Event()

    def slow_plan(_self, *_args, **_kwargs):
        started.set()
        assert release.wait(5)
        return {"config": schema, "source": "llm", "references": []}

    monkeypatch.setattr(AIOperator, "generate_config", slow_plan)
    with TestClient(make_app(tmp_path)) as client:
        responses = []
        thread = threading.Thread(
            target=lambda: responses.append(
                client.post("/api/v1/ai/prompt/", json={"prompt": "test"})
            )
        )
        thread.start()
        try:
            assert started.wait(5)
            assert client.post("/api/v1/preview/", json={"config": schema}).status_code == 200
            assert (
                client.post("/api/v1/ai/prompt/", json={"prompt": "test2"}).status_code == 429
            )
        finally:
            release.set()
            thread.join(timeout=5)
        assert responses[0].status_code == 200


def test_task_events_sse_stream_and_404(schema, tmp_path):
    with TestClient(make_app(tmp_path)) as client:
        assert (
            client.get("/api/v1/tasks/00000000-0000-0000-0000-000000000000/events/").status_code
            == 404
        )
        job = client.post("/api/v1/generate/", json=schema).json()
        task_id = job["task_id"]
        wait_for(client.app.state.jobs, task_id)
        with client.stream("GET", f"/api/v1/tasks/{task_id}/events/") as resp:
            assert resp.status_code == 200
            assert resp.headers["content-type"].startswith("text/event-stream")
            body = "".join(resp.iter_text())
        assert "event: done" in body
        assert '"status": "SUCCESS"' in body


def test_queue_capacity_cancellation_and_cleanup(schema, tmp_path, monkeypatch):
    started, release, cleaning, finish_cleanup = (threading.Event() for _ in range(4))
    original_save = DataGenerator.save

    def slow_save(self, *args, **kwargs):
        started.set()
        assert release.wait(5)
        return original_save(self, *args, **kwargs)

    import zero_data.jobs as job_module

    original_rmtree = job_module.shutil.rmtree

    def slow_cleanup(path, *args, **kwargs):
        if path.name == "data":
            cleaning.set()
            assert finish_cleanup.wait(5)
        return original_rmtree(path, *args, **kwargs)

    monkeypatch.setattr(DataGenerator, "save", slow_save)
    monkeypatch.setattr(job_module.shutil, "rmtree", slow_cleanup)
    manager = JobManager(tmp_path / "jobs", DocumentStore(tmp_path / "sources"), capacity=1)
    try:
        state = manager.submit(schema)
        task_id = state["task_id"]
        assert started.wait(5)
        with pytest.raises(QueueFull):
            manager.submit(schema)
        manager.cancel(task_id)
        release.set()
        assert cleaning.wait(5)
        assert manager.get(task_id)["status"] == "PROGRESS"
        with pytest.raises(ValueError, match="active task"):
            manager.delete(task_id)
        finish_cleanup.set()
        state = wait_for(manager, task_id)
        assert state["status"] == "CANCELLED"
        assert manager.artifact(task_id) is None
        assert not (tmp_path / "jobs" / task_id / "data").exists()
        assert manager.delete(task_id)
    finally:
        release.set()
        finish_cleanup.set()
        manager.close()


def test_completed_tasks_survive_restart_and_expire(schema, tmp_path):
    schema["package"] = "zip"
    root, store = tmp_path / "jobs", DocumentStore(tmp_path / "sources")
    manager = JobManager(root, store)
    state = manager.submit(schema)
    task_id = state["task_id"]
    assert wait_for(manager, task_id)["status"] == "SUCCESS"
    manager.close()
    manager = JobManager(root, store)
    try:
        assert manager.get(task_id)["status"] == "SUCCESS" and manager.artifact(task_id)
        manager.jobs[task_id]["updated_at"] = time.time() - 8 * 86400
        manager.cleanup()
        assert manager.get(task_id) is None and not (root / task_id).exists()
    finally:
        manager.close()


def test_sharded_files_download_without_duplicate_zip(schema, tmp_path):
    schema.update(package="files", rows_per_file=100, workers=2)
    with TestClient(make_app(tmp_path)) as client:
        response = client.post("/api/v1/generate/", json=schema)
        task_id = response.json()["task_id"]
        state = wait_for(client.app.state.jobs, task_id)
        assert state["status"] == "SUCCESS", state.get("error")
        assert state["file_count"] == 5 and state["execution"]["effective_workers"] == 2
        assert not (tmp_path / "jobs" / task_id / "export.zip").exists()
        data = []
        for item in state["files"]:
            result = client.get(item["download_url"])
            assert result.status_code == 200 and len(result.content) == item["bytes"]
            if item["name"].endswith(".jsonl"):
                data.extend(result.content.splitlines())
        assert len(data) == 250
        assert client.get(f"/api/v1/download/{task_id}/").status_code == 409
        assert client.get(f"/api/v1/files/{task_id}/status.json/").status_code == 404
        assert "files" not in client.get("/api/v1/tasks/").json()[0]
        assert client.delete(f"/api/v1/tasks/{task_id}/").status_code == 200


def test_benchmark_is_measured_bounded_and_removes_sample_files(schema, tmp_path):
    schema["tables"][0]["rows_count"] = 10000
    with TestClient(make_app(tmp_path)) as client:
        response = client.post("/api/v1/benchmark/", json={"config": schema, "rows": 1000})
        assert response.status_code == 200
        result = response.json()
        assert result["sample_rows"] == 1000 and result["rows_per_second"] > 0
        assert result["estimated_data_bytes"] == result["data_bytes"] * 10
        assert not list((tmp_path / "benchmarks").iterdir())
        assert not client.get("/api/v1/tasks/").json()
        schema["tables"][0]["fields"].append({"name": "answer", "generator": "llm"})
        assert client.post("/api/v1/benchmark/", json={"config": schema}).status_code == 400


def test_interrupted_tasks_are_failed_and_partial_files_removed(schema, tmp_path):
    root, store = tmp_path / "jobs", DocumentStore(tmp_path / "sources")
    manager = JobManager(root, store)
    state = manager.submit(schema)
    task_id = state["task_id"]
    wait_for(manager, task_id)
    manager.close()
    status = root / task_id / "status.json"
    state = json.loads(status.read_text())
    state["status"] = "PROGRESS"
    status.write_text(json.dumps(state))
    (root / task_id / "data").mkdir(exist_ok=True)
    (root / task_id / "data/partial.jsonl").write_text("partial")
    manager = JobManager(root, store)
    try:
        assert manager.get(task_id)["status"] == "FAILURE"
        assert manager.artifact(task_id) is None
        assert not (root / task_id / "data").exists()
        assert not (root / task_id / "export.zip").exists()
    finally:
        manager.close()


@pytest.mark.parametrize("package", ["files", "zip"])
def test_procedural_contract_preview_quality_and_shards(package, tmp_path):
    fixtures = runpy.run_path(str(Path(__file__).parent / "fixtures/procedural.py"))
    config = fixtures["inventory_config"](20, workers=2)
    config.update(rows_per_file=7, package=package, gzip=True)
    with TestClient(make_app(tmp_path)) as client:
        result = client.post(
            "/api/v1/rule-packs/validate/", json={"pack": config["rule_packs"]["inventory"]}
        )
        assert result.status_code == 200 and len(result.json()["sha256"]) == 64
        preview = client.post("/api/v1/preview/", json={"config": config, "rows": 5}).json()
        assert preview["procedural"]["training"]["rows"] == 20
        assert preview["execution"]["effective_workers"] == 2
        job = client.post("/api/v1/generate/", json=config).json()
        state = wait_for(client.app.state.jobs, job["task_id"])
        assert state["status"] == "SUCCESS", state.get("error")
        report = client.get(f"/api/v1/tasks/{job['task_id']}/quality/").json()
        assert report["status"] == "passed" and report["rows"] == 20
        assert state["timings"]["audit_wall_seconds"] > 0
        if package == "zip":
            with zipfile.ZipFile(
                io.BytesIO(client.get(state["download_url"]).content)
            ) as bundle:
                assert "quality-report.json" in bundle.namelist()
                assert any(name.endswith(".jsonl.gz") for name in bundle.namelist())
        else:
            assert any(item["name"] == "rule-packs.json" for item in state["files"])


@pytest.mark.parametrize("target_rows", [1000, 200000])
def test_procedural_benchmark_preserves_authored_family_quotas(target_rows, tmp_path):
    fixtures = runpy.run_path(str(Path(__file__).parent / "fixtures/procedural.py"))
    config = fixtures["messenger_pilot_config"]()
    with TestClient(make_app(tmp_path)) as client:
        response = client.post(
            "/api/v1/benchmark/", json={"config": config, "rows": target_rows}
        )
        assert response.status_code == 200, response.json()
        result = response.json()
        assert result["quality"]["status"] == "passed"
        assert 0.75 <= result["quality"]["metrics"]["nonliteral_fraction"] <= 0.85
        assert result["payload_bytes"] < result["data_bytes"] < result["total_bytes"]
        if target_rows >= 1440:
            assert result["sample_rows"] == 1440
            assert result["quality"]["metrics"]["splits"]["train"] == 1152
