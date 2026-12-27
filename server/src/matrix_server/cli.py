import argparse
import os
import sys

# On SIGTERM, how long the API waits for requests still running before it cancels them (Z1 of ciclo 8, O1-01).
# Without a limit uvicorn waits for the last answer, however slow (a streamed answer of a local model), and only then
# runs the lifespan shutdown that writes the queued spans: Docker's SIGKILL came first and the spans were lost.
API_REQUEST_GRACE_SECONDS = 10


def run_api() -> None:
    import uvicorn

    uvicorn.run(
        "matrix_server.app:create_app",
        factory=True,
        host=os.environ.get("MATRIX_HOST", "0.0.0.0"),
        port=int(os.environ.get("MATRIX_PORT", "8000")),
        timeout_graceful_shutdown=API_REQUEST_GRACE_SECONDS,
    )


def schedule_periodic_jobs(session_factory) -> None:
    """Arm the self-rescheduling system jobs (`runs.reaper`, `artifacts.gc`) when the worker starts,
    so they run even before the first run is created or the first artifact deleted."""
    from matrix_server.artifacts.service import ensure_gc_scheduled
    from matrix_server.runs.service import ensure_reaper_scheduled

    with session_factory() as session, session.begin():
        ensure_reaper_scheduled(session)
    with session_factory() as session, session.begin():
        ensure_gc_scheduled(session)


def worker_pool_size(slots: int, system_slot: bool) -> int:
    """Database connections the worker keeps: each slot may hold its claim, its handler's session and
    its heartbeat at once, plus start-up and hook sessions (review M4)."""
    return 3 * (slots + int(system_slot)) + 2


def run_worker() -> None:
    import logging
    import signal
    import socket
    import threading

    from matrix_server.config import Settings
    from matrix_server.hooks import install_worker_hooks
    from matrix_server.storage.db import init_db, make_engine, make_session_factory
    from matrix_server.storage.spans import build_span_store
    from matrix_server.workers import runner

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    settings = Settings()
    engine = make_engine(
        settings.database_url, pool_size=worker_pool_size(settings.worker_slots, settings.worker_system_slot)
    )
    init_db(engine)
    runner.load_handler_modules()
    # The online-eval handler creates scores here: span store + rules score hook, as in the API.
    install_worker_hooks(build_span_store(settings))
    stop_event = threading.Event()

    def _stop(signum, _frame) -> None:
        logging.getLogger("matrix_server.worker").info("received %s, finishing the current jobs", signum)
        stop_event.set()

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    worker_id = f"{socket.gethostname()}-{os.getpid()}"
    session_factory = make_session_factory(engine)
    schedule_periodic_jobs(session_factory)
    from matrix_server.metrics_http import start_worker_server

    # Prometheus `/metrics` of the worker (M1, ciclo 7): only with MATRIX_METRICS_TOKEN; nothing listens otherwise.
    metrics_server = start_worker_server(
        settings.metrics_token, settings.worker_metrics_host, settings.worker_metrics_port
    )
    try:
        runner.run_forever(
            session_factory,
            stop_event=stop_event,
            worker_id=worker_id,
            slots=settings.worker_slots,
            system_slot=settings.worker_system_slot,
            kinds=[k.strip() for k in settings.worker_kinds.split(",") if k.strip()] or None,
            lease_seconds=settings.worker_lease_seconds,
            health_file=settings.worker_health_file,
            shutdown_grace=settings.worker_shutdown_seconds,
        )
    finally:
        if metrics_server is not None:
            metrics_server.shutdown()
        engine.dispose()


def _build_admin_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="matrix-admin", description="MATRIX administration")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("create-user", help="create a user (password read from stdin or a prompt)")
    p.add_argument("email")
    p.add_argument("--name", default="")
    p = sub.add_parser("create-project", help="create a project and its first API key")
    p.add_argument("name")
    p.add_argument("--owner-email", default=None, help="existing user who becomes the owner")
    p = sub.add_parser("add-member", help="add an existing user to a project")
    p.add_argument("project_id")
    p.add_argument("email")
    p.add_argument("--role", choices=["viewer", "member", "admin", "owner"], default="member")
    p = sub.add_parser("create-key", help="create a new API key for a project")
    p.add_argument("project", help="id or name")
    p.add_argument("--name", default=None, help="shown in the keys page")
    p.add_argument("--scopes", default=None, help="comma-separated subset of ingest,read,write (default: all)")
    sub.add_parser("list-projects", help="print `<id><TAB><name>` of every project")
    p = sub.add_parser("revoke-key", help="revoke an API key by its prefix")
    p.add_argument("prefix")
    p = sub.add_parser(
        "recount-online-eval-stats", help="rebuild the online-eval counts from the scores (D1; repairs drift)"
    )
    p.add_argument("--project", default=None, help="only this project (default: all)")
    sub.add_parser(
        "serve-version",
        add_help=False,
        help="create a registry version's model on this machine's Ollama and bind the version to it (S1; "
        "needs the matrix-sdk package; arguments as in `matrix-serve-version --help`)",
    )
    return parser


def _serve_version(argv: list[str]) -> None:
    """`matrix-admin serve-version ...`: the SDK's operator command, run where Ollama runs (the Mac).

    The server never creates models on Ollama (ADR-016); this goes through the API with the SDK's own
    endpoint and key settings, like any client, so it needs no database access.
    """
    try:
        from matrix_sdk import serving
    except ImportError:
        _fail("serve-version needs the matrix-sdk package on this machine (uv sync in sdk/python)")
    sys.exit(serving.main(argv))


