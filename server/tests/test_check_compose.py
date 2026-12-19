"""scripts/check_compose.py: the real compose passes, and the ollama/local-model rules (ADR-016) bite."""

from __future__ import annotations

import copy
import importlib.util
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml")

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("check_compose", ROOT / "scripts" / "check_compose.py")
check_compose = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check_compose)


@pytest.fixture
def doc():
    return yaml.safe_load((ROOT / "deploy" / "compose.yaml").read_text())


def test_repository_compose_passes(doc):
    assert check_compose.check(doc) == []


def test_ollama_service_shape(doc):
    ollama = doc["services"]["ollama"]
    assert ollama["profiles"] == ["llm"]
    assert ollama["ports"] == ["127.0.0.1:11434:11434"]
    api_env = doc["services"]["api"]["environment"]
    assert "http://ollama:11434" in api_env["MATRIX_LOCAL_MODEL_ENDPOINTS"]


@pytest.mark.parametrize(
    "mutate, needle",
    [
        (lambda d: d["services"]["ollama"].update(image="ollama/ollama:latest"), "tag fixa"),
        (lambda d: d["services"]["ollama"].update(image="ollama/ollama"), "tag fixa"),
        (lambda d: d["services"]["ollama"].update(image="ollama/ollama:latest@sha256:" + "a" * 64), "tag fixa"),
        (lambda d: d["services"]["ollama"].update(image="ollama/ollama:0.12.6@sha256:abc"), "digest inválido"),
        (lambda d: d["services"]["ollama"].pop("profiles"), "profiles"),
        (lambda d: d["services"]["ollama"].update(ports=["11434:11434"]), "127.0.0.1"),
        (lambda d: d["services"]["ollama"].update(volumes=["/tmp/x:/root/.ollama"]), "ollama-data"),
        (lambda d: d["services"]["ollama"].pop("healthcheck"), "healthcheck"),
        (lambda d: d["services"]["ollama"]["environment"].update(OLLAMA_KEEP_ALIVE="5m"), "ambiente"),
        (lambda d: d["services"]["api"]["environment"].pop("MATRIX_LOCAL_MODEL_ENDPOINTS"), "MATRIX_LOCAL_MODEL"),
        (lambda d: d["services"]["worker"].update(depends_on=["ollama"]), "depender de ollama"),
    ],
)
def test_ollama_rules(doc, mutate, needle):
    d = copy.deepcopy(doc)
    mutate(d)
    errors = check_compose.check(d)
    assert any(needle in e for e in errors), errors


# --- R3: operator variables reach the containers and are documented (audit P-4), pins report (S-7) ---


@pytest.fixture
def env_example():
    return (ROOT / "deploy" / ".env.example").read_text()


def test_repository_compose_and_env_example_agree(doc, env_example):
    assert check_compose.check(doc, env_example) == []


@pytest.mark.parametrize("var", check_compose.OPERATOR_VARS)
@pytest.mark.parametrize("service", ["api", "worker"])
def test_operator_variable_missing_from_a_service_fails(doc, var, service):
    d = copy.deepcopy(doc)
    d["services"][service]["environment"].pop(var)
    assert any(var in e and service in e for e in check_compose.check(d)), var


def test_operator_variable_with_a_literal_value_fails(doc):
    d = copy.deepcopy(doc)
    d["services"]["api"]["environment"]["MATRIX_GATEWAY_LOCAL_MODELS"] = "qwen3:8b"
    assert any("MATRIX_GATEWAY_LOCAL_MODELS" in e for e in check_compose.check(d))


def test_variable_not_documented_in_env_example_fails(doc, env_example):
    stripped = "\n".join(line for line in env_example.splitlines() if "MATRIX_GATEWAY_LOCAL_MODELS" not in line)
    assert any("MATRIX_GATEWAY_LOCAL_MODELS" in e for e in check_compose.check(doc, stripped))


def test_every_operator_variable_is_in_the_readme(doc):
    readme = (ROOT / "README.md").read_text()
    missing = [v for v in check_compose.OPERATOR_VARS if v not in readme]
    assert not missing, missing


def test_compose_operator_defaults_match_the_code(doc):
    from matrix_server.config import Settings
    from matrix_server.gateway.local_catalog import GatewayLocalSettings

    env = doc["services"]["api"]["environment"]

    def default(var: str) -> str:
        return env[var].split(":-", 1)[1].rstrip("}")

    fields = Settings.model_fields  # the class defaults: the test environment overrides some by variable
    assert int(default("MATRIX_DATA_SET_MAX_FILES")) == fields["data_set_max_files"].default
    assert int(default("MATRIX_DATA_SET_MAX_PROJECT_FILES")) == fields["data_set_max_project_files"].default
    assert float(default("MATRIX_VECTOR_CACHE_SECONDS")) == fields["vector_cache_seconds"].default
    assert float(default("MATRIX_GATEWAY_LOCAL_TIMEOUT_SECONDS")) == GatewayLocalSettings().local_timeout_seconds
    assert float(default("MATRIX_GATEWAY_LOCAL_STREAM_IDLE_SECONDS")) == GatewayLocalSettings().local_stream_idle_seconds
    assert default("MATRIX_API_DOCS") == "false"  # the stack keeps /docs off


