"""Zero-config resource detection, worker planning, 95–99% CPU governor and coordination."""

from __future__ import annotations

import math
import multiprocessing
import os
import resource
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any


def _cgroup_cpu_limit() -> int | None:
    try:
        quota, period = Path("/sys/fs/cgroup/cpu.max").read_text().split()
        if quota != "max":
            return max(1, math.ceil(int(quota) / int(period)))
    except (OSError, ValueError, ZeroDivisionError):
        pass
    try:
        quota = int(Path("/sys/fs/cgroup/cpu/cpu.cfs_quota_us").read_text().strip())
        period = int(Path("/sys/fs/cgroup/cpu/cpu.cfs_period_us").read_text().strip())
        if quota > 0 and period > 0:
            return max(1, math.ceil(quota / period))
    except (OSError, ValueError, ZeroDivisionError):
        pass
    return None


def cpu_capacity() -> int:
    """Affinity- and cgroup-aware logical CPU count."""
    if hasattr(os, "process_cpu_count"):
        capacity = os.process_cpu_count() or 1
    elif hasattr(os, "sched_getaffinity"):
        capacity = len(os.sched_getaffinity(0)) or 1
    else:
        capacity = os.cpu_count() or 1
    if (cg := _cgroup_cpu_limit()) is not None:
        capacity = min(capacity, cg)
    return max(1, capacity)


def physical_core_count(logical_fallback: int | None = None) -> int:
    """Detect physical CPU cores on Linux, falling back to logical CPU count."""
    fallback = logical_fallback if logical_fallback is not None else cpu_capacity()
    try:
        pairs: set[tuple[str, str]] = set()
        phys_id = "0"
        core_id = None
        for line in (
            Path("/proc/cpuinfo").read_text(encoding="utf-8", errors="ignore").splitlines()
        ):
            if not line.strip():
                if core_id is not None:
                    pairs.add((phys_id, core_id))
                phys_id = "0"
                core_id = None
                continue
            if ":" not in line:
                continue
            key, val = (p.strip() for p in line.split(":", 1))
            if key == "physical id":
                phys_id = val
            elif key == "core id":
                core_id = val
        if core_id is not None:
            pairs.add((phys_id, core_id))
        if pairs:
            return min(fallback, len(pairs)) if fallback else len(pairs)
    except OSError:
        pass
    try:
        topo: set[tuple[str, str]] = set()
        for cpu_dir in Path("/sys/devices/system/cpu").glob("cpu[0-9]*/topology"):
            pkg = (cpu_dir / "physical_package_id").read_text().strip()
            core = (cpu_dir / "core_id").read_text().strip()
            topo.add((pkg, core))
        if topo:
            return min(fallback, len(topo)) if fallback else len(topo)
    except OSError:
        pass
    return max(1, fallback)


def available_memory_bytes() -> int:
    """Read available host RAM from /proc/meminfo, bounded by cgroup v1/v2 limits."""
    mem_bytes = 4 * 1024**3
    try:
        info: dict[str, int] = {}
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            parts = line.split()
            if len(parts) >= 2 and parts[0].endswith(":"):
                info[parts[0][:-1]] = int(parts[1]) * 1024
        if "MemAvailable" in info:
            mem_bytes = info["MemAvailable"]
        elif "MemTotal" in info:
            mem_bytes = info["MemTotal"]
    except (OSError, ValueError):
        pass

    # cgroup v2
    try:
        raw_max = Path("/sys/fs/cgroup/memory.max").read_text().strip()
        if raw_max != "max":
            limit = int(raw_max)
            current = int(Path("/sys/fs/cgroup/memory.current").read_text().strip())
            mem_bytes = min(mem_bytes, max(0, limit - current))
    except (OSError, ValueError):
        pass

    # cgroup v1
    try:
        limit = int(Path("/sys/fs/cgroup/memory/memory.limit_in_bytes").read_text().strip())
        if limit < 1 << 60:
            usage = int(Path("/sys/fs/cgroup/memory/memory.usage_in_bytes").read_text().strip())
            mem_bytes = min(mem_bytes, max(0, limit - usage))
    except (OSError, ValueError):
        pass

    return max(256 * 1024 * 1024, mem_bytes)


