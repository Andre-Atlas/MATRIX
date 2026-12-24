import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from matrix_sdk import system
from matrix_sdk.system import (
    IOREG_GPU_ARGV,
    IOREG_GPU_ARGV_TEXT,
    MB,
    SYSCTL_PRESSURE_ARGV,
    AppleSiliconBackend,
    NvmlBackend,
    PsutilBackend,
    SystemMonitor,
    default_backends,
    parse_ioreg_plist,
    parse_ioreg_text,
)

PSUTIL_KEYS = {"sys/cpu.percent", "sys/memory.used_mb", "sys/proc.rss_mb"}


class FakeNvml:
    """Mimics the pynvml calls the backend uses; GPU 1 does not report power."""

    NVML_TEMPERATURE_GPU = 0

    def __init__(self, count=2):
        self.count = count
        self.inited = self.shut = False

    def nvmlInit(self):
        self.inited = True

    def nvmlShutdown(self):
        self.shut = True

    def nvmlDeviceGetCount(self):
        return self.count

    def nvmlDeviceGetHandleByIndex(self, i):
        return i

    def nvmlDeviceGetUtilizationRates(self, h):
        return SimpleNamespace(gpu=50 + h, memory=10)

    def nvmlDeviceGetMemoryInfo(self, h):
        return SimpleNamespace(used=(h + 1) * 1024 * MB, total=16 * 1024 * MB)

    def nvmlDeviceGetTemperature(self, h, sensor):
        assert sensor == self.NVML_TEMPERATURE_GPU
        return 60 + h

    def nvmlDeviceGetPowerUsage(self, h):
        if h == 1:
            raise RuntimeError("NVML_ERROR_NOT_SUPPORTED")
        return 150_500  # mW


def test_psutil_backend_keys():
    sample = PsutilBackend().sample()
    assert PSUTIL_KEYS <= set(sample)
    assert all(k.startswith("sys/") for k in sample)
    assert sample["sys/memory.used_mb"] > 0 and sample["sys/proc.rss_mb"] > 0
    for key in ("sys/disk.read_mb", "sys/disk.write_mb", "sys/net.sent_mb", "sys/net.recv_mb"):
        if key in sample:  # some containers expose no counters
            assert sample[key] >= 0


def test_psutil_deltas_since_start():
    counters = {"disk": SimpleNamespace(read_bytes=10 * MB, write_bytes=0),
                "net": SimpleNamespace(bytes_sent=0, bytes_recv=5 * MB)}
    calls = []

    class FakePs:
        def Process(self):
            return SimpleNamespace(memory_info=lambda: SimpleNamespace(rss=200 * MB))

        def cpu_percent(self, interval):
            calls.append(interval)
            return 42.0

        def virtual_memory(self):
            return SimpleNamespace(used=1024 * MB)

        def disk_io_counters(self):
            return counters["disk"]

        def net_io_counters(self):
            return counters["net"]

    backend = PsutilBackend(FakePs())
    counters["disk"] = SimpleNamespace(read_bytes=13 * MB, write_bytes=2 * MB)
    counters["net"] = SimpleNamespace(bytes_sent=MB, bytes_recv=6 * MB)
    s = backend.sample()
    assert calls == [None, None]  # non-blocking delta mode, primed once at construction
    assert s == {"sys/cpu.percent": 42.0, "sys/memory.used_mb": 1024.0, "sys/disk.read_mb": 3.0,
                 "sys/disk.write_mb": 2.0, "sys/net.sent_mb": 1.0, "sys/net.recv_mb": 1.0,
                 "sys/proc.rss_mb": 200.0}


def test_nvml_per_gpu_keys():
    nvml = FakeNvml()
    backend = NvmlBackend.create(nvml)
    s = backend.sample()
    assert s["sys/gpu.0.utilization"] == 50 and s["sys/gpu.1.utilization"] == 51
    assert s["sys/gpu.0.memory_used_mb"] == 1024 and s["sys/gpu.1.memory_used_mb"] == 2048
    assert s["sys/gpu.0.temperature_c"] == 60 and s["sys/gpu.1.temperature_c"] == 61
    assert s["sys/gpu.0.power_w"] == 150.5 and "sys/gpu.1.power_w" not in s
    backend.close()
    assert nvml.inited and nvml.shut


def test_nvml_absent_is_silent(monkeypatch):
    monkeypatch.setitem(sys.modules, "pynvml", None)  # import raises ImportError
    assert NvmlBackend.create() is None
    assert NvmlBackend.create(FakeNvml(count=0)) is None

    class Broken(FakeNvml):
        def nvmlInit(self):
            raise OSError("NVML Shared Library Not Found")

    assert NvmlBackend.create(Broken()) is None
    assert any(isinstance(b, PsutilBackend) for b in default_backends())