def test_repository_compose_images_are_pinned(doc):
    # S-7 (ciclo 5, O1): every image of the compose carries its multi-arch index digest, and no `latest`.
    assert check_compose.unpinned_images(doc) == []
    assert not any(":latest" in str(svc.get("image", "")) for svc in doc["services"].values())


def test_unpinned_images_report(doc):
    unpinned = copy.deepcopy(doc)
    unpinned["services"]["postgres"]["image"] = "pgvector/pgvector:pg16"
    unpinned["services"]["rustfs"]["image"] = "rustfs/rustfs:latest"
    assert check_compose.unpinned_images(unpinned) == ["pgvector/pgvector:pg16", "rustfs/rustfs:latest"]
    assert not any("@sha256:" in i for i in check_compose.unpinned_images(unpinned))


def test_dockerfiles_pin_base_images():
    # S-7: the FROM lines (and COPY --from) of the images the CI builds name a digest too.
    for rel in ("server/Dockerfile", "apps/web/Dockerfile"):
        text = (ROOT / rel).read_text()
        refs = [line.split()[1] for line in text.splitlines() if line.startswith("FROM ")]
        refs += [line.split()[1].removeprefix("--from=") for line in text.splitlines() if line.startswith("COPY --from=") and "/" in line.split()[1]]
        assert refs, rel
        assert all("@sha256:" in r for r in refs), (rel, refs)


def _code_env_vars() -> set[str]:
    """Every MATRIX_* variable the server reads: the fields of its settings classes (with their prefixes)
    plus the names it reads from the environment directly (quoted literals in server/src)."""
    from pydantic_settings import BaseSettings

    import matrix_server.config
    import matrix_server.egress.local_models
    import matrix_server.egress.policy
    import matrix_server.gateway.local_catalog
    import matrix_server.gateway.local_gate  # noqa: F401 - registers the settings classes

    def subclasses(cls):
        for sub in cls.__subclasses__():
            yield sub
            yield from subclasses(sub)

    names = check_compose.code_env_vars(ROOT / "server" / "src")
    for cls in subclasses(BaseSettings):
        prefix = cls.model_config.get("env_prefix", "")
        if cls.__module__.startswith("matrix_server.") and prefix.startswith("MATRIX_"):
            names |= {prefix + field.upper() for field in cls.model_fields}
    return names


def test_every_variable_the_code_reads_is_passed_or_explicitly_left_out(doc):
    """R3-spec-1 (P-4): the operator list is derived from the code, not hand-picked, so a variable the
    code reads (and an API error may name) cannot silently miss the closed compose environment."""
    services = doc["services"]
    passed = set(services["api"]["environment"]) | set(services["worker"]["environment"])
    missing = sorted(v for v in _code_env_vars() - passed if v not in check_compose.NOT_PASSED)
    assert not missing, missing


def test_left_out_variables_are_really_left_out_and_still_exist(doc):
    services = doc["services"]
    passed = set(services["api"]["environment"]) | set(services["worker"]["environment"])
    assert not (set(check_compose.NOT_PASSED) & passed)
    assert all(reason.strip() for reason in check_compose.NOT_PASSED.values())
    stale = sorted(set(check_compose.NOT_PASSED) - _code_env_vars())
    assert not stale, stale


@pytest.mark.parametrize(
    "var",
    ["MATRIX_MAX_EXPERIMENT_CELLS", "MATRIX_EXPERIMENT_CONCURRENCY", "MATRIX_JUDGE_BASE_URL",
     "MATRIX_PRICES_FILE", "MATRIX_ALLOW_PROJECT_CREATION", "MATRIX_MAX_PROJECTS_PER_USER",
     "MATRIX_PROJECT_QUOTA_BYTES"],
)
def test_operator_variables_named_by_the_readme_reach_api_and_worker(doc, var):
    assert var in check_compose.OPERATOR_VARS
    for svc in ("api", "worker"):
        assert f"${{{var}" in str(doc["services"][svc]["environment"].get(var, "")), (svc, var)


def test_script_flags_a_code_variable_missing_from_compose(doc):
    errors = check_compose.check(doc, code_vars={"MATRIX_SOMETHING_NEW"})
    assert any("MATRIX_SOMETHING_NEW" in e for e in errors)


