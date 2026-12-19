"""R5 / audit T-13: `sandboxes/inspect_entry.py` had 0% hermetic coverage.

The file is never imported by the server: it runs inside the sandbox container as `python -c <source>`
and has import-time side effects (`os.dup2`). The tests run it the same way, as a subprocess, speaking its
real stdio protocol (spec / req / res / sample / done frames). The Inspect evaluation itself (`run`) needs
`inspect_ai`, which is not installed here, so a wrapper replaces `run` with a stdlib fake that talks to the
real relay HTTP server; everything around it (spec parsing, fd redirection, relay, watchdog, stdin reader,
exit codes, error frames) is the production code.
"""

from __future__ import annotations

import json
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from matrix_server.sandboxes.inspect_engine import ENTRY_SOURCE_PATH

ENTRY = Path(ENTRY_SOURCE_PATH)

# Loads the entry source like the container does, optionally swaps `run`, then runs `main()`.
WRAPPER = r"""
import os, sys
src = open(sys.argv[1], encoding="utf-8").read()
ns = {"__name__": "inspect_entry_under_test"}
exec(compile(src, "inspect_entry.py", "exec"), ns)
mode = sys.argv[2]
if mode != "real":
    import json, os, time, urllib.request, urllib.error

    def fake_run(spec, base_url):
        print("stray print that must never reach the protocol channel", flush=True)
        if mode == "relay":
            def call(data):
                req = urllib.request.Request(base_url + "/chat/completions", data=data, method="POST")
                try:
                    with urllib.request.urlopen(req, timeout=20) as r:
                        return r.status, r.read().decode()
                except urllib.error.HTTPError as exc:
                    return exc.code, exc.read().decode()
            status, body = call(b'{"x":1}')
            import http.client
            host, port = base_url[len("http://"):].split("/")[0].split(":")
            conn = http.client.HTTPConnection(host, int(port), timeout=20)
            conn.putrequest("POST", "/v1/chat/completions")
            conn.putheader("Content-Length", str(1024 * 1024 + 1))  # declared too large: refused before the body
            conn.endheaders()
            big_status = conn.getresponse().status
            ns["emit"]({"t": "done", "status": "success", "got": [status, body], "big": big_status})
            return 0
        time.sleep(30)  # "hang": the watchdog or the closed stdin must end the process
        return 0

    ns["run"] = fake_run
sys.stderr.flush()
code = ns["main"]()
sys.stderr.flush()
os._exit(code)
"""


