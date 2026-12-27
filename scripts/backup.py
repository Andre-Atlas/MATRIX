#!/usr/bin/env python3
"""Backup e restauração da stack local do MATRIX (Ciclo 7, H1, AND-93).

Fala só com o `docker compose` desta máquina (`make backup`, `make restore`, `make backup-verify`); nada sai dela.

O que entra num backup (uma pasta, `backups/<UTC>/` por padrão, criada com permissão 0700):
- PostgreSQL: `pg_dump -Fc` do banco `matrix`, feito pela role `matrix`, dona do schema, dentro do contêiner.
- ClickHouse: cada tabela do banco do MATRIX (`matrix`, ou `MATRIX_CLICKHOUSE_DATABASE`) em formato Native com
  gzip, e o `CREATE TABLE` dela no manifesto.
- Artefatos: o volume `artifacts-data` (o armazenamento padrão, `MATRIX_ARTIFACT_BACKEND=local`) em tar com gzip.
- RustFS (perfil `dev`): o diretório de dados inteiro (todos os buckets), em tar com gzip, só se o serviço estiver
  rodando na hora do backup. O RustFS para durante a cópia e volta depois.
- `manifest.json`: formato, data, commit do git, versões do PostgreSQL e do ClickHouse, revisão do Alembic do banco
  e a cabeça das migrações do código, contagem de linhas por tabela, arquivos e bytes de cada volume e o sha256 e o
  tamanho de cada arquivo.

Um backup que termina grava também `deploy/observability/textfile/matrix_backup.prom` (Ciclo 8 P1, AND-103): a hora
em que terminou e o total de bytes, no formato de texto do Prometheus, para o alerta de backup velho do perfil
`observability`. Só esses dois números: nenhum caminho, nome ou dado do backup. Se a gravação falhar, o backup vale
do mesmo jeito e o script avisa.

`api` e `worker` param durante o backup (e voltam depois), para que o dump, os spans e os arquivos sejam do mesmo
momento. O `pg_dump` é consistente sozinho; o resto não seria com escritas no meio.

A restauração:
- confere o sha256 e o tamanho de todos os arquivos e recusa um backup cuja revisão do Alembic o código não conhece
  (schema mais novo que o código), antes de tocar em qualquer coisa;
- sem `--confirm` (`CONFIRM=1` no make) só diz o que faria e sai com código 2;
- recusa um Docker que não seja o desta máquina (`DOCKER_HOST` ou contexto `tcp://`/`ssh://` para outra máquina)
  sem `--allow-remote-docker` (`ALLOW_REMOTE_DOCKER=1` no make; R2 do Ciclo 8, H1-07);
- para `web`, `worker` e `api`; restaura o PostgreSQL num banco novo (`matrix_restore`, `pg_restore
  --single-transaction`), confere as contagens de linhas dele com o manifesto logo depois do `pg_restore`, antes
  de qualquer migrate (R2 do Ciclo 8, H1-06: vale também para um backup de schema mais antigo), e só então troca
  os nomes; roda o serviço `migrate` (leva um backup mais antigo à cabeça e
  refaz as permissões da `matrix_app`, B1); restaura o ClickHouse num banco novo e troca os nomes; extrai os volumes
  numa pasta de preparo dentro do próprio volume e só então troca o conteúdo; confere as contagens com o manifesto;
  apaga os bancos antigos e volta a subir o que estava rodando.

Códigos de saída: 0 ok, 1 erro, 2 falta confirmação, 3 backup recusado (checksum, formato ou schema mais novo).
Só a biblioteca padrão: roda com o `python3` do sistema.
"""

from __future__ import annotations

import argparse
import datetime as dt
import gzip
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import time
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stack_lock  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
MIGRATIONS_DIR = ROOT / "server" / "migrations" / "versions"
DEFAULT_COMPOSE = "docker compose -f deploy/compose.yaml"

FORMAT_VERSION = 1
MANIFEST = "manifest.json"
PG_FILE = "postgres.dump"
ARTIFACTS_FILE = "artifacts.tar.gz"
RUSTFS_FILE = "rustfs.tar.gz"

# Nomes do deploy/compose.yaml.
PG_DATABASE = "matrix"
PG_OWNER = "matrix"
PG_RESTORE_DATABASE = "matrix_restore"
OLD_SUFFIX = "_before_restore"  # + _<UTC>: o banco anterior de cada restauração, apagado só quando ela termina
ARTIFACTS_DIR = "/app/artifacts"
RUSTFS_DIR = "/data"
RUSTFS_SYSTEM = ".rustfs.sys"  # metadados internos do RustFS: copiados, mas fora das contagens
STAGING = ".matrix-restore-staging"
WRITERS = ("api", "worker")  # param durante o backup
STOP_ON_RESTORE = ("web", "worker", "api")  # nesta ordem; voltam na ordem inversa
CHUNK = 1 << 20
# Lido pelo serviço backup-status (node-exporter, só o coletor textfile) do perfil observability.
STATUS_DIR = ROOT / "deploy" / "observability" / "textfile"
STATUS_FILE = "matrix_backup.prom"

# Motores do ClickHouse cujo count() muda com merges em segundo plano: a contagem usa FINAL.
_FINAL_ENGINES = {
    "ReplacingMergeTree",
    "CollapsingMergeTree",
    "VersionedCollapsingMergeTree",
    "SummingMergeTree",
    "AggregatingMergeTree",
}


class BackupError(Exception):
    """Falha de operação (código 1)."""


class Refused(BackupError):
    """Backup recusado antes de tocar em qualquer dado (código 3)."""


def log(message: str) -> None:
    print(f"[backup] {message}", flush=True)


# --------------------------------------------------------------------------------------- funções puras (testadas)


_REV_RE = re.compile(r"^revision(?:\s*:\s*[^=]+)?\s*=\s*['\"]([^'\"]+)['\"]", re.MULTILINE)
_DOWN_RE = re.compile(r"^down_revision(?:\s*:\s*[^=]+)?\s*=\s*(.+)$", re.MULTILINE)


