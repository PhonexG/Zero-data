"""One local-first API process; no database, message broker or background service."""

import io
import ipaddress
import json
import math
import os
import re
import secrets
import tempfile
import threading
import time
from collections import Counter
from contextlib import asynccontextmanager
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Any

import numpy as np
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from zero_data.ai import DocumentStore, ModelError
from zero_data.engine import DataGenerator, object_column, rows_from_columns
from zero_data.export import execution_plan
from zero_data.exporters import get_exporter
from zero_data.infer import infer_schema
from zero_data.jobs import TERMINAL, JobManager, QueueFull
from zero_data.local_llm import LocalLLMManager, create_local_llm_router
from zero_data.resources import ResourceController, detect_resources, recommend_workers
from zero_data.schema import (
    DISTRIBUTIONS,
    FORMATS,
    GENERATORS,
    TEXT_PATTERNS,
    TYPES,
    ConfigError,
    normalize_config,
)

_TEXT_PREVIEW_FORMATS = {
    "csv",
    "tsv",
    "jsonl",
    "json",
    "sql",
    "graph_jsonl",
    "cypher",
    "redis_resp",
    "custom_text",
}
_MAX_FORMATTED_BYTES = 64 * 1024
_PREVIEW_TOK_RE = re.compile(r"[^\W_]+", re.UNICODE)


