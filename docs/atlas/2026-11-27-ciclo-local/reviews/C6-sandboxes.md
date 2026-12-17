# C6: revisão de segurança adversarial dos sandboxes com Inspect AI (L4, AND-50)

Escopo: `sandboxes/{inspect_engine,inspect_entry,runner}.py`, `api/sandboxes.py`, `deploy/sandbox-inspect/`, a parte de
sandboxes de `workers/handlers.py` e a validação de `sandbox_policy`. Cada achado corrigido tem teste que falhava antes do
conserto, em `server/tests/test_sandboxes_hardening.py` (os de Docker real levam a marca `docker`). A revisão foi retomada
depois de uma interrupção: o trabalho sem commit do revisor anterior (threads de leitura e escrita, relay, limpeza de
texto) foi conferido, completado e commitado (`c36f769`).

**Resultado: nenhum CRITICAL e nenhum HIGH aberto.** Havia um HIGH, já corrigido (item 1).

## CRITICAL
Nenhum. O `argv` real do `docker run` foi exercitado com um probe dentro da imagem (ver "Tentativas sem falha").

## HIGH
1. **A validação do regex do scorer compilava o padrão no servidor, sem limite** (corrigido). `validate_regex_pattern`
   roda no worker e na API (qualquer MEMBER). Um padrão de 25 caracteres, `(?:(?:a{500}){500}){500}`, passa nos 512
   caracteres e faz o `regex.compile` consumir mais de 3 GiB (MemoryError com teto de 3 GiB; sem teto, o OOM mata o
   processo do servidor). O tempo limite de 1 s só vale para `search`, não para compilar. Conserto: `_regex_expansion`
   estima, antes de compilar, o tamanho depois de expandir os `{m,n}` aninhados e recusa acima de 20 000 (422); o
   `MemoryError` também vira recusa. Padrões comuns (`\d{4}-\d{2}-\d{2}`, `(?:\w+\s){1,100}`, `\p{L}{3,5}`) continuam valendo.
   Testes: 5 bombas rodadas num filho com `RLIMIT_AS` de 2 GiB e 7 padrões legítimos.

## MEDIUM
2. **O daemon guardava uma cópia de tudo que o contêiner imprime** (corrigido). Com o `json-file` padrão, 50 MB escritos
   no stderr viraram 50 MB em `/var/lib/docker/containers/.../*-json.log`, fora de qualquer limite (o `ulimit fsize` não
   vale para o daemon). Um contêiner que imprime sem parar enche o disco do host durante os até 3600 s do run. Conserto:
   `--log-driver none` em `hardened_container_flags` (vale para `inspect` e `docker`); o cliente `docker run` ligado
   continua recebendo stdout e stderr. Testes: argv dos dois backends e contêiner real com 20 MB de stderr
   (`LogConfig.Type == none`, sem `LogPath`).
3. **Contêiner órfão se o worker morrer** (corrigido). O `finally` que faz `docker rm -f` não roda com SIGKILL no worker, e
   o `inspect_entry` não tinha relógio próprio. Conserto: o spec leva `watchdog_seconds` (= `timeout_seconds` + 30 s) e o
   contêiner sai com 124; ao fechar o stdin (o que o cliente `docker run` faz ao morrer) ele sai com 125. Testes com a
   imagem real: os dois caminhos, sem `kill` por nome.
4. **Inundação do relay** (corrigido). O servidor responde a cada quadro `req`; um contêiner que manda milhares de `req`
   sem ler as respostas faz a fila de saída crescer sem limite, e o `id` do `req` (qualquer JSON de até 2 MiB) era
   devolvido na resposta. Conserto: teto de `req` por run (`4 x orçamento de chamadas + 64`), acima dele o run falha com
   `engine_info.flooded = true`; `id` só inteiro ou string de até 64 caracteres, senão erro de protocolo sem resposta.
5. **`solver_config.tasks` malformado era gravado e travava o worker** (corrigido, `api/sandboxes.py`). `"tasks": "abc"`,
   `[null]`, `[["x"]]` davam 201; cada tentativa do job quebrava com `AttributeError` até o `on_final_failure` fechar o run.
   `"initial_files": 5` dava 500. Conserto: `_validate_task_shapes` (lista de até 1000 objetos, `task_key` e `prompt`
   string, `initial_files` objeto de strings, `env` objeto de strings), 422.
6. **Número inteiro de 400 dígitos em `solver_config.max_tokens`, `temperature` ou `seed` dava 500** (corrigido):
   `float(int)` estourava. A comparação agora só usa `float` quando o valor já é `float`. `sandbox_policy` não tinha o
   problema (Pydantic estrito), e agora há teste para os dois backends.
7. **Quadro de spec acima do que o contêiner lê** (corrigido). O contêiner lê no máximo 4 MiB da primeira linha; 200 tarefas
   grandes truncavam o JSON e o run falhava com "invalid spec". Agora o servidor recusa antes de subir o contêiner
   (limite de 3 MiB, mensagem clara).

## LOW
8. **`memory: "1g\n"` passava na validação** (corrigido): o `$` da regex aceita quebra de linha final. Era um único argumento
   do `argv`, sem injeção, mas chegava ao Docker. Agora `fullmatch`.
9. **Modelo `*-cloud` do operador** (corrigido, defesa em profundidade; C3 item 8). Se `MATRIX_LOCAL_CHAT_MODEL` terminasse
   em `-cloud` ou `:cloud`, o relay repassaria prompts ao ollama.com. `validate_inspect_config` agora recusa (422).