def code_revisions(versions_dir: Path = MIGRATIONS_DIR) -> dict[str, str | None]:
    """Revisões do Alembic que o código conhece: {revisão: down_revision}. A cadeia do MATRIX é linear."""
    revisions: dict[str, str | None] = {}
    for path in sorted(versions_dir.glob("*.py")):
        text = path.read_text(encoding="utf-8")
        rev = _REV_RE.search(text)
        if not rev:
            continue
        down = _DOWN_RE.search(text)
        down_value = None
        if down:
            found = re.findall(r"['\"]([^'\"]+)['\"]", down.group(1))
            if len(found) > 1:
                raise BackupError(f"{path.name}: merge de revisões não suportado por este script")
            down_value = found[0] if found else None
        revisions[rev.group(1)] = down_value
    if not revisions:
        raise BackupError(f"nenhuma migração encontrada em {versions_dir}")
    return revisions


def code_head(revisions: dict[str, str | None]) -> str:
    """A revisão que nenhuma outra tem como down_revision. Mais de uma = cadeia com ramos (erro)."""
    parents = {down for down in revisions.values() if down}
    heads = sorted(set(revisions) - parents)
    if len(heads) != 1:
        raise BackupError(f"esperava uma cabeça de migração, achei {heads}")
    return heads[0]


def check_schema_revision(backup_revision: str | None, revisions: dict[str, str | None]) -> str:
    """Recusa (Refused) um backup cuja revisão o código não conhece: veio de um código mais novo. Devolve a cabeça."""
    head = code_head(revisions)
    if not backup_revision:
        raise Refused("o manifesto não tem a revisão do Alembic; não dá para saber se o schema cabe neste código")
    if backup_revision not in revisions:
        raise Refused(
            f"o backup tem o schema na revisão {backup_revision}, que este código não conhece (a cabeça aqui é "
            f"{head}): ele veio de um código mais novo. Atualize o código (git pull), reconstrua as imagens "
            f"(make up) e restaure de novo."
        )
    return head


_HEAD_RE = re.compile(r"^(\S+) \(head\)", re.MULTILINE)


def parse_alembic_heads(output: str) -> set[str]:
    return set(_HEAD_RE.findall(output))


_LOCAL_TCP_HOSTS = {"localhost", "127.0.0.1", "::1", "[::1]"}


