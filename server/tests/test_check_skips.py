import importlib.util
from pathlib import Path

SPEC = importlib.util.spec_from_file_location("check_skips", Path(__file__).resolve().parents[2] / "scripts" / "check_skips.py")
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