def detect_resources() -> dict[str, int]:
    logical = cpu_capacity()
    physical = physical_core_count(logical)
    avail = available_memory_bytes()
    return {
        "logical_cpus": logical,
        "physical_cores": physical,
        "available_memory_bytes": avail,
        "available_memory_mib": avail // (1024 * 1024),
    }


def process_rss_mib() -> float:
    """Current resident set size in MiB."""
    try:
        for line in Path("/proc/self/status").read_text(encoding="utf-8").splitlines():
            if line.startswith("VmRSS:"):
                return round(int(line.split()[1]) / 1024, 2)
    except (OSError, ValueError):
        pass
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 2)


def recommend_workers(batch_memory_bytes: int = 64 * 1024 * 1024) -> int:
    """Compute optimal worker count bounded by CPU and RAM (>=20% or >=1 GiB OS reserve)."""
    resources = detect_resources()
    w_cpu = max(1, resources["logical_cpus"])
    avail = resources["available_memory_bytes"]
    reserve = max(int(avail * 0.20), 1024**3)
    worker_footprint = 160 * 1024 * 1024 + max(1, batch_memory_bytes)
    w_mem = max(1, max(0, avail - reserve) // worker_footprint)
    return max(1, min(64, w_cpu, w_mem))


def plan_workers(
    requested: int,
    work_chunks: int,
    *,
    total_rows: int = 0,
    procedural: bool = False,
    batch_memory_bytes: int = 64 * 1024 * 1024,
) -> int:
    """Determine effective worker count without spawning for tiny workloads."""
    chunks = max(1, work_chunks)
    if requested > 0:
        return max(1, min(requested, chunks))
    if (not procedural and total_rows < 50_000) or (procedural and total_rows < 200):
        return 1
    return max(1, min(recommend_workers(batch_memory_bytes), chunks))


def configure_worker_priority() -> None:
    """Lower worker scheduling priority on Linux so OS and UI stay responsive."""
    try:
        os.nice(10)
    except (OSError, AttributeError):
        pass
    if hasattr(os, "sched_setscheduler") and hasattr(os, "SCHED_BATCH"):
        try:
            os.sched_setscheduler(0, os.SCHED_BATCH, os.sched_param(0))
        except (OSError, PermissionError):
            pass


def _read_proc_stat() -> tuple[int, int] | None:
    try:
        line = Path("/proc/stat").read_text(encoding="utf-8").splitlines()[0]
        if not line.startswith("cpu "):
            return None
        fields = [int(v) for v in line.split()[1:]]
        idle = fields[3] + (fields[4] if len(fields) > 4 else 0)
        total = sum(fields)
        return total, idle
    except (OSError, ValueError, IndexError):
        return None


def _read_cgroup_cpu_usec() -> int | None:
    try:
        for line in Path("/sys/fs/cgroup/cpu.stat").read_text(encoding="utf-8").splitlines():
            if line.startswith("usage_usec "):
                return int(line.split()[1])
    except (OSError, ValueError):
        pass
    return None


class CPUGovernor:
    """Closed-loop PI controller keeping CPU utilization in the 95.0%–98.5% corridor."""

    TARGET_LOW = 95.0
    TARGET_HIGH = 98.5
    SETPOINT = 97.0
    MAX_YIELD = 0.45

    def __init__(self, interval: float = 0.1) -> None:
        self.interval = interval
        self.yield_ratio: Any = multiprocessing.Value("d", 0.0, lock=False)
        self._lock = threading.Lock()
        self._cpu_percent = 0.0
        self._status = "idle"
        self._integral = 0.0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._active = False
        self._cg_limit = _cgroup_cpu_limit()

    def step(self, cpu_percent: float) -> float:
        """Update PI controller for one measurement tick and return new yield_ratio."""
        ratio = float(self.yield_ratio.value)
        if cpu_percent > self.TARGET_HIGH:
            error = cpu_percent - self.SETPOINT
            self._integral = min(20.0, self._integral + error * self.interval)
            delta = 0.008 * error + 0.004 * self._integral
            ratio = min(self.MAX_YIELD, ratio + max(0.005, delta))
            status = "throttling"
        elif cpu_percent < self.TARGET_LOW:
            self._integral = max(0.0, self._integral * 0.7)
            ratio = max(0.0, ratio * 0.75 - 0.005)
            status = "ramping" if self._active else "idle"
        else:
            status = "target"
        self.yield_ratio.value = ratio
        with self._lock:
            self._cpu_percent = round(cpu_percent, 1)
            self._status = status
        return ratio

    def _run(self) -> None:
        prev_stat = _read_proc_stat()
        prev_cg = _read_cgroup_cpu_usec() if self._cg_limit else None
        prev_time = time.monotonic()
        while not self._stop.wait(self.interval):
            now = time.monotonic()
            dt = max(now - prev_time, 1e-3)
            prev_time = now
            cpu_pct = 0.0
            stat = _read_proc_stat()
            if stat is not None and prev_stat is not None:
                d_total = stat[0] - prev_stat[0]
                d_idle = stat[1] - prev_stat[1]
                if d_total > 0:
                    cpu_pct = 100.0 * (d_total - d_idle) / d_total
            prev_stat = stat
            if self._cg_limit:
                cg = _read_cgroup_cpu_usec()
                if cg is not None and prev_cg is not None:
                    cg_pct = 100.0 * (cg - prev_cg) / (dt * 1_000_000 * self._cg_limit)
                    cpu_pct = max(cpu_pct, min(100.0, cg_pct))
                prev_cg = cg
            self.step(cpu_pct)

    def start(self) -> None:
        with self._lock:
            self._active = True
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, name="cpu-governor", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        with self._lock:
            self._active = False
            thread = self._thread
            self._thread = None
        self._stop.set()
        if thread is not None:
            thread.join(timeout=1.0)
        self.yield_ratio.value = 0.0
        self._integral = 0.0
        with self._lock:
            self._status = "idle"

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "cpu_percent": self._cpu_percent,
                "yield_ratio": round(float(self.yield_ratio.value), 4),
                "status": self._status,
            }


