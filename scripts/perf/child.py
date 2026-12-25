"""Processo medido: a API (pelo mesmo `serve` do teste de carga da C1) ou o worker, com as sondas por fora.

Sem `--probe` e sem `--profile` o processo é o de sempre, e é assim que as rodadas do benchmark rodam. As sondas só
entram na passada de perfil, que não vira número do antes e depois:

- `--profile`: o amostrador de `flame.py`, um flame graph por fase;
- `--probe`: conta e cronometra o que cada requisição manda ao banco e ao ClickHouse.

Nada aqui muda o código do MATRIX: tudo é preso de fora (eventos do SQLAlchemy, um invólucro do cliente do
ClickHouse e um invólucro ASGI), só neste processo, que ouve em 127.0.0.1.
"""

from __future__ import annotations

import argparse
import contextvars
import json
import re
import sys
import threading
import time
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]

from flame import StackSampler, write_folded

PHASE_PATH = "/__perf__/phase/"
DRAIN_PATH = "/__perf__/requests"


class Probe:
    """Por fase: uma linha por requisição e o total por comando (texto parametrizado, sem valores)."""

    def __init__(self) -> None:
        self.current: contextvars.ContextVar[dict[str, Any] | None] = contextvars.ContextVar("perf_request", default=None)
        self.requests: list[dict[str, Any]] = []
        self.statements: dict[tuple[str, str], list[float]] = {}
        self.lock = threading.Lock()

    def note(self, kind: str, statement: str, ms: float) -> None:
        text = re.sub(r"\s+", " ", statement).strip()
        text = re.sub(r"\((?:%\(\w+\)s|\?|:\w+|\s|,|::\w+)+\)", "(…)", text)[:600]
        request = self.current.get()
        with self.lock:
            entry = self.statements.setdefault((kind, text), [0, 0.0, 0.0])
            entry[0] += 1
            entry[1] += ms
            entry[2] = max(entry[2], ms)
            if request is not None:
                request[f"{kind}_n"] = request.get(f"{kind}_n", 0) + 1
                request[f"{kind}_ms"] = request.get(f"{kind}_ms", 0.0) + ms

    def attach_engine(self, engine: Any) -> None:
        from sqlalchemy import event

        @event.listens_for(engine, "before_cursor_execute")
        def _before(conn, _cursor, _statement, _params, _context, _many) -> None:
            conn.info.setdefault("perf_started", []).append(time.perf_counter())

        @event.listens_for(engine, "after_cursor_execute")
        def _after(conn, _cursor, statement, _params, _context, _many) -> None:
            started = conn.info["perf_started"].pop()
            self.note("sql", statement, (time.perf_counter() - started) * 1000)

        @event.listens_for(engine, "handle_error")
        def _error(context) -> None:
            if context.connection is not None and context.connection.info.get("perf_started"):
                context.connection.info["perf_started"].pop()

        @event.listens_for(engine, "commit")
        def _commit(_conn) -> None:
            self.note("commit", "COMMIT", 0.0)

    def attach_clickhouse(self, owner: Any) -> None:
        client = getattr(owner, "_client", None)
        for name in ("query", "insert", "command"):
            original = getattr(client, name, None)
            if original is None:
                continue

            def timed(*args: Any, _original: Any = original, _name: str = name, **kwargs: Any) -> Any:
                started = time.perf_counter()
                try:
                    return _original(*args, **kwargs)
                finally:
                    text = f"INSERT {args[0]}" if _name == "insert" and args else str(args[0] if args else _name)
                    self.note("clickhouse", text, (time.perf_counter() - started) * 1000)

            setattr(client, name, timed)

    def take(self) -> dict[str, Any]:
        with self.lock:
            requests, self.requests = self.requests, []
            statements, self.statements = self.statements, {}
        rows = [
            {"kind": kind, "statement": text, "count": int(n), "total_ms": round(total, 2), "max_ms": round(worst, 2)}
            for (kind, text), (n, total, worst) in statements.items()
        ]
        rows.sort(key=lambda r: -r["total_ms"])
        return {"requests": requests, "statements": rows[:60]}


