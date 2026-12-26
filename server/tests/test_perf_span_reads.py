"""Reads of the ClickHouse store that need two queries send them together, and a session reads only its own traces."""

import threading
from types import SimpleNamespace

import pytest

from matrix_server.storage.spans import ClickHouseSpanStore, _empty_overview


class Client:
    """Answers with no rows (or the totals of an empty project) once `parties` queries are waiting at the same time."""

    def __init__(self, parties: int, error: Exception | None = None) -> None:
        self.sent: list[tuple[str, dict]] = []
        self._barrier = threading.Barrier(parties, timeout=5)
        self._error = error

    def query(self, sql, parameters=None):
        self.sent.append((sql, parameters))
        self._barrier.wait()
        if self._error is not None and "model_cost" in sql:
            raise self._error
        names = ["trace_count"] if "quantileExactInclusive" in sql else []
        return SimpleNamespace(column_names=names, result_rows=[[0]] if names else [])


def _store(client) -> ClickHouseSpanStore:
    return ClickHouseSpanStore("http://ch:8123", "matrix", client=client)


def test_overview_sends_its_two_queries_together():
    client = Client(parties=2)
    assert _store(client).overview("p1") == _empty_overview()
    assert len(client.sent) == 2


def test_an_error_of_the_second_query_reaches_the_caller():
    with pytest.raises(RuntimeError, match="clickhouse is down"):
        _store(Client(parties=2, error=RuntimeError("clickhouse is down"))).overview("p1")


def test_a_session_reads_only_its_traces_with_two_queries_together():
    client = Client(parties=2)
    assert _store(client).get_session("p1", "s1") is None
    assert len(client.sent) == 2
    for sql, params in client.sent:
        # The value goes as a parameter, inside the pre-filter that the primary key serves.
        assert "session_id = {session_id:String}" in sql and params["session_id"] == "s1"
        assert "session_id != ''\n        )" not in sql


def test_filters_by_session_user_and_model_narrow_the_scan():
    client = Client(parties=1)
    _store(client).list_traces("p1", session_id="s", user_id="u", model="m")
    ((sql, params),) = client.sent
    for column, value in (("session_id", "s"), ("user_id", "u"), ("model", "m")):
        assert f"AND {column} = {{{column}:String}}\n" in sql and params[column] == value