def _start(mode: str) -> subprocess.Popen:
    proc = subprocess.Popen(
        [sys.executable, "-I", "-c", WRAPPER, str(ENTRY), mode],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    timer = threading.Timer(40, proc.kill)  # a hung entry must not hang the suite
    timer.daemon = True
    timer.start()
    proc._r5_timer = timer  # type: ignore[attr-defined]
    return proc


def _send(proc: subprocess.Popen, frame: dict | bytes) -> None:
    data = frame if isinstance(frame, bytes) else json.dumps(frame).encode() + b"\n"
    proc.stdin.write(data)
    proc.stdin.flush()


def _frames(proc: subprocess.Popen) -> list[dict]:
    return [json.loads(line) for line in proc.stdout.read().splitlines()]


def _finish(proc: subprocess.Popen) -> tuple[int, str]:
    try:
        return proc.wait(40), proc.stderr.read().decode()
    finally:
        proc._r5_timer.cancel()  # type: ignore[attr-defined]
        proc.kill()
        for f in (proc.stdin, proc.stdout, proc.stderr):
            f.close()


@pytest.mark.parametrize("first_line", [b"not json\n", b'{"t": "res"}\n', b"[1, 2]\n", b"\n"])
def test_an_invalid_first_line_is_reported_as_a_done_error_frame_with_exit_2(first_line):
    proc = _start("fake")
    _send(proc, first_line)
    proc.stdin.close()
    frames = _frames(proc)
    code, _err = _finish(proc)
    assert code == 2
    assert len(frames) == 1 and frames[0]["t"] == "done" and frames[0]["status"] == "error"
    assert frames[0]["error"].startswith("invalid spec")


def test_without_inspect_ai_the_failure_is_one_error_frame_and_the_traceback_goes_to_stderr():
    proc = _start("real")
    _send(proc, {"t": "spec", "model": "m", "samples": [{"id": 1, "input": "q", "target": "a"}]})
    frames = _frames(proc)  # stdin stays open: the process must end on its own
    code, err = _finish(proc)
    assert code == 1
    assert [f["t"] for f in frames] == ["done"]
    assert frames[0]["status"] == "error" and "inspect_ai" in frames[0]["error"]
    assert "Traceback" in err and "Traceback" not in json.dumps(frames)


def test_the_relay_turns_a_model_call_into_a_req_frame_and_answers_with_the_matching_res_frame():
    proc = _start("relay")
    _send(proc, {"t": "spec", "model": "m", "samples": []})
    first = json.loads(proc.stdout.readline())
    assert first["t"] == "req" and first["id"] == 1 and first["method"] == "POST"
    assert first["path"] == "/v1/chat/completions" and first["body"] == '{"x":1}'
    _send(proc, {"t": "res", "id": 99, "status": 500, "body": "wrong id: must be ignored"})
    _send(proc, {"t": "req", "id": 1, "status": 500, "body": "wrong frame type: must be ignored"})
    _send(proc, [1, 2, 3])  # not a frame
    _send(proc, b"garbage\n")
    time.sleep(0.5)  # a frame wrongly accepted would have been answered by now
    _send(proc, {"t": "res", "id": 1, "status": 200, "body": '{"ok":true}'})
    rest = _frames(proc)
    code, _err = _finish(proc)
    done = next(f for f in rest if f["t"] == "done")
    assert done["status"] == "success" and done["got"] == [200, '{"ok":true}']
    assert done["big"] == 413  # a request over 1 MiB is refused without a req frame
    assert [f["t"] for f in rest] == ["done"]
    assert code == 0


def test_stray_prints_never_reach_the_protocol_channel():
    proc = _start("relay")
    _send(proc, {"t": "spec", "model": "m", "samples": []})
    json.loads(proc.stdout.readline())
    _send(proc, {"t": "res", "id": 1, "status": 200, "body": "{}"})
    frames = _frames(proc)
    _code, err = _finish(proc)
    assert all(isinstance(f, dict) for f in frames)  # every stdout line parsed as a frame
    assert "stray print" in err  # fd 1 was redirected to stderr


def test_the_watchdog_ends_a_hung_evaluation_with_exit_124():
    proc = _start("hang")
    _send(proc, {"t": "spec", "model": "m", "samples": [], "watchdog_seconds": 1})
    code, _err = _finish(proc)  # stdin stays open: only the watchdog can stop it
    assert code == 124


# Loads the entry source, swaps `threading.Timer` for a recorder and calls `_start_watchdog` with each
# value of argv[2]: prints, per value, the seconds of the timer it armed (or null for none).
WATCHDOG_PROBE = r"""
import json, sys, threading
armed = []

class Timer:
    def __init__(self, seconds, fn):
        self.seconds = seconds
    def start(self):
        armed.append(self.seconds)

threading.Timer = Timer
src = open(sys.argv[1], encoding="utf-8").read()
ns = {"__name__": "inspect_entry_under_test"}
exec(compile(src, "inspect_entry.py", "exec"), ns)
out = []
for value in json.loads(sys.argv[2]):
    armed.clear()
    ns["_start_watchdog"]({"watchdog_seconds": value})
    out.append(armed[0] if armed else None)
sys.stderr.write(json.dumps(out))
"""

OUT_OF_RANGE = [0, 0.5, 7201, True, "5", None]


def _armed(values: list) -> list:
    done = subprocess.run(
        [sys.executable, "-I", "-c", WATCHDOG_PROBE, str(ENTRY), json.dumps(values)],
        capture_output=True, timeout=30, check=True,
    )
    return json.loads(done.stderr.decode().strip().splitlines()[-1])


def test_the_watchdog_arms_exactly_the_in_range_values_and_ignores_every_other():
    """Each of the 6 out-of-range values is checked on its own (audit T-16 residue: closing stdin used to
    end the process first, so the old test passed for 4 of them whatever the watchdog did)."""
    assert _armed(OUT_OF_RANGE) == [None] * len(OUT_OF_RANGE)
    assert _armed([1, 2.5, 7200]) == [1.0, 2.5, 7200.0]


@pytest.mark.parametrize("seconds", OUT_OF_RANGE)
def test_an_out_of_range_watchdog_is_ignored(seconds):
    proc = _start("hang")
    _send(proc, {"t": "spec", "model": "m", "samples": [], "watchdog_seconds": seconds})
    proc.stdin.close()  # no watchdog: the closed stdin is what stops it
    code, _err = _finish(proc)
    assert code == 125


def test_a_closed_stdin_makes_the_orphaned_container_exit_with_125():
    proc = _start("hang")
    _send(proc, {"t": "spec", "model": "m", "samples": []})
    proc.stdin.close()  # the `docker run` client died
    code, _err = _finish(proc)
    assert code == 125
