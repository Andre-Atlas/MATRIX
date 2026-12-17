"""L7 verification (C2): RBAC per role and key scope, project isolation, limits, error handling and
lineage of the file data-sets (`/api/v1/data-sets`). Complements `test_data_sets.py`."""

from __future__ import annotations

import base64
import hashlib
import uuid

import pytest
from rbac_helpers import api_key_headers
from sqlalchemy import select
from test_data_sets import _entry, _mk, _upload, _version, env  # noqa: F401 - `env` is a fixture
from test_rbac import _guards, _routes

from matrix_server.data_sets import service
from matrix_server.data_sets.models import DataSetFile, DataSetTag, DataSetVersion
from matrix_server.storage.models import ArtifactLineage

VIEWER, MEMBER, ADMIN = "viewer", "member", "admin"

# (method, path template, minimum role, needs an API key scope). Every route of the router must be
# listed (`test_every_route_has_a_policy`), so a new route cannot ship without an RBAC decision.
POLICY = [
    ("POST", "/api/v1/data-sets/_files/missing", MEMBER),
    ("POST", "/api/v1/data-sets", MEMBER),
    ("GET", "/api/v1/data-sets", VIEWER),
    ("GET", "/api/v1/data-sets/{name}", VIEWER),
    ("DELETE", "/api/v1/data-sets/{name}", ADMIN),
    ("POST", "/api/v1/data-sets/{name}/versions", MEMBER),
    ("GET", "/api/v1/data-sets/{name}/versions", VIEWER),
    ("GET", "/api/v1/data-sets/{name}/versions/{version}", VIEWER),
    ("GET", "/api/v1/data-sets/{name}/versions/{a}/diff/{b}", VIEWER),
    ("GET", "/api/v1/data-sets/{name}/versions/{version}/files/{file_path}", VIEWER),
    ("GET", "/api/v1/data-sets/{name}/tags", VIEWER),
    ("PUT", "/api/v1/data-sets/{name}/tags/{tag}", MEMBER),
    ("DELETE", "/api/v1/data-sets/{name}/tags/{tag}", MEMBER),
]
MUTATING = {"POST", "PUT", "DELETE"}


def _url(template: str, name: str = "ghost") -> str:
    return template.format(name=name, version="1", a="1", b="2", tag="t", file_path="x")


def _call(client, method: str, template: str, headers, name: str = "ghost"):
    kwargs = {"json": {}} if method in {"POST", "PUT"} else {}
    return client.request(method, _url(template, name), headers=headers or {}, **kwargs)


def test_every_route_has_a_policy(env):  # noqa: F811
    """The table above is the policy, and it is what the routes enforce: same minimum role and scope."""
    _client, app, *_ = env
    found: dict[tuple[str, str], tuple] = {}
    for route in _routes(app):
        if not route.path.startswith("/api/v1/data-sets"):
            continue
        specs = [g for g in _guards(route.dependant) if g != "platform"]
        assert len(specs) == 1, route.path
        for method in route.methods:
            found[(method, route.path.replace("{file_path:path}", "{file_path}"))] = (specs[0].min_role, specs[0].scope)
    from matrix_server.auth import Role

    expected = {}
    for method, template, min_role in POLICY:
        role = {VIEWER: Role.VIEWER, MEMBER: Role.MEMBER, ADMIN: Role.ADMIN}[min_role]
        scope = None if min_role == ADMIN else ("write" if method in MUTATING else "read")
        expected[(method, template)] = (role, scope)
    assert found == expected


@pytest.mark.parametrize("subject", ["anon", "viewer", "member", "admin", "owner", "key_all", "key_write",
                                     "key_read", "key_ingest"])
def test_rbac_matrix_per_role_and_key_scope(env, subject):  # noqa: F811
    client, app, pid, heads, _ = env
    factory = app.state.session_factory
    headers = {
        "anon": None,
        "viewer": heads["viewer"], "member": heads["member"], "admin": heads["admin"], "owner": heads["owner"],
        "key_all": api_key_headers(factory, pid),
        "key_write": api_key_headers(factory, pid, ("write",)),
        "key_read": api_key_headers(factory, pid, ("read",)),
        "key_ingest": api_key_headers(factory, pid, ("ingest",)),
    }[subject]
    for method, template, min_role in POLICY:
        resp = _call(client, method, template, headers)
        if subject == "anon":
            allowed = False
        elif subject in ("admin", "owner"):
            allowed = True
        elif subject == "member" or subject in ("key_all", "key_write"):
            allowed = min_role != ADMIN  # a project API key is never ADMIN
        elif subject in ("viewer", "key_read"):
            allowed = min_role == VIEWER
        else:  # key_ingest: write-only ingestion, no data-set route
            allowed = False
        denied = resp.status_code in (401, 403)
        assert denied == (not allowed), (subject, method, template, resp.status_code, resp.text)
        if subject == "anon":
            assert resp.status_code == 401


