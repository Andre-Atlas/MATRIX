"""System telemetry (`sys/*` metrics): psutil plus one GPU backend, picked automatically.

GPU backends, in order: NVML via `pynvml` (NVIDIA), then Apple Silicon (`ioreg` for the GPU, psutil and
`sysctl` for unified memory, MLX for Metal memory when the process already imported `mlx.core`), else none.
Nothing here needs `sudo` or installs anything.

The collector takes injectable backends, each exposing `sample() -> dict[str, float]` (keys already
carrying the `sys/` prefix), an optional `name` and an optional `close()`. A failing backend is skipped,
never raised.
"""

from __future__ import annotations

import contextlib
import logging
import platform
import plistlib
import re
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from typing import Any, Protocol

log = logging.getLogger("matrix_sdk.system")
MB = 1024 * 1024
GPU_BACKENDS = ("nvml", "apple")


class Backend(Protocol):
    def sample(self) -> dict[str, float]: ...


class PsutilBackend:
    """CPU % (delta since the previous sample), memory, disk/net I/O since start (MB) and process RSS."""

    name = "psutil"

    def __init__(self, psutil_module: Any = None) -> None:
        if psutil_module is None:
            import psutil as psutil_module
        self._ps = psutil_module
        self._proc = psutil_module.Process()
        psutil_module.cpu_percent(interval=None)  # primes the delta; the first call always returns 0.0
        self._disk0 = self._disk()
        self._net0 = self._net()

    def _disk(self):
        try:
            return self._ps.disk_io_counters()
        except Exception:  # noqa: BLE001 - unavailable in some containers
            return None

    def _net(self):
        try:
            return self._ps.net_io_counters()
        except Exception:  # noqa: BLE001
            return None

    def sample(self) -> dict[str, float]:
        out: dict[str, float] = {"sys/cpu.percent": float(self._ps.cpu_percent(interval=None))}
        out["sys/memory.used_mb"] = self._ps.virtual_memory().used / MB
        disk = self._disk()
        if disk is not None and self._disk0 is not None:
            out["sys/disk.read_mb"] = max(0, disk.read_bytes - self._disk0.read_bytes) / MB
            out["sys/disk.write_mb"] = max(0, disk.write_bytes - self._disk0.write_bytes) / MB
        net = self._net()
        if net is not None and self._net0 is not None:
            out["sys/net.sent_mb"] = max(0, net.bytes_sent - self._net0.bytes_sent) / MB
            out["sys/net.recv_mb"] = max(0, net.bytes_recv - self._net0.bytes_recv) / MB
        with contextlib.suppress(Exception):
            out["sys/proc.rss_mb"] = self._proc.memory_info().rss / MB
        return out


class NvmlBackend:
    """Per GPU: utilization %, memory used (MB), temperature (C), power (W)."""

    name = "nvml"

    def __init__(self, nvml: Any) -> None:
        self._nvml = nvml
        nvml.nvmlInit()
        self._handles = [nvml.nvmlDeviceGetHandleByIndex(i) for i in range(nvml.nvmlDeviceGetCount())]
        self.info: dict[str, Any] = {"gpus": len(self._handles)}

    @classmethod
    def create(cls, nvml: Any = None) -> NvmlBackend | None:
        """None when `pynvml` is missing, there is no driver, or no GPU."""
        try:
            if nvml is None:
                import pynvml as nvml
            backend = cls(nvml)
        except Exception:  # noqa: BLE001 - ImportError, NVMLError_LibraryNotFound, driver errors...
            return None
        if not backend._handles:
            backend.close()
            return None
        return backend

    def sample(self) -> dict[str, float]:
        nv = self._nvml
        out: dict[str, float] = {}
        for i, h in enumerate(self._handles):
            p = f"sys/gpu.{i}."
            readers: dict[str, Callable[[], float]] = {
                "utilization": lambda h=h: nv.nvmlDeviceGetUtilizationRates(h).gpu,
                "memory_used_mb": lambda h=h: nv.nvmlDeviceGetMemoryInfo(h).used / MB,
                "temperature_c": lambda h=h: nv.nvmlDeviceGetTemperature(h, getattr(nv, "NVML_TEMPERATURE_GPU", 0)),
                "power_w": lambda h=h: nv.nvmlDeviceGetPowerUsage(h) / 1000.0,  # mW
            }
            for name, read in readers.items():
                with contextlib.suppress(Exception):
                    out[p + name] = float(read())
        return out

    def close(self) -> None:
        with contextlib.suppress(Exception):
            self._nvml.nvmlShutdown()


# -- Apple Silicon ---------------------------------------------------------------------------------

