"""Writing in the settings of other programs: one entry, a copy first, and nothing at all when in doubt."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from matrix_mcp import connect

REPO = Path(__file__).resolve().parents[3]


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    (tmp_path / "home").mkdir()
    (tmp_path / "bin").mkdir()
    return tmp_path / "home"


def _claude(home: Path, status: int = 0, program: Path | None = None) -> Path:
    """A `claude` that writes down how it was called."""
    log = home / "claude.log"
    program = program or home.parent / "bin" / "claude"
    program.parent.mkdir(parents=True, exist_ok=True)
    program.write_text(f'#!/bin/sh\necho "$@" >> "{log}"\n[ "$2" = add ] && exit {status}\nexit 0\n')
    program.chmod(0o755)
    return log


def _copies(path: Path) -> list[Path]:
    return list(path.parent.glob(f"{path.name}.antes-do-matrix-*"))


def test_connects_what_is_installed(home, capsys):
    log = _claude(home)
    desktop, antigravity, codex = (f(home) for f in (connect._desktop_file, connect._antigravity_file, connect._codex_file))
    desktop.parent.mkdir(parents=True)
    desktop.write_text('{"tema": "escuro", "mcpServers": {"outro": {"command": "x"}}}')
    (home / ".gemini").mkdir()
    codex.parent.mkdir()
    codex.write_text('model = "gpt-5" # meu\n\n[mcp_servers.outro]\ncommand = "x"\n')
    codex.chmod(0o600)

    assert connect.main(["--write"]) == 0
    program = str(Path(sys.executable).with_name("matrix-mcp"))
    assert Path(program).is_absolute() and Path(program).exists()
    assert log.read_text().splitlines()[-1] == (
        f"mcp add --scope user --transport stdio matrix -- {program} --write"
    )
    saved = json.loads(desktop.read_text())
    assert saved["tema"] == "escuro" and set(saved["mcpServers"]) == {"outro", "matrix"}
    assert saved["mcpServers"]["matrix"] == {"command": program, "args": ["--write"]}
    assert json.loads(antigravity.read_text())["mcpServers"]["matrix"]["timeoutSeconds"] == 600
    text = codex.read_text()
    assert text.startswith('model = "gpt-5" # meu\n')
    assert tomllib.loads(text)["mcp_servers"]["matrix"]["tool_timeout_sec"] == 600
    assert codex.stat().st_mode & 0o777 == 0o600
    assert len(_copies(desktop)) == len(_copies(codex)) == 1 and not _copies(antigravity)
    assert "mx_" not in desktop.read_text() + text

    connect.main(["--write"])  # again: nothing to write, no new copy
    assert len(_copies(desktop)) == 1 and codex.read_text() == text

    assert connect.main(["--remove"]) == 0
    assert set(json.loads(desktop.read_text())["mcpServers"]) == {"outro"}
    assert set(tomllib.loads(codex.read_text())["mcp_servers"]) == {"outro"}
    assert "ERRO" not in capsys.readouterr().err


def test_keeps_the_persons_choices_in_the_entry(home):
    antigravity, codex = connect._antigravity_file(home), connect._codex_file(home)
    antigravity.parent.mkdir(parents=True)
    antigravity.write_text('{"mcpServers": {"matrix": {"command": "velho", "disabledTools": ["overview"]}}}')
    codex.parent.mkdir()
    codex.write_text(
        '[mcp_servers.matrix]\ncommand = "velho"\nenabled = false\n\n'
        '[mcp_servers.matrix.tools.overview]\napproval_mode = "approve"\n\n[tui]\ntheme = "x"\n'
    )
    assert connect.main(["--clients", "antigravity,chatgpt"]) == 0
    entry = json.loads(antigravity.read_text())["mcpServers"]["matrix"]
    assert entry["disabledTools"] == ["overview"] and entry["command"].endswith("matrix-mcp")
    saved = tomllib.loads(codex.read_text())
    assert saved["mcp_servers"]["matrix"]["enabled"] is False
    assert saved["mcp_servers"]["matrix"]["tools"]["overview"]["approval_mode"] == "approve"
    assert saved["tui"] == {"theme": "x"}


@pytest.mark.parametrize("text", [
    "{ // comentário\n}", "[1]", '{"mcpServers": []}', '{"mcpServers": {"matrix": "x"}}',
])
def test_leaves_a_json_it_does_not_understand(home, text, capsys):
    path = connect._antigravity_file(home)
    path.parent.mkdir(parents=True)
    path.write_text(text)
    assert connect.main(["--clients", "antigravity"]) == 1
    assert path.read_text() == text and not _copies(path) and "não mexi" in capsys.readouterr().err


@pytest.mark.parametrize("text", [
    "a = ", 'mcp_servers = { outro = { command = "x" } }\n', 'mcp_servers = 3\n',
    'x = """\n[mcp_servers.matrix]\n"""\n[mcp_servers.matrix]\ncommand = "y"\n',
])
def test_leaves_a_toml_it_cannot_change_safely(home, text, capsys):
    path = connect._codex_file(home)
    path.parent.mkdir()
    path.write_text(text)
    assert connect.main(["--clients", "chatgpt"]) == 1
    assert path.read_text() == text and not _copies(path) and "não mexi" in capsys.readouterr().err


def test_a_linked_file_stays_a_link(home):
    real = home / "dotfiles.json"
    real.write_text("{}")
    path = connect._antigravity_file(home)
    path.parent.mkdir(parents=True)
    path.symlink_to(real)
    assert connect.main(["--clients", "antigravity"]) == 0
    assert path.is_symlink() and "matrix" in json.loads(real.read_text())["mcpServers"]


def test_show_changes_nothing_and_missing_clients_are_told(home, capsys):
    (home / ".gemini").mkdir()
    assert connect.main(["--show"]) == 0
    out = capsys.readouterr().out
    assert "claude mcp add" in out and "[mcp_servers.matrix]" in out
    assert not connect._antigravity_file(home).exists()
    assert connect.main(["--clients", "claude-desktop"]) == 1
    assert "não encontrei" in capsys.readouterr().out


def test_claude_code_error_is_reported(home, capsys):
    _claude(home, status=3)
    assert connect.main(["--clients", "claude-code"]) == 1
    assert "falhou" in capsys.readouterr().err


def test_finds_the_claude_code_inside_the_claude_app(home):
    """On a Mac with only the Claude app, `claude` is not in the PATH: the app keeps its versions in its own folder."""
    kept = connect._desktop_file(home).parent / "claude-code"
    inside = "claude.app/Contents/MacOS/claude"
    assert connect.claude_program(home) is None
    for build in ("2.1.99/aaaa", "2.1.355/bbbb"):
        log = _claude(home, program=kept / build / inside)
    (kept / "2.1.400" / "cccc").mkdir(parents=True)  # a download that did not finish
    assert connect.claude_program(home) == str(kept / "2.1.355" / "bbbb" / inside)
    assert connect.main(["--clients", "claude-code"]) == 0
    assert "mcp add --scope user" in log.read_text()
    _claude(home)
    assert connect.claude_program(home) == str(home.parent / "bin" / "claude")  # the one of the terminal comes first


# --- scripts/mcp_key.py, with a docker compose that is a shell script ---------------------------------------

FIRST, SECOND = "mx_aaaaaaaa_" + "a" * 43, "mx_bbbbbbbb_" + "b" * 43
FAKE_COMPOSE = """#!/bin/sh
echo "$@" >> "{log}"
shift 4
case "$1" in
  list-projects) printf '{projects}' ;;
  create-key) [ -n "{fail}" ] && {{ echo "{fail}" >&2; exit 1; }}; echo "api_key: {key}"; echo "Store this key" >&2 ;;