class Recorder:
    """Troca de fase: fecha o perfil e as contagens da fase anterior num par de arquivos."""

    def __init__(self, out: Path, profile: bool, probe: Probe | None, interval: float) -> None:
        self.out, self.probe, self.interval, self.profile = out, probe, interval, profile
        self.phase = "start"
        self.sampler = StackSampler(interval).start() if profile else None

    def switch(self, phase: str) -> None:
        name, self.phase = self.phase, phase
        if self.sampler is not None:
            self.sampler.stop()
            write_folded(self.out / f"{name}.folded", self.sampler.stacks)
            (self.out / f"{name}.meta.json").write_text(json.dumps(self.sampler.meta(), indent=2) + "\n")
            self.sampler = StackSampler(self.interval).start()
        if self.probe is not None:
            (self.out / f"{name}.probe.json").write_text(json.dumps(self.probe.take(), indent=1) + "\n")


def wrap_asgi(app: Any, recorder: Recorder, probe: Probe | None) -> Any:
    async def wrapped(scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await app(scope, receive, send)
            return
        path = scope["path"]
        if path.startswith(PHASE_PATH):
            recorder.switch(re.sub(r"[^a-z0-9-]", "", path[len(PHASE_PATH):]) or "sem-nome")
            await send({"type": "http.response.start", "status": 204, "headers": []})
            await send({"type": "http.response.body", "body": b""})
            return
        if probe is None:
            await app(scope, receive, send)
            return
        if path == DRAIN_PATH:  # as requisições desde a última leitura, para ligar tela -> rotas -> comandos
            with probe.lock:
                rows, probe.requests = probe.requests, []
            await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"application/json")]})
            await send({"type": "http.response.body", "body": json.dumps(rows).encode()})
            return
        row: dict[str, Any] = {"method": scope["method"], "path": path, "status": 0, "bytes": 0}
        token = probe.current.set(row)
        started = time.perf_counter()

        async def counted(message: dict[str, Any]) -> None:
            if message["type"] == "http.response.start":
                row["status"] = message["status"]
            elif message["type"] == "http.response.body":
                row["bytes"] += len(message.get("body", b""))
            await send(message)

        try:
            await app(scope, receive, counted)
        finally:
            probe.current.reset(token)
            row["ms"] = round((time.perf_counter() - started) * 1000, 3)
            for key in ("sql_ms", "clickhouse_ms"):
                if key in row:
                    row[key] = round(row[key], 3)
            with probe.lock:
                probe.requests.append(row)

    wrapped.state = app.state  # type: ignore[attr-defined]  # `serve` lê app.state
    return wrapped


def run_api(args: argparse.Namespace) -> int:
    import load_gateway_otlp as load

    import matrix_server.app as app_module

    recorder: Recorder | None = None
    if args.profile or args.probe:
        probe = Probe() if args.probe else None
        recorder = Recorder(args.out, args.profile, probe, args.interval)
        original = app_module.create_app

        def create_app(settings: Any = None) -> Any:
            app = original(settings)
            if probe is not None:
                probe.attach_engine(app.state.db_engine)
                probe.attach_clickhouse(app.state.span_store)
                probe.attach_clickhouse(app.state.metric_store)
            return wrap_asgi(app, recorder, probe)

        app_module.create_app = create_app
    code = load.serve(args.port, args.ready_file)
    if recorder is not None:
        recorder.switch("fim")
    return code


def run_worker(args: argparse.Namespace) -> int:
    from matrix_server import cli

    sampler = StackSampler(args.interval).start() if args.profile else None
    try:
        cli.run_worker()
    finally:
        if sampler is not None:
            sampler.stop()
            write_folded(args.out / "worker-processo.folded", sampler.stacks)
            (args.out / "worker-processo.meta.json").write_text(json.dumps(sampler.meta(), indent=2) + "\n")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("role", choices=("api", "worker"))
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--ready-file", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--profile", action="store_true")
    parser.add_argument("--probe", action="store_true")
    parser.add_argument("--interval", type=float, default=0.005)
    args = parser.parse_args(argv)
    if (args.profile or args.probe) and args.out is None:
        parser.error("--profile e --probe pedem --out")
    return run_api(args) if args.role == "api" else run_worker(args)


if __name__ == "__main__":
    sys.exit(main())