def test_new_compose_defaults_match_the_code(doc):
    from matrix_server.config import Settings
    from matrix_server.evals import runner

    env = doc["services"]["api"]["environment"]

    def default(var: str) -> str:
        return env[var].split(":-", 1)[1].rstrip("}")

    fields = Settings.model_fields
    assert int(default("MATRIX_MAX_EXPERIMENT_CELLS")) == runner.DEFAULT_MAX_CELLS
    assert int(default("MATRIX_EXPERIMENT_CONCURRENCY")) == runner.DEFAULT_CONCURRENCY
    assert float(default("MATRIX_JUDGE_CELL_TIMEOUT_S")) == runner.DEFAULT_JUDGE_CELL_TIMEOUT_S
    assert float(default("MATRIX_JUDGE_JOB_TIMEOUT_S")) == runner.DEFAULT_JUDGE_JOB_TIMEOUT_S
    assert default("MATRIX_ALLOW_PROJECT_CREATION") == str(fields["allow_project_creation"].default).lower()
    assert int(default("MATRIX_MAX_PROJECTS_PER_USER")) == fields["max_projects_per_user"].default
    assert int(default("MATRIX_MAX_ARTIFACT_BYTES")) == fields["max_artifact_bytes"].default
    assert int(default("MATRIX_PROJECT_QUOTA_BYTES")) == fields["project_quota_bytes"].default
    assert float(default("MATRIX_SANDBOX_CPUS")) == fields["sandbox_cpus"].default
    assert default("MATRIX_SANDBOX_MEMORY") == fields["sandbox_memory"].default
    assert int(default("MATRIX_SANDBOX_PIDS_LIMIT")) == fields["sandbox_pids_limit"].default


def test_server_image_leaves_code_root_owned():
    """Z1-L12: the service user may write only to its own directories, never to /app itself (it could
    rename src, .venv or migrations). A default SQLite database lives in a writable directory of its own."""
    text = (ROOT / "server/Dockerfile").read_text()
    chowned = [
        path
        for line in text.replace("\\\n", " ").splitlines()
        for part in line.split("&&")
        if part.strip().startswith("chown")
        for path in part.split()[2:]
    ]
    assert chowned and set(chowned) <= {"/app/artifacts", "/app/data"}, chowned
    assert "/app" not in chowned
    assert 'MATRIX_DATABASE_URL="sqlite:////app/data/' in text
    assert "USER matrix" in text


# --- B1 (Ciclo 6, audit S-6): PostgreSQL without superuser for api and worker --------------------------------


def test_repository_compose_has_no_database_role_warnings(doc):
    assert check_compose.warnings(doc) == []


def test_migrate_service_runs_before_api_and_holds_the_owner_url_alone(doc):
    services = doc["services"]
    migrate = services["migrate"]
    assert migrate["restart"] == "no"
    assert "alembic upgrade head" in " ".join(migrate["command"]) and "matrix-db-roles" in " ".join(migrate["command"])
    assert "MATRIX_MIGRATION_DATABASE_URL" in migrate["environment"]
    assert services["api"]["depends_on"]["migrate"]["condition"] == "service_completed_successfully"
    assert "alembic" not in " ".join(services["api"]["command"])
    for svc in ("api", "worker"):
        url = services[svc]["environment"]["MATRIX_DATABASE_URL"]
        assert url == migrate["environment"]["MATRIX_DATABASE_URL"]
        assert "matrix${POSTGRES_APP_PASSWORD:+_app}" in url


def test_old_single_role_compose_still_passes_and_warns(doc):
    """Without the second URL nothing breaks (the check passes) and check_compose warns."""
    d = copy.deepcopy(doc)
    d["services"].pop("migrate")
    d["services"]["api"]["depends_on"].pop("migrate")
    superuser_url = "postgresql+psycopg://matrix:${POSTGRES_PASSWORD:?x}@postgres:5432/matrix"
    d["services"]["api"]["environment"]["MATRIX_DATABASE_URL"] = superuser_url
    d["services"]["worker"]["environment"]["MATRIX_DATABASE_URL"] = superuser_url
    assert check_compose.check(d) == []
    found = check_compose.warnings(d)
    assert any("nenhum serviço define MATRIX_MIGRATION_DATABASE_URL" in w for w in found), found
    assert any(w.startswith("api:") and "superusuário" in w for w in found), found
    assert any(w.startswith("worker:") and "superusuário" in w for w in found), found


def test_owner_url_reaching_the_api_warns(doc):
    d = copy.deepcopy(doc)
    d["services"]["api"]["environment"]["MATRIX_MIGRATION_DATABASE_URL"] = "${X:-}"
    assert any(w.startswith("api:") and "MATRIX_MIGRATION_DATABASE_URL" in w for w in check_compose.warnings(d))


# --- Ciclo 8 P1 (AND-103): Prometheus in the `observability` profile, the /metrics token only as a secret file ---


