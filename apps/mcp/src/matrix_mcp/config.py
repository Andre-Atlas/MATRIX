"""Where the MATRIX API is and which key to use.

Two rules live here (ADR-023): the API must be on this machine (loopback only, no override), and the key never comes
from the command line nor from a file other users of the machine can read.
"""

from __future__ import annotations

import ipaddress
import os
import stat
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

DEFAULT_ENDPOINT = "http://127.0.0.1:8000"
DEFAULT_KEY_FILE = "~/.config/matrix/mcp.key"
KEY_HELP = "create one with `make mcp-key PROJECT=<name>` in the MATRIX folder"


class ConfigError(ValueError):
    """A setting the person has to fix; the message says how and never carries the key."""


def check_endpoint(raw: str) -> str:
    """The endpoint without its trailing slash, or `ConfigError` unless it is `http(s)://<loopback>[:port]`."""
    url = raw.strip().rstrip("/")
    try:
        parts = urlsplit(url)
        host, _port = parts.hostname or "", parts.port
    except ValueError as exc:
        raise ConfigError("MATRIX_ENDPOINT is not a valid URL") from exc
    if parts.scheme not in ("http", "https") or not host:
        raise ConfigError("MATRIX_ENDPOINT must look like http://127.0.0.1:8000")
    if parts.username is not None or parts.path or parts.query or parts.fragment:
        raise ConfigError("MATRIX_ENDPOINT takes only scheme, host and port")
    if host != "localhost":
        try:
            local = ipaddress.ip_address(host).is_loopback
        except ValueError:
            local = False
        if not local:
            raise ConfigError("MATRIX_ENDPOINT must be on this machine (127.0.0.1, ::1 or localhost)")
    return url


@dataclass(frozen=True)
class Config:
    endpoint: str = DEFAULT_ENDPOINT
    key_file: Path = Path(DEFAULT_KEY_FILE)
    env_key: str | None = None
    write: bool = False

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None, *, write: bool = False) -> Config:
        env = os.environ if environ is None else environ
        return cls(
            endpoint=check_endpoint(env.get("MATRIX_ENDPOINT") or DEFAULT_ENDPOINT),
            key_file=Path(env.get("MATRIX_API_KEY_FILE") or DEFAULT_KEY_FILE).expanduser(),
            env_key=(env.get("MATRIX_API_KEY") or "").strip() or None,
            write=write,
        )

    def api_key(self) -> str:
        """Read at every request, so replacing the file does not need a restart of the MCP client."""
        if self.env_key:
            return self._checked(self.env_key, "MATRIX_API_KEY")
        try:
            fd = os.open(self.key_file, os.O_RDONLY)
        except OSError as exc:
            raise ConfigError(f"no MATRIX API key: {self.key_file} cannot be read; {KEY_HELP}") from exc
        with os.fdopen(fd, encoding="utf-8", errors="replace") as handle:
            if stat.S_IMODE(os.fstat(handle.fileno()).st_mode) & 0o077:
                raise ConfigError(f"{self.key_file} can be read by other users; run: chmod 600 {self.key_file}")
            return self._checked(handle.read(1000).strip(), str(self.key_file))

    @staticmethod
    def _checked(key: str, source: str) -> str:
        if not key.startswith("mx_") or not key.isascii() or any(c.isspace() for c in key):
            raise ConfigError(f"{source} does not hold a MATRIX API key (mx_...); {KEY_HELP}")
        return key
