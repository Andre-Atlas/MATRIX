"""R5 / audit T-14: skip reasons stay coherent with `scripts/check_skips.py`.

CI fails on any skip whose (file, exact reason) is not in `ALLOWED`. These tests make that a local, early
failure: every literal reason a test file passes to `pytest.skip(...)` / `skipif(reason=...)` must be allowed
for that file, and the shared Ollama helper must skip with exactly the two documented reasons."""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import pytest
from ollama_helpers import model_pulled, require_ollama

TESTS = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("check_skips", TESTS.parents[1] / "scripts" / "check_skips.py")
assert SPEC is not None and SPEC.loader is not None
check_skips = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(check_skips)

SKIP_CALL = re.compile(r"""pytest\.skip\(\s*(?:f?)(["'])(.+?)\1\s*\)""")
SKIPIF_REASON = re.compile(r"""skipif\(.*?reason\s*=\s*(["'])(.+?)\1""", re.DOTALL)


def _literal_reasons(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    return [m.group(2) for m in SKIP_CALL.finditer(text)] + [m.group(2) for m in SKIPIF_REASON.finditer(text)]


def test_every_literal_skip_reason_in_the_tests_is_allowed_for_its_file():
    offenders = []
    for path in sorted(TESTS.glob("test_*.py")):
        if path.name in {"test_check_skips.py", Path(__file__).name}:
            continue  # they quote reasons as data
        for reason in _literal_reasons(path):
            if reason.startswith("MATRIX_TEST_") and reason.endswith(" not set"):
                continue  # the CI services (PostgreSQL, ClickHouse) are always provided; a skip there is a CI bug
            if not check_skips._allowed(f"tests/{path.name}", reason):
                offenders.append(f"tests/{path.name}: {reason!r}")
    assert offenders == [], "skip reasons missing from scripts/check_skips.py ALLOWED:\n" + "\n".join(offenders)


def test_the_two_ollama_reasons_are_allowed_for_every_live_ollama_file():
    calls_helper = re.compile(r"\brequire_ollama\(")  # not a file's own `_require_ollama`
    helper_users = sorted(
        p.name for p in TESTS.glob("test_*.py")
        if p.name != Path(__file__).name and calls_helper.search(p.read_text(encoding="utf-8"))
    )
    assert {"test_safety_real_ollama.py", "test_gateway_ollama_live.py", "test_vectors_drift.py"} <= set(helper_users)
    for name in helper_users:
        for reason in ("Ollama not available", "Ollama model not available"):
            assert check_skips._allowed(f"tests/{name}", reason), (name, reason)


def test_the_helper_itself_is_not_an_allowed_skip_location():
    """Z1 do Ciclo 5: a helper-located skip used to let any file skip by lack of Ollama."""
    for reason in ("Ollama not available", "Ollama model not available"):
        assert not check_skips._allowed("tests/ollama_helpers.py", reason)


def test_require_ollama_reports_the_skip_at_the_calling_test(tmp_path):
    """Run a real pytest on a throwaway test that calls the helper with Ollama down: the -rs line must name
    that test file, not `ollama_helpers.py`."""
    import subprocess
    import sys

    probe = tmp_path / "test_probe_ollama.py"
    probe.write_text(
        "import sys\n"
        f"sys.path.insert(0, {str(TESTS)!r})\n"
        "from ollama_helpers import require_ollama\n\n\n"
        "def test_needs_ollama(monkeypatch):\n"
        "    from matrix_server import egress\n\n"
        "    monkeypatch.setattr(egress, 'local_llm_available', lambda timeout=2.0, settings=None: False)\n"
        "    require_ollama(monkeypatch)\n",
        encoding="utf-8",
    )
    out = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider", probe.name],
        cwd=tmp_path, capture_output=True, text=True, timeout=120, check=False,
    ).stdout
    lines = [line for line in out.splitlines() if line.startswith("SKIPPED")]
    assert lines == ["SKIPPED [1] test_probe_ollama.py:6: Ollama not available"], out


def test_require_ollama_skip_uses_the_item_location(ollama_down, monkeypatch):
    with pytest.raises(pytest.skip.Exception) as skipped:
        require_ollama(monkeypatch)
    assert skipped.value._use_item_location is True


@pytest.fixture
def ollama_down(monkeypatch):
    from matrix_server import egress

    monkeypatch.setattr(egress, "local_llm_available", lambda timeout=2.0, settings=None: False)


def test_require_ollama_skips_with_the_server_reason_when_it_is_down(ollama_down, monkeypatch):
    with pytest.raises(pytest.skip.Exception) as skipped:
        require_ollama(monkeypatch, models=("qwen2.5:0.5b",))
    assert skipped.value.msg == "Ollama not available"


def test_require_ollama_skips_with_the_model_reason_when_the_model_is_not_pulled(monkeypatch):
    import ollama_helpers

    from matrix_server import egress

    monkeypatch.setattr(egress, "local_llm_available", lambda timeout=2.0, settings=None: True)
    monkeypatch.setattr(ollama_helpers, "pulled_models", lambda url, timeout=3.0: {"all-minilm:latest"})
    with pytest.raises(pytest.skip.Exception) as skipped:
        require_ollama(monkeypatch, models=("all-minilm", "qwen2.5:0.5b"))
    assert skipped.value.msg == "Ollama model not available"
    assert require_ollama(monkeypatch, models=("all-minilm",)).startswith("http")  # pulled: no skip


def test_model_names_match_with_or_without_the_latest_tag():
    names = {"all-minilm:latest", "qwen2.5:0.5b"}
    assert model_pulled("all-minilm", names) and model_pulled("qwen2.5:0.5b", names)
    assert not model_pulled("qwen2.5:7b", names) and not model_pulled("qwen2.5", {"qwen2.5-coder:7b"})