def _prom_config():
    return yaml.safe_load((ROOT / "deploy" / "observability" / "prometheus.yml").read_text())


def test_observability_services_shape(doc):
    prom, status = doc["services"]["prometheus"], doc["services"]["backup-status"]
    assert prom["profiles"] == status["profiles"] == ["observability"]
    assert prom["ports"] == ["127.0.0.1:9090:9090"]
    assert "ports" not in status and "environment" not in prom and "environment" not in status
    assert prom["secrets"] == ["matrix_metrics_token"]
    assert doc["secrets"]["matrix_metrics_token"] == {"environment": "MATRIX_METRICS_TOKEN"}
    assert all("@sha256:" in s["image"] for s in (prom, status))
    assert check_compose.check_prometheus_config(_prom_config()) == []


def test_rule_files_are_mounted_where_the_config_reads_them(doc):
    cfg = _prom_config()
    assert cfg["rule_files"] == ["/etc/prometheus/rules/*.rules.yml"]
    assert "./observability/rules:/etc/prometheus/rules:ro" in doc["services"]["prometheus"]["volumes"]
    rules = yaml.safe_load((ROOT / "deploy" / "observability" / "rules" / "matrix.rules.yml").read_text())
    names = {r["alert"] for g in rules["groups"] for r in g["rules"]}
    assert {"MatrixQueueStalled", "MatrixApi5xxHigh", "MatrixJudgeNotEvaluatedHigh", "MatrixBackupStale"} <= names


@pytest.mark.parametrize(
    "mutate, needle",
    [
        (lambda d: d["services"]["prometheus"].pop("profiles"), "observability"),
        (lambda d: d["services"]["backup-status"].update(profiles=["dev"]), "observability"),
        (lambda d: d["services"]["prometheus"].update(environment={"MATRIX_METRICS_TOKEN": "${MATRIX_METRICS_TOKEN:-}"}),
         "secret"),
        (lambda d: d["services"]["prometheus"].update(ports=["9090:9090"]), "127.0.0.1"),
        (lambda d: d["services"]["backup-status"].update(ports=["127.0.0.1:9100:9100"]), "não publica"),
        (lambda d: d["services"]["prometheus"].update(secrets=[]), "falta o secret"),
        (lambda d: d["secrets"]["matrix_metrics_token"].update(environment="OTHER"), "environment"),
        (lambda d: d["services"]["prometheus"]["volumes"].__setitem__(0, "./observability/prometheus.yml:/etc/p.yml"),
         ":ro"),
        (lambda d: d["services"]["api"].update(depends_on={"prometheus": {"condition": "service_started"}}),
         "depender de prometheus"),
        # web reads /metrics for its Operations screen (W1); any other service must not get the token
        (lambda d: d["services"]["migrate"]["environment"].update(MATRIX_METRICS_TOKEN="${MATRIX_METRICS_TOKEN:-}"),
         "só em api, worker e web"),
        (lambda d: d["services"]["prometheus"].update(env_file=["../deploy/.env"]), "env_file"),
        (lambda d: d["services"]["prometheus"].update(healthcheck={"test": ["CMD", "echo", "$MATRIX_METRICS_TOKEN"]}),
         "só em api, worker e web"),
        (lambda d: d["services"]["backup-status"]["volumes"].__setitem__(
            0, {"type": "bind", "source": "./observability/textfile", "target": "/textfile"}), ":ro"),
        (lambda d: d["services"]["backup-status"]["volumes"].__setitem__(0, "/srv/textfile:/textfile"), ":ro"),
    ],
)
def test_observability_rules(doc, mutate, needle):
    d = copy.deepcopy(doc)
    mutate(d)
    errors = check_compose.check(d)
    assert any(needle in e for e in errors), errors


@pytest.mark.parametrize(
    "mutate, needle",
    [
        (lambda c: c["scrape_configs"][0].update(authorization={"type": "Bearer", "credentials": "x" * 32}),
         "credentials_file"),
        (lambda c: c["scrape_configs"][1].pop("authorization"), "credentials_file"),
        (lambda c: c["scrape_configs"][2].update(bearer_token="x" * 32), "bearer_token"),
        (lambda c: c.update(scrape_configs=c["scrape_configs"][1:]), "falta o job matrix-api"),
        (lambda c: c["scrape_configs"][0].pop("follow_redirects"), "follow_redirects"),
        (lambda c: c.update(remote_write=[{"url": "https://x", "basic_auth": {"username": "u", "password": "p"}}]),
         "password"),
    ],
)
def test_prometheus_config_rules(mutate, needle):
    cfg = _prom_config()
    mutate(cfg)
    errors = check_compose.check_prometheus_config(cfg)
    assert any(needle in e for e in errors), errors
