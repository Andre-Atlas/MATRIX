"""`matrix-mcp-connect`: put the MATRIX MCP in the settings of the AI clients installed on this machine.

It writes one entry, `matrix`, and leaves the rest of each file as it was: the change is refused when the file cannot be
read, a copy is kept before the first write, and the result is parsed again before it replaces the original. The entry holds
the path of the program and nothing secret; the API key stays in its own file (see config.py).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

NAME = "matrix"
TOOL_TIMEOUT_SECONDS = 600  # the playground waits for local models; ChatGPT gives up after 60 s by default


class ConnectError(RuntimeError):
    pass


@dataclass(frozen=True)
class Client:
    title: str
    after: str  # what the person does next
    installed: Callable[[Path], bool]
    apply: Callable[[Path, list[str], bool], str]  # (home, command, remove) -> what was done
    snippet: Callable[[Path, list[str]], str]


def program(write: bool) -> list[str]:
    """Absolute: apps opened from the Dock do not see the PATH of the terminal."""
    path = Path(sys.executable).with_name("matrix-mcp")
    return [str(path), *(["--write"] if write else [])]


# --- files -----------------------------------------------------------------------------------------


def _replace(path: Path, text: str) -> None:
    """Swap the file's content in one step, with a copy of the old one beside it. A link stays a link."""
    path = path.resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = 0o600
    if path.exists():
        mode = path.stat().st_mode & 0o777
        copy = path.with_name(f"{path.name}.antes-do-matrix-{time.strftime('%Y%m%d-%H%M%S')}")
        shutil.copy2(path, copy)
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""
    except (OSError, UnicodeDecodeError) as exc:
        raise ConnectError(f"não consegui ler {path}") from exc


def edit_json(path: Path, entry: dict[str, Any] | None) -> str:
    raw = _read(path)
    try:
        data = json.loads(raw) if raw.strip() else {}
    except ValueError as exc:
        raise ConnectError(f"{path} não é um JSON simples; não mexi nele") from exc
    servers = data.get("mcpServers", {}) if isinstance(data, dict) else None
    if not isinstance(servers, dict) or not isinstance(servers.get(NAME, {}), dict):
        raise ConnectError(f"{path} não tem o formato esperado; não mexi nele")
    old = servers.get(NAME)
    new = None if entry is None else {**(old or {}), **entry}  # keeps what the person set, such as disabledTools
    if new == old:
        return f"nada a mudar em {path}"
    servers = {k: v for k, v in servers.items() if k != NAME} if new is None else {**servers, NAME: new}
    _replace(path, json.dumps({**data, "mcpServers": servers}, indent=2, ensure_ascii=False) + "\n")
    return f"{'removido de' if new is None else 'gravado em'} {path}"


def _toml_value(value: Any) -> str:
    if isinstance(value, bool | int | float | str) or (
        isinstance(value, list) and all(isinstance(v, str) for v in value)
    ):
        return json.dumps(value, ensure_ascii=False)  # the same text in TOML for these types
    raise ConnectError("a entrada matrix do config.toml tem um valor que não sei manter; não mexi nele")


def toml_table(entry: dict[str, Any]) -> str:
    return "\n".join([f"[mcp_servers.{NAME}]", *(f"{k} = {_toml_value(v)}" for k, v in entry.items())]) + "\n"


def _without_table(text: str, *, subtables: bool) -> str:
    """The text without the `[mcp_servers.matrix]` table, and without its subtables when asked."""
    kept, skipping = [], False
    for line in text.splitlines(keepends=True):
        head = line.strip().split("#", 1)[0].strip()
        if head.startswith("["):
            name = head.strip("[] \t").replace('"', "").replace("'", "").replace(" ", "")
            own = name == f"mcp_servers.{NAME}"
            skipping = own or (subtables and name.startswith(f"mcp_servers.{NAME}."))
        if not skipping:
            kept.append(line)
    return "".join(kept)


