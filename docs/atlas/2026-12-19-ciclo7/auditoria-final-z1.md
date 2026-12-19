# Auditoria final do Ciclo 7 (Z1, AND-100) — 2026-12-19

`ATLAS · audit · auditoria · large → três frentes em paralelo, verificação no código, correção, relatório · lanes: auditoria`

Escopo: o Ciclo 7 como está no `main` depois da W1 (`a6a093c`), com X1 (#40), H1 (#41), M1 (#42), C1 (#43),
R1 (#57 e #58) e W1 (#55) mesclados, mais as correções que vieram da V1 no Mac: restauração com tabela vazia
do ClickHouse (#45), `--provider` na carga e linha de base com Ollama (#49), medidas da V1 (#59) e hora dos
logs do gateway em UTC (#61). O código foi lido no estado do `main`, não no de cada PR de fase.

Frentes, revisadas em paralelo e com os achados conferidos no código antes de entrar aqui:
1. Servidor: M1 (`/metrics`), R1 do gateway e R1 da fila e do banco.
2. Operação e SDK: H1 (backup e restauração), C1 (carga) e X1 (SDK TypeScript).
3. Web: W1 (tela de operação e itens web do Z1 do Ciclo 6), #61 e o achado do Mac sobre o login por
   `127.0.0.1`.

## Resumo

**0 CRITICAL e 0 HIGH abertos.** As revisões acharam 0 HIGH, 4 MEDIUM e 21 LOW (mais um ajuste de texto). Três MEDIUM e sete LOW
entraram em três PRs (#68 a #70), cada correção com teste que falhava no código anterior. A quarta MEDIUM
(W1-M2) é uma escolha de acesso que não muda nada no uso de uma pessoa só; ficou documentada e com destino na
tabela "Backlog". O login por `127.0.0.1`, achado do Mac na V1, foi corrigido na documentação e na mensagem do
login, sem afrouxar a checagem de origem.

| Frente | CRITICAL | HIGH | MEDIUM | LOW |
|---|---|---|---|---|
| Servidor | 0 | 0 | 0 | 4 |
| Operação e SDK | 0 | 0 | 2 | 11 |
| Web | 0 | 0 | 2 | 6 (+1 ajuste de texto) |

## Verificação executada (nuvem)

- Servidor no `main` com um PostgreSQL 16 temporário: suíte inteira 3105 passed, 222 skipped, 0 falhas;
  `test_m1_metrics.py`, `test_r1_c7_gateway.py` e `test_r1_c7_queue.py` 64 passed. Os testes da R1 falham no
  código de antes de cada PR (gateway: 6 de 10; fila: 15 de 18). `ruff check` limpo.
- Backup e carga: `test_backup_script.py` e `test_c1_load_report.py` 28 passed; smoke de carga
  (`load_gateway_otlp.py --smoke`, SQLite e spans em memória) "smoke OK" em ~20 s, 0 erros. O ciclo completo
  backup → `down -v` → restauração → `verify_mvp` roda no job `deploy` do CI.
- SDK TypeScript (cópia com `npm ci` do lock): `tsc --noEmit` limpo, `npm test` 31/31, `openapi:check` "match",
  `test:integration` 5/5 contra a API e o worker de verdade.
- Web (cópia com `npm ci` do lock, Node 22): `tsc --noEmit` limpo, Vitest 66 arquivos e 709 testes, `next
  build` (Next 16.5.3) com um aviso (W1-L1). Com as correções do Z1: 67 arquivos, 713 testes. `next start`
  com `MATRIX_MOCK=1`: owner vê `/operations`, viewer recebe 403, o token não aparece no HTML, login com
  `Origin: http://127.0.0.1:3000` recebe 403. Playwright e axe rodam no job `e2e` do CI.
- Cada PR do Z1 só foi mesclado com o CI inteiro verde, conferido nos check-runs do commit pelo GitHub.

## Conferência do plano

| Tarefa | Issue | Critério do plano | Situação no `main` |
|---|---|---|---|
| H1 | AND-93 | backup → volume novo → restauração → `verify_mvp` no CI; recusa schema mais novo; manifesto com checksums | atendido (sha256 e tamanho antes de tudo, nomes com `/` ou `..` recusados, `CONFIRM=1`); a restauração ainda confiava no checkout e não na imagem (H1-01) e lia o banco do ClickHouse do shell (H1-02), corrigidos aqui; restauração com tabela vazia corrigida no Mac (#45) |
| M1 | AND-94 | 404 sem token, 401 com token errado, nomes e rótulos documentados e testados, sem rótulo de alta cardinalidade | atendido (`hmac.compare_digest`, token curto desliga, até 2000 séries, rota é o template, teste que mantém `docs/metrics.md` em sincronia) |
| X1 | AND-95 | `npm test` verde, integração contra o servidor no CI, tipos do OpenAPI conferidos | atendido; a conferência cobre de verdade só prompts, traces e scores (X1-01) |
| C1 | AND-96 | 4 cenários com p50/p95/p99 e concorrência declarada; smoke < 2 min | atendido (1, 16 e 64 na nuvem e no Mac; smoke ~20 s com `timeout-minutes: 2`) |
| R1 | AND-97 | cada resíduo com teste que falhava antes; tabela de destino do Z1 do Ciclo 6 | atendido; o cancelamento ainda deixava lease numa corrida com o worker (R1-L1), corrigido aqui |
| W1 | AND-98 | Vitest, Playwright e axe (com `moderate`) verdes; ausente como "—" | atendido; o token não chega ao navegador; datas fora da tela de operação ainda no fuso do navegador (W1-M1), corrigido aqui |
| V1 | AND-99 | `make verify-local` no Mac, backup no compose real, carga com Ollama, SDK TS local | feita no Mac (verify-local 10/10, backup e restauração, carga com Ollama, SDK TS); falta a tela de operação da W1, que o Mac confere na próxima rodada |

## Corrigido neste Z1

| ID | Sev. | Achado | Correção | PR |
|---|---|---|---|---|
| H1-01 | MEDIUM | A restauração conferia a revisão do backup contra as migrações do checkout, mas quem roda o `alembic upgrade head` é a imagem do `migrate`. Depois de um `git pull` sem reconstruir (o caminho que a própria recusa indicava), a restauração trocava o PostgreSQL e parava no meio. | Com `CONFIRM=1` e antes de tocar em qualquer dado, pergunta à imagem a sua cabeça (`alembic heads`) e recusa se não bater com a do código; a recusa e o `docs/local.md` mandam reconstruir (`make up`). | #68 |
| H1-02 | MEDIUM | O banco do ClickHouse vinha de `MATRIX_CLICKHOUSE_DATABASE` do shell, que o compose não repassa à api. Com `matrix_load` exportado (como na carga da C1), o backup copiava o banco errado, o `backup-verify LIVE=1` aprovava e a restauração trocava o banco errado. | Sempre `matrix`, o da stack; aviso quando o shell diz outro. | #68 |
| W1-M1 | MEDIUM | O mesmo erro de hidratação (React #418) que o #61 corrigiu no gateway: a data do scan no safety (`toLocaleDateString`) e a hora dos gaps de vetores (`toLocaleTimeString`) saíam no fuso do navegador, diferentes das que o servidor desenhou em UTC; o número de consultas do drift usava o idioma do navegador. | Data e hora em UTC (`formatTimestamp`, `formatClock`), escritas com "UTC"; número em `en-US`. Testes com `TZ=America/Sao_Paulo`. | #69 |
| Login (V1) | LOW | O README e o `docs/local.md` mandavam abrir a web também por `http://127.0.0.1:3000`; o login só aceita a origem de `MATRIX_WEB_ORIGIN` (`http://localhost:3000`) e respondia 403 com o texto cru "cross-origin request refused". | Documentação só com `http://localhost:3000` e como usar `127.0.0.1` (pondo-o em `MATRIX_WEB_ORIGIN`); o formulário diz que endereço abrir. A checagem de origem não mudou. | #69 |

Também entraram, por serem pequenos: H1-03 (`verify --live` não validava o nome do banco do manifesto antes de
usá-lo no SQL), H1-04 (falha no `pg_restore` não dizia que `web`, `worker` e `api` ficaram parados nem onde
estavam os dados de antes) e H1-05 (a mensagem de falha não citava o `rustfs` parado), em #68; W1-L2 (cabeçalho
"Timestamp (UTC)" e `scope="col"` nos logs do gateway) e W1-L5/W1-L6 (o login acima), em #69; R1-L1 (com um
worker pegando o job entre a leitura e o commit do cancelamento, o job em execução virava `cancelled` e ficava
com lease e dono; agora é um `UPDATE ... WHERE status = 'queued'`), em #70.

## Backlog (LOW e resíduos, com destino)

| ID | Achado | Destino |
|---|---|---|
| W1-M2 | A tela de operação mostra números do servidor inteiro e confere só o papel no projeto ativo; com `MATRIX_ALLOW_PROJECT_CREATION=true` (padrão), qualquer usuário cria um projeto, vira owner e a vê. Os números não identificam ninguém e no uso de uma pessoa só nada muda. | Documentado em `docs/local.md` §2.10 neste Z1. Uma lista de administradores da plataforma só se o MATRIX passar a ter outros usuários (fora do escopo aprovado) |
| W1-L1 | `operations-fetch.ts` lê o disco com caminho dinâmico; o Turbopack passa a levar o projeto inteiro (`src/`, `e2e/`, configs) para `.next/standalone` e para a imagem da web. Arquivos `.env*` não entram. | Ciclo 10: `/*turbopackIgnore: true*/` ou caminho fixo em produção |
| W1-L3 | `res.text()` lê a resposta do `/metrics` inteira antes de conferir o limite de tamanho. Origem de confiança e 3 s de prazo. | Ciclo 10 |
| W1-L4 | Faltam testes de timeout e de 3xx no `operations-fetch`; o e2e roda com `MATRIX_MOCK=1` e não exercita o token real; o job `deploy` não procura o token no HTML de `/operations`. | Ciclo 10: testes unitários e uma checagem no job `deploy` |
| W1-N1 | Texto "A online_eval.score job" e coluna da faixa com `td` em vez de `th scope="row"` na tabela de vagas. | Ciclo 10 |
| R1-L2 | O reaper e o GC agendam com o relógio da máquina (`utcnow()+delay`), e a métrica da fila separa `queued` de `scheduled` pelo relógio da API, enquanto o `run_after` padrão vem do banco. Só desloca jobs de sistema e a classificação da métrica. | Ciclo 10: `db_now(session)+delay` e `statement_timestamp()` no snapshot |
| R1-L3 | `db_now` faz um `SELECT statement_timestamp()` a mais em cada `enqueue`, `claim`, `heartbeat` e `fail_status` no PostgreSQL. | Ciclo 10: usar `now()` direto nas expressões SQL |
| M1-L1 | `worker_metrics_host` tem padrão `0.0.0.0`; com `make worker-host` e o token definido, o `/metrics` do worker escuta na rede local (token obrigatório, e `docs/metrics.md` avisa). | Ciclo 10: padrão `127.0.0.1` e `0.0.0.0` só no compose |
| H1-06 | O caminho "backup de schema mais antigo, depois migrate" não é conferido de ponta a ponta e não compara as contagens do PostgreSQL. | Ciclo 10: contar o PostgreSQL logo depois do `pg_restore` |
| H1-07 | A restauração segue o `DOCKER_HOST`/contexto configurado sem conferir que é o Docker local. | Ciclo 10: recusar Docker remoto sem uma flag explícita |
| C1-01 | p95 e p99 do Ollama saem de 13 a 15 amostras (iguais ao máximo); a tabela do Mac não mostra o número de amostras. | Ciclo 10: coluna com n e aviso para n < 100 |
| C1-02 | A vazão sai um pouco subestimada quando a latência passa do aquecimento (com Ollama, ~20% a menos). A conclusão não muda. | Ciclo 10: contar pela hora de término |
| X1-01 | As rotas de datasets, data-sets e experiments devolvem `dict` sem schema; os tipos do SDK TS para elas foram escritos à mão e o `openapi:check` não pega mudança no servidor. | Ciclo 10: `response_model` nessas rotas ou teste de contrato no job `sdk-ts` |
| X1-02 | Resposta 2xx que não é JSON gera `SyntaxError` cru, não `MatrixError`. | Ciclo 10 |
| X1-03 | `filesFromDirectory` pula links simbólicos sem avisar. | Ciclo 10 |
| X1-04 | Sem `x-content-sha256` na resposta, o download não confere nada (o servidor atual sempre manda). | Ciclo 10 |

## Pendências e aprovações (não bloqueiam)

- **V1 do Ciclo 7 (AND-99, só Mac):** falta conferir a tela de operação da W1 no compose real. A AND-99 fica
  aberta só por isso.
- **Para o André revisar (decisão da W1, não mudada aqui):** o `web` recebe `MATRIX_METRICS_TOKEN` pelo
  ambiente, não por `secret`, para um `deploy/.env` antigo sem a linha não parar o `make up`. Efeito: o token
  aparece no `docker inspect` do contêiner `web`. Ele só abre o `/metrics`, que traz contagens sem
  identificação.
- Nenhuma aprovação nova saiu deste Z1.

## Nota sobre o Gate 2

O plano diz que o Z1 termina com o PR mesclado quando o CI passa (regra do André de 2026-12-19). Este
relatório segue essa regra, como os Z1 dos Ciclos 4, 5 e 6.
