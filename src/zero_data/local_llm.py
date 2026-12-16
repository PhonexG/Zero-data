"""On-demand ultra-quantized local LLM runner (Bonsai-8B default) and FastAPI router."""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from zero_data.ai import ConfigAssistant, DocumentStore, ModelError
from zero_data.resources import ResourceController, physical_core_count

DEFAULT_PRESET = "bonsai-8b"
DEFAULT_CTX_SIZE = 4096
DEFAULT_IDLE_TIMEOUT = 300.0
LOCAL_LLM_NICE = 15

PRISM_BUILD_HINT = (
    "Bonsai 1-bit models (Q1_0_g128) require the PrismML llama.cpp fork:\n"
    "  git clone https://github.com/PrismML-Eng/llama.cpp prism-llama.cpp\n"
    "  cmake -S prism-llama.cpp -B prism-llama.cpp/build -DCMAKE_BUILD_TYPE=Release\n"
    "  cmake --build prism-llama.cpp/build --target llama-server -j\n"
    "  export ZDG_LLAMA_SERVER=$PWD/prism-llama.cpp/build/bin/llama-server"
)

LOCAL_LLM_PRESETS: dict[str, dict[str, Any]] = {
    "bonsai-8b": {
        "id": "bonsai-8b",
        "label": "Bonsai-8B (1-bit Q1_0_g128, ~1.1 GB)",
        "description": (
            "Default ultra-quantized 1-bit 8B assistant (~1.1 GB file, ~1.4 GB active RAM). "
            "Requires Q1_0_g128-enabled llama-server (PrismML fork)."
        ),
        "repo": "prism-ml/Bonsai-8B-gguf",
        "filename": "Bonsai-8B.gguf",
        "download_url": "https://huggingface.co/prism-ml/Bonsai-8B-gguf/resolve/main/Bonsai-8B.gguf",
        "quantization": "Q1_0_g128",
        "approx_size_mb": 1150,
        "ctx_size": DEFAULT_CTX_SIZE,
        "cache_type_k": "q4_0",
        "cache_type_v": "q4_0",
        "requires_prism_fork": True,
    },
    "bonsai-4b": {
        "id": "bonsai-4b",
        "label": "Bonsai-4B (1-bit Q1_0_g128, ~560 MB)",
        "description": (
            "Ultra-compact 1-bit 4B assistant for low-RAM systems (~560 MB file). "
            "Requires Q1_0_g128-enabled llama-server (PrismML fork)."
        ),
        "repo": "prism-ml/Bonsai-4B-gguf",
        "filename": "Bonsai-4B.gguf",
        "download_url": "https://huggingface.co/prism-ml/Bonsai-4B-gguf/resolve/main/Bonsai-4B.gguf",
        "quantization": "Q1_0_g128",
        "approx_size_mb": 560,
        "ctx_size": DEFAULT_CTX_SIZE,
        "cache_type_k": "q4_0",
        "cache_type_v": "q4_0",
        "requires_prism_fork": True,
    },
    "qwen-3b": {
        "id": "qwen-3b",
        "label": "Qwen2.5-Coder-3B (Q4_K_M, ~1.9 GB)",
        "description": (
            "Fast JSON/code specialist compatible with standard upstream llama-server."
        ),
        "repo": "Qwen/Qwen2.5-Coder-3B-Instruct-GGUF",
        "filename": "qwen2.5-coder-3b-instruct-q4_k_m.gguf",
        "download_url": (
            "https://huggingface.co/Qwen/Qwen2.5-Coder-3B-Instruct-GGUF/resolve/main/"
            "qwen2.5-coder-3b-instruct-q4_k_m.gguf"
        ),
        "quantization": "Q4_K_M",
        "approx_size_mb": 1930,
        "ctx_size": DEFAULT_CTX_SIZE,
        "cache_type_k": "q8_0",
        "cache_type_v": "q8_0",
        "requires_prism_fork": False,
    },
    "qwen3-4b": {
        "id": "qwen3-4b",
        "label": "Qwen3-4B (Q4_K_M, ~2.5 GB)",
        "description": (
            "Strong EN/UK schema planner compatible with standard upstream llama-server "
            "(IQ4_XS ~2.1 GB also supported)."
        ),
        "repo": "Qwen/Qwen3-4B-GGUF",
        "filename": "Qwen3-4B-Q4_K_M.gguf",
        "download_url": (
            "https://huggingface.co/Qwen/Qwen3-4B-GGUF/resolve/main/Qwen3-4B-Q4_K_M.gguf"
        ),
        "quantization": "Q4_K_M",
        "approx_size_mb": 2500,
        "ctx_size": DEFAULT_CTX_SIZE,
        "cache_type_k": "q8_0",
        "cache_type_v": "q8_0",
        "requires_prism_fork": False,
    },
}