def test_session_of_another_project_is_not_a_member(env):  # noqa: F811
    client, _app, pid, heads, heads2 = env
    _mk(client, heads["member"])
    foreign = {**heads2["owner"], "X-Matrix-Project": pid}  # owner of p2 naming p1
    for method, template, _ in POLICY:
        resp = _call(client, method, template, foreign, name="corpus")
        assert resp.status_code in (403, 404), (method, template, resp.status_code)
    assert client.get("/api/v1/data-sets/corpus", headers=heads["viewer"]).status_code == 200  # untouched
    # An API key is bound to its project: naming another one is refused.
    key = api_key_headers(_app.state.session_factory, pid)
    other_pid = heads2["owner"]["X-Matrix-Project"]
    assert client.get("/api/v1/data-sets", headers={**key, "X-Matrix-Project": other_pid}).status_code == 404


def test_api_key_works_end_to_end_with_write_scope(env):  # noqa: F811
    client, app, pid, heads, _ = env
    key = api_key_headers(app.state.session_factory, pid, ("read", "write"))
    assert client.post("/api/v1/data-sets", json={"name": "bykey"}, headers=key).status_code == 201
    art = _upload(client, key, b"k")
    assert _version(client, key, [_entry(art, "k")], name="bykey").status_code == 201
    ds = client.get("/api/v1/data-sets/bykey", headers=key).json()
    assert ds["created_by"] == "api_key"
    assert client.delete("/api/v1/data-sets/bykey", headers=key).status_code == 403
    assert client.delete("/api/v1/data-sets/bykey", headers=heads["admin"]).status_code == 204


# --- project isolation ----------------------------------------------------------------------------


def test_isolation_between_projects_on_every_route(env):  # noqa: F811
    client, app, pid, heads, heads2 = env
    m1, m2 = heads["member"], heads2["member"]
    _mk(client, m1, "shared-name")
    a1 = _upload(client, m1, b"same-bytes", "a.bin")
    _version(client, m1, [_entry(a1, "a.bin")], name="shared-name")
    client.put("/api/v1/data-sets/shared-name/tags/prod", json={"version": 1}, headers=m1)
    # Project 2 holds nothing of project 1, on any route, with any of its roles.
    for role in ("viewer", "member", "admin", "owner"):
        h = heads2[role]
        assert client.get("/api/v1/data-sets", headers=h).json()["items"] == []
        for path in ("", "/versions", "/versions/1", "/versions/latest", "/versions/prod", "/tags",
                     "/versions/1/diff/1", "/versions/1/files/a.bin"):
            assert client.get(f"/api/v1/data-sets/shared-name{path}", headers=h).status_code == 404, (role, path)
    assert client.put("/api/v1/data-sets/shared-name/tags/x", json={"version": 1}, headers=m2).status_code == 404
    assert client.delete("/api/v1/data-sets/shared-name/tags/prod", headers=m2).status_code == 404
    assert _version(client, m2, [{"path": "a.bin", "artifact_id": a1["id"]}], name="shared-name").status_code == 404
    assert client.delete("/api/v1/data-sets/shared-name", headers=heads2["admin"]).status_code == 404
    # The digest of a blob of project 1 is "missing" for project 2 and cannot be referenced.
    assert client.post("/api/v1/data-sets/_files/missing", json={"sha256": [a1["sha256"]]}, headers=m2).json() == {
        "missing": [a1["sha256"]]}
    assert client.post("/api/v1/data-sets/_files/missing", json={"sha256": [a1["sha256"]]}, headers=m1).json() == {
        "missing": []}
    assert client.post("/api/v1/data-sets", json={"name": "shared-name"}, headers=m2).status_code == 201
    r = _version(client, m2, [{"path": "a.bin", "sha256": a1["sha256"]}], name="shared-name")
    assert r.status_code == 422 and "no artifact" in r.json()["detail"]
    assert _version(client, m2, [{"path": "a.bin", "artifact_id": a1["id"], "sha256": a1["sha256"]}],
                    name="shared-name").status_code == 422
    # Same content uploaded to project 2 is a different blob: each project keeps its own copy and
    # numbering, and deleting the data-set or the artifact of one never touches the other.
    a2 = _upload(client, m2, b"same-bytes", "a.bin")
    assert a2["sha256"] == a1["sha256"] and a2["id"] != a1["id"]
    v2 = _version(client, m2, [_entry(a2, "a.bin")], name="shared-name")
    assert v2.status_code == 201 and v2.json()["version"] == 1 and v2.json()["id"] != a1["id"]
    assert client.get("/api/v1/data-sets/shared-name/versions/1/files/a.bin", headers=m2).content == b"same-bytes"
    assert client.get("/api/v1/data-sets/shared-name/versions/prod", headers=m2).status_code == 404  # tags too
    assert client.delete("/api/v1/data-sets/shared-name", headers=heads2["admin"]).status_code == 204
    assert client.delete(f"/api/v1/artifacts/{a2['id']}", headers=m2).status_code == 204
    assert client.get("/api/v1/data-sets/shared-name/versions/1/files/a.bin", headers=m1).content == b"same-bytes"
    assert client.delete(f"/api/v1/artifacts/{a1['id']}", headers=m2).status_code == 404
    assert client.get("/api/v1/data-sets/shared-name/versions/prod", headers=m1).status_code == 200
    with app.state.session_factory() as s:
        assert {r for r in s.scalars(select(DataSetFile.project_id))} == {pid}