def _read_password() -> str:
    """Never from argv (shell history, `ps`): a prompt on a terminal, else the first stdin line."""
    import getpass

    if sys.stdin.isatty():
        password = getpass.getpass("Password: ")
        if getpass.getpass("Repeat password: ") != password:
            print("error: passwords do not match", file=sys.stderr)
            sys.exit(1)
        return password
    return sys.stdin.readline().rstrip("\r\n")


def _fail(message: str) -> None:
    print(f"error: {message}", file=sys.stderr)
    sys.exit(1)


def admin(argv: list[str] | None = None) -> None:
    from sqlalchemy import select

    from matrix_server import audit, auth, users
    from matrix_server.storage.db import init_db, make_engine, make_session_factory
    from matrix_server.storage.models import Membership, Project

    raw = list(sys.argv[1:] if argv is None else argv)
    if raw[:1] == ["serve-version"]:
        _serve_version(raw[1:])
        return
    args = _build_admin_parser().parse_args(argv)
    database_url = os.environ.get("MATRIX_DATABASE_URL", "sqlite:///./matrix.db")
    engine = make_engine(database_url)
    init_db(engine)
    session = make_session_factory(engine)()
    try:
        if args.command == "create-user":
            try:
                user = users.create_user(session, args.email, args.name, _read_password())
            except users.UserError as exc:
                _fail(str(exc))
            audit.record(session, action="user.create", target=user.id, detail={"via": "cli"})
            session.commit()
            print(f"user_id: {user.id}")
        elif args.command == "create-project":
            owner_id = None
            if args.owner_email:
                owner = users.get_user_by_email(session, args.owner_email)
                if owner is None:
                    _fail("owner user not found")
                owner_id = owner.id
            try:
                project, key = auth.create_project(session, args.name, owner_user_id=owner_id)
            except auth.ProjectExistsError:
                _fail(f"project {args.name!r} already exists")
            audit.record(
                session, action="project.create", project_id=project.id, target=project.id,
                detail={"name": project.name, "owner": owner_id, "via": "cli"},
            )
            session.commit()
            print(f"project_id: {project.id}")
            print(f"api_key: {key}")
            print("Store this key now; it will not be shown again.", file=sys.stderr)
        elif args.command == "add-member":
            if session.get(Project, args.project_id) is None:
                _fail("project not found")
            user = users.get_user_by_email(session, args.email)
            if user is None:
                _fail("user not found")
            exists = session.query(Membership).filter_by(user_id=user.id, project_id=args.project_id).first()
            if exists is not None:
                _fail("user is already a member")
            session.add(Membership(user_id=user.id, project_id=args.project_id, role=args.role))
            audit.record(
                session, action="member.add", project_id=args.project_id, target=user.id,
                detail={"role": args.role, "via": "cli"},
            )
            session.commit()
            print(f"member: {user.id} {args.role}")
        elif args.command == "create-key":
            project = session.get(Project, args.project) or session.scalar(
                select(Project).where(Project.name == args.project)
            )
            if project is None:
                _fail("project not found")
            scopes = None if args.scopes is None else [s.strip() for s in args.scopes.split(",")]
            try:
                row, key = auth.issue_api_key(session, project.id, name=args.name, scopes=scopes)
            except ValueError as exc:
                _fail(str(exc))
            audit.record(
                session, action="key.create", project_id=project.id, target=row.id,
                detail={"prefix": row.prefix, "name": row.name, "scopes": row.scopes, "via": "cli"},
            )
            session.commit()
            print(f"api_key: {key}")
            print("Store this key now; it will not be shown again.", file=sys.stderr)
        elif args.command == "list-projects":
            for project in session.scalars(select(Project).order_by(Project.name)):
                print(f"{project.id}\t{project.name}")
        elif args.command == "revoke-key":
            if not auth.revoke_api_key(session, args.prefix):
                print("error: key not found", file=sys.stderr)
                sys.exit(1)
            session.commit()
            print(f"revoked: {args.prefix}")
        elif args.command == "recount-online-eval-stats":
            from matrix_server.storage import online_eval_stats

            evals = online_eval_stats.recount(session, args.project)
            audit.record(
                session, action="online_eval_stats.recount", project_id=args.project,
                detail={"evals": evals, "via": "cli"},
            )
            session.commit()
            print(f"recounted: {evals} online eval(s) with counts")
    finally:
        session.close()
        engine.dispose()


def db_roles() -> None:
    """`matrix-db-roles` (Ciclo 6, B1): connected as the schema owner (MATRIX_MIGRATION_DATABASE_URL), create or
    update the application role of MATRIX_DATABASE_URL and grant it row access. Run after `alembic upgrade
    head`; idempotent. Without the owner URL, or with both URLs on the same role, it only warns and exits 0."""
    from matrix_server.config import Settings
    from matrix_server.storage.db_roles import RoleSetupError, provision_app_role

    settings = Settings()
    try:
        result = provision_app_role(settings.migration_database_url, settings.database_url)
    except RoleSetupError as exc:
        _fail(str(exc))
    prefix = "warning" if result.status == "skipped" else "db-roles"
    for note in result.notes:
        print(f"{prefix}: {note}", file=sys.stderr if result.status == "skipped" else sys.stdout)
