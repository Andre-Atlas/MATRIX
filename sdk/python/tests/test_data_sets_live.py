"""SDK data-sets (L7) against a real MATRIX server: `uvicorn` over loopback in a subprocess (the
server's own virtualenv), real HTTP, real streaming uploads, real artifact store on disk.

The in-memory fake of `test_data_sets_sdk.py` only checks what the SDK sends; this checks that the
server accepts it and that what comes back is what the SDK expects. The server is found at
`$MATRIX_SERVER_DIR` or `../../server` (this repository); without its virtualenv the module is
skipped with that exact reason. With `MATRIX_TEST_DATABASE_URL` the server runs on a private
PostgreSQL schema, else on SQLite.
"""

from __future__ import annotations

import hashlib
import os
import socket
import subprocess
import time
import uuid
from pathlib import Path

import httpx
import pytest

import matrix_sdk as mx
from matrix_sdk import data_sets

SERVER_DIR = Path(os.environ.get("MATRIX_SERVER_DIR") or Path(__file__).resolve().parents[3] / "server")
SERVER_PYTHON = SERVER_DIR / ".venv" / "bin" / "python"
PG_URL = os.environ.get("MATRIX_TEST_DATABASE_URL")
ADMIN_TOKEN = "live-admin-token"

pytestmark = pytest.mark.skipif(not SERVER_PYTHON.exists(), reason="matrix-server virtualenv not found")


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _server_snippet(code: str, env: dict[str, str]) -> None:
    subprocess.run([str(SERVER_PYTHON), "-I", "-c", code], check=True, env=env, cwd=SERVER_DIR, timeout=60)


@pytest.fixture(scope="module")
def live(tmp_path_factory):
    """`(endpoint, artifact_dir, project_key)` of a running server."""
    tmp = tmp_path_factory.mktemp("live")
    schema = None
    env = {k: v for k, v in os.environ.items() if not k.startswith("MATRIX_") and "PROXY" not in k.upper()}
    if PG_URL:
        schema = f"sdkl7_{uuid.uuid4().hex[:10]}"
        admin = (
            "import sqlalchemy as sa, os\n"
            "e = sa.create_engine(os.environ['URL'])\n"
            "with e.begin() as c:\n"
            f"    c.execute(sa.text('CREATE SCHEMA {schema}'))\n"
        )
        _server_snippet(admin, {**env, "URL": PG_URL})
        sep = "&" if "?" in PG_URL else "?"
        db_url = f"{PG_URL}{sep}options=-csearch_path%3D{schema}"
    else:
        db_url = f"sqlite:///{tmp / 'live.db'}"
    port = _free_port()
    artifacts = tmp / "artifacts"
    server_env = {
        **env,
        "MATRIX_DATABASE_URL": db_url,
        "MATRIX_SPAN_STORE": "memory",
        "MATRIX_ARTIFACT_LOCAL_DIR": str(artifacts),
        "MATRIX_ADMIN_TOKEN": ADMIN_TOKEN,
    }
    log = (tmp / "server.log").open("wb")
    proc = subprocess.Popen(
        [str(SERVER_PYTHON), "-m", "uvicorn", "matrix_server.app:create_app", "--factory", "--host", "127.0.0.1",
         "--port", str(port), "--log-level", "warning"],
        env=server_env, cwd=SERVER_DIR, stdout=log, stderr=subprocess.STDOUT,
    )
    endpoint = f"http://127.0.0.1:{port}"
    try:
        deadline = time.monotonic() + 60
        while True:
            if proc.poll() is not None:
                raise RuntimeError(f"server exited early:\n{(tmp / 'server.log').read_text()}")
            try:
                if httpx.get(f"{endpoint}/health", timeout=1, trust_env=False).status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            if time.monotonic() > deadline:
                raise RuntimeError("server did not start")
            time.sleep(0.2)
        yield endpoint, artifacts, server_env
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()
        log.close()
        if schema:
            _server_snippet(
                "import sqlalchemy as sa, os\n"
                "e = sa.create_engine(os.environ['URL'])\n"
                "with e.begin() as c:\n"
                f"    c.execute(sa.text('DROP SCHEMA {schema} CASCADE'))\n",
                {**env, "URL": PG_URL},
            )