def test_blob_in_use_is_scoped_to_the_project(env):  # noqa: F811
    client, app, pid, heads, heads2 = env
    m1, m2 = heads["member"], heads2["member"]
    _mk(client, m1)
    a1 = _upload(client, m1, b"payload")
    a2 = _upload(client, m2, b"payload")
    _version(client, m1, [_entry(a1, "p")])
    with app.state.session_factory() as s:
        assert service.blob_in_use(s, pid, a1["sha256"]) is True
        assert service.blob_in_use(s, heads2["owner"]["X-Matrix-Project"], a1["sha256"]) is False
    # Project 2 is not blocked by project 1's data-set, which uses the same digest.
    assert client.delete(f"/api/v1/artifacts/{a2['id']}", headers=m2).status_code == 204


def test_classify_version_ref_scopes_by_project(env):  # noqa: F811
    client, app, pid, heads, heads2 = env
    m1 = heads["member"]
    _mk(client, m1)
    a = _upload(client, m1, b"z")
    ver = _version(client, m1, [_entry(a, "z")]).json()
    other_pid = heads2["owner"]["X-Matrix-Project"]
    with app.state.session_factory() as s:
        assert service.classify_version_ref(s, pid, ver["id"]) == "own"
        assert service.classify_version_ref(s, other_pid, ver["id"]) == "foreign"
        assert service.classify_version_ref(s, pid, uuid.uuid4().hex) is None
        assert service.version_by_id(s, other_pid, ver["id"]) is None
        assert service.version_by_id(s, pid, ver["id"]).version == 1


# --- limits ----------------------------------------------------------------------------------------


def _b64(raw: str) -> str:
    return base64.urlsafe_b64encode(raw.encode()).decode()


def test_page_size_bounds(env):  # noqa: F811
    client, _app, _pid, heads, _ = env
    v = heads["viewer"]
    _mk(client, heads["member"])
    a = _upload(client, heads["member"], b"x")
    _version(client, heads["member"], [_entry(a, "x")])
    bounds = {
        "/api/v1/data-sets": 200,
        "/api/v1/data-sets/corpus/versions": 200,
        "/api/v1/data-sets/corpus/versions/1": 1000,
        "/api/v1/data-sets/corpus/versions/1/diff/1": 1000,
    }
    for path, top in bounds.items():
        assert client.get(f"{path}?limit={top}", headers=v).status_code == 200, path
        assert client.get(f"{path}?limit={top + 1}", headers=v).status_code == 422, path
        assert client.get(f"{path}?limit=0", headers=v).status_code == 422, path
        assert client.get(f"{path}?limit=-5", headers=v).status_code == 422, path
        assert client.get(f"{path}?limit=abc", headers=v).status_code == 422, path


def test_pagination_is_complete_and_never_repeats(env):  # noqa: F811
    client, _app, _pid, heads, _ = env
    m = heads["member"]
    for i in range(7):
        _mk(client, m, f"set-{i}")
    seen, cursor = [], None
    while True:
        page = client.get("/api/v1/data-sets?limit=3" + (f"&cursor={cursor}" if cursor else ""), headers=m).json()
        seen += [d["name"] for d in page["items"]]
        cursor = page["next_cursor"]
        if not cursor:
            break
    assert seen == [f"set-{i}" for i in range(7)]


@pytest.mark.parametrize("cursor", ["@@@", "====", "!!", _b64("a\x00b"), "/w==", "gA=="])
def test_bad_cursors_are_400_never_500(env, cursor):  # noqa: F811
    client, _app, _pid, heads, _ = env
    v = heads["viewer"]
    _mk(client, heads["member"])
    a = _upload(client, heads["member"], b"x")
    _version(client, heads["member"], [_entry(a, "x")])
    for path in ("/api/v1/data-sets", "/api/v1/data-sets/corpus/versions/1", "/api/v1/data-sets/corpus/versions/1/diff/1"):
        assert client.get(path, params={"cursor": cursor}, headers=v).status_code == 400, path


def test_nul_in_prefix_and_path_never_reaches_the_database(env):  # noqa: F811
    client, _app, _pid, heads, _ = env
    v = heads["viewer"]
    _mk(client, heads["member"])
    a = _upload(client, heads["member"], b"x")
    _version(client, heads["member"], [_entry(a, "x")])
    assert client.get("/api/v1/data-sets/corpus/versions/1", params={"prefix": "a\x00b"}, headers=v).status_code in (400, 422)
    assert client.get("/api/v1/data-sets/corpus/versions/1/files/a%00b", headers=v).status_code == 404
    assert client.get("/api/v1/data-sets/co%00rpus", headers=v).status_code == 404
    assert client.get("/api/v1/data-sets/corpus/versions/1%00", headers=v).status_code == 404
    assert client.put("/api/v1/data-sets/corpus/tags/a%00b", json={"version": 1}, headers=heads["member"]).status_code == 422
    assert client.delete("/api/v1/data-sets/corpus/tags/a%00b", headers=heads["member"]).status_code == 404