def test_monitor_steps_are_whole_seconds_and_failures_skipped():
    now = [100.0]
    got = []

    class Bad:
        def sample(self):
            raise RuntimeError("x")

    nv = NvmlBackend(FakeNvml(count=1))
    mon = SystemMonitor(lambda m, step: got.append((step, m)), interval=10, backends=[Bad(), nv],
                        clock=lambda: now[0])
    mon.sample_once()
    now[0] = 112.7
    mon.sample_once()
    assert [s for s, _ in got] == [0, 12]
    assert "sys/gpu.0.utilization" in got[1][1]
    mon.stop()


def test_monitor_thread_runs_and_stops():
    got = []

    class B:
        def sample(self):
            return {"sys/cpu.percent": 1.0}

    mon = SystemMonitor(lambda m, s: got.append(m), interval=0.01, backends=[B()])
    mon.start()
    import time

    deadline = time.monotonic() + 2
    while not got and time.monotonic() < deadline:
        time.sleep(0.01)
    mon.stop()
    assert got and not mon._thread.is_alive()


# -- Apple Silicon ---------------------------------------------------------------------------------

IOREG_DIR = Path(__file__).parent / "fixtures" / "ioreg"


def ioreg(name):
    return (IOREG_DIR / name).read_text()


class FakeMacPs:
    def virtual_memory(self):
        return SimpleNamespace(total=24 * 1024 * MB, available=9 * 1024 * MB, percent=62.5, used=15 * 1024 * MB)

    def swap_memory(self):
        return SimpleNamespace(used=512 * MB)


class Runner:
    """Answers the exact argv the backend runs with recorded output; anything else fails like a missing tool."""

    def __init__(self, outputs):
        self.outputs = dict(outputs)
        self.calls = []

    def __call__(self, argv):
        self.calls.append(list(argv))
        out = self.outputs.get(tuple(argv))
        if isinstance(out, BaseException):
            raise out
        if out is None:
            raise FileNotFoundError(argv[0])
        return out


def mac_runner(**extra):
    outputs = {tuple(IOREG_GPU_ARGV): ioreg("agx_m_series.plist"), tuple(SYSCTL_PRESSURE_ARGV): "1\n"}
    outputs.update(extra)
    return Runner(outputs)


def test_parse_ioreg_plist_and_text_agree_on_shape():
    plist = parse_ioreg_plist(ioreg("agx_m_series.plist"))
    text = parse_ioreg_text(ioreg("agx_m_series.txt"))
    assert len(plist) == len(text) == 1
    assert plist[0]["model"] == text[0]["model"] == "Apple M5 Pro"
    assert plist[0]["gpu-core-count"] == text[0]["gpu-core-count"] == 20
    assert plist[0]["PerformanceStatistics"]["Device Utilization %"] == 87
    assert text[0]["PerformanceStatistics"]["Device Utilization %"] == 3
    assert parse_ioreg_plist(ioreg("no_gpu.plist")) == []
    assert parse_ioreg_text("") == []


def test_apple_backend_gpu_unified_memory_and_pressure():
    runner = mac_runner()
    backend = AppleSiliconBackend.create(runner, FakeMacPs(), check_platform=False)
    assert backend is not None and backend.name == "apple"
    assert backend.info == {"model": "Apple M5 Pro", "gpu_cores": 20, "gpus": 1}
    s = backend.sample()
    assert s["sys/gpu.0.utilization"] == 87
    assert s["sys/gpu.0.renderer_utilization"] == 85 and s["sys/gpu.0.tiler_utilization"] == 12
    assert s["sys/gpu.0.memory_used_mb"] == 4096 and s["sys/gpu.0.memory_alloc_mb"] == 6144
    assert s["sys/unified_memory.total_mb"] == 24 * 1024 and s["sys/unified_memory.available_mb"] == 9 * 1024
    assert s["sys/unified_memory.percent"] == 62.5 and s["sys/swap.used_mb"] == 512
    assert s["sys/unified_memory.pressure_level"] == 1
    assert all(k.startswith("sys/") for k in s)
    assert not any("sys/metal." in k for k in s)  # mlx.core not imported in this process
    # Only read-only tools, by absolute path, never sudo.
    for argv in runner.calls:
        assert argv[0] in (system.IOREG, system.SYSCTL) and "sudo" not in argv


def test_apple_backend_falls_back_to_plain_ioreg_output():
    runner = Runner({tuple(IOREG_GPU_ARGV): "not a plist", tuple(IOREG_GPU_ARGV_TEXT): ioreg("agx_m_series.txt")})
    backend = AppleSiliconBackend.create(runner, FakeMacPs(), check_platform=False)
    s = backend.sample()
    assert s["sys/gpu.0.utilization"] == 3 and s["sys/gpu.0.memory_used_mb"] == 2048
    # Text mode is remembered: later samples skip the `-a` call.
    assert [c for c in runner.calls if c == IOREG_GPU_ARGV] == [IOREG_GPU_ARGV]
    # sysctl failed once, so it is not asked again.
    assert "sys/unified_memory.pressure_level" not in s
    backend.sample()
    assert runner.calls.count(SYSCTL_PRESSURE_ARGV) == 1


