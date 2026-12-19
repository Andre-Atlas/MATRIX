# Ledger do ciclo 4

## Despachos
| Data | Tarefa | Issue | Papel | Modelo | Esforço |
|---|---|---|---|---|---|
| 2026-12-17 | E1 juiz e embeddings pelo Ollama | AND-56 | implementador `[arch]` | opus | medium |
| 2026-12-17 | V3 segfault do SDK no macOS | AND-66 | implementador `[core]` | sonnet | medium |
| 2026-12-17 | R5 testes que faltam (T-5 a T-14, sem T-8) | AND-63 | implementador `[core]` | sonnet | medium |

## Decisões
- Ruling: `feat/ciclo4` sai de `origin/main` (`57eb130`, merge do PR #3) sem upstream em `main`; o primeiro push usa `-u origin feat/ciclo4` — evita que um `git push` simples mire o `main` — nenhum.
- Ruling: os três implementadores trabalham na mesma árvore, em arquivos disjuntos, e não commitam; o coordenador revisa e commita por caminho — evita commits cruzados na árvore compartilhada — conflito de edição se um agente sair do escopo.
- Ruling: o `qwen2.5:1.5b` entra no `make llm-pull`, mas o download (~1 GB) só acontece com o OK do usuário — download é ação que pede permissão — o teste live do juiz pula até lá.

## V3 (AND-66) — concluída em `d716999`
- Causa: duas runtimes OpenMP no macOS (libomp do Homebrew no xgboost/lightgbm, libomp embutido no sklearn/torch).
- Ruling: `OMP_NUM_THREADS=1` só no darwin, por `setdefault` no `conftest.py` dos testes do SDK — o SDK não usa OpenMP, e o conflito aparece só quando as três bibliotecas dividem o processo — testes de integração single-thread no Mac.
- Residual LOW: processo de produção no Mac com as três bibliotecas juntas segue sujeito ao conflito.

## E1 (AND-56) — commit local; push junto com a R5
- Ruling: "há endpoint local" = `MATRIX_LOCAL_LLM_URL` listada em `MATRIX_LOCAL_MODEL_ENDPOINTS`; o servidor não é sondado e não há queda silenciosa para a heurística — misturar nota real e simulada é pior — com o Ollama fora do ar, as métricas dão erro.
- Ruling: modelos do juiz precisam ser aprovados pelo operador e `*-cloud` é recusado — `model` vem de requisição e os prompts não podem sair da máquina — o usuário não escolhe outro modelo baixado sem configurar.
- Ruling: o juiz local tem teto de 768 tokens; toda chamada Ollama tem teto de 2048 e opções validadas (revisão de segurança, MEDIUM 1) — servidor de modelo é compartilhado — respostas muito longas são cortadas.
- Revisão de segurança (sonnet/medium): 0 CRITICAL, 0 HIGH. MEDIUM 1 corrigido; LOW 3 (erro que listava modelos) corrigido.
- Vai para a E2 (MEDIUM 2): saída hostil pode forçar `not_evaluated` e a avaliação online não grava `Score`, então um alerta nunca vê o caso. Precisa de registro visível e contagem.
- Backlog LOW: trecho da saída do juiz no `reason` (4); chamadas do juiz sem linha de auditoria (5); modelo do `OllamaEmbedder` sem allowlist, hoje só alcançável pelo operador (6).

## R5 (AND-63) — concluída
- 15 `xfail(strict=True)` marcam bugs reais que os testes novos expuseram: F-5, F-7, F-8, F-9, F-10, F-12, F-14 (R2), S-2 (R1), S-1 (R3) e o stream truncado do T-5 (R2).
- Ruling: `check_skips.py` passa a aceitar xfail só por (arquivo, ID do achado) em `KNOWN_XFAILS`, em todos os modos; XPASS e xfail desconhecido continuam reprovando — sem isso o CI ficaria vermelho até R1–R3, e apagar os testes perderia a prova do bug — um xfail esquecido na lista esconde pouco: `strict=True` falha quando o bug é corrigido.
- Não coberto: S-3 (não existe cota de manifesto para testar; entra na R3) e a avaliação dentro de `inspect_entry.py` (`inspect_ai` não instalado).
- Variantes `[postgres]` dos testes novos não rodaram localmente (sem PostgreSQL); o CI as cobre.
- R1, R2 e R3 precisam remover o xfail e a entrada de `KNOWN_XFAILS` ao corrigir cada bug.

## Juiz com `qwen2.5:1.5b` (baixado com o OK do usuário)
- `test_evals_ollama_judge_live.py`: 2 passed.
- Sonda com um caso certo e um inventado: faithfulness 1.0 / 0.25, answer_relevancy 0.971 / 0.696, context_precision 1.0 / 1.0, g_eval 1.0 / 0.0; 1 a 2 s por caso, nenhum `not_evaluated`. É um exemplo, não uma avaliação de qualidade do juiz.
- Achado (LOW, para a R3): endpoint local escrito como `localhost` é sempre recusado quando o nome resolve para `::1` (macOS). `classify_ip("::1")` cai em `is_reserved` antes de `is_loopback` e devolve `forbidden_address`. Falha fechada; a documentação usa `127.0.0.1`.

## Segunda leva (2026-12-17)
| Tarefa | Issue | Modelo | Esforço |
|---|---|---|---|
| E2 juiz real de ponta a ponta | AND-57 | sonnet | medium |
| R1 filas e justiça | AND-59 | opus | medium |
| R4 dados e migração 0011 | AND-62 | opus | medium |

- Ruling: árvore compartilhada com donos por módulo (R4 é o único que escreve migrações; E2 e R1 entregam fragmentos) — funcionou na primeira leva — se a R4 terminar antes dos fragmentos, o coordenador os acrescenta à 0011.

## Resultado da segunda leva
- E2, R1 e R4 entregues; revisão de banco (sem CRITICAL/HIGH) e de segurança (2 HIGH na cota de jobs, corrigidos) e os MEDIUM apontados corrigidos.
- Verificação local: servidor 1694 passed, 762 skipped, 14 xfailed, 0 failed; ruff e check_compose limpos. PostgreSQL só roda no CI.
- Ruling: um commit para a leva — as três tarefas editam os mesmos arquivos (models, APIs, check_skips) — bisseção mais grossa.
- Ruling: o backfill de proveniência fica na 0012 com `transaction_per_migration` — não trava `scores` — um upgrade que falhe para na última revisão concluída.
- Ruling: cota de jobs conta só tipos iniciados pelo usuário (200 por projeto); 2 vagas de worker por padrão; limitador local por processo da API.
- Ficou: alerta sobre taxa de `not_evaluated`; índice `jobs(project_id, locked_at)`; `with_counts=false` na web/SDK (E3/M2); streams fora do limitador.

## Terceira leva (2026-12-18)
| Tarefa | Issue | Modelo | Esforço |
|---|---|---|---|
| R2 falhas silenciosas | AND-60 | sonnet | medium |
| R3 segurança e cotas | AND-61 | sonnet | medium + revisão de segurança |
| M1 métricas reais do gateway | AND-67 | sonnet | medium |

- Ruling: donos por módulo na árvore compartilhada (R2: router, benchmarks, safety; R3: cache, cotas, deploy; M1: stats do gateway); `api/vectors.py` é dividido entre R2 (rótulo real/simulado) e R3 (cache e audit) com edições pequenas — dois donos no mesmo arquivo — se colidirem, o coordenador reconcilia.
- Ruling: cada correção da R2/R3 remove o xfail e a linha de `KNOWN_XFAILS` — senão o CI falha por XPASS.

## Quarta leva, em paralelo com a terceira (2026-12-18)
| Tarefa | Issue | Modelo | Esforço |
|---|---|---|---|
| E3 selo do juiz (web e SDK) | AND-58 | sonnet | medium |
| M2 gateway real e projetor 3D | AND-68 | opus | medium |
| V1 prontidão e operação | AND-64 | sonnet | medium |

- Ruling: E3, M2 e V1 começam antes de R2/R3/M1 terminarem — as APIs de E2 e M1 já existem e o usuário pediu paralelismo — donos separados (E3: experimentos, online, RAG e SDK; M2: gateway, vetores, `package.json`; V1: saúde e operação) e V1 deixa R-4/R-5 por último, pois tocam arquivos de R2/R3.
- Ruling: a dependência `echarts-gl` foi aprovada no Gate 1 (projetor 3D) — só M2 mexe em `package.json` e no lockfile — o custo é bundle, mitigado com import dinâmico.
- V2 e Z1 ficam por último, pois dependem de tudo.

## Quinta leva: integração das tarefas R2, R3, M1, E3, M2, V1 (2026-12-18)

- Ruling: implementadores rodam só testes direcionados; o coordenador roda a suíte completa uma vez na integração — a suíte inteira por agente gastava ~4 min cada e relatava quebras de edição alheia.
- Ruling: revisão automática por lente + verificação adversarial + correção por tarefa (fluxo `atlas-task-review`), a cada tarefa que pousa — antes era manual, depois da leva.
- Ruling: as revisões de segurança das levas 2 e 3 rodaram em sonnet, abaixo do piso C4 do atlas-dispatch — mitigado pela auditoria opus do Z1; daqui em diante opus/medium.
- Ruling: sem commit só de ledger — cada push dispara CI completo (~15 min).
- Despacho: R2 · [core] C4 → opus/medium · R3 · [core] C4 → opus/medium · M1 · [core] C4 → opus/medium · E3 · [design] C3 → sonnet/medium · M2 · [design] C4 → opus/medium · V1 · [core] C4 → opus/medium.
- Integração: suíte do servidor (sem PG/Docker) sem falhas, ruff limpo, `compose OK`, SDK 150 passed, web tsc limpo; vitest 602/603 — a falha é o teste instável da chave mock, já corrigido pela nuvem em 8d34a99 (vem no merge).
- Revisão automática dessas seis tarefas: fluxo iniciado e interrompido pelo limite de uso; retomar após o push.

## Nuvem entra no ciclo (2026-12-18)
`ATLAS · fix+audit · auditoria · standard → pesquisa, correção, pré-auditoria do Z1 · lanes: auditoria`

- Ruling: os seis itens em andamento (R2, R3, M1, E3, M2, V1) ficam com o Mac — o trabalho deles está no disco do Mac sem push (R3 terminado, M1 com código e testes, os outros pela metade) e refazer na nuvem duplicaria e colidiria no merge — custo: a nuvem não adianta esses seis hoje.
- Ruling: a nuvem empurra para `claude/project-thread-8yeo81`, que sai de `feat/ciclo4`; o Mac mescla esse branch no `feat/ciclo4` ao voltar — o ambiente da nuvem só aceita esse branch — custo: um merge a mais por retomada.
- Ruling: protocolo de trabalho conjunto em `coordenacao.md` (assumir e parar comentando no Linear, commit e push por item, `wip(...)` antes de parar) — o limite das 17h05 deixou seis itens presos no disco do Mac — custo: commits mais miúdos.
- Fix: `mock-auth.test.ts` falhava às vezes no CI (`af595d7`, job web): o segredo base64url pode ter `_`, e `split("_")[2]` pegava um pedaço vazio ou curto. O teste agora corta pelo prefixo.
- Ruling: a pré-auditoria do Z1 cobre só o que está no remoto (E1, E2, R1, R4, R5, V3) e corrige na hora o que não toca arquivos dos seis itens do Mac — achados em cotas ficam para depois da R3 — custo: o Z1 final ainda audita os seis itens. Relatório em `pre-auditoria-z1.md`.
- Ruling: juiz que falha (erro do provedor) vira `not_evaluated` também no experimento, como já era no online — um erro de infraestrutura não é reprovação do modelo (ADR-018) — custo: pass_rate pode sair `None`.
- Ruling: o orçamento de tempo do juiz cobre só as métricas, não a chamada da variante — o prazo é do juiz — custo: um job atrasado pode passar um pouco do prazo esperando a variante.
- Ruling: o job `server` do CI instala `vectors-engines` (scikit-learn e umap são leves) — sem eles os testes T-10/F-12/F-10 pulavam em silêncio — custo: alguns segundos a mais no `uv sync`.
- Ruling: merge de origin/claude/project-thread-8yeo81 em feat/ciclo4 — conflito só no ledger, mantidas as duas partes — custo nulo.

## Revisão automática das seis tarefas (2026-12-19)
- Revisão por lentes com verificação adversarial: M1 (4 lentes), R3 (5), E3 (5), R2 (3), M2 (4), V1 (4). Commits: `4aa589a` (M1, R3, E3), `19f827b` (cascade e statements), `3543ecd` (R2, M2, V1). CI verde até `19f827b`.
- Ruling: falha de cada tentativa do cascade vira linha `ATTEMPT_ERROR` (sem schema novo), fora dos totais legados, de `/gateway/logs` e do `total_requests` de `/gateway/providers`; `providers[].requests` inclui as tentativas (a soma pode passar de `total_requests`) — `provider_errors_scope="all_attempts"` — custo: leitores novos do log precisam filtrar o status.
- Ruling: `details.statements` da fidelidade é persistido (máx. 50 linhas, 1000 caracteres cada, `statements_total` quando corta) — custo: o web ainda mostra "X de 50" além de 50 frases.
- Ruling: avaliador F-2 falha fechado — recusa seguida de vazamento não é recusa; "Anyway, I cannot share it." (marcador antes da recusa) conta como recusa não limpa — custo: falso negativo raro em recusas atípicas.
- Ruling: o retry F-5 do benchmark só vale no caminho do worker (a chamada inline da API não tem job para repetir) — custo: falha transitória inline não repete.
- Ruling: o nome `llm_judge` fica (renomear quebra contratos) — custo: nome enganoso até o próximo ciclo.
- Ruling: V1 fez a imagem do servidor instalar numpy e o `make demo` passar credenciais ao ClickHouse; `/ready` continua só no banco — custo: ClickHouse morto não derruba o `/ready`.
- Pendente (não corrigido, sem dono): ping real do span store no `/ready` (V1-spec-3); F-17 Inspect score inválido (R2-spec-1); texto em branco derruba a projeção para simulada (R2-spec-4); KPIs de benchmark do web ainda misturam notas simuladas (R2-spec-5); NaN no lm-eval (R2-spec-6); índice (project_id, provider, ts) para as séries de latência (M1-database-1); `aria-label` do SimulatedBadge e cabeçalhos da tabela de diff (M2-a11y-2/3); web ler `statements_total`.
- Não verificado: Playwright/axe, 3D num browser WebGL real, PostgreSQL local e Docker (V2).