def edit_toml(path: Path, entry: dict[str, Any] | None) -> str:
    """The file keeps its comments and order, so only our table is rewritten, and the result is compared with what it
    should be before anything is saved."""
    raw = _read(path)
    try:
        before = tomllib.loads(raw)
    except tomllib.TOMLDecodeError as exc:
        raise ConnectError(f"{path} não é um TOML válido; não mexi nele") from exc
    servers = before.get("mcp_servers", {})
    old = servers.get(NAME) if isinstance(servers, dict) else None
    if not isinstance(servers, dict) or not isinstance(old, dict | None):
        raise ConnectError(f"{path} não tem o formato esperado; não mexi nele")
    if entry is None:
        if old is None:
            return f"nada a mudar em {path}"
        wanted = {k: v for k, v in servers.items() if k != NAME}
        text = _without_table(raw, subtables=True)
    else:
        merged = {**(old or {}), **entry}
        if merged == old:
            return f"nada a mudar em {path}"
        wanted = {**servers, NAME: merged}
        own_values = {k: v for k, v in merged.items() if not isinstance(v, dict)}  # its subtables stay in place
        rest = _without_table(raw, subtables=False).rstrip("\n")
        text = f"{rest}\n\n{toml_table(own_values)}" if rest else toml_table(own_values)
    try:
        after = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ConnectError(f"não consegui mudar {path} com segurança; não mexi nele") from exc
    same_rest = {k: v for k, v in after.items() if k != "mcp_servers"} == {
        k: v for k, v in before.items() if k != "mcp_servers"
    }
    if not same_rest or after.get("mcp_servers", {}) != wanted:
        raise ConnectError(f"não consegui mudar {path} com segurança; não mexi nele")
    _replace(path, text)
    return f"{'removido de' if entry is None else 'gravado em'} {path}"


# --- clients ---------------------------------------------------------------------------------------


def claude_program(home: Path) -> str | None:
    """The `claude` of the terminal, or the newest one that the Claude app keeps for itself, which no PATH shows."""
    if found := shutil.which("claude"):
        return found
    inside = _desktop_file(home).parent / "claude-code"
    own = [
        path for pattern in ("*", "*/*") for path in inside.glob(f"{pattern}/claude.app/Contents/MacOS/claude")
    ]  # <version>/<build>/claude.app
    own.sort(key=lambda path: [int(n) for n in re.findall(r"\d+", path.relative_to(inside).parts[0])], reverse=True)
    choices = [home / ".local" / "bin" / "claude", *own]
    return next((str(path) for path in choices if path.is_file() and os.access(path, os.X_OK)), None)


def _claude_code(home: Path, command: list[str], remove: bool) -> str:
    """Through its own command: `~/.claude.json` also holds the program's state and is rewritten while it runs."""
    claude = claude_program(home) or "claude"
    run = subprocess.run(
        [claude, "mcp", "remove", "--scope", "user", NAME],
        check=False, capture_output=True, text=True, timeout=60,
    )
    if remove:
        return "removido do Claude Code" if run.returncode == 0 else "nada a mudar no Claude Code"
    added = subprocess.run(
        [claude, "mcp", "add", "--scope", "user", "--transport", "stdio", NAME, "--", *command],
        check=False, capture_output=True, text=True, timeout=60,
    )
    if added.returncode != 0:
        raise ConnectError(f"o comando claude mcp add falhou: {(added.stderr or added.stdout).strip()[:300]}")
    return "gravado no Claude Code, para todas as pastas"


def _desktop_file(home: Path) -> Path:
    return home / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"


def _antigravity_file(home: Path) -> Path:
    return home / ".gemini" / "config" / "mcp_config.json"


def _codex_file(home: Path) -> Path:
    return home / ".codex" / "config.toml"


def _entry(command: list[str]) -> dict[str, Any]:
    return {"command": command[0], "args": command[1:]}


