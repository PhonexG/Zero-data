"""Bounded local queue with atomic status files and cooperative cancellation."""

from __future__ import annotations

import copy
import json
import logging
import shutil
import threading
import time
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from zero_data.ai import DocumentStore
from zero_data.engine import DataGenerator, GenerationCancelled
from zero_data.export import execution_plan
from zero_data.resources import ResourceController, process_rss_mib
from zero_data.schema import normalize_config

logger = logging.getLogger(__name__)
TERMINAL = {"SUCCESS", "FAILURE", "CANCELLED"}


class QueueFull(Exception):
    pass


class JobManager:
    def __init__(
        self,
        root: Path,
        store: DocumentStore,
        *,
        workers: int = 1,
        capacity: int = 4,
        retention_days: int = 7,
        max_rows: int = 1_000_000_000,
        controller: ResourceController | None = None,
    ):
        if (
            type(workers) is not int
            or not 1 <= workers <= 16
            or type(capacity) is not int
            or not 1 <= capacity <= 64
            or type(retention_days) is not int
            or not 1 <= retention_days <= 3650
            or type(max_rows) is not int
            or not 1 <= max_rows <= 1_000_000_000
        ):
            raise ValueError(
                "Invalid job limits: workers 1–16, capacity 1–64, retention 1–3650"
            )
        self.root, self.store, self.max_rows = Path(root), store, max_rows
        self.retention_days = retention_days
        self.controller = controller or ResourceController()
        self.pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="generation")
        self.slots = threading.BoundedSemaphore(capacity)
        self.lock = threading.RLock()
        self.condition = threading.Condition(self.lock)
        self.jobs: dict[str, dict] = {}
        self.cancellations: dict[str, threading.Event] = {}
        if self.root.exists():
            for directory in self.root.iterdir():
                if (
                    directory.is_symlink()
                    or not directory.is_dir()
                    or not self.valid_id(directory.name)
                ):
                    continue
                try:
                    state = json.loads((directory / "status.json").read_text(encoding="utf-8"))
                    if (
                        not isinstance(state, dict)
                        or state.get("task_id") != directory.name
                        or any(
                            type(state.get(k)) not in (int, float)
                            for k in ("created_at", "updated_at")
                        )
                    ):
                        continue
                    if state.get("status") not in TERMINAL:
                        shutil.rmtree(directory / "data", ignore_errors=True)
                        (directory / "export.zip").unlink(missing_ok=True)
                        state.update(
                            status="FAILURE",
                            error="Backend stopped before generation completed",
                            updated_at=time.time(),
                        )
                    self.jobs[directory.name] = state
                except (ValueError, OSError, TypeError):
                    continue
        self.cleanup()
        for task_id in self.jobs:
            self._persist(task_id)

    @staticmethod
    def valid_id(value: str) -> bool:
        try:
            return str(uuid.UUID(value)) == value
        except (ValueError, AttributeError):
            return False

    def _persist(self, task_id: str) -> None:
        directory = self.root / task_id
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        temporary = directory / ".status.tmp"
        temporary.write_text(json.dumps(self.jobs[task_id]), encoding="utf-8")
        temporary.chmod(0o600)
        temporary.replace(directory / "status.json")

    def _update(self, task_id: str, **values) -> None:
        with self.condition:
            self.jobs[task_id].update(values, updated_at=time.time())
            self._persist(task_id)
            self.condition.notify_all()

    def wait_for_update(
        self, task_id: str, last_updated: float, timeout: float = 0.5
    ) -> dict | None:
        with self.condition:
            state = self.jobs.get(task_id)
            if state is None:
                return None
            if state["updated_at"] == last_updated and state["status"] not in TERMINAL:
                self.condition.wait(timeout=timeout)
            state = self.jobs.get(task_id)
            return copy.deepcopy(state) if state is not None else None

    def list(self) -> list[dict]:
        with self.lock:
            return copy.deepcopy(
                [
                    {key: value for key, value in state.items() if key != "files"}
                    for state in sorted(
                        self.jobs.values(), key=lambda job: job["created_at"], reverse=True
                    )[:50]
                ]
            )

    def get(self, task_id: str) -> dict | None:
        with self.lock:
            return copy.deepcopy(self.jobs.get(task_id))

    def submit(self, config: dict) -> dict:
        config = normalize_config(config, max_rows=self.max_rows)
        self.cleanup()
        if not self.slots.acquire(blocking=False):
            raise QueueFull()
        task_id = str(uuid.uuid4())
        now = time.time()
        state = {
            "task_id": task_id,
            "status": "PENDING",
            "project_name": config["project_name"],
            "current": 0,
            "total": sum(t["rows_count"] for t in config["tables"]),
            "percent": 0,
            "phase": "queued",
            "format": config["format"],
            "package": config["package"],
            "effective_seed": config["seed"],
            "execution": execution_plan(config),
            "created_at": now,
            "updated_at": now,
        }
        try:
            with self.lock:
                self.jobs[task_id] = state
                self.cancellations[task_id] = threading.Event()
                self._persist(task_id)
                self.pool.submit(self._run, task_id, copy.deepcopy(config))
                snapshot = copy.deepcopy(state)
        except Exception:
            with self.lock:
                self.jobs.pop(task_id, None)
                self.cancellations.pop(task_id, None)
                # Only remove the just-created task, never existing project data.
                shutil.rmtree(self.root / task_id, ignore_errors=True)
            self.slots.release()
            raise
        return snapshot

    def _run(self, task_id: str, config: dict) -> None:
        event = self.cancellations[task_id]
        directory = self.root / task_id
        result = {"status": "FAILURE", "error": "Generation did not complete"}
        self.controller.job_started()
        try:
            if event.is_set():
                raise GenerationCancelled()
            plan = execution_plan(config)
            active_workers = plan["effective_workers"]
            self._update(
                task_id,
                status="PROGRESS",
                phase="generating",
                active_workers=active_workers,
            )
            generator = DataGenerator(config, max_rows=self.max_rows)
            self._update(task_id, effective_seed=generator.effective_seed)
            last_update = 0.0
            started = time.monotonic()

            def _dir_bytes() -> int:
                data_dir = directory / "data"
                if not data_dir.is_dir():
                    return 0
                total_bytes = 0
                try:
                    for item in data_dir.iterdir():
                        if item.is_file():
                            total_bytes += item.stat().st_size
                except OSError:
                    pass
                return total_bytes

            def _telemetry(elapsed_s: float) -> dict:
                gov = self.controller.governor.snapshot()
                disk_mb_s = round((_dir_bytes() / (1024 * 1024)) / max(elapsed_s, 0.001), 2)
                return {
                    "cpu_percent": gov["cpu_percent"],
                    "governor_status": gov["status"],
                    "rss_mib": process_rss_mib(),
                    "disk_mb_per_s": disk_mb_s,
                    "active_workers": active_workers,
                }

            def progress(current: int, total: int) -> None:
                nonlocal last_update
                now = time.monotonic()
                if current == total or now - last_update >= 0.3:
                    elapsed_s = now - started
                    self._update(
                        task_id,
                        current=current,
                        percent=min(99, int(current / total * 100)),
                        elapsed_seconds=round(elapsed_s, 3),
                        rows_per_second=round(current / max(elapsed_s, 0.001)),
                        eta_seconds=round((total - current) * elapsed_s / max(current, 1)),
                        **_telemetry(elapsed_s),
                    )
                    last_update = now

            audit_started = None

            def phase(value: str) -> None:
                nonlocal audit_started, last_update
                if value == "auditing":
                    audit_started = time.monotonic()
                    last_update = 0
                    self._update(
                        task_id,
                        phase=value,
                        eta_seconds=None,
                        rows_per_second=None,
                        audit_current=0,
                        audit_total=sum(r.plan.rows for r in generator.scenarios.values()),
                        **_telemetry(time.monotonic() - started),
                    )

            def audit_progress(current: int, total: int) -> None:
                nonlocal last_update
                now = time.monotonic()
                if current == total or now - last_update >= 0.3:
                    elapsed = now - (audit_started or now)
                    self._update(
                        task_id,
                        audit_current=current,
                        audit_total=total,
                        audit_rows_per_second=round(current / max(elapsed, 0.001)),
                        eta_seconds=round((total - current) * elapsed / max(current, 1)),
                        elapsed_seconds=round(now - started, 3),
                        **_telemetry(now - started),
                    )
                    last_update = now

            files = generator.save(
                directory / "data",
                progress=progress,
                cancelled=event.is_set,
                phase=phase,
                audit_progress=audit_progress,
                yield_ratio=self.controller.governor.yield_ratio,
            )
            if config["package"] == "zip":
                self._update(task_id, phase="packaging", eta_seconds=None)
                with zipfile.ZipFile(
                    directory / "export.zip",
                    "w",
                    compression=zipfile.ZIP_STORED
                    if config["gzip"] or config["archive_compression"] == "stored"
                    else zipfile.ZIP_DEFLATED,
                    compresslevel=1,
                ) as bundle:
                    for path in files:
                        if event.is_set():
                            raise GenerationCancelled()
                        # Chunked copies keep cancellation responsive even for huge shards.
                        with (
                            path.open("rb") as source,
                            bundle.open(path.name, "w", force_zip64=True) as target,
                        ):
                            while block := source.read(4 * 1024 * 1024):
                                if event.is_set():
                                    raise GenerationCancelled()
                                target.write(block)
            if event.is_set():
                raise GenerationCancelled()
            result = dict(
                status="SUCCESS",
                phase="complete",
                percent=100,
                current=sum(t["rows_count"] for t in config["tables"]),
                bytes=sum(path.stat().st_size for path in files),
                file_count=len(files),
                elapsed_seconds=round(time.monotonic() - started, 3),
                eta_seconds=0,
                quality=generator.quality_report,
                timings=generator.measurements,
                effective_seed=generator.effective_seed,
            )
            if config["package"] == "zip":
                result.update(
                    download_url=f"/api/v1/download/{task_id}/",
                    filename=f"{config['project_name']}.zip",
                    bytes=(directory / "export.zip").stat().st_size,
                )
            else:
                result["files"] = [
                    {
                        "name": path.name,
                        "bytes": path.stat().st_size,
                        "download_url": f"/api/v1/files/{task_id}/{path.name}/",
                    }
                    for path in files
                ]
        except GenerationCancelled:
            result = {"status": "CANCELLED"}
        except ValueError as error:
            result = {"status": "FAILURE", "error": str(error)}
        except Exception as error:
            # Do not log model payloads, source text, environment variables or credentials.
            logger.error("Generation failed (%s)", type(error).__name__)
            result = dict(
                status="FAILURE",
                error="Generation failed; check disk space and server configuration",
            )
        finally:
            try:
                # Files mode keeps shards in place; ZIP mode removes its intermediate copies.
                if result["status"] != "SUCCESS" or config["package"] == "zip":
                    shutil.rmtree(directory / "data", ignore_errors=True)
                if result["status"] != "SUCCESS":
                    (directory / "export.zip").unlink(missing_ok=True)
                with self.lock:
                    self.cancellations.pop(task_id, None)
                    # Publish terminal status only after cleanup; deletion is now safe.
                    self._update(task_id, **result)
            finally:
                self.controller.job_finished()
                self.slots.release()

    def cancel(self, task_id: str) -> dict | None:
        with self.lock:
            if task_id not in self.jobs:
                return None
            if task_id in self.cancellations:
                self.cancellations[task_id].set()
                self._update(task_id, cancel_requested=True)
            return self.get(task_id)

    def artifact(self, task_id: str) -> Path | None:
        state = self.get(task_id)
        path = self.root / task_id / "export.zip"
        return path if state and state["status"] == "SUCCESS" and path.is_file() else None

    def artifact_file(self, task_id: str, name: str) -> Path | None:
        state = self.get(task_id)
        if not state or state["status"] != "SUCCESS" or name != Path(name).name:
            return None
        if not any(item["name"] == name for item in state.get("files", [])):
            return None
        path = self.root / task_id / "data" / name
        return path if path.is_file() and not path.is_symlink() else None

    def delete(self, task_id: str) -> bool:
        with self.lock:
            state = self.jobs.get(task_id)
            if state is None:
                return False
            if task_id in self.cancellations:
                raise ValueError(
                    "Cancel an active task and wait for it to finish before deleting it"
                )
            shutil.rmtree(self.root / task_id)
            del self.jobs[task_id]
            return True

    def cleanup(self) -> None:
        cutoff = time.time() - self.retention_days * 86400
        with self.lock:
            expired = [
                task_id
                for task_id, state in self.jobs.items()
                if state["status"] in TERMINAL
                and state.get("updated_at", 0) < cutoff
                and task_id not in self.cancellations
            ]
            for task_id in expired:
                shutil.rmtree(self.root / task_id)
                del self.jobs[task_id]

    def close(self) -> None:
        with self.lock:
            for event in self.cancellations.values():
                event.set()
        self.pool.shutdown(wait=True)