esac
"""


def _mcp_key(tmp_path, *args, key=FIRST, projects="id1\\tdemo\\n", fail=""):
    compose = tmp_path / "compose"
    log = tmp_path / "compose.log"
    compose.write_text(FAKE_COMPOSE.format(log=log, projects=projects, key=key, fail=fail))
    compose.chmod(0o755)
    run = subprocess.run(
        [sys.executable, str(REPO / "scripts/mcp_key.py"), "--compose", str(compose), "--file",
         str(tmp_path / "conf" / "mcp.key"), *args],
        check=False, capture_output=True, text=True, timeout=30, env={**os.environ, "HOME": str(tmp_path)},
    )
    assert key not in run.stdout + run.stderr
    return run, log.read_text().splitlines()


def test_key_goes_straight_to_a_private_file_and_replaces_the_old_one(tmp_path):
    run, calls = _mcp_key(tmp_path)
    path = tmp_path / "conf" / "mcp.key"
    assert run.returncode == 0, run.stderr
    assert path.read_text() == FIRST + "\n" and path.stat().st_mode & 0o777 == 0o600
    assert calls[-1] == "exec -T api matrix-admin create-key demo --name MCP --scopes read"

    run, calls = _mcp_key(tmp_path, "--write", "--project", "meu projeto", key=SECOND)
    assert run.returncode == 0 and path.read_text() == SECOND + "\n"
    assert calls[-2].endswith("--scopes read,write") and calls[-1].endswith("revoke-key aaaaaaaa")


def test_key_errors(tmp_path):
    run, calls = _mcp_key(tmp_path, projects="id1\\tdemo\\nid2\\tmeu projeto\\n")
    assert run.returncode == 1 and "PROJECT='meu projeto'" in run.stderr and len(calls) == 1
    run, _ = _mcp_key(tmp_path, fail='service "api" is not running')
    assert run.returncode == 1 and "make start" in run.stderr
    assert not (tmp_path / "conf" / "mcp.key").exists()