IOREG = "/usr/sbin/ioreg"
SYSCTL = "/usr/sbin/sysctl"
# One entry per GPU (on Apple Silicon: the single AGXAccelerator), its own properties only, as an XML plist.
IOREG_GPU_ARGV = [IOREG, "-r", "-d", "1", "-w", "0", "-c", "IOAccelerator", "-a"]
IOREG_GPU_ARGV_TEXT = IOREG_GPU_ARGV[:-1]
SYSCTL_PRESSURE_ARGV = [SYSCTL, "-n", "kern.memorystatus_vm_pressure_level"]
# `PerformanceStatistics` key -> metric suffix under `sys/gpu.<i>.`, and the divisor (bytes -> MB).
_IOREG_STATS: dict[str, tuple[str, float]] = {
    "Device Utilization %": ("utilization", 1.0),
    "Renderer Utilization %": ("renderer_utilization", 1.0),
    "Tiler Utilization %": ("tiler_utilization", 1.0),
    "In use system memory": ("memory_used_mb", MB),
    "Alloc system memory": ("memory_alloc_mb", MB),
}
_TEXT_ENTRY = re.compile(r"^[\s|]*\+-o ", re.MULTILINE)
_TEXT_PERF = re.compile(r'"PerformanceStatistics"\s*=\s*\{([^}]*)\}')
_TEXT_PAIR = re.compile(r'"([^"]+)"\s*=\s*(-?\d+(?:\.\d+)?)')
_TEXT_MODEL = re.compile(r'"model"\s*=\s*"([^"]*)"')
_TEXT_CORES = re.compile(r'"gpu-core-count"\s*=\s*(\d+)')

Runner = Callable[[list[str]], str]


def run_command(argv: list[str], timeout: float = 2.0) -> str:
    """stdout of a short, read-only command; raises on a missing binary, non-zero exit or timeout."""
    return subprocess.run(argv, capture_output=True, text=True, timeout=timeout, check=True).stdout


def is_apple_silicon() -> bool:
    return sys.platform == "darwin" and platform.machine() == "arm64"


def parse_ioreg_plist(output: str) -> list[dict[str, Any]]:
    """`ioreg -a` output -> one dict per accelerator that reports `PerformanceStatistics`."""
    data = plistlib.loads(output.encode())
    entries = data if isinstance(data, list) else [data]
    return [e for e in entries if isinstance(e, dict) and isinstance(e.get("PerformanceStatistics"), dict)]


def parse_ioreg_text(output: str) -> list[dict[str, Any]]:
    """Plain `ioreg -w 0` output -> same shape as `parse_ioreg_plist` (fallback when `-a` is not usable)."""
    entries: list[dict[str, Any]] = []
    for block in _TEXT_ENTRY.split(output):
        perf = _TEXT_PERF.search(block)
        if perf is None:
            continue
        entry: dict[str, Any] = {"PerformanceStatistics": {k: float(v) for k, v in _TEXT_PAIR.findall(perf.group(1))}}
        if (m := _TEXT_MODEL.search(block)) is not None:
            entry["model"] = m.group(1)
        if (m := _TEXT_CORES.search(block)) is not None:
            entry["gpu-core-count"] = int(m.group(1))
        entries.append(entry)
    return entries


def _text(value: Any) -> str | None:
    if isinstance(value, bytes):
        value = value.rstrip(b"\0").decode(errors="replace")
    return value.strip() or None if isinstance(value, str) else None


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