def docker_endpoint(environ: dict[str, str] | None = None) -> str:
    """O endereço do Docker que o `docker compose` vai usar: `DOCKER_HOST`, senão o do contexto (`DOCKER_CONTEXT` ou
    o atual). Vazio quando o cliente não diz (sem `docker` no PATH, por exemplo)."""
    env = os.environ if environ is None else environ
    if env.get("DOCKER_HOST"):
        return env["DOCKER_HOST"].strip()
    command = ["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"]
    if env.get("DOCKER_CONTEXT"):
        command.insert(3, env["DOCKER_CONTEXT"])
    try:
        out = subprocess.run(command, capture_output=True, text=True, check=False, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return out.stdout.strip() if out.returncode == 0 else ""


def is_local_docker(endpoint: str) -> bool:
    """Socket desta máquina (`unix://`, `npipe://`) ou `tcp://` para ela mesma. Vazio conta como local: é o socket
    padrão do cliente."""
    if not endpoint or endpoint.startswith(("unix://", "npipe://")):
        return True
    if endpoint.startswith("tcp://"):
        host = endpoint[len("tcp://"):].split("/", 1)[0]
        host = host.rsplit(":", 1)[0] if host.count(":") == 1 or host.startswith("[") else host
        return host in _LOCAL_TCP_HOSTS
    return False  # ssh:// e qualquer outro esquema falam com outra máquina


def check_local_docker(allow_remote: bool, environ: dict[str, str] | None = None) -> None:
    """R2 do Ciclo 8 (H1-07): a restauração apaga os bancos e volumes do Docker que o cliente usar. Um `DOCKER_HOST`
    ou contexto apontando para outra máquina apagaria a stack de lá: só com `--allow-remote-docker`."""
    endpoint = docker_endpoint(environ)
    if is_local_docker(endpoint):
        return
    if allow_remote:
        log(f"AVISO: restaurando no Docker de {endpoint} (--allow-remote-docker)")
        return
    raise Refused(
        f"o Docker em uso é {endpoint}, não o desta máquina (DOCKER_HOST ou contexto do docker). A restauração apagaria "
        "os dados de lá. Use o Docker local, ou repita com ALLOW_REMOTE_DOCKER=1 (--allow-remote-docker) se for isso mesmo."
    )


def check_image_head(compose: Compose, head: str) -> None:
    """Recusa a restauração se a imagem do `migrate` não estiver na mesma cabeça do código (Z1 do Ciclo 7, H1-01).

    A revisão do backup é conferida contra as migrações do checkout, mas quem migra é a imagem: depois de um
    `git pull` sem reconstruir, o `alembic upgrade head` da imagem velha falharia com o PostgreSQL já trocado.
    """
    out = compose.run("run", "--rm", "--no-deps", "migrate", "alembic", "heads", capture=True)
    heads = parse_alembic_heads(out)
    if heads != {head}:
        found = ", ".join(sorted(heads)) or "nenhuma"
        raise Refused(
            f"a imagem do serviço migrate está no schema {found} e o código em {head}; nada foi tocado. "
            "Reconstrua as imagens (make up) e restaure de novo."
        )


_TTL_RE = re.compile(r"\s+TTL toDateTime\(start_time\) \+ toIntervalDay\(\d+\)")


def rewrite_create_table(ddl: str, database: str, table: str) -> str:
    """Troca o nome qualificado do `CREATE TABLE` do ClickHouse pelo banco de destino da restauração."""
    pattern = re.compile(r"^\s*CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?(?:`[^`]+`|[\w.]+)(?:\.(?:`[^`]+`|\w+))?", re.IGNORECASE)
    if not pattern.match(ddl):
        raise BackupError(f"DDL inesperado para a tabela {table}: {ddl[:80]!r}")
    renamed = pattern.sub(f"CREATE TABLE {quote_ch(database)}.{quote_ch(table)}", ddl, count=1)
    # Sem o prazo dos traces (MATRIX_SPAN_RETENTION_DAYS): num backup antigo ele apagaria linhas durante a restauração.
    # A API põe de novo o que o deploy/.env manda quando sobe.
    return _TTL_RE.sub("", renamed, count=1)


def quote_ch(identifier: str) -> str:
    if "`" in identifier or "\\" in identifier:
        raise BackupError(f"identificador inesperado no ClickHouse: {identifier!r}")
    return f"`{identifier}`"


def quote_pg(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def tar_summary(path: Path, skip_top: str | None = None) -> dict[str, int]:
    """Arquivos regulares e bytes dentro de um .tar.gz (o tar inteiro é lido: também prova que ele abre).
    `skip_top` deixa de fora uma pasta do primeiro nível (os metadados internos do RustFS, que mudam sozinhos)."""
    files = total = 0
    with tarfile.open(path, "r:gz") as archive:
        for member in archive:
            top = member.name.removeprefix("./")
            if skip_top and (top == skip_top or top.startswith(skip_top + "/")):
                continue
            if member.isfile():
                files += 1
                total += member.size
    return {"files": files, "bytes": total}


def verify_files(directory: Path, manifest: dict[str, Any]) -> list[str]:
    """Problemas de integridade dos arquivos do backup (lista vazia = tudo confere)."""
    problems: list[str] = []
    files = manifest.get("files")
    if not isinstance(files, dict) or not files:
        return ["o manifesto não lista arquivos"]
    for name, meta in sorted(files.items()):
        if "/" in name or "\\" in name or name.startswith("."):
            problems.append(f"nome de arquivo inválido no manifesto: {name!r}")
            continue
        path = directory / name
        if not path.is_file():
            problems.append(f"{name}: falta o arquivo")
            continue
        size = path.stat().st_size
        if size != meta.get("bytes"):
            problems.append(f"{name}: {size} bytes, o manifesto diz {meta.get('bytes')}")
            continue
        if sha256_file(path) != meta.get("sha256"):
            problems.append(f"{name}: sha256 não confere")
    needed = {PG_FILE, ARTIFACTS_FILE}
    needed |= {t["file"] for t in manifest.get("clickhouse", {}).get("tables", {}).values()}
    if manifest.get("rustfs"):
        needed.add(RUSTFS_FILE)
    for name in sorted(needed - set(files)):
        problems.append(f"{name}: faltando no manifesto")
    return problems


def load_manifest(directory: Path) -> dict[str, Any]:
    path = directory / MANIFEST
    if not path.is_file():
        raise Refused(f"{path} não existe: isto não é uma pasta de backup do MATRIX")
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise Refused(f"{path} não é JSON válido: {exc}") from exc
    if manifest.get("format") != FORMAT_VERSION:
        raise Refused(
            f"formato de backup {manifest.get('format')!r}; este script lê o formato {FORMAT_VERSION}"
        )
    return manifest


def compare_counts(expected: dict[str, int], actual: dict[str, int], what: str) -> list[str]:
    problems = []
    for name in sorted(set(expected) | set(actual)):
        if expected.get(name) != actual.get(name):
            problems.append(f"{what} {name}: backup {expected.get(name)}, agora {actual.get(name)}")
    return problems


# ------------------------------------------------------------------------------------------------- docker compose


class Compose:
    """Executa `docker compose` com o prefixo do Makefile (`COMPOSE`), na raiz do repositório."""

    def __init__(self, base: Sequence[str]) -> None:
        self.base = list(base)

    def cmd(self, *args: str, profiles: Iterable[str] = ()) -> list[str]:
        out = list(self.base)
        for profile in profiles:
            out += ["--profile", profile]
        return out + list(args)

    def run(
        self,
        *args: str,
        profiles: Iterable[str] = (),
        capture: bool = False,
        env_input: str | None = None,
    ) -> str:
        command = self.cmd(*args, profiles=profiles)
        result = subprocess.run(
            command,
            cwd=ROOT,
            input=env_input,
            stdout=subprocess.PIPE if capture else None,
            stderr=subprocess.PIPE if capture else None,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            detail = (result.stderr or "").strip()[-800:] if capture else ""
            raise BackupError(f"falhou ({result.returncode}): {shlex.join(command)}\n{detail}".rstrip())
        return result.stdout or ""

    def running(self) -> set[str]:
        out = self.run("ps", "--services", "--status", "running", profiles=("dev", "llm"), capture=True)
        return {line.strip() for line in out.splitlines() if line.strip()}

    def stream_out(self, command: list[str], dest: Path, compress: bool) -> None:
        """Grava a saída de um comando num arquivo 0600 (gzip opcional), em blocos."""
        fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as raw:
            sink = gzip.GzipFile(fileobj=raw, mode="wb", compresslevel=3, mtime=0) if compress else raw
            proc = subprocess.Popen(command, cwd=ROOT, stdout=subprocess.PIPE)
            try:
                assert proc.stdout is not None
                for chunk in iter(lambda: proc.stdout.read(CHUNK), b""):
                    sink.write(chunk)
            finally:
                if proc.stdout:
                    proc.stdout.close()
                code = proc.wait()
                if compress:
                    sink.close()
        if code != 0:
            raise BackupError(f"falhou ({code}): {shlex.join(command)}")

    def stream_in(self, command: list[str], source: Path, compressed: bool) -> None:
        """Manda um arquivo (gzip opcional) para a entrada de um comando, em blocos."""
        proc = subprocess.Popen(command, cwd=ROOT, stdin=subprocess.PIPE)
        assert proc.stdin is not None
        broken = False
        try:
            opener = gzip.open if compressed else open
            with opener(source, "rb") as handle:  # type: ignore[operator]
                for chunk in iter(lambda: handle.read(CHUNK), b""):
                    proc.stdin.write(chunk)
        except BrokenPipeError:
            broken = True
        finally:
            try:
                proc.stdin.close()
            except BrokenPipeError:
                broken = True
            code = proc.wait()
        if code != 0 or broken:
            raise BackupError(f"falhou ({code}): {shlex.join(command)}")


# --------------------------------------------------------------------------------------------- PostgreSQL


def _psql(compose: Compose, sql: str, database: str = PG_DATABASE) -> str:
    """psql no contêiner, pelo socket local, como a dona do schema. O SQL vai por variável de ambiente."""
    script = 'exec psql -X -q -v ON_ERROR_STOP=1 -At -U "$PGUSER" -d "$PGDB" -c "$SQL"'
    return compose.run(
        "exec", "-T", "-e", f"PGUSER={PG_OWNER}", "-e", f"PGDB={database}", "-e", f"SQL={sql}",
        "postgres", "sh", "-c", script, capture=True,
    ).strip()


def pg_version(compose: Compose) -> str:
    return _psql(compose, "SHOW server_version")


def pg_revision(compose: Compose, database: str = PG_DATABASE) -> str | None:
    exists = _psql(compose, "SELECT to_regclass('public.alembic_version') IS NOT NULL", database)
    if exists != "t":
        return None
    rows = _psql(compose, "SELECT version_num FROM alembic_version", database).splitlines()
    if len(rows) != 1:
        raise BackupError(f"alembic_version tem {len(rows)} linhas; esperava 1")
    return rows[0]


_PG_COUNTS = (
    "SELECT c.relname || '|' || (xpath('/row/n/text()', query_to_xml(format('SELECT count(*) AS n FROM %I.%I', "
    "n.nspname, c.relname), false, true, '')))[1]::text FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
    "WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p') ORDER BY 1"
)


def pg_counts(compose: Compose, database: str = PG_DATABASE) -> dict[str, int]:
    """Linhas exatas de cada tabela do schema public."""
    counts: dict[str, int] = {}
    for line in _psql(compose, _PG_COUNTS, database).splitlines():
        name, _, value = line.rpartition("|")
        counts[name] = int(value)
    return counts


def pg_database_exists(compose: Compose, name: str) -> bool:
    sql = f"SELECT 1 FROM pg_database WHERE datname = '{name}'"
    return _psql(compose, sql, "postgres") == "1"


def pg_dump(compose: Compose, dest: Path) -> None:
    command = compose.cmd(
        "exec", "-T", "postgres", "pg_dump", "-U", PG_OWNER, "-d", PG_DATABASE, "-Fc", "--no-password",
    )
    compose.stream_out(command, dest, compress=False)


def pg_restore(compose: Compose, source: Path, old_name: str, expected: dict[str, int] | None = None) -> None:
    """Restaura num banco novo e troca os nomes; o banco anterior fica como `old_name` até o fim.

    Com `expected` (as contagens do manifesto), conta as linhas do banco restaurado logo depois do `pg_restore`,
    ainda com o schema do backup, e recusa a troca se não baterem (R2 do Ciclo 8, H1-06): um backup de schema
    mais antigo passa pelo migrate depois, e as contagens de depois do migrate não servem para conferir."""
    restore_db, old_db, live_db = quote_pg(PG_RESTORE_DATABASE), quote_pg(old_name), quote_pg(PG_DATABASE)
    _psql(compose, f"DROP DATABASE IF EXISTS {restore_db} WITH (FORCE)", "postgres")
    _psql(compose, f"CREATE DATABASE {restore_db} OWNER {quote_pg(PG_OWNER)} TEMPLATE template0", "postgres")
    log(f"PostgreSQL: pg_restore em {PG_RESTORE_DATABASE} (uma transação)")
    command = compose.cmd(
        "exec", "-T", "postgres", "pg_restore", "-U", PG_OWNER, "-d", PG_RESTORE_DATABASE,
        "--no-owner", "--no-privileges", "--exit-on-error", "--single-transaction", "--no-password",
    )
    compose.stream_in(command, source, compressed=False)
    if expected is not None:
        problems = compare_counts(expected, pg_counts(compose, PG_RESTORE_DATABASE), "PostgreSQL")
        if problems:
            raise BackupError(
                f"as contagens de {PG_RESTORE_DATABASE} não batem com o manifesto (o banco {PG_DATABASE} ficou como "
                "estava):\n  " + "\n  ".join(problems)
            )
        log(f"PostgreSQL: {len(expected)} tabelas batem com o manifesto logo depois do pg_restore")
    if pg_database_exists(compose, PG_DATABASE):
        _psql(
            compose,
            "SELECT count(pg_terminate_backend(pid)) FROM pg_stat_activity "
            f"WHERE datname = '{PG_DATABASE}' AND pid <> pg_backend_pid()",
            "postgres",
        )
        _psql(compose, f"ALTER DATABASE {live_db} RENAME TO {old_db}", "postgres")
        log(f"PostgreSQL: o banco anterior ficou como {old_name} até o fim da restauração")
    _psql(compose, f"ALTER DATABASE {restore_db} RENAME TO {live_db}", "postgres")
    log(f"PostgreSQL: {PG_RESTORE_DATABASE} agora é {PG_DATABASE}")


# --------------------------------------------------------------------------------------------- ClickHouse


def valid_name(name: Any) -> str:
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
        raise BackupError(f"nome de banco inesperado: {name!r}")
    return name


# O compose não repassa MATRIX_CLICKHOUSE_DATABASE à api: a stack usa sempre este banco. A variável do shell
# (a carga da C1 usa `matrix_load`) não vale para o backup nem para a restauração (Z1 do Ciclo 7, H1-02).
CH_DATABASE = "matrix"


def ch_database() -> str:
    return CH_DATABASE


def warn_host_ch_database() -> None:
    env = os.environ.get("MATRIX_CLICKHOUSE_DATABASE")
    if env and env != CH_DATABASE:
        log(f"aviso: MATRIX_CLICKHOUSE_DATABASE={env} no shell é ignorado; a stack do compose usa o banco {CH_DATABASE}")


def ch_wait_mutations(compose: Compose, database: str, timeout: float = 120.0) -> int:
    """Espera as mutações pendentes (o DELETE de spans de um projeto apagado) terminarem; devolve as que sobraram."""
    deadline = time.monotonic() + timeout
    query = f"SELECT count() FROM system.mutations WHERE database = '{database}' AND NOT is_done"
    while True:
        pending = int(_ch(compose, query))
        if pending == 0 or time.monotonic() >= deadline:
            return pending
        time.sleep(2)


def _ch_cmd(compose: Compose, query: str, *extra: str) -> list[str]:
    """clickhouse-client no contêiner, com a senha que o próprio contêiner já tem (nada na linha de comando)."""
    script = 'exec clickhouse-client --user default --password "$CLICKHOUSE_PASSWORD" --query "$Q"'
    for arg in extra:
        script += " " + shlex.quote(arg)
    return compose.cmd("exec", "-T", "-e", f"Q={query}", "clickhouse", "sh", "-c", script)


def _ch(compose: Compose, query: str) -> str:
    command = _ch_cmd(compose, query)
    return compose.run(*command[len(compose.base):], capture=True).strip()


def ch_version(compose: Compose) -> str:
    return _ch(compose, "SELECT version()")


def ch_tables(compose: Compose, database: str) -> dict[str, str]:
    """{tabela: motor} do banco; recusa views (não há no MATRIX e não saberíamos restaurá-las)."""
    query = (
        f"SELECT name, engine FROM system.tables WHERE database = '{database}' AND NOT is_temporary "
        "ORDER BY name FORMAT TSV"
    )
    tables: dict[str, str] = {}
    for line in _ch(compose, query).splitlines():
        name, _, engine = line.partition("\t")
        if not engine.endswith("MergeTree"):
            raise BackupError(f"ClickHouse: {database}.{name} usa {engine}, que este script não sabe copiar")
        tables[name] = engine
    return tables


def ch_count(compose: Compose, database: str, table: str, engine: str) -> int:
    final = " FINAL" if engine in _FINAL_ENGINES else ""
    return int(_ch(compose, f"SELECT count() FROM {quote_ch(database)}.{quote_ch(table)}{final}"))


def ch_database_exists(compose: Compose, database: str) -> bool:
    return _ch(compose, f"SELECT count() FROM system.databases WHERE name = '{database}'") == "1"


def ch_backup(compose: Compose, directory: Path, database: str) -> dict[str, Any]:
    tables: dict[str, Any] = {}
    if not ch_database_exists(compose, database):
        log(f"ClickHouse: o banco {database} não existe; nada a copiar")
        return {"database": database, "tables": tables}
    pending = ch_wait_mutations(compose, database)
    if pending:
        log(f"ClickHouse: {pending} mutação(ões) ainda pendentes; o backup leva as linhas como estão agora")
    for table, engine in ch_tables(compose, database).items():
        name = f"clickhouse.{table}.native.gz"
        ddl = _ch(compose, f"SHOW CREATE TABLE {quote_ch(database)}.{quote_ch(table)} FORMAT TSVRaw")
        expires = _TTL_RE.search(ddl) is not None
        if expires:  # nenhum trace pode vencer entre a contagem e a cópia
            _ch(compose, f"SYSTEM STOP TTL MERGES {quote_ch(database)}.{quote_ch(table)}")
        try:
            rows = ch_count(compose, database, table, engine)
            log(f"ClickHouse: {database}.{table} ({rows} linhas)")
            command = _ch_cmd(compose, f"SELECT * FROM {quote_ch(database)}.{quote_ch(table)} FORMAT Native")
            compose.stream_out(command, directory / name, compress=True)
        finally:
            if expires:
                _ch(compose, f"SYSTEM START TTL MERGES {quote_ch(database)}.{quote_ch(table)}")
        tables[table] = {"file": name, "engine": engine, "rows": rows, "create": ddl}
    return {"database": database, "tables": tables}


def ch_restore(compose: Compose, directory: Path, section: dict[str, Any], target: str, old: str) -> None:
    staging = f"{target}_restore"
    _ch(compose, f"DROP DATABASE IF EXISTS {quote_ch(staging)} SYNC")
    _ch(compose, f"CREATE DATABASE {quote_ch(staging)}")
    for table, meta in sorted(section.get("tables", {}).items()):
        engine = str(meta.get("engine", ""))
        if not engine.endswith("MergeTree") or f"ENGINE = {engine}" not in meta["create"]:
            raise BackupError(f"ClickHouse: {table} com motor inesperado no manifesto ({engine!r})")
        _ch(compose, rewrite_create_table(meta["create"], staging, table))
        # An empty table has an empty Native stream and clickhouse-client refuses an INSERT with no data
        # (NO_DATA_TO_INSERT, found restoring a fresh stack on the Mac, V1): the CREATE TABLE is enough.
        if meta["rows"]:
            # One INSERT per table may cover every monthly partition the table ever had.
            command = _ch_cmd(compose, f"INSERT INTO {quote_ch(staging)}.{quote_ch(table)} FORMAT Native",
                              "--max_partitions_per_insert_block=0")
            compose.stream_in(command, directory / meta["file"], compressed=True)
        got = ch_count(compose, staging, table, meta.get("engine", "MergeTree"))
        if got != meta["rows"]:
            raise BackupError(f"ClickHouse: {table} tem {got} linhas depois da carga; o backup tinha {meta['rows']}")
        log(f"ClickHouse: {table} ({got} linhas) em {staging}")
    if ch_database_exists(compose, target):
        _ch(compose, f"RENAME DATABASE {quote_ch(target)} TO {quote_ch(old)}")
        log(f"ClickHouse: o banco anterior ficou como {old} até o fim da restauração")
    _ch(compose, f"RENAME DATABASE {quote_ch(staging)} TO {quote_ch(target)}")
    log(f"ClickHouse: {staging} agora é {target}")


# ------------------------------------------------------------------------------------------ volumes (tar)


def _volume_cmd(compose: Compose, service: str, script: str) -> list[str]:
    """Contêiner avulso do serviço (sem dependências e sem portas), com o volume dele montado."""
    profiles = ("dev",) if service == "rustfs" else ()
    return compose.cmd("run", "--rm", "--no-deps", "-T", "--entrypoint", "sh", service, "-c", script,
                       profiles=profiles)


def volume_backup(
    compose: Compose, service: str, path: str, dest: Path, skip_top: str | None = None
) -> dict[str, int]:
    compose.stream_out(_volume_cmd(compose, service, f"exec tar -C {path} -cf - ."), dest, compress=True)
    return tar_summary(dest, skip_top)


def volume_restore(compose: Compose, service: str, path: str, source: Path) -> None:
    """Extrai numa pasta de preparo do próprio volume; só com o tar inteiro lido o conteúdo antigo sai."""
    staging = f"{path}/{STAGING}"
    script = (
        "set -e; "
        f"rm -rf {staging}; mkdir {staging}; tar -C {staging} -xf -; "
        f"find {path} -mindepth 1 -maxdepth 1 ! -name {STAGING} -exec rm -rf {{}} +; "
        f"find {staging} -mindepth 1 -maxdepth 1 -exec mv {{}} {path}/ \\;; "
        f"rmdir {staging}"
    )
    compose.stream_in(_volume_cmd(compose, service, script), source, compressed=True)


def volume_file_count(compose: Compose, service: str, path: str, skip_top: str | None = None) -> int:
    prune = f"-path {path}/{skip_top} -prune -o " if skip_top else ""
    script = f"find {path} {prune}-type f -print | wc -l"
    out = compose.run(*_volume_cmd(compose, service, script)[len(compose.base):], capture=True)
    return int(out.strip().splitlines()[-1])


# --------------------------------------------------------------------------------------------------- comandos


def backup_status_text(finished_at: float, total_bytes: int) -> str:
    """As duas métricas do último backup que terminou, no formato de texto do Prometheus (0.0.4)."""
    return (
        "# HELP matrix_backup_last_success_timestamp_seconds When the last make backup that finished ended (epoch).\n"
        "# TYPE matrix_backup_last_success_timestamp_seconds gauge\n"
        f"matrix_backup_last_success_timestamp_seconds {finished_at:.3f}\n"
        "# HELP matrix_backup_last_size_bytes Total bytes of the files of the last make backup that finished.\n"
        "# TYPE matrix_backup_last_size_bytes gauge\n"
        f"matrix_backup_last_size_bytes {int(total_bytes)}\n"
    )


def write_backup_status(finished_at: float, total_bytes: int, status_dir: Path = STATUS_DIR) -> bool:
    """Grava o arquivo do backup-status de forma atômica (o node-exporter nunca lê meio arquivo). Nunca derruba o
    backup: uma falha só vira aviso, e o alerta MatrixBackupStale/Missing acaba disparando."""
    tmp = status_dir / f".{STATUS_FILE}.tmp"
    try:
        status_dir.mkdir(parents=True, exist_ok=True)
        tmp.unlink(missing_ok=True)  # sobra de uma gravação interrompida; O_EXCL não segue link nem reaproveita
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o644)
        os.fchmod(fd, 0o644)  # o node-exporter roda como nobody; o arquivo não tem nada secreto (ignora o umask)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(backup_status_text(finished_at, total_bytes))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, status_dir / STATUS_FILE)
    except OSError as exc:
        log(f"AVISO: não gravei {status_dir / STATUS_FILE} ({exc}); o alerta de backup velho não vai saber deste")
        try:
            tmp.unlink()
        except OSError:
            pass
        return False
    return True


def _utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)  # noqa: UP017 - o python3 do sistema (macOS) pode ser < 3.11


def secret_key_fingerprint(compose: Compose) -> str | None:
    """Impressão (sha256 com prefixo, 16 hex) do MATRIX_SECRET_KEY do compose: os segredos de webhook no banco só
    abrem com a mesma chave. A chave em si nunca sai do contêiner."""
    script = 'test -n "$MATRIX_SECRET_KEY" || exit 0; printf "matrix-backup:%s" "$MATRIX_SECRET_KEY" | sha256sum'
    out = compose.run(*_volume_cmd(compose, "api", script)[len(compose.base):], capture=True).strip()
    return out.split()[0][:16] if out else None


def git_commit() -> str | None:
    try:
        out = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=False)
    except OSError:
        return None
    return out.stdout.strip() or None