@pytest.mark.parametrize("ref", ["0", "-1", "v0", "vv1", "1e3", "1.0", " ", "9" * 30, "٣", "v٣", "latest ",
                                 "LATEST", "%", "a b", "x" * 5000])
def test_odd_version_refs_are_404_not_500(env, ref):  # noqa: F811
    client, _app, _pid, heads, _ = env
    v = heads["viewer"]
    _mk(client, heads["member"])
    a = _upload(client, heads["member"], b"x")
    _version(client, heads["member"], [_entry(a, "x")])
    for path in (f"/versions/{ref}", f"/versions/{ref}/diff/1", f"/versions/1/diff/{ref}", f"/versions/{ref}/files/x"):
        resp = client.get(f"/api/v1/data-sets/corpus{path}", headers=v)
        # "latest " is stripped to `latest`; every other odd reference does not exist.
        assert resp.status_code in (200, 404), (ref, path, resp.status_code)
    if ref not in ("latest ",):
        assert client.get(f"/api/v1/data-sets/corpus/versions/{ref}", headers=v).status_code == 404


def test_numeric_inputs_beyond_the_integer_range_are_rejected(env):  # noqa: F811
    client, _app, _pid, heads, _ = env
    m = heads["member"]
    _mk(client, m)
    a = _upload(client, m, b"x")
    _version(client, m, [_entry(a, "x")])
    huge = 2**63
    assert client.put("/api/v1/data-sets/corpus/tags/t", json={"version": huge}, headers=m).status_code == 422
    assert client.get(f"/api/v1/data-sets/corpus/versions?cursor={huge}", headers=m).status_code == 422
    assert _version(client, m, [_entry(a, "x")], parent_version=huge).status_code == 422
    assert _version(client, m, [{"path": "x", "artifact_id": a["id"], "size": huge}]).status_code == 422


def test_field_length_limits(env):  # noqa: F811
    client, _app, _pid, heads, _ = env
    m = heads["member"]
    assert client.post("/api/v1/data-sets", json={"name": "n" * 128, "description": "d" * 4000}, headers=m).status_code == 201
    assert client.post("/api/v1/data-sets", json={"name": "n" * 129}, headers=m).status_code == 422
    assert client.post("/api/v1/data-sets", json={"name": "ok", "description": "d" * 4001}, headers=m).status_code == 422
    _mk(client, m)
    a = _upload(client, m, b"x")
    entry = _entry(a, "x")
    assert _version(client, m, [entry], message="m" * 4001).status_code == 422
    assert _version(client, m, [entry], message="m" * 4000).status_code == 201
    # A path of exactly 1024 characters with segments of at most 255 is accepted, one more is not.
    ok = "/".join(["s" * 255] * 3 + ["s" * 128, "s" * 127])
    assert len(ok) == 1024
    assert _version(client, m, [_entry(a, ok)]).status_code == 201
    assert client.get(f"/api/v1/data-sets/corpus/versions/latest/files/{ok}", headers=m).content == b"x"
    assert _version(client, m, [_entry(a, ok + "y")]).status_code == 422
    # Media type: 127 chars fit the column; longer is refused before reaching the database.
    long_type = "application/" + "a" * 62
    assert _version(client, m, [{**entry, "path": "t", "media_type": long_type}]).status_code == 201
    assert _version(client, m, [{**entry, "path": "t2", "media_type": "application/" + "a" * 300}]).status_code == 422
    assert _version(client, m, [{**entry, "path": "t3", "media_type": "no-slash"}]).status_code == 422
    # Tags: 64 characters at most, starting with a letter.
    assert client.put(f"/api/v1/data-sets/corpus/tags/{'t' * 64}", json={"version": 1}, headers=m).status_code == 200
    assert client.put(f"/api/v1/data-sets/corpus/tags/{'t' * 65}", json={"version": 1}, headers=m).status_code == 422


def test_missing_files_check_validates_and_bounds(env):  # noqa: F811
    client, _app, _pid, heads, _ = env
    m = heads["member"]
    url = "/api/v1/data-sets/_files/missing"
    assert client.post(url, json={"sha256": ["zz"]}, headers=m).status_code == 422
    assert client.post(url, json={"sha256": ["a" * 63]}, headers=m).status_code == 422
    assert client.post(url, json={"sha256": ["a" * 65]}, headers=m).status_code == 422
    assert client.post(url, json={"sha256": []}, headers=m).status_code == 422
    assert client.post(url, json={}, headers=m).status_code == 422
    digests = [hashlib.sha256(str(i).encode()).hexdigest() for i in range(10_000)]
    assert client.post(url, json={"sha256": digests}, headers=m).json() == {"missing": sorted(digests)}
    assert client.post(url, json={"sha256": digests + ["a" * 64]}, headers=m).status_code == 422


