"""Stage 5 API tests: one-time download tickets and updated health profiles."""

from __future__ import annotations

import time
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient

from zero_data.server import create_app


def _sample_config(package: str = "zip") -> dict:
    return {
        "version": 2,
        "project_name": "ticket_demo",
        "format": "csv",
        "package": package,
        "seed": 42,
        "tables": [
            {
                "name": "items",
                "rows_count": 20,
                "fields": [
                    {
                        "name": "id",
                        "type": "integer",
                        "generator": "sequence",
                        "primary_key": True,
                    },
                    {"name": "score", "type": "float", "generator": "normal"},
                ],
            }
        ],
    }


def _wait_for_job(client: TestClient, task_id: str, headers: dict[str, str]) -> dict:
    for _ in range(100):
        resp = client.get(f"/api/v1/tasks/{task_id}/", headers=headers)
        assert resp.status_code == 200
        data = resp.json()
        if data["status"] in {"SUCCESS", "FAILURE", "CANCELLED"}:
            return data
        time.sleep(0.05)
    raise AssertionError("Job did not finish in time")


def test_health_lists_all_procedural_profiles(tmp_path: Path) -> None:
    app = create_app(data_dir=tmp_path)
    with TestClient(app) as client:
        resp = client.get("/api/v1/health/")
        assert resp.status_code == 200
        profiles = resp.json()["procedural"]["profiles"]
        for expected in (
            "messages",
            "prompt_completion",
            "qwen-react",
            "pretraining",
            "alpaca",
            "sharegpt",
            "dpo",
        ):
            assert expected in profiles


def test_download_ticket_requires_auth_and_is_single_use(tmp_path: Path) -> None:
    token = "secret-stage5-token"
    headers = {"Authorization": f"Bearer {token}"}
    app = create_app(data_dir=tmp_path, token=token)
    with TestClient(app) as client:
        submit = client.post(
            "/api/v1/generate/",
            json=_sample_config(package="zip"),
            headers=headers,
        )
        assert submit.status_code == 202
        task_id = submit.json()["task_id"]
        state = _wait_for_job(client, task_id, headers)
        assert state["status"] == "SUCCESS"

        # Issuing ticket requires auth
        unauth = client.post(f"/api/v1/download-ticket/{task_id}/")
        assert unauth.status_code == 401

        # Issue ticket with auth
        issued = client.post(f"/api/v1/download-ticket/{task_id}/", headers=headers)
        assert issued.status_code == 200
        payload = issued.json()
        assert payload["expires_in"] == 60
        redeem_url = payload["url"]

        # Redeem once WITHOUT auth header (native browser download)
        first = client.get(redeem_url)
        assert first.status_code == 200
        assert "attachment" in first.headers.get("content-disposition", "")
        assert first.headers.get("cache-control") == "no-store"
        assert len(first.content) > 0
        # Verify valid ZIP archive
        zip_path = tmp_path / "downloaded.zip"
        zip_path.write_bytes(first.content)
        with zipfile.ZipFile(zip_path) as zf:
            assert any(name.endswith("schema.json") for name in zf.namelist())

        # Second redemption must fail with 404
        second = client.get(redeem_url)
        assert second.status_code == 404


def test_download_ticket_single_file_and_errors(tmp_path: Path) -> None:
    app = create_app(data_dir=tmp_path)
    with TestClient(app) as client:
        # Missing task
        assert client.post("/api/v1/download-ticket/missing-task/").status_code == 404

        submit = client.post("/api/v1/generate/", json=_sample_config(package="files"))
        assert submit.status_code == 202
        task_id = submit.json()["task_id"]
        state = _wait_for_job(client, task_id, {})
        assert state["status"] == "SUCCESS"

        # Archive not available when package="files"
        assert client.post(f"/api/v1/download-ticket/{task_id}/").status_code == 409

        # Missing file
        assert (
            client.post(f"/api/v1/download-ticket/{task_id}/?name=nope.csv").status_code == 404
        )

        # Valid single file
        issued = client.post(f"/api/v1/download-ticket/{task_id}/?name=schema.json")
        assert issued.status_code == 200
        redeem = client.get(issued.json()["url"])
        assert redeem.status_code == 200
        assert b"ticket_demo" in redeem.content
        assert client.get(issued.json()["url"]).status_code == 404