def _require_running(running: set[str], services: Iterable[str], hint: str) -> None:
    missing = [s for s in services if s not in running]
    if missing:
        raise BackupError(f"serviço(s) parado(s): {', '.join(missing)}. {hint}")


def cmd_backup(compose: Compose, out: Path | None) -> Path:
    running = compose.running()
    _require_running(running, ("postgres", "clickhouse"), "Suba a stack (make up) antes do backup.")
    stamp = _utcnow().strftime("%Y%m%dT%H%M%SZ")
    directory = (out or ROOT / "backups" / stamp).resolve()
    directory.parent.mkdir(parents=True, exist_ok=True)
    directory.mkdir(mode=0o700)  # falha se já existir: um backup nunca sobrescreve outro
    log(f"destino {directory}")
    revisions = code_revisions()
    stopped = [s for s in reversed(WRITERS) if s in running]  # worker antes da api
    manifest: dict[str, Any] = {
        "format": FORMAT_VERSION,
        "created_at": _utcnow().isoformat(timespec="seconds").replace("+00:00", "Z"),
        "git_commit": git_commit(),
        "code_alembic_head": code_head(revisions),
        "stopped_during_backup": stopped,
    }
    if stopped:
        log(f"parando {', '.join(stopped)} durante o backup")
        compose.run("stop", *stopped)
    ok = False
    try:
        manifest["versions"] = {"postgres": pg_version(compose), "clickhouse": ch_version(compose)}
        manifest["alembic_revision"] = pg_revision(compose)
        log(f"PostgreSQL: revisão {manifest['alembic_revision']}, pg_dump -Fc como {PG_OWNER}")
        counts = pg_counts(compose)
        pg_dump(compose, directory / PG_FILE)
        manifest["postgres"] = {"database": PG_DATABASE, "file": PG_FILE, "tables": counts}
        manifest["clickhouse"] = ch_backup(compose, directory, ch_database())
        log("artefatos: volume artifacts-data")
        manifest["secret_key_fingerprint"] = secret_key_fingerprint(compose)
        manifest["artifacts"] = {"file": ARTIFACTS_FILE, **volume_backup(compose, "api", ARTIFACTS_DIR,
                                                                         directory / ARTIFACTS_FILE)}
        if "rustfs" in running:
            log("RustFS: parado durante a cópia do diretório de dados")
            compose.run("stop", "rustfs", profiles=("dev",))
            try:
                manifest["rustfs"] = {"file": RUSTFS_FILE, **volume_backup(compose, "rustfs", RUSTFS_DIR,
                                                                           directory / RUSTFS_FILE, RUSTFS_SYSTEM)}
            finally:
                compose.run("start", "rustfs", profiles=("dev",))
        else:
            manifest["rustfs"] = None
            log("RustFS: não está rodando (perfil dev); fica de fora")
        ok = True
    finally:
        if not ok:
            log(f"backup incompleto em {directory} (sem manifesto, a restauração recusa); pode apagar a pasta")
        if stopped:
            log(f"subindo de novo {', '.join(reversed(stopped))}")
            try:
                compose.run("start", *reversed(stopped))
            except BackupError as exc:
                if ok:
                    raise
                log(f"também falhou ao subir de novo ({exc}); suba com make up")
    manifest["files"] = {
        path.name: {"bytes": path.stat().st_size, "sha256": sha256_file(path)}
        for path in sorted(directory.iterdir())
        if path.is_file() and path.name != MANIFEST
    }
    fd = os.open(directory / MANIFEST, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(manifest, handle, indent=2, ensure_ascii=False)
        handle.write("\n")
    total = sum(meta["bytes"] for meta in manifest["files"].values())
    if write_backup_status(time.time(), total):
        log(f"hora do backup gravada para o Prometheus em {STATUS_DIR.relative_to(ROOT) / STATUS_FILE}")
    log(f"pronto: {directory}")
    return directory


def live_problems(compose: Compose, manifest: dict[str, Any], postgres: bool = True) -> list[str]:
    """Contagens da stack agora contra as do manifesto (`postgres=False` depois de um migrate que mudou o schema)."""
    problems: list[str] = []
    if postgres:
        problems += compare_counts(manifest["postgres"]["tables"], pg_counts(compose), "PostgreSQL")
    section = manifest["clickhouse"]
    database = valid_name(section["database"])
    actual = {}
    if ch_database_exists(compose, database):
        actual = {t: ch_count(compose, database, t, e) for t, e in ch_tables(compose, database).items()}
    expected = {t: meta["rows"] for t, meta in section["tables"].items()}
    problems += compare_counts(expected, actual, "ClickHouse")
    files = volume_file_count(compose, "api", ARTIFACTS_DIR)
    if files != manifest["artifacts"]["files"]:
        problems.append(f"artefatos: backup {manifest['artifacts']['files']} arquivos, agora {files}")
    if manifest.get("rustfs"):
        files = volume_file_count(compose, "rustfs", RUSTFS_DIR, RUSTFS_SYSTEM)
        if files != manifest["rustfs"]["files"]:
            problems.append(f"RustFS: backup {manifest['rustfs']['files']} arquivos, agora {files}")
    return problems


def cmd_verify(compose: Compose, directory: Path, live: bool) -> None:
    manifest = load_manifest(directory)
    problems = verify_files(directory, manifest)
    if problems:
        raise Refused("o backup não confere:\n  " + "\n  ".join(problems))
    log(f"{len(manifest['files'])} arquivos conferem com o manifesto (sha256 e tamanho)")
    if live:
        problems = live_problems(compose, manifest)
        if problems:
            raise BackupError("a stack não bate com o backup:\n  " + "\n  ".join(problems))
        log("contagens da stack batem com o manifesto")


def cmd_restore(compose: Compose, directory: Path, confirm: bool, allow_remote_docker: bool = False) -> None:
    directory = directory.resolve()
    manifest = load_manifest(directory)
    problems = verify_files(directory, manifest)
    if problems:
        raise Refused("o backup não confere; nada foi tocado:\n  " + "\n  ".join(problems))
    revisions = code_revisions()
    head = check_schema_revision(manifest.get("alembic_revision"), revisions)
    rev = manifest["alembic_revision"]
    ch_target = valid_name(manifest["clickhouse"]["database"])
    if ch_target != ch_database():
        raise Refused(f"o backup é do banco {ch_target} do ClickHouse; esta stack usa {ch_database()}")
    log(f"backup de {manifest.get('created_at')}, schema {rev} (código em {head}); arquivos conferem")
    plan = [
        f"PostgreSQL: o banco {PG_DATABASE} é substituído pelo do backup",
        f"ClickHouse: o banco {ch_target} é substituído pelo do backup",
        "artefatos: o conteúdo do volume artifacts-data é substituído",
        "RustFS: o diretório de dados é substituído" if manifest.get("rustfs") else "RustFS: não está no backup; fica como está",
    ]
    if rev != head:
        plan.append(f"migrate: o schema sobe de {rev} para {head} depois da restauração")
    if not confirm:
        print("A restauração apaga os dados atuais da stack local:\n  - " + "\n  - ".join(plan))
        print("Nada foi feito. Para seguir: make restore BACKUP=<pasta> CONFIRM=1")
        raise SystemExit(2)

    check_local_docker(allow_remote_docker)
    check_image_head(compose, head)
    log("subindo postgres e clickhouse (se ainda não estiverem)")
    compose.run("up", "-d", "--wait", "postgres", "clickhouse")
    running = compose.running()
    stopped = [s for s in STOP_ON_RESTORE if s in running]
    if stopped:
        log(f"parando {', '.join(stopped)}")
        compose.run("stop", *stopped)
    rustfs_was_running = "rustfs" in running
    stamp = _utcnow().strftime("%Y%m%dt%H%M%S")
    pg_old, ch_old = f"{PG_DATABASE}{OLD_SUFFIX}_{stamp}", f"{ch_target}{OLD_SUFFIX}_{stamp}"
    try:
        # Falha no pg_restore ou nas contagens = banco atual intacto (a troca de nomes vem depois).
        pg_restore(compose, directory / PG_FILE, pg_old, expected=manifest["postgres"]["tables"])
    except Exception as exc:
        raise BackupError(
            f"a restauração do PostgreSQL falhou: {exc}\nSe o banco {PG_DATABASE} sumiu, os dados de antes estão em "
            f"{pg_old}."
            + (f" {', '.join(stopped)} ficou parado." if stopped else "")
            + " Corrija a causa e rode a restauração de novo."
        ) from exc
    try:
        log("migrate: alembic upgrade head e permissões da role da aplicação")
        compose.run("run", "--rm", "migrate")
        ch_restore(compose, directory, manifest["clickhouse"], ch_target, ch_old)
        log("artefatos: volume artifacts-data")
        volume_restore(compose, "api", ARTIFACTS_DIR, directory / ARTIFACTS_FILE)
        if manifest.get("rustfs"):
            if rustfs_was_running:
                compose.run("stop", "rustfs", profiles=("dev",))
            log("RustFS: diretório de dados")
            volume_restore(compose, "rustfs", RUSTFS_DIR, directory / RUSTFS_FILE)
            if rustfs_was_running:
                compose.run("start", "rustfs", profiles=("dev",))
        problems = live_problems(compose, manifest, postgres=rev == head)
        if problems:
            raise BackupError("as contagens não batem com o manifesto:\n  " + "\n  ".join(problems))
        log("contagens batem com o manifesto" + ("" if rev == head else f" (PostgreSQL conferido antes do migrate, que levou {rev} a {head})"))
    except Exception as exc:
        raise BackupError(
            f"a restauração parou no meio: {exc}\nO PostgreSQL já é o do backup. Os dados de antes continuam em "
            f"{pg_old} (PostgreSQL, se havia banco) e {ch_old} (ClickHouse, se a troca chegou lá); os volumes só "
            f"mudam depois que o tar inteiro foi lido."
            + (f" {', '.join(stopped)} ficou parado de propósito." if stopped else "")
            + (" O rustfs pode ter ficado parado também." if manifest.get("rustfs") and rustfs_was_running else "")
            + " "
            "Corrija a causa e rode a restauração de novo: ela não apaga esses bancos."
        ) from exc
    _psql(compose, f"DROP DATABASE IF EXISTS {quote_pg(pg_old)} WITH (FORCE)", "postgres")
    _ch(compose, f"DROP DATABASE IF EXISTS {quote_ch(ch_old)} SYNC")
    leftovers = [d for d in _psql(compose, f"SELECT datname FROM pg_database WHERE datname LIKE '{PG_DATABASE}{OLD_SUFFIX}%'", "postgres").splitlines() if d]
    leftovers += _ch(compose, f"SELECT name FROM system.databases WHERE startsWith(name, '{ch_target}{OLD_SUFFIX}')").splitlines()
    if leftovers:
        log(f"ainda há bancos de restaurações que falharam antes (dados antigos): {', '.join(leftovers)}")
    if manifest.get("secret_key_fingerprint") and manifest["secret_key_fingerprint"] != secret_key_fingerprint(compose):
        log("AVISO: o MATRIX_SECRET_KEY desta stack não é o do backup; segredos de webhook gravados não vão abrir")
    if stopped:
        log(f"subindo de novo {', '.join(reversed(stopped))}")
        compose.run("start", *reversed(stopped))
    log("restauração concluída")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--compose", default=os.environ.get("COMPOSE") or DEFAULT_COMPOSE,
                        help=f"prefixo do docker compose (padrão: {DEFAULT_COMPOSE})")
    sub = parser.add_subparsers(dest="command", required=True)
    p_backup = sub.add_parser("backup", help="faz um backup da stack local")
    p_backup.add_argument("--out", type=Path, help="pasta nova do backup (padrão: backups/<UTC>/)")
    p_restore = sub.add_parser("restore", help="restaura um backup (apaga os dados atuais)")
    p_restore.add_argument("directory", type=Path)
    p_restore.add_argument("--confirm", action="store_true", help="sem isto, só mostra o que faria")
    p_restore.add_argument("--allow-remote-docker", action="store_true",
                           help="aceita restaurar num Docker de outra máquina (DOCKER_HOST/contexto remoto)")
    p_verify = sub.add_parser("verify", help="confere os arquivos de um backup com o manifesto")
    p_verify.add_argument("directory", type=Path)
    p_verify.add_argument("--live", action="store_true", help="também compara as contagens com a stack rodando")
    args = parser.parse_args(argv)

    if shutil.which(shlex.split(args.compose)[0]) is None:
        print(f"[backup] não achei {shlex.split(args.compose)[0]!r} no PATH", file=sys.stderr)
        return 1
    compose = Compose(shlex.split(args.compose))
    warn_host_ch_database()
    try:
        if args.command == "backup":
            with stack_lock.hold():
                cmd_backup(compose, args.out)
        elif args.command == "verify":
            cmd_verify(compose, args.directory, args.live)
        else:
            with stack_lock.hold():
                cmd_restore(compose, args.directory, args.confirm, args.allow_remote_docker)
    except Refused as exc:
        print(f"[backup] RECUSADO: {exc}", file=sys.stderr)
        return 3
    except (BackupError, stack_lock.Busy) as exc:
        print(f"[backup] ERRO: {exc}", file=sys.stderr)
        return 1
    except (OSError, EOFError, ValueError, KeyError, tarfile.TarError) as exc:
        print(f"[backup] ERRO: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
