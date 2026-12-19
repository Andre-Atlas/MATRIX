# B1 (Ciclo 6): revisão de segurança, PostgreSQL sem superusuário

Escopo: `server/src/matrix_server/storage/db_roles.py`, `cli.py` (`matrix-db-roles`), `config.py`, `migrations/env.py`, `app.py` (aviso), `deploy/compose.yaml`, `deploy/.env.example`, `scripts/check_compose.py`, `.github/workflows/ci.yml`. Issue AND-87, auditoria S-6.

Resultado: **nenhum CRITICAL ou HIGH.** Dois MEDIUM corrigidos durante a fase, um LOW aceito.

| # | Severidade | Achado | Destino |
|---|---|---|---|
| 1 | MEDIUM | A senha da role da aplicação ia em texto puro no `CREATE/ALTER ROLE ... PASSWORD`; um servidor com `log_statement = ddl` a gravaria no log. | Corrigido: o verificador SCRAM-SHA-256 é calculado no cliente (`PQencryptPasswordConn`) e só ele vai ao servidor; teste confere `pg_authid`. |
| 2 | MEDIUM | Com a URL da dona no ambiente da API, uma falha no processo da API daria a senha do superusuário. | Corrigido: só o serviço `migrate` (uma vez por `up`) recebe `MATRIX_MIGRATION_DATABASE_URL`; `check_compose.py` avisa se ela chegar a `api` ou `worker`, e um teste trava o compose do repositório. |
| 3 | LOW | Sem `POSTGRES_APP_PASSWORD`, API e worker continuam como `matrix` (superusuário), por compatibilidade com instalações existentes. | Aceito pelo critério da issue ("sem a segunda URL, nada quebra"). A API registra aviso no log a cada subida, o `matrix-db-roles` avisa, e o `deploy/.env.example` já traz a variável. |

Conferido sem achado:
- **Injeção de SQL:** nomes de role, banco e schema passam por `psycopg.sql.Identifier`; o verificador por `sql.Literal`; as consultas de catálogo usam parâmetros.
- **Mínimo privilégio:** `matrix_app` sem SUPERUSER, CREATEROLE, CREATEDB, REPLICATION, BYPASSRLS; `_check_role` recusa a role se ela tiver algum desses, for membro de outra role (ex.: `pg_read_all_data`) ou for dona de qualquer objeto no banco. Só `SELECT, INSERT, UPDATE, DELETE` em tabelas e `USAGE, SELECT, UPDATE` em sequências; `alembic_version` só leitura; `CREATE` no schema revogado de `PUBLIC` (padrão do PostgreSQL 15+, explícito para bancos antigos ou restaurados).
- **Vazamento em mensagens:** notas e erros citam nomes de role e banco, nunca a senha (teste dedicado).
- **Funções:** nenhuma migração cria função `SECURITY DEFINER`; `EXECUTE` segue o padrão de `PUBLIC`.
- **Operações da aplicação que pedem mais que linhas:** `pg_advisory_xact_lock` (fila) não exige privilégio; `LOCK TABLE online_eval_stats IN SHARE ROW EXCLUSIVE MODE` exige UPDATE/DELETE, concedidos; `create_all` na subida só consulta o catálogo quando o schema está migrado. Testado como `matrix_app` em `tests/test_b1_db_roles.py` e no job `e2e` do CI.