def _antigravity_entry(command: list[str]) -> dict[str, Any]:
    return {**_entry(command), "timeoutSeconds": TOOL_TIMEOUT_SECONDS}


def _codex_entry(command: list[str]) -> dict[str, Any]:
    return {**_entry(command), "startup_timeout_sec": 30, "tool_timeout_sec": TOOL_TIMEOUT_SECONDS}


def _json_snippet(path: Path, entry: dict[str, Any]) -> str:
    return f"{path}\n{json.dumps({'mcpServers': {NAME: entry}}, indent=2, ensure_ascii=False)}"


CLIENTS: dict[str, Client] = {
    "claude-code": Client(
        "Claude Code", "abra uma sessão nova e digite /mcp",
        lambda home: claude_program(home) is not None,
        _claude_code,
        lambda home, cmd: shlex.join(
            [claude_program(home) or "claude", "mcp", "add", "--scope", "user", "--transport", "stdio", NAME, "--", *cmd]
        ),
    ),
    "claude-desktop": Client(
        "Claude (app)", "feche o app por completo (Cmd+Q) e abra de novo",
        lambda home: _desktop_file(home).parent.is_dir(),
        lambda home, cmd, remove: edit_json(_desktop_file(home), None if remove else _entry(cmd)),
        lambda home, cmd: _json_snippet(_desktop_file(home), _entry(cmd)),
    ),
    "antigravity": Client(
        "Antigravity", "em MCP Servers, atualize a lista (ou reabra o app)",
        lambda home: (home / ".gemini").is_dir(),
        lambda home, cmd, remove: edit_json(_antigravity_file(home), None if remove else _antigravity_entry(cmd)),
        lambda home, cmd: _json_snippet(_antigravity_file(home), _antigravity_entry(cmd)),
    ),
    "chatgpt": Client(
        "ChatGPT (app do Mac) e Codex", "em Settings > MCP servers, confira o matrix e reinicie o app",
        lambda home: (home / ".codex").is_dir() or Path("/Applications/ChatGPT.app").exists(),
        lambda home, cmd, remove: edit_toml(_codex_file(home), None if remove else _codex_entry(cmd)),
        lambda home, cmd: f"{_codex_file(home)}\n{toml_table(_codex_entry(cmd))}",
    ),
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="matrix-mcp-connect", description="Liga o MCP do MATRIX aos programas de IA deste computador."
    )
    parser.add_argument(
        "--clients", default="", help=f"separados por vírgula: {', '.join(CLIENTS)} (padrão: os instalados)"
    )
    parser.add_argument("--write", action="store_true", help="oferece também as ferramentas que criam coisas")
    parser.add_argument("--show", action="store_true", help="só mostra o que gravaria, sem mudar nada")
    parser.add_argument("--remove", action="store_true", help="tira o MATRIX dos programas")
    args = parser.parse_args(argv)
    chosen = [c.strip() for c in args.clients.split(",") if c.strip()]
    if unknown := [c for c in chosen if c not in CLIENTS]:
        parser.error(f"cliente desconhecido: {', '.join(unknown)}")
    home, command, failed, done = Path.home(), program(args.write), False, 0
    for key, client in CLIENTS.items():
        if chosen and key not in chosen:
            continue
        if args.show:
            print(f"# {client.title}\n{client.snippet(home, command)}\n")
            continue
        if not client.installed(home):
            print(f"- {client.title}: não encontrei neste computador, pulei")
            failed = failed or bool(chosen)
            continue
        try:
            print(f"- {client.title}: {client.apply(home, command, args.remove)}. Agora {client.after}.")
            done += 1
        except (ConnectError, OSError, subprocess.SubprocessError) as exc:
            failed = True
            print(f"- {client.title}: ERRO, {exc}", file=sys.stderr)
    return 1 if failed or (not args.show and not done) else 0


if __name__ == "__main__":
    raise SystemExit(main())