def test_manifest_above_the_json_limit_is_accepted_up_to_the_file_cap(env):  # noqa: F811
    """The contract allows 100 000 files per version; at ~130 bytes an entry that is ~13 MB, above the
    2 MB JSON limit of the API, so the manifest route has its own bound (`max_body_bytes`)."""
    client, _app, _pid, heads, _ = env
    m = heads["member"]
    _mk(client, m)
    a = _upload(client, m, b"x")
    n = 20_000  # ~2.6 MB of JSON
    entries = [{"path": f"shard/{i:06d}/part-{i:06d}.parquet", "sha256": a["sha256"], "size": a["size"]} for i in range(n)]
    resp = _version(client, m, entries)
    assert resp.status_code == 201, resp.text[:200]
    assert resp.json()["file_count"] == n
    page = client.get("/api/v1/data-sets/corpus/versions/1?limit=1000", headers=m).json()["files"]
    assert len(page["items"]) == 1000 and page["next_cursor"]
    # Beyond the overall body bound the answer is a clean 413, never a hang or a 500.
    big = [{"path": f"p/{i:07d}" + "x" * 900, "sha256": a["sha256"], "size": a["size"]} for i in range(12_000)]
    assert _version(client, m, big).status_code == 413


# --- error handling --------------------------------------------------------------------------------


def test_validation_errors_are_422_with_a_reason(env):  # noqa: F811
    client, _app, _pid, heads, _ = env
    m = heads["member"]
    _mk(client, m)
    a = _upload(client, m, b"x")
    cases = [
        ({"files": "nope"}, 422),
        ({"files": [None]}, 422),
        ({"files": [{"path": 5, "artifact_id": a["id"]}]}, 422),
        ({"files": [{"path": "x", "artifact_id": a["id"], "size": -1}]}, 422),
        ({"files": [{"path": "x", "sha256": "G" * 64}]}, 422),
        ({"files": [{"path": "x", "artifact_id": a["id"]}], "parent_version": 0}, 422),
        ({"files": [{"path": "x", "artifact_id": a["id"]}], "message": 5}, 422),
        ({}, 422),
    ]
    for body, status in cases:
        resp = client.post("/api/v1/data-sets/corpus/versions", json=body, headers=m)
        assert resp.status_code == status, (body, resp.text)
        assert resp.json()["detail"], body
    assert client.post("/api/v1/data-sets/corpus/versions", content=b"{not json", headers={**m, "content-type": "application/json"}).status_code == 422
    r = _version(client, m, [{"path": "x", "artifact_id": a["id"], "size": 99}])
    assert r.status_code == 422 and "size does not match" in r.json()["detail"]
    assert client.post("/api/v1/data-sets", json={"name": "bad name"}, headers=m).json()["detail"]
    assert client.get("/api/v1/data-sets/corpus/versions/1/diff/2?kind=nope", headers=m).status_code == 422
    assert client.post("/api/v1/data-sets", json={"name": "k", "kind": "golden"}, headers=m).status_code == 422


def test_pending_artifact_cannot_be_referenced(env):  # noqa: F811
    client, app, _pid, heads, _ = env
    m = heads["member"]
    _mk(client, m)
    art = _upload(client, m, b"x")
    from matrix_server.artifacts.models import Artifact

    with app.state.session_factory() as s:
        row = s.get(Artifact, art["id"])
        row.status = "pending"
        s.commit()
    r = _version(client, m, [_entry(art, "x")])
    assert r.status_code == 422
    r2 = _version(client, m, [{"path": "x", "sha256": art["sha256"]}])
    assert r2.status_code == 422
    assert client.post("/api/v1/data-sets/_files/missing", json={"sha256": [art["sha256"]]}, headers=m).json()[
        "missing"] == [art["sha256"]]


def test_failed_version_leaves_nothing_behind(env):  # noqa: F811
    client, app, _pid, heads, _ = env
    m = heads["member"]
    _mk(client, m)
    a = _upload(client, m, b"x")
    assert _version(client, m, [_entry(a, "ok"), {"path": "bad", "artifact_id": "nope"}]).status_code == 422
    with app.state.session_factory() as s:
        assert s.scalar(select(DataSetVersion.id).limit(1)) is None
        assert s.scalar(select(DataSetFile.path).limit(1)) is None
    assert _version(client, m, [_entry(a, "ok")]).json()["version"] == 1  # numbering not consumed


def test_blob_missing_from_the_store_is_404_not_500(env):  # noqa: F811
    client, app, pid, heads, _ = env
    m = heads["member"]
    _mk(client, m)
    a = _upload(client, m, b"vanishing")
    _version(client, m, [_entry(a, "v")])
    from matrix_server.api.artifacts import get_store

    get_store(app).delete(pid, a["sha256"])
    resp = client.get("/api/v1/data-sets/corpus/versions/1/files/v", headers=m)
    assert resp.status_code == 404 and resp.json()["detail"] == "file content not found"


