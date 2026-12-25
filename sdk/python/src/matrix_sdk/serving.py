"""Operator command `serve-version` (S1, ciclo 9): make a registry version callable on the local Ollama.

Runs on the operator's own machine (the Mac), never on the server: the server does not create models on
Ollama (ADR-016). Steps:

1. download the version's artifact from the registry (SHA-256 checked);
2. unpack it if it is a zip (an adapter or model directory) and decide what it is:
   - a LoRA adapter (`adapters.safetensors`, `adapter_model.safetensors`, `adapter_config.json`, or a single
     `.safetensors`/`.gguf` file when the version has a `lora_config`) -> `FROM <base>` + `ADAPTER <path>`;
   - a whole model (a `.gguf` file, or a directory with `config.json` and weights, e.g. a fused adapter)
     -> `FROM <path>`;
3. look at this machine's Ollama (`GET /api/tags`) before touching it: a tag that already exists is not
   overwritten unless this version is the one bound to it (or `replace=True`), and the base of an adapter must
   already be there, because `ollama create` would download a missing one;
4. write the Modelfile and run `ollama create <tag> -f Modelfile` here;
5. read the tag's digest from this machine's Ollama and bind the version to the tag with
   `PUT /api/v1/models/{id}/versions/{v}/serving`; the server checks the tag on its own Ollama.

    matrix-serve-version <model id> <version> [--tag name:v1] [--base qwen2.5:0.5b]
    python -m matrix_sdk.serving <model id> <version> ...

`MATRIX_API_KEY` and `MATRIX_ENDPOINT` select the server; `OLLAMA_HOST` the local Ollama.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import zipfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx

from .client import MatrixError, _seg

if TYPE_CHECKING:
    from .client import MatrixClient

TAG_RE = re.compile(r"^[a-z0-9][a-z0-9._/-]{0,150}(:[a-z0-9][a-z0-9._-]{0,60})?$")
_ADAPTER_FILES = ("adapters.safetensors", "adapter_model.safetensors", "adapter_config.json")
_MAX_UNPACKED_BYTES = 64 * 1024**3
_MAX_MEMBERS = 10_000
DEFAULT_OLLAMA_HOST = "http://127.0.0.1:11434"

Runner = Callable[[Sequence[str]], "subprocess.CompletedProcess[str]"]


@dataclass(frozen=True)
class Modelfile:
    kind: str  # "adapter" or "model"
    source: Path  # adapter (file or directory) or model (file or directory)
    base: str | None
    text: str


def default_tag(model_name: str, version: int) -> str:
    slug = re.sub(r"[^a-z0-9._-]+", "-", model_name.lower()).strip("-._") or "model"
    return f"matrix-{slug[:60]}:v{int(version)}"


def _safe_extract(archive: Path, dest: Path) -> Path:
    """Unzip without leaving `dest`: no absolute paths, `..`, links or zip bombs."""
    dest.mkdir(parents=True, exist_ok=True)
    root = dest.resolve()
    with zipfile.ZipFile(archive) as zf:
        members = zf.infolist()
        if len(members) > _MAX_MEMBERS:
            raise MatrixError(f"artifact archive has too many entries ({len(members)})")
        if sum(m.file_size for m in members) > _MAX_UNPACKED_BYTES:
            raise MatrixError("artifact archive unpacks to more than 64 GB")
        for member in members:
            mode = member.external_attr >> 16
            if stat.S_ISLNK(mode):
                raise MatrixError(f"artifact archive contains a link: {member.filename!r}")
            target = (root / member.filename).resolve()
            if target != root and root not in target.parents:
                raise MatrixError(f"artifact archive entry escapes the folder: {member.filename!r}")
        zf.extractall(root)
    entries = [p for p in root.iterdir() if not p.name.startswith(".")]
    # `log_model` zips a directory's contents; a single top folder is unwrapped too.
    if len(entries) == 1 and entries[0].is_dir():
        return entries[0]
    return root


def _is_gguf(path: Path) -> bool:
    try:
        with path.open("rb") as fh:
            return fh.read(4) == b"GGUF"
    except OSError:
        return False


def _check_base(base: str) -> str:
    clean = base.strip()
    if not clean or any(c in clean for c in "\r\n\"") or len(clean) > 500:
        raise MatrixError("base model must be one Ollama model name or path")
    if _is_cloud_name(clean):
        raise MatrixError(_CLOUD_BASE)
    return clean


_CLOUD_BASE = "Ollama cloud models run outside this machine; use a local base model"


def _is_cloud_name(name: str) -> bool:
    """`gpt-oss:120b-cloud`, `foo:cloud`, `foo-cloud:latest`, in any case (same rule as the server's)."""
    model, _, tag = name.lower().partition(":")
    return model.endswith("-cloud") or tag == "cloud" or tag.endswith("-cloud")


def _modelfile_path(path: Path) -> str:
    text = str(path)
    if any(c in text for c in '"\r\n'):
        raise MatrixError(f"artifact path cannot go in a Modelfile: {text!r}")
    return f'"{text}"' if any(c.isspace() for c in text) else text


def build_modelfile(
    artifact: Path, *, base: str | None, is_adapter: bool | None, lora_hint: bool = False
) -> Modelfile:
    """Modelfile for an unpacked artifact. `is_adapter=None` decides from the files; `lora_hint` (the version
    has a `lora_config`) tips a single `.gguf` file towards an adapter."""
    path = artifact.resolve()
    if path.is_dir():
        has_adapter = any((path / name).exists() for name in _ADAPTER_FILES)
        has_model = (path / "config.json").exists() and any(path.glob("*.safetensors"))
        if is_adapter is None:
            is_adapter = has_adapter or not has_model
        if not is_adapter and not has_model and not any(path.glob("*.gguf")):
            raise MatrixError("artifact folder has neither an adapter nor model weights (config.json + .safetensors)")
    elif path.is_file():
        if path.suffix not in (".gguf", ".safetensors", ".bin") and not _is_gguf(path):
            raise MatrixError(f"unsupported artifact file for Ollama: {path.name}")
        if is_adapter is None:
            is_adapter = lora_hint or not _is_gguf(path)
        if path.suffix == ".bin" and _is_gguf(path):
            gguf = path.with_suffix(".gguf")
            path.replace(gguf)
            path = gguf
        elif path.suffix == ".bin":
            st = path.with_suffix(".safetensors")
            path.replace(st)
            path = st
    else:
        raise MatrixError(f"artifact not found: {artifact}")
    if is_adapter:
        if base is None:
            raise MatrixError(
                "the artifact is a LoRA adapter: pass the base model it was trained on (--base, e.g. qwen2.5:0.5b)"
            )
        base = _check_base(base)
        text = f"FROM {base}\nADAPTER {_modelfile_path(path)}\n"
        return Modelfile(kind="adapter", source=path, base=base, text=text)
    return Modelfile(kind="model", source=path, base=None, text=f"FROM {_modelfile_path(path)}\n")


def _run(cmd: Sequence[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(list(cmd), capture_output=True, text=True, check=False)


def _ollama_url(host: str | None = None) -> str:
    """Base URL of this machine's Ollama. `OLLAMA_HOST` may be only a host, as the `ollama` command takes it: port
    11434 is implied, and a server that listens on every address (`0.0.0.0`) is reached on loopback."""
    raw = (host or os.environ.get("OLLAMA_HOST") or DEFAULT_OLLAMA_HOST).strip().rstrip("/")
    if "://" in raw:
        return raw
    url = httpx.URL(f"http://{raw}")
    if url.host in ("0.0.0.0", "::"):
        url = url.copy_with(host="127.0.0.1")
    return str(url if url.port else url.copy_with(port=11434)).rstrip("/")


def _canonical(name: str) -> str:
    lowered = name.strip().lower()
    return lowered if ":" in lowered.rsplit("/", 1)[-1] else f"{lowered}:latest"


def ollama_models(
    *, host: str | None = None, transport: httpx.BaseTransport | None = None
) -> dict[str, dict[str, Any]]:
    """What this machine's Ollama has (`GET /api/tags`), by canonical name."""
    with httpx.Client(timeout=10.0, trust_env=False, transport=transport) as http:
        resp = http.get(f"{_ollama_url(host)}/api/tags")
        resp.raise_for_status()
        rows = resp.json().get("models") or []
    out: dict[str, dict[str, Any]] = {}
    for row in rows:
        name = (row.get("name") or row.get("model")) if isinstance(row, dict) else None
        if isinstance(name, str):
            out[_canonical(name)] = row
    return out


def ollama_digest(tag: str, *, host: str | None = None, transport: httpx.BaseTransport | None = None) -> str | None:
    """Digest of `tag` on this machine's Ollama (`GET /api/tags`), or None if it is not listed."""
    digest = (ollama_models(host=host, transport=transport).get(_canonical(tag)) or {}).get("digest")
    return str(digest) if digest else None


def _is_path(name: str) -> bool:
    return name.startswith(("/", "./", "../", "~"))


def _check_tag_is_free(name: str, installed: dict[str, dict[str, Any]], bound: str | None) -> None:
    """`ollama create` over an existing tag replaces its weights without a word: another version, another project's
    model of the same name or the judge itself would silently become this one."""
    if _canonical(name) in installed and (not bound or _canonical(bound) != _canonical(name)):
        raise MatrixError(
            f"'{name}' already exists on this machine's Ollama and this version is not the one bound to it: pick "
            "another --tag, or pass --replace to overwrite it"
        )


def _pick_base(candidates: Sequence[str], installed: dict[str, dict[str, Any]], *, explicit: bool) -> str:
    """The first candidate that is on this machine. `ollama create` downloads a missing base on its own, so a base
    that is not here is refused; a path only counts when the operator typed it, never from the registry."""
    for raw in candidates:
        base = _check_base(raw)
        if _is_path(base):
            if explicit and Path(base).expanduser().exists():
                return str(Path(base).expanduser())
            continue
        row = installed.get(_canonical(base))
        if row is None:
            continue
        if row.get("remote_host") or row.get("remote_model"):
            raise MatrixError(_CLOUD_BASE)
        return base
    shown = ", ".join(repr(c) for c in candidates)
    raise MatrixError(
        f"base model {shown} is not on this machine's Ollama, and `ollama create` would download it: pass --base with "
        "the installed model the adapter was trained on (see `ollama list`), or `ollama pull` it yourself first"
    )


def serve_version(
    model_id: str,
    version: int,
    *,
    tag: str | None = None,
    base: str | None = None,
    is_adapter: bool | None = None,
    client: MatrixClient | None = None,
    ollama: str = "ollama",
    ollama_host: str | None = None,
    workdir: str | os.PathLike[str] | None = None,
    keep_files: bool = False,
    replace: bool = False,
    runner: Runner | None = None,
    ollama_transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Create the version's model on this machine's Ollama and bind the version to it. See the module doc.

    `replace` allows overwriting a tag that exists and is not the one this version is bound to."""
    from .tracking import _resolve_client

    http_client, owns = _resolve_client(client)
    run = runner or _run
    tmp = Path(tempfile.mkdtemp(prefix="matrix-serve-", dir=workdir))
    try:
        model = http_client.registry.get(model_id)
        mv = next((v for v in model.get("versions") or [] if int(v.get("version", -1)) == int(version)), None)
        if mv is None:
            mv = dict(http_client._request("GET", f"/api/v1/mlops/models/{_seg(model_id)}/versions/{int(version)}"))
        lora = mv.get("lora_config") or {}
        bases = [base] if base else [str(b) for b in (lora.get("base_model"), model.get("base_model")) if b]
        name = tag or default_tag(str(model.get("name") or model_id), version)
        if not TAG_RE.match(name):
            raise MatrixError(f"invalid Ollama tag {name!r} (lowercase name[:tag])")
        installed = ollama_models(host=ollama_host, transport=ollama_transport)
        if not replace:
            _check_tag_is_free(name, installed, (mv.get("serving") or {}).get("model"))

        downloaded = http_client.registry.download(model_id, version=int(version), dest_dir=tmp)
        artifact = _safe_extract(downloaded, tmp / "unpacked") if zipfile.is_zipfile(downloaded) else downloaded
        modelfile = build_modelfile(
            artifact, base=bases[0] if bases else None, is_adapter=is_adapter, lora_hint=bool(lora)
        )
        if modelfile.kind == "adapter":
            picked = _pick_base(bases, installed, explicit=bool(base))
            if picked != modelfile.base:
                modelfile = build_modelfile(modelfile.source, base=picked, is_adapter=True)
        mf_path = tmp / "Modelfile"
        mf_path.write_text(modelfile.text, encoding="utf-8")

        exe = shutil.which(ollama) or ollama
        proc = run([exe, "create", name, "-f", str(mf_path)])
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "").strip()[-500:]
            raise MatrixError(f"`ollama create {name}` failed (exit {proc.returncode}): {detail}")

        digest = ollama_digest(name, host=ollama_host, transport=ollama_transport)
        bound = http_client.registry.serve(model_id, int(version), name, digest=digest)
        return {
            "model_id": model_id,
            "version": int(version),
            "tag": name,
            "digest": digest,
            "kind": modelfile.kind,
            "base": modelfile.base,
            "modelfile": modelfile.text,
            "model_version": bound,
        }
    finally:
        if not keep_files:
            shutil.rmtree(tmp, ignore_errors=True)
        if owns:
            http_client._http.close()


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="serve-version",
        description="Create a registry version's model on this machine's Ollama and bind the version to it.",
    )
    p.add_argument("model_id")
    p.add_argument("version", type=int)
    p.add_argument("--tag", default=None, help="Ollama name to create (default: matrix-<model>:v<version>)")
    p.add_argument("--base", default=None, help="base model of a LoRA adapter (default: lora_config.base_model)")
    kind = p.add_mutually_exclusive_group()
    kind.add_argument("--adapter", dest="is_adapter", action="store_true", default=None, help="artifact is an adapter")
    kind.add_argument("--full-model", dest="is_adapter", action="store_false", help="artifact is a whole model")
    p.add_argument("--ollama", default="ollama", help="ollama executable")
    p.add_argument("--replace", action="store_true", help="overwrite a tag that exists and is not this version's")
    p.add_argument("--keep-files", action="store_true", help="keep the downloaded files and the Modelfile")
    return p


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        out = serve_version(
            args.model_id,
            args.version,
            tag=args.tag,
            base=args.base,
            is_adapter=args.is_adapter,
            ollama=args.ollama,
            keep_files=args.keep_files,
            replace=args.replace,
        )
    except (MatrixError, httpx.HTTPError) as exc:
        detail = ""
        if isinstance(exc, httpx.HTTPStatusError):
            try:
                detail = f": {exc.response.json().get('detail')}"
            except ValueError:
                detail = ""
        print(f"error: {exc}{detail}", file=sys.stderr)
        return 1
    print(f"served: {out['model_id']} v{out['version']} -> {out['tag']} ({out['kind']}, digest {out['digest']})")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