class ResourceController:
    """Unified coordinator for jobs, benchmarks, ConfigAssistant and the CPU governor."""

    def __init__(self, *, on_heavy_start: Callable[[], None] | None = None) -> None:
        self.governor = CPUGovernor()
        self.heavy_slot = threading.BoundedSemaphore(1)
        self.assistant_slot = threading.BoundedSemaphore(1)
        self._lock = threading.Lock()
        self._active_jobs = 0
        self._on_heavy_start: list[Callable[[], None]] = (
            [on_heavy_start] if on_heavy_start is not None else []
        )

    def register_on_heavy_start(self, callback: Callable[[], None]) -> None:
        """Register a callback invoked whenever a heavy generation/benchmark job starts."""
        with self._lock:
            self._on_heavy_start.append(callback)

    def job_started(self) -> None:
        with self._lock:
            self._active_jobs += 1
            self.governor.start()
            callbacks = list(self._on_heavy_start)
        for callback in callbacks:
            try:
                callback()
            except Exception:
                pass

    def job_finished(self) -> None:
        with self._lock:
            self._active_jobs = max(0, self._active_jobs - 1)
            if self._active_jobs == 0:
                self.governor.stop()

    @property
    def active_jobs(self) -> int:
        with self._lock:
            return self._active_jobs