class _PresigningStore:
    """Wraps the local store and answers `presign_get` like S3 does."""

    def __init__(self, inner):
        self._inner = inner
        self.calls: list[tuple] = []

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def presign_get(self, project_id, sha256, ttl, *, filename, media_type):
        from datetime import UTC, datetime

        from matrix_server.artifacts import PresignedRequest

        self.calls.append((project_id, sha256, ttl, filename, media_type))
        return PresignedRequest(method="GET", url=f"https://s3.test/{project_id}/{sha256}?sig=1", expires_at=datetime.now(UTC))


def test_download_redirects_to_the_presigned_url_with_security_headers(env):  # noqa: F811
    client, app, pid, heads, heads2 = env
    m = heads["member"]
    _mk(client, m)
    a = _upload(client, m, b"blob", "d.bin")
    _version(client, m, [_entry(a, "dir/d.bin")])
    from matrix_server.api.artifacts import get_store

    store = _PresigningStore(get_store(app))
    app.state.artifact_store = store
    resp = client.get("/api/v1/data-sets/corpus/versions/1/files/dir/d.bin", headers=m, follow_redirects=False)
    assert resp.status_code == 302
    assert resp.headers["location"] == f"https://s3.test/{pid}/{a['sha256']}?sig=1"
    assert resp.headers["x-content-sha256"] == a["sha256"]
    assert resp.headers["cache-control"] == "private, no-store" and resp.headers["x-content-type-options"] == "nosniff"
    assert store.calls == [(pid, a["sha256"], app.state.settings.artifact_url_ttl_seconds, "d.bin", "application/octet-stream")]
    # An inline-safe image requested inline is streamed (never redirected); another project gets no URL.
    assert client.get("/api/v1/data-sets/corpus/versions/1/files/dir/d.bin", headers=heads2["member"]).status_code == 404
    assert len(store.calls) == 1


def test_download_normalizes_unicode_paths(env):  # noqa: F811
    client, _app, _pid, heads, _ = env
    m = heads["member"]
    _mk(client, m)
    a = _upload(client, m, b"x")
    _version(client, m, [{"path": "café/menu.txt", "artifact_id": a["id"]}])  # stored as NFC
    nfc = client.get("/api/v1/data-sets/corpus/versions/1/files/café/menu.txt", headers=m)
    nfd = client.get("/api/v1/data-sets/corpus/versions/1/files/café/menu.txt", headers=m)
    assert nfc.status_code == nfd.status_code == 200


# --- tags ------------------------------------------------------------------------------------------


@pytest.mark.parametrize("tag", ["v1", "V12", "v123456789"])
def test_a_tag_cannot_shadow_a_version_reference(env, tag):  # noqa: F811
    client, _app, _pid, heads, _ = env
    m = heads["member"]
    _mk(client, m)
    a, b = _upload(client, m, b"1"), _upload(client, m, b"22")
    _version(client, m, [_entry(a, "x")])
    _version(client, m, [_entry(a, "x"), _entry(b, "y")])
    # `v1` always means version 1, so a tag named like that would point to something nobody could read.
    assert client.put(f"/api/v1/data-sets/corpus/tags/{tag}", json={"version": 2}, headers=m).status_code == 422
    assert client.get("/api/v1/data-sets/corpus/versions/v1", headers=m).json()["version"]["version"] == 1


def test_concurrent_tag_writes_do_not_fail(env):  # noqa: F811
    import concurrent.futures

    client, app, _pid, heads, _ = env
    m = heads["member"]
    _mk(client, m)
    a, b = _upload(client, m, b"1"), _upload(client, m, b"22")
    _version(client, m, [_entry(a, "x")])
    _version(client, m, [_entry(a, "x"), _entry(b, "y")])

    def put(i):
        return client.put("/api/v1/data-sets/corpus/tags/prod", json={"version": 1 + i % 2}, headers=m).status_code

    with concurrent.futures.ThreadPoolExecutor(6) as pool:
        codes = list(pool.map(put, range(12)))
    if app.state.db_engine.dialect.name == "postgresql":
        assert set(codes) == {200}  # writers are serialized on the data-set row
    else:
        assert set(codes) <= {200, 409} and 200 in codes  # a lost race is a clean 409, never a 500
    tags = client.get("/api/v1/data-sets/corpus/tags", headers=m).json()["items"]
    assert [t["tag"] for t in tags].count("prod") == 1


# --- lineage ---------------------------------------------------------------------------------------


def _node_kinds(lineage: dict) -> dict[str, str]:
    return {n["id"]: n["kind"] for n in lineage["nodes"]}