def _sanitize_json(value: Any) -> Any:
    """Recursively convert NaN/±Inf, NumPy scalars/arrays and Decimals to JSON-safe values."""
    if value is None or type(value) in (str, bool, int):
        return value
    if type(value) is float:
        return value if math.isfinite(value) else None
    if isinstance(value, np.bool_):
        return bool(value)
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, np.floating):
        fv = float(value)
        return fv if math.isfinite(fv) else None
    if isinstance(value, Decimal):
        return float(value) if value.is_finite() else None
    if isinstance(value, np.ndarray):
        return [_sanitize_json(item) for item in value.tolist()]
    if isinstance(value, dict):
        return {str(k): _sanitize_json(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_sanitize_json(item) for item in value]
    if isinstance(value, (bytes, bytearray)):
        return value.decode("utf-8", errors="replace")
    return value


def _columns_from_rows(rows: list[dict], table: dict) -> dict[str, np.ndarray]:
    if not rows:
        return {f["name"]: np.empty(0, dtype=object) for f in table["fields"]}
    columns: dict[str, np.ndarray] = {}
    for field in table["fields"]:
        name = field["name"]
        vals = [row.get(name) for row in rows]
        if field["type"] == "json" or any(v is None for v in vals):
            columns[name] = object_column(vals)
        else:
            columns[name] = np.asarray(vals)
    return columns


def _format_preview_table(columns: dict[str, np.ndarray], table: dict, config: dict) -> str:
    exporter = get_exporter(config["format"])
    buf = io.BytesIO()
    exporter.write_header(buf, table, config)
    if columns and len(next(iter(columns.values()))):
        exporter.write_batch(buf, columns, table, config, True)
    exporter.write_footer(buf, table, config)
    raw = buf.getvalue()
    if len(raw) > _MAX_FORMATTED_BYTES:
        return (
            raw[:_MAX_FORMATTED_BYTES].decode("utf-8", errors="replace")
            + "\n... (truncated at 64 KB)"
        )
    return raw.decode("utf-8", errors="replace")


def _extract_correlation_pairs(table: dict) -> list[tuple[str, str, float]]:
    corr = table.get("correlations")
    if not corr:
        return []
    if isinstance(corr, dict) and "matrix" in corr:
        names = corr["fields"]
        mat = corr["matrix"]
        pairs: list[tuple[str, str, float]] = []
        for i in range(len(names)):
            for j in range(i + 1, len(names)):
                if abs(mat[i][j]) > 0:
                    pairs.append((names[i], names[j], float(mat[i][j])))
        return pairs
    raw_pairs = corr if isinstance(corr, list) else corr.get("pairs", [])
    return [(p["field1"], p["field2"], float(p["coefficient"])) for p in raw_pairs]


def _table_stats(rows: list[dict], table: dict) -> dict[str, Any]:
    total = len(rows)
    if "scenario" in table:
        unigrams: set[str] = set()
        bigrams: set[tuple[str, str]] = set()
        trigrams: set[tuple[str, str, str]] = set()
        t1 = t2 = t3 = 0
        lengths: list[int] = []
        splits: Counter[str] = Counter()
        for row in rows:
            text = str(row.get("text", ""))
            lengths.append(len(text))
            splits[str(row.get("split", "all"))] += 1
            comp = str(row.get("completion", text))
            toks = _PREVIEW_TOK_RE.findall(comp.casefold())
            if toks:
                t1 += len(toks)
                unigrams.update(toks)
                if len(toks) >= 2:
                    t2 += len(toks) - 1
                    bigrams.update(zip(toks, toks[1:], strict=False))
                if len(toks) >= 3:
                    t3 += len(toks) - 2
                    trigrams.update(zip(toks, toks[1:], toks[2:], strict=False))
        return {
            "rows": total,
            "distinct_1": round(len(unigrams) / max(t1, 1), 4),
            "distinct_2": round(len(bigrams) / max(t2, 1), 4),
            "distinct_3": round(len(trigrams) / max(t3, 1), 4),
            "avg_chars": round(sum(lengths) / max(total, 1), 1) if lengths else 0.0,
            "max_chars": max(lengths, default=0),
            "splits": dict(splits),
        }

    col_stats: dict[str, dict[str, Any]] = {}
    for field in table["fields"]:
        fname = field["name"]
        ftype = field["type"]
        vals = [row.get(fname) for row in rows]
        non_null = [
            v
            for v in vals
            if v is not None
            and not (isinstance(v, (float, np.floating)) and not math.isfinite(float(v)))
        ]
        null_count = total - len(non_null)
        null_pct = round(null_count / total * 100.0, 2) if total else 0.0
        entry: dict[str, Any] = {"null_pct": null_pct}
        if ftype in {"integer", "float", "decimal"}:
            nums = [float(v) for v in non_null if isinstance(v, (int, float, np.number))]
            entry["distinct"] = len(set(nums))
            if nums:
                arr = np.asarray(nums, dtype=np.float64)
                entry["min"] = round(float(np.min(arr)), 6)
                entry["median"] = round(float(np.median(arr)), 6)
                entry["max"] = round(float(np.max(arr)), 6)
        else:
            counter: Counter[str] = Counter()
            for v in non_null:
                key = (
                    json.dumps(v, sort_keys=True, default=str)
                    if isinstance(v, (dict, list))
                    else str(v)
                )
                counter[key] += 1
            entry["distinct"] = len(counter)
            entry["top_values"] = [
                {"value": k, "count": cnt} for k, cnt in counter.most_common(3)
            ]
        col_stats[fname] = entry

    result: dict[str, Any] = {"rows": total, "columns": col_stats}
    corr_pairs = _extract_correlation_pairs(table)
    if corr_pairs:
        observed_list: list[dict[str, Any]] = []
        for f1, f2, target in corr_pairs:
            paired = [
                (float(r[f1]), float(r[f2]))
                for r in rows
                if isinstance(r.get(f1), (int, float, np.number))
                and isinstance(r.get(f2), (int, float, np.number))
                and math.isfinite(float(r[f1]))
                and math.isfinite(float(r[f2]))
            ]
            obs: float | None = None
            if len(paired) >= 2:
                xs = np.asarray([p[0] for p in paired], dtype=np.float64)
                ys = np.asarray([p[1] for p in paired], dtype=np.float64)
                if float(np.std(xs)) > 1e-12 and float(np.std(ys)) > 1e-12:
                    r_val = float(np.corrcoef(xs, ys)[0, 1])
                    if math.isfinite(r_val):
                        obs = round(r_val, 4)
            observed_list.append(
                {"field1": f1, "field2": f2, "target": round(target, 4), "observed": obs}
            )
        result["correlations"] = observed_list
    return result


class ApiRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class PreviewRequest(ApiRequest):
    config: dict[str, Any]
    rows: int = Field(default=10, ge=1, le=100)


class BenchmarkRequest(ApiRequest):
    config: dict[str, Any]
    rows: int = Field(default=200_000, ge=1_000, le=1_000_000)


class ModelOptions(ApiRequest):
    retries: int = Field(default=1, ge=0, le=3)
    temperature: float = Field(default=0.3, ge=0, le=2, allow_inf_nan=False)
    max_tokens: int = Field(default=4096, ge=128, le=32768)
    top_k: int = Field(default=4, ge=1, le=20)
    use_rag: bool = True
    source_ids: list[str] = Field(default_factory=list, max_length=100)


class PromptRequest(ApiRequest):
    prompt: str = Field(min_length=1, max_length=16000)
    current_schema: dict[str, Any] | None = None
    options: ModelOptions = Field(default_factory=ModelOptions)
    history: list[dict[str, Any]] | None = None


class InferRequest(ApiRequest):
    filename: str = Field(min_length=1, max_length=256)
    content: str | None = Field(default=None, max_length=2_100_000)
    content_base64: str | None = Field(default=None, max_length=2_900_000)
    project_name: str | None = Field(default=None, max_length=120)


class DocumentRequest(ApiRequest):
    name: str = Field(min_length=1, max_length=120)
    text: str = Field(min_length=1, max_length=500000)


class PackRequest(ApiRequest):
    pack: dict[str, Any]


def create_app(
    *,
    data_dir: Path | None = None,
    token: str | None = None,
    workers: int | None = None,
    capacity: int | None = None,
) -> FastAPI:
    root = Path(
        data_dir if data_dir is not None else os.environ.get("ZDG_DATA_DIR", ".zero-data")
    ).resolve()
    token = token if token is not None else os.environ.get("ZDG_API_TOKEN", "")
    max_rows = int(os.environ.get("ZDG_MAX_ROWS", "1000000000"))
    local_llm = LocalLLMManager(root)
    controller = ResourceController(on_heavy_start=lambda: local_llm.yield_for_heavy_job())
    documents = DocumentStore(root / "sources")
    jobs = JobManager(
        root / "jobs",
        documents,
        workers=workers if workers is not None else int(os.environ.get("ZDG_JOB_WORKERS", "1")),
        capacity=capacity
        if capacity is not None
        else int(os.environ.get("ZDG_MAX_PENDING_JOBS", "4")),
        retention_days=int(os.environ.get("ZDG_RETENTION_DAYS", "7")),
        max_rows=max_rows,
        controller=controller,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        try:
            yield
        finally:
            await run_in_threadpool(jobs.close)
            await run_in_threadpool(local_llm.close)

    app = FastAPI(title="Zero-Data", version="2.0.0", lifespan=lifespan)
    app.state.jobs, app.state.documents, app.state.local_llm = jobs, documents, local_llm
    allowed = [
        v.strip() for v in os.environ.get("ZDG_CORS_ORIGINS", "").split(",") if v.strip()
    ]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed,
        allow_origin_regex=r"https?://(localhost|127\.0\.0\.1|\[::1\])(:\d+)?",
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["Content-Type", "Authorization"],
        expose_headers=["Content-Disposition"],
    )

    @app.middleware("http")
    async def bounded_body(request: Request, call_next):
        request.state.raw_body = None
        if request.method in {"POST", "PUT", "PATCH"}:
            limit = 2_200_000
            try:
                declared = int(request.headers.get("content-length", "0"))
            except ValueError:
                return JSONResponse({"error": "Invalid content length"}, status_code=400)
            if declared < 0:
                return JSONResponse({"error": "Invalid content length"}, status_code=400)
            if declared > limit:
                return JSONResponse({"error": "Request exceeds 2.2 MB"}, status_code=413)
            chunks, size = [], 0
            async for chunk in request.stream():
                size += len(chunk)
                if size > limit:
                    return JSONResponse({"error": "Request exceeds 2.2 MB"}, status_code=413)
                chunks.append(chunk)
            raw = b"".join(chunks)
            request._body = raw
            request.state.raw_body = raw
        return await call_next(request)

    async def authorize(request: Request):
        host = request.client.host if request.client else ""
        if token:
            provided = request.headers.get("Authorization", "")
            if not secrets.compare_digest(provided.encode(), f"Bearer {token}".encode()):
                raise HTTPException(
                    status_code=401, detail="A valid API access token is required"
                )
        else:
            try:
                loopback = ipaddress.ip_address(host).is_loopback
            except ValueError:
                loopback = host == "testclient"
            if not loopback:
                raise HTTPException(
                    status_code=403, detail="Remote access requires ZDG_API_TOKEN"
                )
            if (
                request.url.hostname not in {"localhost", "127.0.0.1", "::1"}
                and host != "testclient"
            ):
                raise HTTPException(
                    status_code=403, detail="Non-local host names require ZDG_API_TOKEN"
                )
        # Prevent cross-origin browser writes even when requests arrive via loopback.
        origin = request.headers.get("origin")
        if origin:
            from urllib.parse import urlsplit

            parsed = urlsplit(origin)
            local = parsed.scheme in {"http", "https"} and parsed.hostname in {
                "localhost",
                "127.0.0.1",
                "::1",
            }
            same_origin = origin == f"{request.url.scheme}://{request.headers.get('host', '')}"
            if not local and not same_origin and origin not in allowed:
                raise HTTPException(
                    status_code=403, detail="This browser origin is not allowed"
                )

    auth = [Depends(authorize)]

    @app.exception_handler(ConfigError)
    async def config_error(_request: Request, error: ConfigError):
        return JSONResponse(
            {"error": "Invalid dataset schema", "details": error.errors}, status_code=400
        )

    @app.exception_handler(RequestValidationError)
    async def request_error(_request: Request, error: RequestValidationError):
        # Report paths and reasons, not source text or submitted credentials.
        details = [
            f"{'.'.join(str(part) for part in item['loc'])}: {item['msg']}"
            for item in error.errors()
        ]
        return JSONResponse({"error": "Invalid request", "details": details}, status_code=422)

    @app.exception_handler(ModelError)
    async def model_error(_request: Request, error: ModelError):
        return JSONResponse({"error": str(error)}, status_code=502)

    @app.exception_handler(ValueError)
    async def value_error(_request: Request, error: ValueError):
        return JSONResponse({"error": str(error)}, status_code=400)

    @app.get("/api/v1/health/", dependencies=auth)
    def health():
        operator = local_llm.resolve_assistant(documents)
        resources = detect_resources()
        return {
            "status": "ok",
            "version": 2,
            "llm_configured": operator.configured,
            "max_rows": max_rows,
            "generators": sorted(GENERATORS),
            "types": sorted(TYPES),
            "formats": sorted(FORMATS),
            "distributions": sorted(DISTRIBUTIONS),
            "text_patterns": sorted(TEXT_PATTERNS),
            "cpu_capacity": resources["logical_cpus"],
            "physical_cores": resources["physical_cores"],
            "available_memory_mib": resources["available_memory_mib"],
            "recommended_workers": recommend_workers(),
            "procedural": {
                "pack_version": 1,
                "profiles": [
                    "messages",
                    "prompt_completion",
                    "qwen-react",
                    "pretraining",
                    "alpaca",
                    "sharegpt",
                    "dpo",
                ],
                "offline": True,
                "independent_audit": "jsonl",
            },
        }

    async def read_config(request: Request) -> dict:
        raw = (
            request.state.raw_body
            if request.state.raw_body is not None
            else await request.body()
        )
        try:
            value = json.loads(
                raw, parse_constant=lambda _v: (_ for _ in ()).throw(ValueError())
            )
        except (ValueError, UnicodeDecodeError, RecursionError):
            raise HTTPException(status_code=400, detail="Invalid JSON") from None
        return normalize_config(value, max_rows=max_rows)

    Config = Annotated[dict, Depends(read_config)]

    @app.post("/api/v1/schema/validate/", dependencies=auth)
    def validate(config: Config):
        return {"config": config, "execution": execution_plan(config)}

    @app.post("/api/v1/schema/infer/", dependencies=auth)
    def schema_infer(body: InferRequest):
        return _sanitize_json(
            infer_schema(
                filename=body.filename,
                content=body.content,
                content_base64=body.content_base64,
                project_name=body.project_name,
            )
        )

    @app.post("/api/v1/rule-packs/validate/", dependencies=auth)
    def validate_pack(body: PackRequest):
        from zero_data.procedural.contract import PackError, normalize_pack
        from zero_data.procedural.runtime import PackRuntime

        try:
            pack = normalize_pack(body.pack)
            runtime = PackRuntime(pack, 42)
            return {
                "pack": pack,
                "sha256": runtime.digest,
                "paths": len(pack["paths"]),
                "rules": len(pack["rules"]),
            }
        except PackError as error:
            raise ConfigError(error.errors) from None

    @app.post("/api/v1/preview/", dependencies=auth)
    def preview(body: PreviewRequest):
        config = normalize_config(body.config, max_rows=max_rows)
        generator = DataGenerator(config, max_rows=max_rows)
        tables_preview: dict[str, list[dict]] = {}
        formatted_preview: dict[str, str] = {}
        stats_preview: dict[str, dict[str, Any]] = {}
        emit_formatted = config["format"] in _TEXT_PREVIEW_FORMATS
        for table in generator.tables:
            tname = table["name"]
            if tname in generator.scenarios:
                rows = generator.scenarios[tname].preview(body.rows)
                tables_preview[tname] = rows
                if emit_formatted:
                    cols = _columns_from_rows(rows, table)
                    formatted_preview[tname] = _format_preview_table(cols, table, config)
            else:
                cols = generator.generate_columns(table, min(body.rows, table["rows_count"]))
                rows = rows_from_columns(cols)
                tables_preview[tname] = rows
                if emit_formatted:
                    formatted_preview[tname] = _format_preview_table(cols, table, config)
            stats_preview[tname] = _table_stats(rows, table)
        result: dict[str, Any] = {
            "tables": tables_preview,
            "formatted": formatted_preview,
            "stats": stats_preview,
            "effective_seed": generator.effective_seed,
            "source_ids": [],
            "execution": execution_plan(config),
        }
        if generator.scenarios:
            result["procedural"] = {
                name: runtime.plan.summary() for name, runtime in generator.scenarios.items()
            }
            result["quality_notes"] = [
                "Preview includes complete trajectories, not a full export audit.",
                "Exact tokens require an explicitly supplied local tokenizer; "
                "linguistic quality requires review.",
            ]
        return _sanitize_json(result)

    @app.get("/api/v1/ai/status/", dependencies=auth)
    def ai_status():
        return local_llm.resolve_assistant(documents).check_status()

    @app.post("/api/v1/ai/prompt/", dependencies=auth)
    def prompt(body: PromptRequest):
        if not controller.assistant_slot.acquire(blocking=False):
            raise HTTPException(status_code=429, detail="Schema assistant is already running")
        try:
            kwargs: dict[str, Any] = {
                "current_schema": body.current_schema,
                "options": body.options.model_dump(),
                "max_rows": max_rows,
            }
            if body.history is not None:
                kwargs["history"] = body.history
            result = local_llm.resolve_assistant(documents, auto_start=True).generate_config(
                body.prompt, **kwargs
            )
            return {"status": "success", **result}
        finally:
            controller.assistant_slot.release()

    app.include_router(create_local_llm_router(local_llm, documents, controller, auth))

    @app.post("/api/v1/benchmark/", dependencies=auth)
    def benchmark(body: BenchmarkRequest):
        config = normalize_config(body.config, max_rows=max_rows)
        if not controller.heavy_slot.acquire(blocking=False):
            raise HTTPException(status_code=429, detail="A benchmark run is already busy")
        controller.job_started()
        try:
            requested = sum(t["rows_count"] for t in config["tables"])
            ratio = min(1, body.rows / requested)
            for table in config["tables"]:
                if "scenario" in table:
                    settings = table["scenario"]
                    settings["families"] = max(1, int(settings.get("families", 100) * ratio))
                    if ratio < 1:
                        from zero_data.procedural.plan import allocation

                        if counts := settings.get("family_counts"):
                            settings["family_counts"] = dict(
                                zip(
                                    counts,
                                    allocation(settings["families"], list(counts.values())),
                                    strict=True,
                                )
                            )
                        settings["split_tolerance"] = 1
                        settings["train_multiple"] = 1
                    table.pop("rows_count", None)
                    table.pop("fields", None)
                else:
                    table["rows_count"] = max(1, int(table["rows_count"] * ratio))
            config = normalize_config(config, max_rows=max_rows)
            sample_rows = sum(t["rows_count"] for t in config["tables"])
            temporary = root / "benchmarks"
            temporary.mkdir(parents=True, exist_ok=True, mode=0o700)
            generator = DataGenerator(config, max_rows=max_rows)
            with tempfile.TemporaryDirectory(prefix="sample-", dir=temporary) as directory:
                started = time.perf_counter()
                files = generator.save(directory, yield_ratio=controller.governor.yield_ratio)
                seconds = time.perf_counter() - started
                size = sum(
                    p.stat().st_size
                    for p in files
                    if p.name not in {"load.sql", "schema.json", "manifest.json"}
                )
                payload_bytes = sum(
                    p.stat().st_size
                    for p in files
                    if p.name.endswith((f".{config['format']}", f".{config['format']}.gz"))
                    and ".provenance." not in p.name
                    and ".train_ready." not in p.name
                    and p.name != "load.sql"
                )
                total_bytes = sum(p.stat().st_size for p in files)
            rate = sample_rows / seconds
            return {
                "sample_rows": sample_rows,
                "seconds": round(seconds, 6),
                "rows_per_second": round(rate),
                "data_bytes": size,
                "payload_bytes": payload_bytes,
                "total_bytes": total_bytes,
                "estimated_data_bytes": round(size * requested / sample_rows),
                "estimated_generation_seconds": round(requested / rate),
                "execution": generator.execution,
                "quality": generator.quality_report,
                "timings": generator.measurements,
                "notes": [
                    "A short sample is not a full-scale speed guarantee.",
                    "Includes generation, encoding, provenance and scenario JSONL audit; "
                    "excludes ZIP/download.",
                    "Cache, text length, worker startup and disk throughput affect scaling.",
                    "data_bytes includes procedural provenance/audit snapshots; "
                    "payload_bytes contains data shards only.",
                    "Reduced scenario samples proportionally allocate authored family quotas; "
                    "train multiples/split tolerance are relaxed only for the sample, "
                    "but quality ranges remain enforced.",
                ],
            }
        finally:
            controller.job_finished()
            controller.heavy_slot.release()

    @app.post("/api/v1/generate/", status_code=202, dependencies=auth)
    def generate(config: Config):
        DataGenerator(config, max_rows=max_rows)
        try:
            return jobs.submit(config)
        except QueueFull:
            raise HTTPException(
                status_code=429,
                detail="Generation queue is full; try again after a task completes",
            ) from None

    @app.get("/api/v1/tasks/", dependencies=auth)
    def list_tasks():
        return jobs.list()

    def task_or_404(task_id: str):
        state = jobs.get(task_id)
        if state is None:
            raise HTTPException(status_code=404, detail="Task not found")
        return state

    @app.get("/api/v1/tasks/{task_id}/", dependencies=auth)
    def task(task_id: str):
        return task_or_404(task_id)

    @app.get("/api/v1/tasks/{task_id}/events/", dependencies=auth)
    def task_events(task_id: str):
        initial = task_or_404(task_id)

        def _payload(state: dict) -> str:
            data = {
                "task_id": state["task_id"],
                "status": state["status"],
                "phase": state.get("phase"),
                "percent": state.get("percent", 0),
                "current": state.get("current", 0),
                "total": state.get("total", 0),
                "rows_per_second": state.get("rows_per_second"),
                "eta_seconds": state.get("eta_seconds"),
                "cpu_percent": state.get("cpu_percent"),
                "governor_status": state.get("governor_status"),
                "rss_mib": state.get("rss_mib"),
                "disk_mb_per_s": state.get("disk_mb_per_s"),
                "active_workers": state.get("active_workers"),
                "audit_current": state.get("audit_current"),
                "audit_total": state.get("audit_total"),
            }
            return json.dumps(data, ensure_ascii=False)

        def stream():
            state = initial
            last_updated = state["updated_at"]
            event_name = "done" if state["status"] in TERMINAL else "progress"
            yield f"event: {event_name}\ndata: {_payload(state)}\n\n"
            while state["status"] not in TERMINAL:
                nxt = jobs.wait_for_update(task_id, last_updated, timeout=0.5)
                if nxt is None:
                    break
                state = nxt
                last_updated = state["updated_at"]
                event_name = "done" if state["status"] in TERMINAL else "progress"
                yield f"event: {event_name}\ndata: {_payload(state)}\n\n"

        return StreamingResponse(
            stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.get("/api/v1/tasks/{task_id}/quality/", dependencies=auth)
    def task_quality(task_id: str):
        state = task_or_404(task_id)
        if state["status"] != "SUCCESS":
            raise HTTPException(
                status_code=409, detail="Quality report is available after a successful export"
            )
        return state.get("quality", {"status": "not_checked"})

    @app.post("/api/v1/tasks/{task_id}/cancel/", dependencies=auth)
    def cancel(task_id: str):
        task_or_404(task_id)
        return jobs.cancel(task_id)

    @app.delete("/api/v1/tasks/{task_id}/", dependencies=auth)
    def delete_task(task_id: str):
        task_or_404(task_id)
        jobs.delete(task_id)
        return {"deleted": True}

    tickets_lock = threading.Lock()
    tickets: dict[str, tuple[str, str | None, float]] = {}

    def _prune_tickets(now: float) -> None:
        expired = [k for k, (_, _, exp) in tickets.items() if exp <= now]
        for k in expired:
            tickets.pop(k, None)
        while len(tickets) >= 256:
            oldest = next(iter(tickets))
            tickets.pop(oldest, None)

    @app.post("/api/v1/download-ticket/{task_id}/", dependencies=auth)
    def issue_download_ticket(task_id: str, name: str | None = None):
        state = task_or_404(task_id)
        if name is None:
            path = jobs.artifact(task_id)
            if path is None:
                raise HTTPException(status_code=409, detail="The export is not available")
        else:
            path = jobs.artifact_file(task_id, name)
            if path is None:
                raise HTTPException(status_code=404, detail="Export file not found")
        now = time.monotonic()
        ticket = secrets.token_urlsafe(32)
        with tickets_lock:
            _prune_tickets(now)
            tickets[ticket] = (task_id, name, now + 60.0)
        return {
            "ticket": ticket,
            "url": f"/api/v1/download-ticket/redeem/{ticket}/",
            "expires_in": 60,
            "filename": state["filename"] if name is None else path.name,
        }

    @app.get("/api/v1/download-ticket/redeem/{ticket}/")
    def redeem_download_ticket(ticket: str):
        now = time.monotonic()
        with tickets_lock:
            _prune_tickets(now)
            entry = tickets.pop(ticket, None)
        if entry is None:
            raise HTTPException(status_code=404, detail="Download ticket is invalid or expired")
        task_id, name, expires_at = entry
        if expires_at <= now:
            raise HTTPException(status_code=404, detail="Download ticket is invalid or expired")
        state = task_or_404(task_id)
        if name is None:
            path = jobs.artifact(task_id)
            if path is None:
                raise HTTPException(status_code=409, detail="The export is not available")
            return FileResponse(
                path,
                media_type="application/zip",
                filename=state["filename"],
                headers={"Cache-Control": "no-store"},
            )
        path = jobs.artifact_file(task_id, name)
        if path is None:
            raise HTTPException(status_code=404, detail="Export file not found")
        return FileResponse(
            path,
            media_type="application/octet-stream",
            filename=path.name,
            headers={"Cache-Control": "no-store"},
        )

    @app.get("/api/v1/download/{task_id}/", dependencies=auth)
    def download(task_id: str):
        state = task_or_404(task_id)
        path = jobs.artifact(task_id)
        if path is None:
            raise HTTPException(status_code=409, detail="The export is not available")
        return FileResponse(path, media_type="application/zip", filename=state["filename"])

    @app.get("/api/v1/files/{task_id}/{name}/", dependencies=auth)
    def download_file(task_id: str, name: str):
        task_or_404(task_id)
        path = jobs.artifact_file(task_id, name)
        if path is None:
            raise HTTPException(status_code=404, detail="Export file not found")
        return FileResponse(path, media_type="application/octet-stream", filename=path.name)

    @app.get("/api/v1/sources/", dependencies=auth)
    def sources():
        return documents.list()

    @app.post("/api/v1/sources/", status_code=201, dependencies=auth)
    def add_source(body: DocumentRequest):
        return documents.add(body.name, body.text)

    @app.delete("/api/v1/sources/{source_id}/", dependencies=auth)
    def delete_source(source_id: str):
        if not documents.delete(source_id):
            raise HTTPException(status_code=404, detail="Document not found")
        return {"deleted": True}

    @app.get("/api/v1/sources/search/", dependencies=auth)
    def search_sources(
        query: Annotated[str, Field(min_length=1, max_length=16000)],
        top_k: Annotated[int, Field(ge=1, le=20)] = 4,
    ):
        return documents.search(query, top_k=top_k)

    default_web = Path(__file__).resolve().parents[2] / ".cache" / "flutter-build" / "web"
    legacy_web = Path(__file__).resolve().parents[2] / "apps" / "zero_data" / "build" / "web"
    web = Path(
        os.environ.get("ZDG_WEB_DIR", default_web if default_web.is_dir() else legacy_web)
    )
    if web.is_dir():
        app.mount("/", StaticFiles(directory=web, html=True), name="flutter")
    return app


if __name__ == "__main__":
    import uvicorn

    host = os.environ.get("ZDG_HOST", "127.0.0.1")
    if host not in {"localhost", "127.0.0.1", "::1"} and not os.environ.get("ZDG_API_TOKEN"):
        raise SystemExit("Set ZDG_API_TOKEN before binding to a non-loopback address")
    uvicorn.run(
        "zero_data.server:create_app",
        factory=True,
        host=host,
        port=int(os.environ.get("ZDG_PORT", "8000")),
        proxy_headers=False,
    )