def compute_thread_cap() -> int:
    """Cap local LLM CPU threads so desktop UI and host stay snappy."""
    return min(4, max(1, physical_core_count() // 2))


def _pick_free_loopback_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _lower_process_priority() -> None:
    """Lower llama-server scheduling priority so Zero-Data exports & UI stay responsive."""
    try:
        os.nice(LOCAL_LLM_NICE)
    except (OSError, AttributeError):
        pass


def _probe_http_ready(port: int, timeout: float = 0.5) -> bool:
    for path in ("/health", "/v1/models"):
        req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method="GET")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                if 200 <= resp.status < 300:
                    return True
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError):
            continue
    return False


class LocalLLMManager:
    """Zero-idle, low-load on-demand manager for local llama-server GGUF models."""

    def __init__(
        self,
        root: Path,
        *,
        idle_timeout: float | None = None,
        gpu_layers: int | None = None,
        threads: int | None = None,
    ) -> None:
        self.root = Path(root).resolve()
        self.models_dir = self.root / "models"
        self.config_path = self.root / "local_llm.json"
        raw_idle = (
            idle_timeout
            if idle_timeout is not None
            else float(os.environ.get("ZDG_LOCAL_LLM_IDLE_SEC", str(int(DEFAULT_IDLE_TIMEOUT))))
        )
        self.idle_timeout = max(0.0, float(raw_idle))
        raw_ngl = (
            gpu_layers
            if gpu_layers is not None
            else int(os.environ.get("ZDG_LOCAL_LLM_GPU_LAYERS", "0"))
        )
        self.gpu_layers = max(0, int(raw_ngl))
        self.threads = (
            max(1, min(4, int(threads))) if threads is not None else compute_thread_cap()
        )

        self._lock = threading.RLock()
        self._proc: subprocess.Popen[bytes] | None = None
        self._port: int | None = None
        self._active_preset: str = self._load_saved_preset()
        self._last_used: float = 0.0
        self._idle_timer: threading.Timer | None = None

    def _load_saved_preset(self) -> str:
        try:
            data = json.loads(self.config_path.read_text(encoding="utf-8"))
            preset = data.get("preset")
            if isinstance(preset, str) and preset in LOCAL_LLM_PRESETS:
                return preset
        except (OSError, ValueError, TypeError):
            pass
        return DEFAULT_PRESET

    def _save_preset(self, preset_id: str) -> None:
        try:
            self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
            payload = {
                "preset": preset_id,
                "model_file": str(self.model_path(preset_id)),
                "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            }
            tmp = self.root / ".local_llm.json.tmp"
            tmp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
            tmp.chmod(0o600)
            tmp.replace(self.config_path)
        except OSError:
            pass

    @property
    def active_preset(self) -> str:
        with self._lock:
            return self._active_preset

    @property
    def is_running(self) -> bool:
        with self._lock:
            return (
                self._proc is not None and self._proc.poll() is None and self._port is not None
            )

    @property
    def base_url(self) -> str | None:
        with self._lock:
            if self.is_running and self._port is not None:
                return f"http://127.0.0.1:{self._port}/v1"
            return None

    def find_binary(self) -> Path | None:
        env_bin = os.environ.get("ZDG_LLAMA_SERVER", "").strip()
        if env_bin:
            candidate = Path(env_bin).expanduser()
            if candidate.is_file() and os.access(candidate, os.X_OK):
                return candidate
        which_bin = shutil.which("llama-server")
        if which_bin:
            return Path(which_bin)
        local_bin = self.root / "bin" / "llama-server"
        if local_bin.is_file() and os.access(local_bin, os.X_OK):
            return local_bin
        return None

    def model_path(self, preset_id: str) -> Path:
        if preset_id not in LOCAL_LLM_PRESETS:
            raise ValueError(
                f"Unknown local LLM preset '{preset_id}'. "
                f"Choose from: {', '.join(LOCAL_LLM_PRESETS)}"
            )
        return self.models_dir / LOCAL_LLM_PRESETS[preset_id]["filename"]

    def is_model_installed(self, preset_id: str) -> bool:
        path = self.model_path(preset_id)
        try:
            return path.is_file() and path.stat().st_size > 0
        except OSError:
            return False

    def build_command(
        self,
        preset_id: str,
        port: int,
        *,
        binary: Path,
        model_path: Path,
    ) -> list[str]:
        preset = LOCAL_LLM_PRESETS[preset_id]
        return [
            str(binary),
            "-m",
            str(model_path),
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--alias",
            preset_id,
            "--threads",
            str(self.threads),
            "--ctx-size",
            str(preset["ctx_size"]),
            "--cache-type-k",
            str(preset["cache_type_k"]),
            "--cache-type-v",
            str(preset["cache_type_v"]),
            "-ngl",
            str(self.gpu_layers),
        ]

    def _cancel_idle_timer_locked(self) -> None:
        if self._idle_timer is not None:
            self._idle_timer.cancel()
            self._idle_timer = None

    def _schedule_idle_unload_locked(self) -> None:
        self._cancel_idle_timer_locked()
        if self.idle_timeout <= 0 or not self.is_running:
            return
        timer = threading.Timer(self.idle_timeout, self._on_idle_timeout)
        timer.daemon = True
        timer.name = "local-llm-idle"
        self._idle_timer = timer
        timer.start()

    def _on_idle_timeout(self) -> None:
        with self._lock:
            if not self.is_running:
                return
            elapsed = time.monotonic() - self._last_used
            if elapsed + 0.05 < self.idle_timeout:
                self._schedule_idle_unload_locked()
                return
            self._stop_locked()

    def touch(self) -> None:
        with self._lock:
            self._last_used = time.monotonic()
            if self.is_running:
                self._schedule_idle_unload_locked()

    def _stop_locked(self) -> bool:
        self._cancel_idle_timer_locked()
        proc = self._proc
        self._proc = None
        self._port = None
        if proc is None:
            return False
        was_alive = proc.poll() is None
        if was_alive:
            try:
                proc.terminate()
                proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                try:
                    proc.kill()
                    proc.wait(timeout=2.0)
                except OSError:
                    pass
            except OSError:
                pass
        if proc.stderr is not None:
            try:
                proc.stderr.close()
            except OSError:
                pass
        return was_alive

    def stop(self) -> dict[str, Any]:
        with self._lock:
            self._stop_locked()
            return self.status()

    def yield_for_heavy_job(self) -> bool:
        """Immediately unload llama-server so heavy dataset exports get 100% CPU & RAM."""
        with self._lock:
            return self._stop_locked()

    def close(self) -> None:
        with self._lock:
            self._stop_locked()

    def start(self, preset: str | None = None, *, wait_ready: float = 30.0) -> dict[str, Any]:
        preset_id = preset or self._active_preset or DEFAULT_PRESET
        if preset_id not in LOCAL_LLM_PRESETS:
            raise ValueError(
                f"Unknown local LLM preset '{preset_id}'. "
                f"Choose from: {', '.join(LOCAL_LLM_PRESETS)}"
            )
        spec = LOCAL_LLM_PRESETS[preset_id]
        with self._lock:
            if self.is_running and self._active_preset == preset_id:
                self.touch()
                return self.status()
            if self.is_running:
                self._stop_locked()

            binary = self.find_binary()
            if binary is None:
                hint = (
                    PRISM_BUILD_HINT
                    if spec["requires_prism_fork"]
                    else ("Install llama.cpp (llama-server) on PATH or set ZDG_LLAMA_SERVER.")
                )
                raise ModelError(
                    f"llama-server binary not found for '{preset_id}'. "
                    f"Run `./zero-data ai-setup {preset_id}` for setup instructions. {hint}"
                )

            mpath = self.model_path(preset_id)
            if not self.is_model_installed(preset_id):
                raise ModelError(
                    f"Model file missing for '{preset_id}' at {mpath}. "
                    f"Download it with: ./zero-data ai-setup {preset_id}"
                )

            port = _pick_free_loopback_port()
            cmd = self.build_command(preset_id, port, binary=binary, model_path=mpath)
            preexec = _lower_process_priority if os.name == "posix" else None
            try:
                proc = subprocess.Popen(
                    cmd,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                    close_fds=True,
                    preexec_fn=preexec,
                )
            except OSError as exc:
                raise ModelError(f"Failed to launch llama-server: {exc}") from None

            self._proc = proc
            self._port = port
            self._active_preset = preset_id
            self._last_used = time.monotonic()

        # Wait outside lock? Keep quick polling loop while checking exit status.
        deadline = time.monotonic() + max(1.0, wait_ready)
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                stderr_snippet = ""
                if proc.stderr is not None:
                    try:
                        stderr_snippet = proc.stderr.read(2048).decode(
                            "utf-8", errors="replace"
                        )
                    except OSError:
                        pass
                with self._lock:
                    if self._proc is proc:
                        self._stop_locked()
                extra = ""
                if spec["requires_prism_fork"] and (
                    "Q1_0" in stderr_snippet
                    or "unknown" in stderr_snippet.lower()
                    or "unsupported" in stderr_snippet.lower()
                ):
                    extra = f" {PRISM_BUILD_HINT}"
                raise ModelError(
                    f"llama-server exited early (code {proc.returncode}) while loading "
                    f"'{preset_id}'.{extra}"
                )
            if _probe_http_ready(port, timeout=0.4):
                with self._lock:
                    if self._proc is proc:
                        self._last_used = time.monotonic()
                        self._save_preset(preset_id)
                        self._schedule_idle_unload_locked()
                        return self.status()
                    break
            time.sleep(0.15)

        with self._lock:
            if self._proc is proc:
                self._stop_locked()
        raise ModelError(f"Timed out waiting for local llama-server ('{preset_id}') to start")

    def ensure_running(self, preset: str | None = None) -> tuple[str, str]:
        """Start local LLM on demand if needed and return (base_url, model_name)."""
        with self._lock:
            if self.is_running and (preset is None or preset == self._active_preset):
                self.touch()
                assert self._port is not None
                return f"http://127.0.0.1:{self._port}/v1", self._active_preset
        info = self.start(preset)
        return str(info["base_url"]), str(info["active_preset"])

    def resolve_assistant(
        self,
        store: DocumentStore | None = None,
        *,
        auto_start: bool = False,
    ) -> ConfigAssistant:
        """Return a ConfigAssistant using env config if set, else the local llama-server."""
        explicit = ConfigAssistant(store=store)
        if explicit.configured:
            return explicit
        with self._lock:
            if self.is_running and self._port is not None:
                self.touch()
                return ConfigAssistant(
                    store=store,
                    base_url=f"http://127.0.0.1:{self._port}/v1",
                    model=self._active_preset,
                )
        if auto_start and self.find_binary() and self.is_model_installed(self._active_preset):
            url, model_name = self.ensure_running(self._active_preset)
            return ConfigAssistant(store=store, base_url=url, model=model_name)
        return explicit

    def status(self) -> dict[str, Any]:
        with self._lock:
            running = self.is_running
            binary = self.find_binary()
            installed: list[str] = []
            presets_view: list[dict[str, Any]] = []
            for pid, spec in LOCAL_LLM_PRESETS.items():
                has_model = self.is_model_installed(pid)
                if has_model:
                    installed.append(pid)
                presets_view.append(
                    {
                        "id": spec["id"],
                        "label": spec["label"],
                        "description": spec["description"],
                        "repo": spec["repo"],
                        "filename": spec["filename"],
                        "quantization": spec["quantization"],
                        "approx_size_mb": spec["approx_size_mb"],
                        "requires_prism_fork": spec["requires_prism_fork"],
                        "cache_type_k": spec["cache_type_k"],
                        "cache_type_v": spec["cache_type_v"],
                        "installed": has_model,
                        "active": pid == self._active_preset,
                    }
                )
            idle_remaining = (
                max(0.0, round(self.idle_timeout - (time.monotonic() - self._last_used), 1))
                if running and self.idle_timeout > 0
                else None
            )
            return {
                "default_preset": DEFAULT_PRESET,
                "active_preset": self._active_preset,
                "running": running,
                "base_url": f"http://127.0.0.1:{self._port}/v1" if running else None,
                "pid": self._proc.pid if running and self._proc is not None else None,
                "binary_available": binary is not None,
                "binary_path": str(binary) if binary is not None else None,
                "models_dir": str(self.models_dir),
                "installed_models": installed,
                "presets": presets_view,
                "limits": {
                    "threads": self.threads,
                    "ctx_size": DEFAULT_CTX_SIZE,
                    "gpu_layers": self.gpu_layers,
                    "idle_timeout_sec": self.idle_timeout,
                    "idle_remaining_sec": idle_remaining,
                    "nice": LOCAL_LLM_NICE,
                },
                "setup_hint": f"./zero-data ai-setup {self._active_preset}",
            }


class _LocalModelStartRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    preset: str = Field(default=DEFAULT_PRESET, min_length=1, max_length=64)


class _ExpandPhrasingsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    intent: str = Field(min_length=1, max_length=2000)
    examples: list[str] = Field(min_length=1, max_length=50)
    language: str = Field(default="en", min_length=2, max_length=32)
    count: int = Field(default=20, ge=1, le=100)


def create_local_llm_router(
    manager: LocalLLMManager,
    documents: DocumentStore,
    controller: ResourceController,
    auth: list,
) -> APIRouter:
    """Create FastAPI router for local LLM lifecycle and rule-level phrasing distillation."""
    router = APIRouter()

    @router.get("/api/v1/ai/local/status/", dependencies=auth)
    def local_ai_status():
        return manager.status()

    @router.post("/api/v1/ai/local/start/", dependencies=auth)
    def local_ai_start(body: _LocalModelStartRequest | None = None):
        preset = body.preset if body is not None else manager.active_preset
        if preset not in LOCAL_LLM_PRESETS:
            raise ValueError(
                f"Unknown local LLM preset '{preset}'. "
                f"Choose from: {', '.join(LOCAL_LLM_PRESETS)}"
            )
        return manager.start(preset)

    @router.post("/api/v1/ai/local/stop/", dependencies=auth)
    def local_ai_stop():
        return manager.stop()

    @router.post("/api/v1/ai/expand-phrasings/", dependencies=auth)
    def expand_phrasings_endpoint(body: _ExpandPhrasingsRequest):
        if not controller.assistant_slot.acquire(blocking=False):
            raise HTTPException(status_code=429, detail="Schema assistant is already running")
        try:
            assistant = manager.resolve_assistant(documents, auto_start=True)
            phrasings = assistant.expand_phrasings(
                body.intent,
                body.examples,
                language=body.language,
                count=body.count,
            )
            return {
                "phrasings": phrasings,
                "count": len(phrasings),
                "language": body.language,
            }
        finally:
            controller.assistant_slot.release()

    return router