10. **Texto do contêiner e do modelo não gravável** (corrigido pelo revisor anterior, `c36f769`): NUL (Postgres recusa) e
    surrogates soltos faziam o run falhar com "internal error" e perder transcripts; JSON com 400 mil níveis, inteiro
    gigante em `score`/`metrics`/`total_time` e corpo do relay profundo viravam exceção. Agora erro de protocolo ou 0.0.
11. **O servidor travava num contêiner que parou de ler o stdin e o timeout ficava refém de uma chamada lenta ao
    modelo** (corrigido, `c36f769`): escritor e relay em threads próprias; timeout e cancelamento valem em segundos.
    Também entrou a lista de campos aceitos no corpo do relay (`logit_bias`, `tools`, `user`… são recusados) e
    `max_tokens` padrão de 2048 quando ausente.
12. Os dois fakes de teste ficaram fiéis ao `Popen` (um processo morto fecha as pontas e é recolhido na hora); sem isso um
    teste travava ao fechar o leitor de um fake bloqueado.

## Em aberto (aceito, sem CRITICAL/HIGH)
- **Imagem por tag mutável** (LOW): o servidor confere `docker image inspect` e grava `image_id`, mas o `docker run` usa a
  tag; quem tem acesso ao daemon poderia trocar a imagem entre as duas chamadas. Só o operador tem esse acesso. Rodar por
  `sha256:` fecharia a janela.
- **Dependências transitivas da imagem sem hash** (LOW): `inspect-ai`, `openai` e `regex` estão fixados, o restante vem
  da resolução do pip no build. Um `pip-compile --generate-hashes` fecharia.
- **Recursos escolhidos pelo usuário dentro dos tetos** (LOW, por projeto): um MEMBER pode pedir 8 GiB, 4 CPUs e 4096
  pids por run. Não há cota por projeto nem fila justa entre projetos; o limite é a concorrência dos workers.
- **Sem limite de taxa do relay por projeto** (LOW): o orçamento é por run (no máximo 2000 chamadas), vários runs
  simultâneos dividem o mesmo Ollama.
- **Sem varredura de órfãos na subida do worker** (LOW): o watchdog e o EOF do stdin cobrem o caso; um `docker ps -f
  label=matrix.sandbox_run` no start ainda seria uma segunda camada.
- O modo `docker` legado grava `str(exc)[:2000]` em `run.error` (pode citar caminho temporário do worker). Visível só
  para o projeto dono; fora do escopo do Inspect.

## Tentativas sem falha
- **Fuga e recursos (contêiner real, mesmos flags do engine):** uid/gid 65534, `CapEff` 0, `NoNewPrivs` 1, seccomp
  builtin em modo 2, `mount` e `unshare` com EPERM, `/proc/sys` somente leitura, sem `/proc/sysrq-trigger`, `/dev` mínimo,
  sem socket do Docker, rootfs somente leitura, só o ambiente da imagem mais `HOME`/`XDG_*` (nenhum segredo do servidor).
  Fork bomb parou em 126 processos (`--pids-limit 128`); escrita em `/tmp` parou em "File too large" (ulimit `fsize`
  64 MiB, abaixo dos 256 MiB do tmpfs); sem interface de rede além de `lo`; `172.17.0.1`, `127.0.0.1:11434` e `1.1.1.1`
  inalcançáveis.
- **Argumentos:** imagem só por igualdade exata com `MATRIX_SANDBOX_IMAGES` (`-privileged`, lista, vazio, `evil` recusados);
  nome do contêiner e rótulo passam por `_safe_name`; nenhum `-v`/`--mount`/`--privileged`/`--device`/`--pid`/`--net`
  vindos do usuário; `mounts`, `volumes`, `network_mode` diferente de `none`, `is_admin` e chaves desconhecidas recusados.
- **`sandbox_policy`:** `null`, 0, negativos, 10^30, `true`, `"10"`, `NaN`, `Infinity`, `1.0` em campo inteiro, `memory` e
  `memory_mb` juntos, `"٣g"`, `"1g;--privileged"` e valores não-objeto: todos 422 (o caso `"1g\n"` está no item 8).
- **Relay:** só `POST /v1/chat/completions` e `GET /v1/models`; consulta, fragmento, `//host` e barra final recusados (`\n` no meio do caminho é removido pelo `urlsplit` e o
  relay usa o caminho já limpo, então não desvia para outra rota); `model` diferente do operador, `stream`, `n` diferente de 1 (inclusive `true` e `1.0`), `max_tokens`
  fora de 1..2048 e orçamento esgotado recusados antes de chamar o modelo; `api/pull` e afins nunca chegam ao cliente
  (C3 item 1). Chave duplicada no JSON: vale a última e é essa a que o relay reserializa.
- **ReDoS:** `(a+)+$`, `(?:a|aa)+$` contra 16 000 caracteres estouram em 1,0 s e contam como incorreto; lookbehind
  variável e flags inline (`(?i)`, `(?V1)`) não ampliam o risco.
- **Isolamento por projeto e RBAC:** criação e cancelamento exigem MEMBER, leitura VIEWER; run, transcript, dataset e commit
  são filtrados por `project_id` em toda consulta (404 entre projetos); o worker filtra os itens do dataset pelo projeto;
  `engine_info` e `error` não carregam segredo (o contêiner não recebe nenhum); a auditoria do relay guarda só host,
  finalidade e status.
- **Dockerfile:** `USER 65534:65534`, base e pacotes fixados (digest e `==`), CA só como `--secret` (não aparece em
  `docker history` nem no ambiente da imagem).

## Verificação
`uv run pytest tests/test_sandboxes*.py tests/test_check_skips.py -q` (inclui os testes `docker` e a avaliação real do
Inspect com `qwen2.5:0.5b`) e `uv run ruff check src tests` limpos, com `MATRIX_TEST_DATABASE_URL` apontando para
`matrix_test_e`.
