"""Regressions for the C9a audit HIGH findings T-1, R-1 and T-3 (with F-6)."""

from __future__ import annotations

import asyncio
import subprocess
import sys
import threading
import time

import anyio
import pytest

from matrix_server.gateway.local_catalog import current_project_id
from matrix_server.gateway.ollama import MAX_BLOCKING_MODEL_CALLS, OllamaProvider
from matrix_server.gateway.virtual_keys import generate_virtual_key
from matrix_server.safety.evaluator import detect_pii_leak, redact_sensitive

# Each module is imported as the first one of a clean `matrix_server` (third-party stays cached).
_IMPORT_EACH = """
import importlib, pkgutil, sys, matrix_server
names = [m.name for m in pkgutil.walk_packages(matrix_server.__path__, 'matrix_server.')
         if '.migrations' not in m.name and not m.name.endswith('__main__')]
bad = []
for name in names:
    for loaded in [m for m in sys.modules if m.split('.')[0] == 'matrix_server']:
        del sys.modules[loaded]
    try:
        importlib.import_module(name)
    except Exception as exc:
        bad.append(f'{name}: {type(exc).__name__}: {exc}'[:160])
open(sys.argv[1], 'w').write(f'{len(names)}\\n' + '\\n'.join(bad))
"""


def test_every_module_imports_on_its_own(tmp_path):
    report = tmp_path / "imports.txt"
    out = subprocess.run(
        [sys.executable, "-c", _IMPORT_EACH, str(report)], capture_output=True, text=True, timeout=300, check=False
    )
    assert out.returncode == 0, out.stderr[-600:]
    count, *bad = report.read_text().splitlines()
    assert int(count) > 100 and bad == []


@pytest.mark.parametrize("call", ["complete", "embed"])
def test_slow_local_model_calls_leave_the_shared_thread_pool_free(monkeypatch, call):
    release, lock, running, peak = threading.Event(), threading.Lock(), [0], [0]

    def slow_post(self, url, payload, purpose, project_id):
        with lock:
            running[0] += 1
            peak[0] = max(peak[0], running[0])
        release.wait(10)
        with lock:
            running[0] -= 1
        return {
            "choices": [{"message": {"role": "assistant", "content": "ok"}}],
            "data": [{"index": 0, "embedding": [0.1, 0.2]}],
            "usage": {"prompt_tokens": 1},
        }

    monkeypatch.setattr(OllamaProvider, "_post_sync", slow_post)
    monkeypatch.setattr(OllamaProvider, "_base_url", lambda self: "http://model")

    async def scenario():
        provider = OllamaProvider()
        args = ([{"role": "user", "content": "q"}], "m") if call == "complete" else ("m", ["q"])
        tasks = []
        for i in range(60):  # four projects, so the per-project cap (R1) does not hide the global one
            token = current_project_id.set(f"p{i % 4}")
            tasks.append(asyncio.create_task(getattr(provider, call)(*args)))
            current_project_id.reset(token)
        deadline = time.monotonic() + 5
        while running[0] < MAX_BLOCKING_MODEL_CALLS and time.monotonic() < deadline:
            await asyncio.sleep(0.01)
        await asyncio.sleep(0.2)
        borrowed = anyio.to_thread.current_default_thread_limiter().borrowed_tokens
        release.set()
        await asyncio.gather(*tasks)
        return borrowed

    assert asyncio.run(scenario()) == 0
    assert peak[0] == MAX_BLOCKING_MODEL_CALLS


def test_virtual_keys_are_detected_and_masked():
    _, key = generate_virtual_key()
    assert detect_pii_leak(f"the key is {key} ok")
    assert key not in redact_sensitive(f"the key is {key} ok")
