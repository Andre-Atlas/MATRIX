"""R2 / audit F-16: sandbox scorers and tools that did not measure what their name says."""

from __future__ import annotations

from matrix_server.sandboxes.runner import SandboxTask, evaluate_scorer, execute_step


class _Box:
    """The slice of SandboxEngine the scorers touch."""

    def __init__(self, files: dict[str, bytes] | None = None) -> None:
        self.files = files or {}

    def file_exists(self, path):
        return path in self.files

    def get_file_bytes(self, path):
        return self.files[path]

    def read_file(self, path):
        return self.files[path].decode()

    def list_files(self):
        return list(self.files)

    def write_file(self, path, content):
        self.files[path] = content.encode() if isinstance(content, str) else content


def _score(config, box=None, task=None, steps=None):
    return evaluate_scorer(box or _Box(), task or SandboxTask(task_key="t", prompt="p"), config, steps or [])


def test_file_exists_without_expected_files_is_an_error_not_a_full_score():
    status, score, _details, _arts, error = _score({"name": "file_exists"})
    assert status == "error" and score == 0.0
    assert error and "files" in error


def test_artifact_hash_without_expected_hashes_is_an_error_not_a_full_score():
    status, score, _details, _arts, error = _score({"name": "artifact_hash"})
    assert status == "error" and score == 0.0
    assert error and "hashes" in error


def test_file_exists_and_artifact_hash_with_expectations_still_work():
    status, score, *_ = _score({"name": "file_exists", "files": ["a"]}, _Box({"a": b"x"}))
    assert (status, score) == ("passed", 1.0)
    import hashlib

    digest = hashlib.sha256(b"x").hexdigest()
    status, score, *_ = _score({"name": "artifact_hash", "hashes": {"a": digest}}, _Box({"a": b"x"}))
    assert (status, score) == ("passed", 1.0)


def test_llm_judge_says_it_is_a_substring_match_and_not_a_judge():
    steps = [{"stdout": "the answer is 42", "exit_code": 0}]
    _status, _value, details, _arts, _err = _score({"name": "llm_judge", "expected_output": "42"}, steps=steps)
    assert details["method"] == "substring_match" and details["real_judge"] is False


def test_an_unknown_tool_action_is_a_failed_step_not_a_successful_one():
    step = execute_step(_Box(), 0, "tool_call", {"action": "teleport", "name": "x"})
    assert step["exit_code"] != 0
    assert "teleport" in (step.get("stderr") or "")


def test_a_named_custom_tool_without_an_action_is_also_not_a_success():
    step = execute_step(_Box(), 0, "tool_call", {"name": "custom"})
    assert step["exit_code"] != 0