def _project(endpoint: str, name: str | None = None) -> str:
    """A new project; returns its API key (all scopes, never admin)."""
    resp = httpx.post(
        f"{endpoint}/api/v1/admin/projects", json={"name": name or f"p-{uuid.uuid4().hex[:8]}"},
        headers={"Authorization": f"Bearer {ADMIN_TOKEN}"}, trust_env=False,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["api_key"]


@pytest.fixture
def client(live):
    endpoint, _artifacts, _env = live
    c = mx.MatrixClient(_project(endpoint), endpoint, timeout=30.0)
    # The SDK honours proxy variables; the server is on loopback.
    yield c
    c._http.close()


def _write(root: Path, files: dict[str, bytes]) -> Path:
    for rel, data in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return root


def _artifact_count(client) -> int:
    total, cursor = 0, None
    while True:
        page = client._http.get("/api/v1/artifacts", params={"limit": 200, **({"cursor": cursor} if cursor else {})}).json()
        total += len(page["items"])
        cursor = page.get("next_cursor")
        if not cursor:
            return total


def test_push_diff_tags_and_pull_roundtrip(client, tmp_path):
    src = _write(tmp_path / "src", {
        "train/a.txt": b"alpha", "train/b.csv": b"x,y\n1,2\n", "readme.md": b"# corpus\n",
        "empty.bin": b"", "train/copy.csv": b"x,y\n1,2\n",
    })
    ds = client.data_sets
    assert ds.create("corpus", "live")["version_count"] == 0
    v1 = ds.upload_version("corpus", src, message="first")
    assert v1["created"] is True and v1["version"] == 1 and v1["file_count"] == 5 and v1["tags"] == ["latest"]
    assert v1["total_bytes"] == 5 + 8 + 9 + 0 + 8
    assert _artifact_count(client) == 4  # b.csv and copy.csv share one blob; the empty file is one too
    again = ds.upload_version("corpus", src)
    assert again["created"] is False and again["id"] == v1["id"] and _artifact_count(client) == 4
    (src / "train" / "a.txt").write_bytes(b"alpha-2")
    (src / "new.json").write_bytes(b"{}")
    (src / "readme.md").unlink()
    v2 = ds.upload_version("corpus", src, message="second")
    assert v2["version"] == 2 and v2["parent_version"] == 1 and _artifact_count(client) == 6  # only the two new blobs
    diff = ds.diff("corpus", 1, 2)
    assert [f["path"] for f in diff["added"]] == ["new.json"]
    assert [f["path"] for f in diff["removed"]] == ["readme.md"]
    assert [f["path"] for f in diff["modified"]] == ["train/a.txt"] and diff["unchanged_count"] == 3
    assert ds.diff("corpus", 1, "latest", kind="removed")["added"] == []
    assert data_sets.diff("corpus", "v1", "v2", kind="added", client=client)["modified"] == []
    ds.set_tag("corpus", "golden", 1)
    assert ds.get_version("corpus", "golden")["version"]["version"] == 1
    assert [v["version"] for v in ds.list_versions("corpus")["items"]] == [2, 1]
    assert ds.get("corpus")["tags"] == {"golden": 1}
    out = tmp_path / "pulled"
    files = ds.pull("corpus", "golden", out)
    assert sorted(p.relative_to(out).as_posix() for p in files) == [
        "empty.bin", "readme.md", "train/a.txt", "train/b.csv", "train/copy.csv"]
    assert (out / "train/a.txt").read_bytes() == b"alpha" and (out / "empty.bin").read_bytes() == b""
    assert (out / "readme.md").read_bytes() == b"# corpus\n"
    assert not list(out.rglob("*.part"))
    ds.delete_tag("corpus", "golden")
    with pytest.raises(httpx.HTTPStatusError) as err:
        ds.get_version("corpus", "golden")
    assert err.value.response.status_code == 404


def test_awkward_file_names_survive_the_url_and_the_manifest(client, tmp_path):
    names = {
        "dir with space/file name.txt": b"1",
        "q?mark/hash#tag/100%.txt": b"2",
        "caf\u00e9/\u65e5\u672c\u8a9e.txt": b"3",
        "plus+and&amp=eq/semi;colon,comma.txt": b"4",
        "dots/..hidden/.also.txt": b"5",
        "x/y/z/deep.bin": b"6",
    }
    src = _write(tmp_path / "src", names)
    v = client.data_sets.upload_version("odd", src)
    assert v["file_count"] == len(names)
    listed = {f["path"] for f in client.data_sets.list_files("odd")}
    assert listed == set(names)
    for rel, data in names.items():
        got = client.data_sets.download("odd", 1, rel, tmp_path / "dl" / rel)
        assert got.read_bytes() == data, rel
    pulled = client.data_sets.pull("odd", "latest", tmp_path / "pulled")
    assert len(pulled) == len(names)


def test_listing_paginates_across_pages_without_losing_or_repeating_files(client, tmp_path):
    n = 1105  # more than one page of 1000 for `list_files`, one blob thanks to deduplication
    src = tmp_path / "src"
    src.mkdir()
    for i in range(n):
        (src / f"f{i:05d}.txt").write_bytes(b"same")
    v = client.data_sets.upload_version("many", src)
    assert v["file_count"] == n and _artifact_count(client) == 1
    paths = [f["path"] for f in client.data_sets.list_files("many")]
    assert paths == sorted(paths) and len(paths) == len(set(paths)) == n
    assert [f["path"] for f in data_sets.list_files("many", prefix="f0010", client=client)] == [f"f0010{i}.txt" for i in range(10)]
    # Walking the diff with pages as small as 100 yields every change exactly once.
    (src / "f00000.txt").write_bytes(b"changed")
    client.data_sets.upload_version("many", src)
    changed, cursor = [], None
    while True:
        page = client.data_sets.diff("many", 1, 2, limit=1, cursor=cursor)
        changed += [m["path"] for m in page["modified"]]
        cursor = page["next_cursor"]
        if not cursor:
            break
    assert changed == ["f00000.txt"]


def test_large_file_streams_in_both_directions(client, tmp_path):
    big = tmp_path / "big.bin"
    block = os.urandom(1024 * 1024)
    with big.open("wb") as fh:
        for _ in range(19):  # 19 MiB: more than one 8 MiB chunk
            fh.write(block)
        fh.write(b"tail")
    v = client.data_sets.upload_version("big", [big])
    assert v["file_count"] == 1 and v["total_bytes"] == 19 * 1024 * 1024 + 4
    out = client.data_sets.download("big", "latest", "big.bin", tmp_path / "out" / "big.bin")
    assert hashlib.sha256(out.read_bytes()).hexdigest() == hashlib.sha256(big.read_bytes()).hexdigest()


def test_tampered_blob_is_detected_and_leaves_no_partial_file(live, client, tmp_path):
    _endpoint, artifacts, _env = live
    src = _write(tmp_path / "src", {"a.bin": b"original-bytes"})
    client.data_sets.upload_version("tamper", src)
    blobs = [p for p in artifacts.rglob("*") if p.is_file() and p.read_bytes() == b"original-bytes"]
    assert len(blobs) == 1
    blobs[0].write_bytes(b"tampered-bytes")  # same size, other content
    dest = tmp_path / "dl" / "a.bin"
    with pytest.raises(mx.MatrixError, match="sha256 mismatch"):
        data_sets.download("tamper", 1, "a.bin", dest, client=client)
    assert not dest.exists() and not dest.with_name("a.bin.part").exists()


def test_errors_surface_as_matrix_errors_with_the_server_reason(live, client, tmp_path):
    endpoint, _artifacts, _env = live
    src = _write(tmp_path / "src", {"a.txt": b"a"})
    with pytest.raises(mx.MatrixError, match="404"):
        data_sets.get("ghost", client=client)
    with pytest.raises(mx.MatrixError, match="404"):
        data_sets.list_files("ghost", client=client)
    with pytest.raises(mx.MatrixError, match="data-set not found"):
        data_sets.upload_version("ghost", src, create=False, client=client)
    data_sets.create("dup", client=client)
    with pytest.raises(mx.MatrixError, match="409"):
        data_sets.create("dup", client=client)
    with pytest.raises(mx.MatrixError, match="invalid data-set name"):
        data_sets.upload_version("bad name", src, client=client)
    with pytest.raises(mx.MatrixError, match="403"):  # a project API key is never ADMIN
        data_sets.delete("dup", client=client)
    with pytest.raises(mx.MatrixError, match="404"):
        data_sets.download("dup", 1, "a.txt", tmp_path / "x.txt", client=client)
    bad = mx.MatrixClient("mxk_not_a_key", endpoint)
    try:
        with pytest.raises(mx.MatrixError, match="401"):
            data_sets.create("nope", client=bad)
        with pytest.raises(mx.MatrixError, match="could not create data-set"):
            bad.data_sets.upload_version("nope", src)
    finally:
        bad._http.close()
    assert not (tmp_path / "x.txt").exists()


def test_two_projects_never_see_each_others_data_sets_through_the_sdk(live, client, tmp_path):
    endpoint, _artifacts, _env = live
    other = mx.MatrixClient(_project(endpoint), endpoint, timeout=30.0)
    try:
        src = _write(tmp_path / "src", {"secret.txt": b"only-for-project-1"})
        client.data_sets.upload_version("private", src)
        with pytest.raises(mx.MatrixError, match="404"):
            data_sets.get("private", client=other)
        assert other.data_sets.list()["items"] == []
        # Same bytes in the other project: its own artifact and its own numbering.
        v = other.data_sets.upload_version("private", src)
        assert v["version"] == 1
        assert _artifact_count(client) == 1 and _artifact_count(other) == 1
    finally:
        other._http.close()


def test_run_started_with_a_data_set_version_shows_up_in_lineage(client, tmp_path):
    src = _write(tmp_path / "src", {"a.txt": b"a"})
    ver = client.data_sets.upload_version("lineage", src)
    run = mx.start_run("trained", dataset_version=ver["id"], client=client, system_metrics=False, capture_git=False,
                       capture_env=False)
    try:
        run.log({"loss": 1.0})
    finally:
        run.finish()
    up = client._http.get("/api/v1/lineage", params={"node": f"run:{run.id}", "direction": "up"}).json()
    assert {n["id"]: n["kind"] for n in up["nodes"]}[f"data_set_version:{ver['id']}"] == "data_set_version"
    with pytest.raises(httpx.HTTPStatusError) as err:
        client._http.post("/api/v1/runs", json={"dataset_version_id": uuid.uuid4().hex}).raise_for_status()
    assert err.value.response.status_code == 422
