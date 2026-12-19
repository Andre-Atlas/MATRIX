import importlib.util
from pathlib import Path

SPEC = importlib.util.spec_from_file_location("check_skips", Path(__file__).resolve().parents[2] / "scripts" / "check_skips.py")
assert SPEC is not None and SPEC.loader is not None
check_skips = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(check_skips)

S3 = "SKIPPED [84] tests/test_artifacts.py:52: MATRIX_TEST_S3_ENDPOINT not set"
PERF = "SKIPPED [4] tests/test_runs_api.py:581: perf check runs once, on SQLite + ClickHouse"
DOCKER = "SKIPPED [5] tests/test_sandboxes_api.py:400: Docker daemon not available"


def test_only_allowed_skips_pass():
    assert check_skips.unexpected(f"short test summary info\n{S3}\n{PERF}\n{DOCKER}\n1 passed, 93 skipped") == []


def test_inspect_sandbox_skips_are_allowed():
    out = (
        "SKIPPED [4] tests/test_sandboxes_inspect.py:760: Docker daemon not available\n"
        "SKIPPED [1] tests/test_sandboxes_inspect.py:770: Ollama not available"
    )
    assert check_skips.unexpected(out) == []


def test_safety_real_ollama_skip_is_allowed_only_there_and_only_with_that_reason():
    ok = "SKIPPED [3] tests/test_safety_real_ollama.py:81: Ollama not available"
    assert check_skips.unexpected(ok) == []
    wrong_file = "SKIPPED [1] tests/test_safety_real_target.py:81: Ollama not available"
    wrong_reason = "SKIPPED [1] tests/test_safety_real_ollama.py:81: Ollama not available at all"
    assert check_skips.unexpected(f"{wrong_file}\n{wrong_reason}") == [wrong_file, wrong_reason]


def test_an_ollama_skip_located_in_the_helper_is_not_allowed():
    """Z1 do Ciclo 5: `require_ollama` now reports the calling test; a skip located in the helper would hide
    which file skipped, so it no longer passes."""
    helper = [
        "SKIPPED [2] tests/ollama_helpers.py:45: Ollama not available",
        "SKIPPED [1] tests/ollama_helpers.py:50: Ollama model not available",
    ]
    assert check_skips.unexpected("\n".join(helper)) == helper
    callers = (
        "SKIPPED [1] tests/test_e2_ollama_live.py:20: Ollama model not available\n"
        "SKIPPED [1] tests/test_vectors_drift.py:960: Ollama not available"
    )
    assert check_skips.unexpected(callers) == []
    elsewhere = "SKIPPED [1] tests/test_runs_api.py:10: Ollama not available"
    assert check_skips.unexpected(elsewhere) == [elsewhere]


def test_other_skip_fails_even_next_to_s3():
    out = f"{S3}\nSKIPPED [1] tests/test_x.py:5: needs postgres\nSKIPPED tests/test_y.py:9: unconditional skip"
    assert check_skips.unexpected(out) == [
        "SKIPPED [1] tests/test_x.py:5: needs postgres",
        "SKIPPED tests/test_y.py:9: unconditional skip",
    ]


def test_allowed_reason_must_match_exactly_and_in_its_file():
    """LOW (review 7): a reason merely containing an allowed token used to pass anywhere."""
    lines = [
        "SKIPPED [1] tests/test_rbac.py:10: MATRIX_TEST_S3_ENDPOINT not set",  # right reason, wrong file
        "SKIPPED [1] tests/test_artifacts.py:99: oops MATRIX_TEST_S3_ENDPOINT not set",  # only contains it
        "SKIPPED [1] tests/test_runs_api.py:12: perf check runs once",  # truncated reason
        "SKIPPED [1] tests/test_benchmarks_api.py:42: Docker daemon not available",  # right reason, wrong file
        "SKIPPED [1] tests/test_sandboxes_api.py:42: Docker daemon not available right now",  # extra text
        "SKIPPED [1] tests/test_sandboxes_api.py:42: Ollama not available",  # right reason, wrong file
        "SKIPPED [1] tests/test_artifacts.py: no line number",
    ]
    out = "\n".join(lines)
    assert len(check_skips.unexpected(out)) == 7


def test_xfail_and_xpass_fail():
    lines = [
        S3,
        "XFAIL tests/test_a.py::test_x - not ready",
        "XPASS tests/test_a.py::test_y flaky",
        "1 passed, 84 skipped, 1 xfailed, 1 xpassed in 1.0s",
    ]
    out = "\n".join(lines)
    assert check_skips.unexpected(out) == [
        "XFAIL tests/test_a.py::test_x - not ready",
        "XPASS tests/test_a.py::test_y flaky",
        "1 passed, 84 skipped, 1 xfailed, 1 xpassed in 1.0s",
    ]


def test_cli_exit_codes(tmp_path):
    ok, bad, xf = tmp_path / "ok.txt", tmp_path / "bad.txt", tmp_path / "xf.txt"
    ok.write_text(S3 + "\n" + PERF + "\n")
    bad.write_text("SKIPPED [1] tests/a.py:1: nope\n")
    xf.write_text(S3 + "\n1 passed, 1 xfailed\n")
    assert check_skips.main(["x", str(ok)]) == 0
    assert check_skips.main(["x", str(bad)]) == 1
    assert check_skips.main(["x", str(xf)]) == 1


