"""SDK data-sets (L7) against an in-memory server that mimics `/api/v1/data-sets` and the artifact upload."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from urllib.parse import unquote

import httpx
import pytest

import matrix_sdk as mx
from matrix_sdk import data_sets


class FakeDataSetsServer:
    def __init__(self) -> None:
        self.blobs: dict[str, bytes] = {}
        self.sets: dict[str, list[dict]] = {}
        self.uploads: list[str] = []
        self.raw_filenames: list[str] = []
        self.redirect_twice = False
        self.diff_params: list[dict] = []
        self.redirect_downloads = False
        self.corrupt = False
        self.auth_seen: list[tuple[str, str | None]] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        m, path = request.method, request.url.path
        self.auth_seen.append((request.url.host, request.headers.get("authorization")))
        if request.url.host == "storage.test":
            if self.redirect_twice:
                return httpx.Response(302, headers={"location": "https://storage2.test/blob"})
            return httpx.Response(200, content=b"tampered!" if self.corrupt else self.blobs[path.lstrip("/")])
        body = json.loads(request.content) if request.headers.get("content-type", "").startswith("application/json") else None
        if m == "POST" and path == "/api/v1/artifacts":
            sha = hashlib.sha256(request.content).hexdigest()
            self.blobs[sha] = request.content
            self.raw_filenames.append(request.headers["x-filename"])
            self.uploads.append(unquote(request.headers["x-filename"]))
            return httpx.Response(201, json={"id": sha[:8], "sha256": sha, "size": len(request.content)})
        if m == "POST" and path == "/api/v1/data-sets/_files/missing":
            return httpx.Response(200, json={"missing": [s for s in sorted(set(body["sha256"])) if s not in self.blobs]})
        if m == "POST" and path == "/api/v1/data-sets":
            if body["name"] in self.sets:
                return httpx.Response(409, json={"detail": "data-set already exists"})
            self.sets[body["name"]] = []
            return httpx.Response(201, json={"name": body["name"], "kind": "files", "version_count": 0})
        mm = re.fullmatch(r"/api/v1/data-sets/([^/]+)/versions", path)
        if m == "POST" and mm:
            versions = self.sets.get(mm.group(1))
            if versions is None:
                return httpx.Response(404, json={"detail": "data-set not found"})
            files = sorted(body["files"], key=lambda f: f["path"])
            if versions and [(f["path"], f["sha256"]) for f in versions[-1]["files"]] == [(f["path"], f["sha256"]) for f in files]:
                return httpx.Response(200, json={k: v for k, v in versions[-1].items() if k != "files"})
            v = {"version": len(versions) + 1, "dataset": mm.group(1), "file_count": len(files),
                 "message": body.get("message"), "files": files}
            versions.append(v)
            return httpx.Response(201, json={k: x for k, x in v.items() if k != "files"})
        mm = re.fullmatch(r"/api/v1/data-sets/([^/]+)/versions/([^/]+)/diff/([^/]+)", path)
        if m == "GET" and mm:
            self.diff_params.append(dict(request.url.params))
            return httpx.Response(200, json={"added": [], "removed": [], "modified": [], "unchanged_count": 0,
                                             "counts": {}, "next_cursor": None})
        mm = re.fullmatch(r"/api/v1/data-sets/([^/]+)/versions/([^/]+)", path)
        if m == "GET" and mm:
            if mm.group(1) not in self.sets:
                return httpx.Response(404, json={"detail": "data-set not found"})
            versions = self.sets[mm.group(1)]
            v = versions[-1] if mm.group(2) == "latest" else versions[int(mm.group(2)) - 1]
            items = [{**f, "artifact_id": None} for f in v["files"] if f["path"].startswith(request.url.params.get("prefix", ""))]
            return httpx.Response(200, json={"version": {k: x for k, x in v.items() if k != "files"},
                                             "files": {"items": items, "next_cursor": None}})
        mm = re.fullmatch(r"/api/v1/data-sets/([^/]+)/versions/([^/]+)/files/(.+)", path)
        if m == "GET" and mm:
            versions = self.sets[mm.group(1)]
            v = versions[-1] if mm.group(2) == "latest" else versions[int(mm.group(2)) - 1]
            f = next((f for f in v["files"] if f["path"] == mm.group(3)), None)
            if f is None:
                return httpx.Response(404, json={"detail": "file not found in this version"})
            if self.redirect_downloads:
                return httpx.Response(302, headers={"location": f"https://storage.test/{f['sha256']}", "x-content-sha256": f["sha256"]})
            data = b"tampered!" if self.corrupt else self.blobs[f["sha256"]]
            return httpx.Response(200, content=data, headers={"x-content-sha256": f["sha256"]})
        return httpx.Response(404, json={"detail": f"no route {m} {path}"})


@pytest.fixture
def server():
    return FakeDataSetsServer()


@pytest.fixture
def client(server):
    c = mx.MatrixClient("mx_k", "http://m.test", transport=httpx.MockTransport(server.handler))
    yield c
    c._http.close()


def _tree(root: Path) -> None:
    (root / "sub").mkdir(parents=True)
    (root / "a.txt").write_text("alpha")
    (root / "sub" / "b.csv").write_text("x,y\n1,2\n")
    (root / "sub" / "copy.csv").write_text("x,y\n1,2\n")  # same content as b.csv


def test_create_and_upload_directory_dedupes_and_is_idempotent(client, server, tmp_path):
    src = tmp_path / "src"
    _tree(src)
    assert data_sets.create("corpus", "demo", client=client)["name"] == "corpus"
    v1 = data_sets.upload_version("corpus", src, message="first", client=client)
    assert v1["version"] == 1 and v1["created"] is True and v1["file_count"] == 3
    assert len(server.uploads) == 2  # b.csv and copy.csv share one blob: sent once
    got = data_sets.get_version("corpus", client=client)
    assert [f["path"] for f in got["files"]["items"]] == ["a.txt", "sub/b.csv", "sub/copy.csv"]
    assert got["files"]["items"][1]["media_type"] == "text/csv"
    again = data_sets.upload_version("corpus", src, client=client)
    assert again["created"] is False and again["version"] == 1 and len(server.uploads) == 2
    (src / "a.txt").write_text("alpha2")
    v2 = data_sets.upload_version("corpus", src, client=client)
    assert v2["version"] == 2 and v2["created"] and server.uploads[-1] == "a.txt" and len(server.uploads) == 3
    assert data_sets.get_version("corpus", 1, prefix="sub/", client=client)["files"]["items"][0]["path"] == "sub/b.csv"


def test_upload_files_named_relative_to_common_parent(client, tmp_path):
    (tmp_path / "x" / "y").mkdir(parents=True)
    f1, f2 = tmp_path / "x" / "one.txt", tmp_path / "x" / "y" / "two.txt"
    f1.write_text("1")
    f2.write_text("2")
    v = client.data_sets.upload_version("auto", [f1, f2])  # created on the fly
    assert v["file_count"] == 2
    assert [f["path"] for f in client.data_sets.get_version("auto")["files"]["items"]] == ["one.txt", "y/two.txt"]
    with pytest.raises(FileNotFoundError):
        client.data_sets.upload_version("auto", [tmp_path / "missing.txt"])
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(ValueError):
        client.data_sets.upload_version("auto", empty)


def test_download_verifies_content_and_follows_redirect_without_credentials(client, server, tmp_path, monkeypatch):
    from matrix_sdk._net import client_kwargs

    monkeypatch.setattr(data_sets, "client_kwargs", lambda: client_kwargs(httpx.MockTransport(server.handler)))
    src = tmp_path / "src"
    _tree(src)
    data_sets.upload_version("corpus", src, client=client)
    out = data_sets.download("corpus", 1, "sub/b.csv", tmp_path / "out" / "b.csv", client=client)
    assert out.read_text() == "x,y\n1,2\n"
    server.redirect_downloads = True
    server.auth_seen.clear()
    out2 = data_sets.download("corpus", "latest", "a.txt", tmp_path / "a2.txt", client=client)
    assert out2.read_text() == "alpha"
    assert ("storage.test", None) in server.auth_seen  # the MATRIX key never reaches the storage host
    server.corrupt = True
    with pytest.raises(mx.MatrixError, match="sha256 mismatch"):
        data_sets.download("corpus", 1, "a.txt", tmp_path / "bad.txt", client=client)
    assert not (tmp_path / "bad.txt").exists() and not (tmp_path / "bad.txt.part").exists()
    server.corrupt = False
    with pytest.raises(mx.MatrixError, match="404"):
        data_sets.download("corpus", 1, "nope.txt", tmp_path / "n.txt", client=client)


def test_pull_and_errors(client, tmp_path):
    src = tmp_path / "src"
    _tree(src)
    client.data_sets.upload_version("corpus", src)
    files = client.data_sets.pull("corpus", 1, tmp_path / "dst")
    assert sorted(p.relative_to(tmp_path / "dst").as_posix() for p in files) == ["a.txt", "sub/b.csv", "sub/copy.csv"]
    with pytest.raises(mx.MatrixError, match="could not create the version"):
        client.data_sets.upload_version("ghost", src, create=False)
    with pytest.raises(mx.MatrixError):
        data_sets.create("corpus", client=client)  # 409 from the server


def test_non_ascii_and_percent_file_names_are_sent_percent_encoded(client, server, tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "\u65e5\u672c\u8a9e.txt").write_text("a")
    (src / "100%41.txt").write_text("b")
    data_sets.upload_version("corpus", src, client=client)
    assert all(name.isascii() for name in server.raw_filenames)  # httpx cannot send raw non-ASCII headers
    assert sorted(server.uploads) == ["100%41.txt", "\u65e5\u672c\u8a9e.txt"]  # the server unquotes them back


def test_a_second_redirect_from_the_storage_host_is_an_error_not_a_missing_file(client, server, tmp_path, monkeypatch):
    from matrix_sdk._net import client_kwargs

    monkeypatch.setattr(data_sets, "client_kwargs", lambda: client_kwargs(httpx.MockTransport(server.handler)))
    src = tmp_path / "src"
    _tree(src)
    data_sets.upload_version("corpus", src, client=client)
    server.redirect_downloads = True
    server.redirect_twice = True
    dest = tmp_path / "out.txt"
    with pytest.raises(mx.MatrixError, match="redirected again"):
        data_sets.download("corpus", 1, "a.txt", dest, client=client)
    assert not dest.exists() and not dest.with_name("out.txt.part").exists()


def test_module_helpers_pass_the_diff_kind_and_turn_http_errors_into_matrix_errors(client, server, tmp_path):
    data_sets.diff("corpus", 1, "latest", kind="removed", limit=5, client=client)
    assert server.diff_params == [{"limit": "5", "kind": "removed"}]
    with pytest.raises(mx.MatrixError, match="404"):
        data_sets.list_files("ghost", client=client)  # the fake answers 404 for unknown data-sets
    src = tmp_path / "src"
    _tree(src)
    data_sets.upload_version("corpus", src, client=client)
    assert [f["path"] for f in data_sets.list_files("corpus", prefix="sub/", client=client)] == ["sub/b.csv", "sub/copy.csv"]


def _paged_diff_client(seen: list[dict]):
    """A server whose diff has three pages; only the first answers the counts (as the real one does)."""
    pages = {
        None: ({"added": [{"path": "a"}], "removed": [], "modified": []}, "c1"),
        "c1": ({"added": [{"path": "b"}], "removed": [{"path": "x"}], "modified": []}, "c2"),
        "c2": ({"added": [], "removed": [], "modified": [{"path": "m"}]}, None),
    }

    def handler(request: httpx.Request) -> httpx.Response:
        params = dict(request.url.params)
        seen.append(params)
        body, nxt = pages[params.get("cursor")]
        counts = None if params.get("with_counts") == "false" else {"added": 2, "removed": 1, "modified": 1}
        return httpx.Response(200, json={
            "from_version": 1, "to_version": 2, **body,
            "unchanged_count": None if counts is None else 7, "counts": counts, "next_cursor": nxt,
        })

    return mx.MatrixClient("mx_k", "http://m.test", transport=httpx.MockTransport(handler))


def test_diff_asks_for_counts_on_the_first_page_only():
    seen: list[dict] = []
    c = _paged_diff_client(seen)
    first = c.data_sets.diff("corpus", 1, 2)
    assert "with_counts" not in seen[0] and first["counts"] == {"added": 2, "removed": 1, "modified": 1}
    # An existing caller paging with a cursor keeps getting the counts (the default did not change).
    later = c.data_sets.diff("corpus", 1, 2, cursor="c1")
    assert "with_counts" not in seen[1] and later["counts"] is not None
    skipped = c.data_sets.diff("corpus", 1, 2, cursor="c1", with_counts=False)
    assert seen[2]["with_counts"] == "false" and skipped["counts"] is None and skipped["unchanged_count"] is None
    c._http.close()


def test_module_level_diff_forwards_with_counts():
    seen: list[dict] = []
    c = _paged_diff_client(seen)
    skipped = mx.data_sets.diff("corpus", 1, 2, cursor="c1", with_counts=False, client=c)
    assert seen[0]["with_counts"] == "false" and skipped["counts"] is None
    c._http.close()


def test_diff_all_walks_the_pages_and_keeps_the_counts_of_the_first():
    seen: list[dict] = []
    c = _paged_diff_client(seen)
    whole = data_sets.diff_all("corpus", 1, 2, kind=None, limit=1, client=c)
    assert [p.get("with_counts") for p in seen] == [None, "false", "false"]
    assert [p.get("cursor") for p in seen] == [None, "c1", "c2"]
    assert [f["path"] for f in whole["added"]] == ["a", "b"] and [f["path"] for f in whole["removed"]] == ["x"]
    assert [f["path"] for f in whole["modified"]] == ["m"]
    assert whole["counts"] == {"added": 2, "removed": 1, "modified": 1} and whole["unchanged_count"] == 7
    assert whole["next_cursor"] is None
    c._http.close()


def test_redirected_downloads_share_one_storage_client_and_tls_context(client, server, tmp_path, monkeypatch):
    """C3-H4 / R-10 (cycle 5, D2): the storage-host client and its TLS context are built once, on the first
    redirect, and reused by every later file (pull, download, module helpers); shutdown closes it."""
    from matrix_sdk import _net
    from matrix_sdk._net import client_kwargs

    built: list[int] = []

    def counting_kwargs():
        built.append(1)
        return client_kwargs(httpx.MockTransport(server.handler))

    monkeypatch.setattr(data_sets, "client_kwargs", counting_kwargs)
    src = tmp_path / "src"
    _tree(src)
    client.data_sets.upload_version("corpus", src)
    client.data_sets.pull("corpus", 1, tmp_path / "plain")
    assert built == []  # no redirect, no storage client
    server.redirect_downloads = True
    files = client.data_sets.pull("corpus", 1, tmp_path / "dst")
    assert len(files) == 3
    client.data_sets.download("corpus", 1, "a.txt", tmp_path / "again.txt")
    data_sets.download("corpus", 1, "sub/b.csv", tmp_path / "b.csv", client=client)
    assert built == [1]  # one client for five redirected files
    assert ("storage.test", None) in server.auth_seen  # still without the MATRIX key
    storage = client.data_sets._storage
    assert storage is not None and not storage.is_closed
    client.shutdown()
    assert storage.is_closed
    # The TLS context honouring SSL_CERT_FILE/SSL_CERT_DIR is built once per value of those variables.
    assert _net.env_ssl_context() is _net.env_ssl_context()
    assert client_kwargs()["verify"] is _net.env_ssl_context()