class AppleSiliconBackend:
    """Apple Silicon GPU and unified memory, no `sudo`.

    Per GPU (`ioreg`, IOAccelerator `PerformanceStatistics`): `sys/gpu.<i>.utilization` (device %),
    `renderer_utilization`, `tiler_utilization`, `memory_used_mb` (in use) and `memory_alloc_mb`.
    Unified memory (psutil): `sys/unified_memory.total_mb`, `available_mb`, `percent`, `sys/swap.used_mb`,
    and `sys/unified_memory.pressure_level` from `sysctl` (1 normal, 2 warning, 4 critical).
    Metal (only when this process already imported `mlx.core`): `sys/metal.active_mb`, `peak_mb`, `cache_mb`.
    """

    name = "apple"

    def __init__(self, runner: Runner = run_command, psutil_module: Any = None) -> None:
        self._run = runner
        self._ps = psutil_module
        self._text_mode = False
        self._pressure = True
        self.info: dict[str, Any] = {}

    @classmethod
    def create(
        cls, runner: Runner | None = None, psutil_module: Any = None, *, check_platform: bool = True,
    ) -> AppleSiliconBackend | None:
        """None off Apple Silicon, or when `ioreg` is missing or shows no GPU with statistics."""
        if check_platform and not is_apple_silicon():
            return None
        if psutil_module is None:
            try:
                import psutil as psutil_module
            except Exception:  # noqa: BLE001
                psutil_module = None
        backend = cls(runner or run_command, psutil_module)
        entries = backend._gpus()
        if not entries:
            return None
        first = entries[0]
        backend.info = {k: v for k, v in {
            "model": _text(first.get("model")),
            "gpu_cores": _number(first.get("gpu-core-count")),
            "gpus": len(entries),
        }.items() if v is not None}
        if "gpu_cores" in backend.info:
            backend.info["gpu_cores"] = int(backend.info["gpu_cores"])
        return backend

    def _gpus(self) -> list[dict[str, Any]]:
        if not self._text_mode:
            try:
                return parse_ioreg_plist(self._run(IOREG_GPU_ARGV))
            except Exception:
                log.debug("ioreg -a unusable, trying plain output", exc_info=True)
                self._text_mode = True
        try:
            return parse_ioreg_text(self._run(IOREG_GPU_ARGV_TEXT))
        except Exception:
            log.debug("ioreg unusable", exc_info=True)
            return []

    def _gpu_sample(self) -> dict[str, float]:
        out: dict[str, float] = {}
        for i, entry in enumerate(self._gpus()):
            stats = entry["PerformanceStatistics"]
            for key, (suffix, div) in _IOREG_STATS.items():
                value = _number(stats.get(key))
                if value is not None:
                    out[f"sys/gpu.{i}.{suffix}"] = value / div
        return out

    def _memory_sample(self) -> dict[str, float]:
        out: dict[str, float] = {}
        if self._ps is not None:
            with contextlib.suppress(Exception):
                vm = self._ps.virtual_memory()
                out["sys/unified_memory.total_mb"] = vm.total / MB
                out["sys/unified_memory.available_mb"] = vm.available / MB
                out["sys/unified_memory.percent"] = float(vm.percent)
            with contextlib.suppress(Exception):
                out["sys/swap.used_mb"] = self._ps.swap_memory().used / MB
        if self._pressure:
            try:
                out["sys/unified_memory.pressure_level"] = float(int(self._run(SYSCTL_PRESSURE_ARGV).strip()))
            except Exception:  # noqa: BLE001 - not exposed on this macOS: stop asking
                self._pressure = False
        return out

    @staticmethod
    def _metal_sample() -> dict[str, float]:
        mx = sys.modules.get("mlx.core")  # never imported here: only a process already using MLX has Metal memory
        if mx is None:
            return {}
        out: dict[str, float] = {}
        metal = getattr(mx, "metal", None)
        for suffix, fn in (("active_mb", "get_active_memory"), ("peak_mb", "get_peak_memory"),
                           ("cache_mb", "get_cache_memory")):
            getter = getattr(mx, fn, None) or getattr(metal, fn, None)
            if getter is None:
                continue
            with contextlib.suppress(Exception):
                out[f"sys/metal.{suffix}"] = float(getter()) / MB
        return out

    def sample(self) -> dict[str, float]:
        return {**self._gpu_sample(), **self._memory_sample(), **self._metal_sample()}


def select_gpu_backend() -> Any | None:
    """NVML when an NVIDIA GPU answers, else Apple Silicon when `ioreg` shows the GPU, else None."""
    gpu: Any | None = NvmlBackend.create()
    if gpu is None:
        gpu = AppleSiliconBackend.create()
    return gpu


def default_backends() -> list[Any]:
    backends: list[Any] = []
    try:
        backends.append(PsutilBackend())
    except Exception:
        log.debug("psutil telemetry unavailable", exc_info=True)
    gpu = select_gpu_backend()
    if gpu is not None:
        backends.append(gpu)
    return backends


def backend_name(backend: Any) -> str:
    return str(getattr(backend, "name", None) or type(backend).__name__)


class SystemMonitor:
    """Samples every `interval` seconds on a daemon thread; step = whole seconds since start."""

    def __init__(
        self,
        sink: Callable[[dict[str, float], int], None],
        interval: float = 10.0,
        backends: list[Any] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._sink = sink
        self.interval = interval
        self._backends = default_backends() if backends is None else list(backends)
        self._clock = clock
        self._t0 = clock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def gpu_backend(self) -> str:
        """`nvml`, `apple` or `none`: which GPU backend this monitor samples."""
        for backend in self._backends:
            if backend_name(backend) in GPU_BACKENDS:
                return backend_name(backend)
        return "none"

    def describe(self) -> dict[str, Any]:
        """What the run records about its telemetry (no metric values)."""
        out: dict[str, Any] = {"gpu_backend": self.gpu_backend,
                               "backends": [backend_name(b) for b in self._backends],
                               "interval_s": self.interval}
        for backend in self._backends:
            info = getattr(backend, "info", None)
            if backend_name(backend) == out["gpu_backend"] and isinstance(info, dict) and info:
                out["gpu"] = dict(info)
        return out

    def sample_once(self) -> dict[str, float]:
        metrics: dict[str, float] = {}
        for backend in self._backends:
            try:
                metrics.update(backend.sample())
            except Exception:
                log.debug("telemetry backend %r failed", backend, exc_info=True)
        if metrics:
            self._sink(metrics, int(self._clock() - self._t0))
        return metrics

    def _loop(self) -> None:
        while not self._stop.wait(self.interval):
            self.sample_once()

    def start(self) -> None:
        if self._thread is None and self._backends:
            self._thread = threading.Thread(target=self._loop, daemon=True, name="matrix-system-metrics")
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(2.0)
        for backend in self._backends:
            close = getattr(backend, "close", None)
            if close is not None:
                close()