def test_lineage_links_data_set_versions_commits_datasets_and_runs(env):  # noqa: F811
    client, app, pid, heads, heads2 = env
    m, v = heads["member"], heads["viewer"]
    _mk(client, m)
    a = _upload(client, m, b"x")
    ver = _version(client, m, [_entry(a, "x")]).json()
    ds = client.post("/api/v1/datasets", json={"name": "golden"}, headers=m)
    assert ds.status_code in (200, 201), ds.text
    run_files = client.post("/api/v1/runs", json={"name": "on-files", "dataset_version_id": ver["id"]}, headers=m).json()
    run_set = client.post("/api/v1/runs", json={"name": "on-set", "dataset_version_id": ds.json()["id"]}, headers=m)
    assert run_set.status_code == 201, run_set.text
    # Each run points up to the right kind of node; kinds are never mixed up.
    up = client.get(f"/api/v1/lineage?node=run:{run_files['id']}&direction=up", headers=v).json()
    assert _node_kinds(up)[f"data_set_version:{ver['id']}"] == "data_set_version"
    assert f"dataset:{ds.json()['id']}" not in _node_kinds(up)
    up2 = client.get(f"/api/v1/lineage?node=run:{run_set.json()['id']}&direction=up", headers=v).json()
    assert _node_kinds(up2)[f"dataset:{ds.json()['id']}"] == "dataset"
    assert not any(k == "data_set_version" for k in _node_kinds(up2).values())
    # Down from the version finds every run that consumed it, and only those.
    run_b = client.post("/api/v1/runs", json={"name": "again", "dataset_version_id": ver["id"]}, headers=m).json()
    down = client.get(f"/api/v1/lineage?node=data_set_version:{ver['id']}&direction=down", headers=v).json()
    assert {n["id"] for n in down["nodes"]} == {
        f"data_set_version:{ver['id']}", f"run:{run_files['id']}", f"run:{run_b['id']}"}
    assert {(e["from"], e["kind"]) for e in down["edges"]} == {(f"data_set_version:{ver['id']}", "trained_on")}
    # A project never reaches the runs of another through a version id.
    assert client.get(f"/api/v1/lineage?node=data_set_version:{ver['id']}", headers=heads2["viewer"]).status_code == 404
    foreign_run = client.post("/api/v1/runs", json={"name": "theirs"}, headers=heads2["member"]).json()
    assert client.get(f"/api/v1/lineage?node=run:{foreign_run['id']}&direction=up", headers=v).status_code == 404
    with app.state.session_factory() as s:
        rows = s.scalars(select(ArtifactLineage).where(ArtifactLineage.source_type == "data_set_version")).all()
        assert {r.target_id for r in rows} == {run_files["id"], run_b["id"]} and {r.project_id for r in rows} == {pid}


def test_force_deleting_a_data_set_does_not_break_the_lineage_of_its_runs(env):  # noqa: F811
    client, app, _pid, heads, _ = env
    m, v = heads["member"], heads["viewer"]
    _mk(client, m)
    a = _upload(client, m, b"x")
    ver = _version(client, m, [_entry(a, "x")]).json()
    run = client.post("/api/v1/runs", json={"name": "r", "dataset_version_id": ver["id"]}, headers=m).json()
    assert client.delete("/api/v1/data-sets/corpus?force=true", headers=heads["admin"]).status_code == 204
    resp = client.get(f"/api/v1/lineage?node=run:{run['id']}&direction=up", headers=v)
    assert resp.status_code == 200, resp.text
    nodes = resp.json()["nodes"]
    # The run is still there; no edge or node is left pointing at the deleted version as a live one.
    assert f"run:{run['id']}" in {n["id"] for n in nodes}
    assert not [n for n in nodes if n["kind"] == "data_set_version"]
    assert client.get(f"/api/v1/lineage?node=data_set_version:{ver['id']}", headers=v).status_code == 404
    with app.state.session_factory() as s:
        assert s.scalar(select(ArtifactLineage.id).where(ArtifactLineage.source_id == ver["id"]).limit(1)) is None
        assert s.scalar(select(DataSetTag).limit(1)) is None


def test_runs_cannot_name_a_deleted_or_foreign_version_afterwards(env):  # noqa: F811
    client, _app, _pid, heads, _ = env
    m = heads["member"]
    _mk(client, m)
    a = _upload(client, m, b"x")
    ver = _version(client, m, [_entry(a, "x")]).json()
    assert client.delete("/api/v1/data-sets/corpus", headers=heads["admin"]).status_code == 204
    resp = client.post("/api/v1/runs", json={"name": "late", "dataset_version_id": ver["id"]}, headers=m)
    assert resp.status_code == 422


def test_resolve_version_unit_rejects_non_ascii_digits():
    class FakeDs:
        id = "d"

    class FakeDb:
        def get(self, *_a):
            return None

        def scalar(self, *_a):
            return None

    with pytest.raises(service.NotFound):
        service.resolve_version(FakeDb(), FakeDs(), "٣")