def test_ollama_and_strict_local_skips(tmp_path):
    ollama = "SKIPPED [1] tests/test_vectors_drift.py:941: Ollama not available"
    engines = "SKIPPED [1] tests/test_vectors_drift.py:900: vectors-engines extra not installed"
    assert check_skips.unexpected(f"{S3}\n{PERF}\n{DOCKER}\n{ollama}\n{engines}") == []

    strict_ok = tmp_path / "strict_ok.txt"
    strict_ok.write_text(PERF + "\n")
    assert check_skips.main(["x", "--strict-local", str(strict_ok)]) == 0

    for line in (S3, DOCKER, ollama, engines):
        strict_bad = tmp_path / "strict_bad.txt"
        strict_bad.write_text(f"{PERF}\n{line}\n")
        assert check_skips.unexpected(line, strict_local=True) == [line]
        assert check_skips.main(["x", "--strict-local", str(strict_bad)]) == 1


def test_ansi_colors_summary_mismatch_and_invalid_cli_flags(tmp_path):
    colored_skip = "\x1b[33mSKIPPED\x1b[0m [1] \x1b[1mtests/a.py\x1b[0m:1: blocked"
    colored_xfail = "\x1b[1m1 xfailed\x1b[0m in 0.2s"
    assert check_skips.unexpected(colored_skip) == ["SKIPPED [1] tests/a.py:1: blocked"]
    assert check_skips.unexpected(colored_xfail) == ["1 xfailed in 0.2s"]

    # Missing -rs detail lines (e.g. pytest -rN) must fail summary reconciliation
    suppressed = "10 passed, 2 skipped in 0.5s"
    bad_suppressed = check_skips.unexpected(suppressed, strict_local=True)
    assert len(bad_suppressed) == 1
    assert "summary skipped count mismatch" in bad_suppressed[0]

    # Typo flags must fail cleanly rather than opening a file named '--strict'
    ok_file = tmp_path / "ok.txt"
    ok_file.write_text("10 passed in 0.1s\n")
    assert check_skips.main(["x", "--strict", str(ok_file)]) != 0


def test_require_docker_rejects_docker_skips(tmp_path):
    assert check_skips.unexpected(DOCKER, require_docker=True) == [DOCKER]
    assert check_skips.unexpected(S3, require_docker=True) == []
    docker_file = tmp_path / "docker.txt"
    docker_file.write_text(DOCKER + "\n")
    assert check_skips.main(["x", "--require-docker", str(docker_file)]) == 1


def test_known_audit_xfails_pass_only_in_their_file_and_with_their_id(monkeypatch):
    monkeypatch.setattr(check_skips, "KNOWN_XFAILS", frozenset({("tests/test_r5_aggregates.py", "F-7")}))
    ok = "XFAIL tests/test_r5_aggregates.py::test_mean - F-7: blends real and simulated"
    assert check_skips.unexpected(f"{ok}\n3 passed, 1 xfailed in 1.0s", strict_local=True) == []
    wrong_file = "XFAIL tests/test_a.py::test_mean - F-7: blends real and simulated"
    wrong_id = "XFAIL tests/test_r5_aggregates.py::test_mean - F-99: something new"
    no_reason = "XFAIL tests/test_r5_aggregates.py::test_mean"
    stale = "stale KNOWN_XFAILS entry (no XFAIL line for it; remove it): tests/test_r5_aggregates.py F-7"
    assert check_skips.unexpected(f"{wrong_file}\n{wrong_id}\n{no_reason}") == [
        wrong_file, wrong_id, no_reason, stale]


def test_xfail_count_and_xpass_are_still_checked(monkeypatch):
    monkeypatch.setattr(check_skips, "KNOWN_XFAILS", frozenset({("tests/test_r5_aggregates.py", "F-7")}))
    ok = "XFAIL tests/test_r5_aggregates.py::test_mean - F-7: blends"
    assert len(check_skips.unexpected(f"{ok}\n2 xfailed in 1.0s")) == 1
    xpass = check_skips.unexpected("1 passed, 1 xpassed in 1.0s")
    assert xpass[0] == "1 passed, 1 xpassed in 1.0s" and xpass[1].startswith("stale KNOWN_XFAILS entry")


def test_a_known_xfail_without_its_xfail_line_is_reported_as_stale(monkeypatch):
    """A fixed bug whose entry stayed in `KNOWN_XFAILS` would let a future xfail with that ID through."""
    monkeypatch.setattr(check_skips, "KNOWN_XFAILS", frozenset({
        ("tests/test_r5_aggregates.py", "F-7"), ("tests/test_r2_silent_failures.py", "F-17")}))
    seen = "XFAIL tests/test_r5_aggregates.py::test_mean - F-7: blends"
    assert check_skips.unexpected(f"{seen}\n3 passed, 1 xfailed in 1.0s") == [
        "stale KNOWN_XFAILS entry (no XFAIL line for it; remove it): tests/test_r2_silent_failures.py F-17"]
    both = f"{seen}\nXFAIL tests/test_r2_silent_failures.py::test_x - F-17: open"
    assert check_skips.unexpected(f"{both}\n3 passed, 2 xfailed in 1.0s") == []


def test_the_shipped_known_xfails_list_is_empty():
    """Every audit xfail of cycle 4 was fixed (R5): any new entry must come with its own xfail test."""
    assert check_skips.KNOWN_XFAILS == frozenset()