def test_apple_backend_absent_when_no_gpu_or_no_ioreg_or_not_a_mac(monkeypatch):
    assert AppleSiliconBackend.create(Runner({tuple(IOREG_GPU_ARGV): ioreg("no_gpu.plist"),
                                              tuple(IOREG_GPU_ARGV_TEXT): ""}),
                                      FakeMacPs(), check_platform=False) is None
    assert AppleSiliconBackend.create(Runner({}), FakeMacPs(), check_platform=False) is None
    monkeypatch.setattr(system, "is_apple_silicon", lambda: False)
    called = Runner({tuple(IOREG_GPU_ARGV): ioreg("agx_m_series.plist")})
    assert AppleSiliconBackend.create(called) is None and called.calls == []


def test_apple_backend_metal_memory_only_when_mlx_is_loaded(monkeypatch):
    backend = AppleSiliconBackend.create(mac_runner(), FakeMacPs(), check_platform=False)
    fake_mx = SimpleNamespace(get_active_memory=lambda: 3 * 1024 * MB, get_peak_memory=lambda: 5 * 1024 * MB,
                              metal=SimpleNamespace(get_cache_memory=lambda: 256 * MB))
    monkeypatch.setitem(sys.modules, "mlx.core", fake_mx)
    s = backend.sample()
    assert s["sys/metal.active_mb"] == 3072 and s["sys/metal.peak_mb"] == 5120 and s["sys/metal.cache_mb"] == 256


def test_apple_backend_ioreg_failing_later_keeps_memory_metrics():
    runner = mac_runner()
    backend = AppleSiliconBackend.create(runner, FakeMacPs(), check_platform=False)
    runner.outputs[tuple(IOREG_GPU_ARGV)] = TimeoutError("ioreg")
    runner.outputs[tuple(IOREG_GPU_ARGV_TEXT)] = TimeoutError("ioreg")
    s = backend.sample()
    assert "sys/gpu.0.utilization" not in s and s["sys/unified_memory.percent"] == 62.5


@pytest.mark.parametrize(
    ("nvml", "apple", "expected"),
    [(True, True, "nvml"), (False, True, "apple"), (False, False, "none")],
)
def test_backend_is_picked_automatically(monkeypatch, nvml, apple, expected):
    make_apple = AppleSiliconBackend.create  # bound before patching
    monkeypatch.setattr(system.NvmlBackend, "create",
                        classmethod(lambda cls, nv=None: NvmlBackend(FakeNvml(count=1)) if nvml else None))
    monkeypatch.setattr(system.AppleSiliconBackend, "create", classmethod(
        lambda cls, *a, **k: make_apple(mac_runner(), FakeMacPs(), check_platform=False) if apple else None))
    mon = SystemMonitor(lambda m, s: None, backends=None)
    assert mon.gpu_backend == expected
    described = mon.describe()
    assert described["gpu_backend"] == expected and described["backends"][0] == "psutil"
    assert len(described["backends"]) == (1 if expected == "none" else 2)
    if expected == "apple":
        assert described["gpu"] == {"model": "Apple M5 Pro", "gpu_cores": 20, "gpus": 1}
    if expected == "nvml":
        assert described["gpu"] == {"gpus": 1}
    mon.stop()


def test_explicit_backends_without_names_report_none():
    class Custom:
        def sample(self):
            return {}

    mon = SystemMonitor(lambda m, s: None, backends=[Custom()])
    assert mon.gpu_backend == "none" and mon.describe()["backends"] == ["Custom"]


def test_real_ioreg_output_of_an_m5_pro_parses():
    """Real `ioreg` output recorded on the MacBook Pro M5 Pro (V1 do ciclo 9, AND-116), not the example numbers."""
    plist = parse_ioreg_plist(ioreg("agx_m5_pro.plist"))
    assert len(plist) == 1 and str(plist[0]["model"]).startswith("Apple M")
    assert isinstance(plist[0]["gpu-core-count"], int) and plist[0]["gpu-core-count"] > 0
    runner = Runner({tuple(IOREG_GPU_ARGV): ioreg("agx_m5_pro.plist"), tuple(SYSCTL_PRESSURE_ARGV): "1\n"})
    backend = AppleSiliconBackend.create(runner, FakeMacPs(), check_platform=False)
    assert backend is not None
    sample = backend.sample()
    assert 0 <= sample["sys/gpu.0.utilization"] <= 100 and sample["sys/gpu.0.memory_used_mb"] >= 0