def test_listing_data_sets_runs_a_constant_number_of_queries(env):  # noqa: F811
    from sqlalchemy import event

    client, app, _pid, heads, _ = env
    m = heads["member"]
    arts = [_upload(client, m, bytes([i])) for i in range(3)]
    for i in range(12):
        _mk(client, m, f"set-{i:02d}")
        if i % 3 != 0:  # a third has no version
            _version(client, m, [_entry(arts[0], "a")], name=f"set-{i:02d}")
            if i % 2:
                _version(client, m, [_entry(arts[0], "a"), _entry(arts[1], "b")], name=f"set-{i:02d}")
    statements: list[str] = []

    def count(_conn, _cursor, statement, *_rest):
        statements.append(statement)

    event.listen(app.state.db_engine, "before_cursor_execute", count)
    try:
        items = client.get("/api/v1/data-sets?limit=200", headers=m).json()["items"]
        small = len(statements)
        statements.clear()
        client.get("/api/v1/data-sets?limit=3", headers=m)
        few = len(statements)
    finally:
        event.remove(app.state.db_engine, "before_cursor_execute", count)
    assert len(items) == 12 and small == few  # same cost for 12 rows as for 3: no query per data-set
    by_name = {d["name"]: d for d in items}
    assert by_name["set-00"]["latest_version"] is None and by_name["set-00"]["version_count"] == 0
    assert by_name["set-01"]["version_count"] == 2 and by_name["set-01"]["latest_version"]["file_count"] == 2
    assert by_name["set-02"]["version_count"] == 1 and by_name["set-02"]["latest_version"]["version"] == 1
    assert items == sorted(items, key=lambda d: d["name"])


def test_concurrent_distinct_versions_are_numbered_without_gaps_or_duplicates(env):  # noqa: F811
    import concurrent.futures

    client, app, _pid, heads, _ = env
    m = heads["member"]
    _mk(client, m)
    arts = [_upload(client, m, f"blob-{i}".encode()) for i in range(6)]

    def push(i):
        return _version(client, m, [_entry(arts[i], f"f{i}")]).status_code

    with concurrent.futures.ThreadPoolExecutor(6) as pool:
        codes = list(pool.map(push, range(6)))
    listing = client.get("/api/v1/data-sets/corpus/versions", headers=m).json()["items"]
    numbers = sorted(v["version"] for v in listing)
    assert numbers == list(range(1, len(listing) + 1))  # no gaps, no duplicates, whatever the interleaving
    parents = {v["version"]: v["parent_version"] for v in listing}
    assert all(p is None or p < n for n, p in parents.items())
    if app.state.db_engine.dialect.name == "postgresql":
        assert codes == [201] * 6 and len(listing) == 6  # serialized on the data-set row
    else:
        assert set(codes) <= {201, 409} and codes.count(201) == len(listing)


def test_openapi_documents_every_route(env):  # noqa: F811
    client, _app, _pid, _heads, _ = env
    spec = client.get("/openapi.json").json()
    paths = {p for p in spec["paths"] if p.startswith("/api/v1/data-sets")}
    assert "/api/v1/data-sets/{name}/versions/{version}/files/{file_path}" in paths and len(paths) == 9


def test_manifest_is_resolved_before_the_quota_lock_is_taken(env, monkeypatch):  # noqa: F811
    """R-3: validating a large manifest and looking up its artifacts took ~7 s under the project's quota
    lock, stalling every upload of the project. The lookup now runs first; the lock only covers a cheap
    re-check of the artifact ids and the insert."""
    client, _app, _pid, heads, _ = env
    m = heads["member"]
    _mk(client, m)
    arts = [_upload(client, m, f"r3-{i}".encode()) for i in range(3)]
    events: list[str] = []
    real_resolve, real_lock = service.resolve_manifest, service.lock_for_new_version

    def resolve(*args, **kwargs):
        events.append("resolve")
        return real_resolve(*args, **kwargs)

    def lock(*args, **kwargs):
        events.append("lock")
        return real_lock(*args, **kwargs)

    monkeypatch.setattr(service, "resolve_manifest", resolve)
    monkeypatch.setattr(service, "lock_for_new_version", lock)
    assert _version(client, m, [_entry(a, f"f{i}") for i, a in enumerate(arts)]).status_code == 201
    assert events == ["resolve", "lock"]


def test_artifact_deleted_between_resolution_and_lock_fails_the_version(env, monkeypatch):  # noqa: F811
    """The other side of R-3: an artifact deleted after the unlocked lookup but before the lock (the DELETE
    saw no version using its content, so it removed the blob) must not end up in a version: 409, nothing
    written."""
    client, app, _pid, heads, _ = env
    m = heads["member"]
    _mk(client, m)
    keep, gone = _upload(client, m, b"keep"), _upload(client, m, b"gone")
    real_lock = service.lock_for_new_version

    def lock_after_a_concurrent_delete(*args, **kwargs):
        assert client.delete(f"/api/v1/artifacts/{gone['id']}", headers=heads["admin"]).status_code == 204
        return real_lock(*args, **kwargs)

    monkeypatch.setattr(service, "lock_for_new_version", lock_after_a_concurrent_delete)
    resp = _version(client, m, [_entry(keep, "k"), _entry(gone, "g")])
    assert resp.status_code == 409, resp.text
    assert "retry" in resp.json()["detail"]
    with app.state.session_factory() as db:
        assert db.scalar(select(DataSetVersion.id)) is None
        assert db.scalar(select(DataSetFile.path)) is None
