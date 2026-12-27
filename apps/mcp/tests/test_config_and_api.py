from __future__ import annotations

import json

import httpx
import pytest
from mcp.server.mcpserver.exceptions import ToolError

from matrix_mcp.api import MAX_ANSWER_CHARS, MatrixApi, compact, render, seg, shorten
from matrix_mcp.config import Config, ConfigError, check_endpoint
from matrix_mcp.server import main

KEY = "mx_0a1b2c3d_" + "s" * 43


@pytest.mark.parametrize("url", ["http://127.0.0.1:8000", "http://localhost:8000/", "http://[::1]:8000", "http://127.9.9.9"])
def test_endpoint_on_this_machine(url):
    assert check_endpoint(url) == url.rstrip("/")


@pytest.mark.parametrize("url", [
    "http://192.168.0.10:8000", "https://matrix.example.com", "http://0.0.0.0:8000", "http://localhost.example.com",
    "http://127.0.0.1@example.com", "http://example.com#127.0.0.1", "http://127.0.0.1:8000/api", "file:///etc/passwd",
    "127.0.0.1:8000", "http://127.0.0.1:abc", "http://[::1", "",
])
def test_endpoint_elsewhere_is_refused(url):
    with pytest.raises(ConfigError):
        check_endpoint(url)


def test_the_program_refuses_a_remote_endpoint(monkeypatch, capsys):
    monkeypatch.setenv("MATRIX_ENDPOINT", "https://matrix.example.com")
    with pytest.raises(SystemExit) as exc:
        main([])
    assert exc.value.code == 2 and "on this machine" in capsys.readouterr().err


def test_key_file(tmp_path):
    path = tmp_path / "mcp.key"
    config = Config.from_env({"MATRIX_API_KEY_FILE": str(path)})
    with pytest.raises(ConfigError, match="make mcp-key"):
        config.api_key()
    path.write_text(KEY + "\n")
    path.chmod(0o644)
    with pytest.raises(ConfigError, match="chmod 600"):
        config.api_key()
    path.chmod(0o600)
    assert config.api_key() == KEY
    path.write_text("not a key: segredo")
    with pytest.raises(ConfigError) as exc:
        config.api_key()
    assert "segredo" not in str(exc.value)


def test_no_redirect_and_no_proxy(monkeypatch):
    """The key goes to the API and nowhere else."""
    monkeypatch.setenv("HTTP_PROXY", "http://proxy.example.com:3128")
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(307, headers={"Location": "https://example.com/roubo"})

    with pytest.raises(ToolError, match="307"):
        MatrixApi(Config(env_key=KEY), httpx.MockTransport(handler)).get("/api/v1/prompts")
    assert seen == ["http://127.0.0.1:8000/api/v1/prompts"]
    assert not MatrixApi(Config(env_key=KEY))._http._mounts


def test_something_else_on_the_port():
    api = MatrixApi(Config(env_key=KEY), httpx.MockTransport(lambda _r: httpx.Response(200, text="<html>")))
    with pytest.raises(ToolError, match="not the MATRIX API"):
        api.get("/ready")


def test_answers_are_short():
    assert shorten({"a": ["x" * 60], "n": 3}, 50) == {"a": ["x" * 50 + "… [+10 chars]"], "n": 3}
    assert compact({"a": None, "b": [], "c": {"d": ""}, "zero": 0, "no": False}) == {"zero": 0, "no": False}
    cut = render(["y" * 100] * 1000)
    assert len(cut) < MAX_ANSWER_CHARS + 300 and "answer cut" in cut
    assert json.loads(render({"ç": 1})) == {"ç": 1}


def test_path_segments():
    assert seg("geo/capital?x#y") == "geo%2Fcapital%3Fx%23y"
    for bad in ("", ".", ".."):
        with pytest.raises(ToolError):
            seg(bad)
