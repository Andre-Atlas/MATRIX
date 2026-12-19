"""R3 / audit S-3: the manifest rows of a project's data-set versions are bounded by a quota."""

from __future__ import annotations

from test_data_sets import _entry, _mk, _upload, _version, env  # noqa: F401 - `env` is a fixture

from matrix_server.data_sets import service


def _limit(app, rows: int):
    app.state.settings.__dict__["data_set_max_project_files"] = rows


def test_default_project_quota_is_set(env):  # noqa: F811
    _client, app, *_ = env
    assert service.max_project_files(app.state.settings) == service.DEFAULT_MAX_PROJECT_FILES == 500_000


def test_manifest_rows_over_the_project_quota_get_413(env):  # noqa: F811
    client, app, _pid, heads, _ = env
    m = heads["member"]
    _mk(client, m)
    arts = [_upload(client, m, bytes([i]) * 3) for i in range(4)]
    _limit(app, 5)
    assert _version(client, m, [_entry(a, f"f{i}") for i, a in enumerate(arts[:3])]).status_code == 201  # 3 rows
    over = _version(client, m, [_entry(a, f"g{i}") for i, a in enumerate(arts)])  # 3 + 4 > 5
    assert over.status_code == 413, over.text
    assert "quota" in over.json()["detail"]
    # Under the quota (3 + 2) it still works, and the rejected attempt left nothing behind.
    assert _version(client, m, [_entry(a, f"h{i}") for i, a in enumerate(arts[:2])]).status_code == 201
    listed = client.get("/api/v1/data-sets/corpus/versions", headers=heads["viewer"]).json()["items"]
    assert [v["version"] for v in listed] == [2, 1]


def test_identical_manifest_is_idempotent_even_at_the_quota(env):  # noqa: F811
    client, app, _pid, heads, _ = env
    m = heads["member"]
    _mk(client, m)
    arts = [_upload(client, m, bytes([i]) * 3) for i in range(3)]
    files = [_entry(a, f"f{i}") for i, a in enumerate(arts)]
    _limit(app, 3)
    assert _version(client, m, files).status_code == 201
    again = _version(client, m, files)  # adds no row: the quota does not apply
    assert again.status_code == 200, again.text


def test_the_quota_is_per_project(env):  # noqa: F811
    client, app, _pid, heads, heads2 = env
    m, m2 = heads["member"], heads2["member"]
    _limit(app, 2)
    _mk(client, m)
    _mk(client, m2)
    a = [_upload(client, m, bytes([i]) * 3) for i in range(2)]
    b = [_upload(client, m2, bytes([i + 9]) * 3) for i in range(2)]
    assert _version(client, m, [_entry(x, f"f{i}") for i, x in enumerate(a)]).status_code == 201
    assert _version(client, m, [_entry(a[0], "only")]).status_code == 413  # project 1 is full
    # Project 2 has its own budget: project 1's rows do not count against it.
    assert _version(client, m2, [_entry(x, f"f{i}") for i, x in enumerate(b)]).status_code == 201


def test_deleting_a_data_set_frees_its_rows(env):  # noqa: F811
    client, app, _pid, heads, _ = env
    m = heads["member"]
    _mk(client, m)
    a = [_upload(client, m, bytes([i]) * 3) for i in range(2)]
    _limit(app, 2)
    assert _version(client, m, [_entry(x, f"f{i}") for i, x in enumerate(a)]).status_code == 201
    assert client.delete("/api/v1/data-sets/corpus", headers=heads["admin"]).status_code == 204
    _mk(client, m)
    assert _version(client, m, [_entry(x, f"f{i}") for i, x in enumerate(a)]).status_code == 201
