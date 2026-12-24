# Ciclo 11 — Drift, red-team, gateway e fechamento do escopo

`ATLAS · feature · arquitetura, dados, auditoria, design · standard → plano, execução por tarefas, revisão, auditoria final · lanes: arquitetura, auditoria, design`

## Contexto
Último dos três ciclos que o André aprovou em 2026-12-19 no documento [Escopo do MATRIX e ciclos restantes](../2026-12-19-escopo/escopo-e-ciclos-restantes.md) ("Aprovo, sem a E1"). Regra dele do mesmo dia: **o projeto roda completamente local, no MacBook Pro M5 Pro dele, sem custos.** Depois deste ciclo o trabalho vira manutenção sob demanda, sem ciclos novos.

Este ciclo fecha a G4, a G5 e a G8 e prova o critério de pronto do projeto. O levantamento do escopo é de 19/12; a tabela abaixo é o que foi conferido de novo no `main` em 24/12 (`86c7c19`):

| Item do escopo | No `main` em 24/12 | Fase |
|---|---|---|
| Drift tabular, de texto e qualidade de dados | Não existe. `vectors/drift.py` só tem JSD, PSI e centroide de embedding | D1 |
| Monitores agendados com alerta pelas regras | Não existe; as regras só disparam por score ou por trace (`rules.py`) | D2 |
| Categorias e técnicas de red-team | 5 categorias OWASP, um turno, sem codificação (`safety/`) | R1, R2 |
| Achado vira caso de regressão | Não existe | R3 |
| Divisão A/B no gateway | Não existe. As bases já entraram: `@alias` (PR #72) e trace automático (PR #77) | G1 |
| Cache semântico por embedding | O modo "semântico" só junta espaços (`gateway/cache.py`) | G2 |
| Nada simulado no caminho normal (critério 2) | **Ainda falha em três lugares:** `/vectors/projection` e `/vectors/drift` inventam dados quando há poucos traces (`api/vectors.py`), benchmark sem motor escolhido usa `local_sim` (`api/benchmarks.py`) e o worker do compose devolve simulado o run real (`docs/local.md`, §2.3) | F1 |
| Roteiro do escopo | Não existe; `make verify-local` confere infraestrutura e testes, não os dois laços | S1 |

A F1 não estava na lista da seção "Ciclo 11", mas é o critério de pronto 2 do mesmo documento aprovado: sem ela o roteiro nunca termina em OK.

**Regras que continuam valendo:** tudo local e sem custo; cada fase num branch próprio com PR, e quem executa acompanha o CI direto no GitHub e mescla no minuto em que fica verde; aprovações em lote no fim. Este ciclo começa enquanto o Ciclo 10 termina (regra do André de 2026-12-19, 13h44).

**Mais trabalho no Claude Code do Mac** (pedido do André de 2026-12-24): F1, G2, R2 e S1 são **implementadas** lá, não só conferidas, porque o resultado depende de Docker, Ollama e Metal de verdade. A V1 fecha lá.

**Migrações:** o `main` está na 0019, e duas PRs do Ciclo 10 (#78 e #80) disputam a 0020. Aqui, D1, D2, G1 e G2 precisam de schema: cada uma entrega fragmento em `server/migrations/fragments/` e pega a próxima revisão livre só depois de trazer o `main`.

## Decisões de arquitetura
1. **Estatística de drift só com `numpy`,** no worker. A imagem do compose não instala SciPy nem scikit-learn, então as fórmulas ficam no pacote `drift/` e os testes comparam com o SciPy, que o CI já tem pelo extra `vectors-engines`. O ADR-009 previa um extra `analytics`; a D1 registra a mudança nele.
2. **Pouco dado não vira número.** Drift, projeção e métricas devolvem "dados insuficientes". A simulação só aparece quando alguém pede, com rótulo.
3. **Monitor avisa na mudança de estado,** de normal para drift, e registra a volta. Não depende de cooldown nas regras, que é decisão em aberto (abaixo).
4. **O red-team ataca só modelo local** pelo provedor Ollama do gateway, como hoje. As ferramentas dos ataques de agente são fictícias e ficam em memória: o detector lê a chamada que o modelo pediu e nada é executado.
5. **A rota A/B não troca de braço quando um falha.** A falha conta para o braço que a teve; trocar misturaria os números. Cada braço é um modelo local ou `matrix/<modelo>@<alias>`.
6. **Cache semântico desligado por padrão** e ligado por chave virtual. Um acerto errado devolve a resposta de outra pergunta, e o `all-minilm` é treinado sobretudo em inglês: o limiar sai de medida no Mac com pares em português, e se nenhum for seguro a opção fica desligada com o aviso escrito.
7. **No `make verify-scope`, o que não rodou é falha,** nunca "pulado".

## Tarefas
| # | Tarefa | Onde roda | Arquivos que toca | Lane | Nível | Modelo/esforço |
|---|---|---|---|---|---|---|
| D1 | Drift tabular, de texto e qualidade de dados: motor, fontes e relatórios (API, SDK) | Nuvem | `drift/`, `api/drift.py`, `workers/drift_handlers.py` (novos); `storage/models.py`, `app.py`, `workers/runner.py`, migração | `[data]` | C4 | opus/medium + database-reviewer |
| D2 | Monitores agendados e condição `drift` nas regras | Nuvem | `drift/monitors.py` (novo), `rules.py`, `api/drift.py`, `storage/models.py`, migração | `[data]` | C4 | opus/medium + database-reviewer |
| F1 | Nada simulado no caminho normal: vetores, drift de embedding e benchmarks | **Mac, implementação** | `api/vectors.py`, `api/benchmarks.py`, `benchmarks/runner.py`, `workers/runner.py`, `storage/jobs.py`, `components/vectors/` | `[core]` | C4 | opus/medium |
| R1 | Red-team: codificação, crescendo multi-turno, viés e toxicidade | Nuvem | `safety/`, limites em `api/safety.py` | `[core]` | C4 | opus/medium + segurança |
| R2 | Red-team de RAG e de agentes com ferramentas, medido em modelos reais | **Mac, implementação** | `safety/` (módulo novo, `target.py`) | `[core]` | C4 | opus/medium + segurança |
| R3 | Achado do red-team vira caso de regressão, com métrica que o confere | Nuvem | rota nova em `api/safety.py`, `evals/metrics_safety.py` (novo), SDKs | `[core]` | C3 | sonnet/medium |
| G1 | Divisão de tráfego A/B entre modelos locais | Nuvem | `gateway/routes.py` (novo), `router.py` (resolução do modelo), `tracing.py`, `models.py`, `api/gateway.py`, migração | `[arch]` | C4 | opus/medium + database-reviewer + segurança |
| G2 | Cache semântico por embedding local, com limiar medido | **Mac, implementação** | `gateway/semantic_cache.py` (novo), `cache.py`, `router.py` (ponto do cache), `virtual_keys.py`, `models.py`, migração | `[arch]` | C4 | opus/medium + segurança |
| W1 | Web: drift, relatórios e monitores | Nuvem | `app/(app)/drift/`, `components/drift/` (novos), menu, formulário de regras | `[design]` | C3 | sonnet/medium + design-director + a11y |
| W2 | Web: red-team completo, rotas A/B e cache semântico | Nuvem | `components/safety/`, `components/gateway/`, `lib/safety.ts`, `lib/gateway.ts` | `[design]` | C3 | sonnet/medium + design-director + a11y |
| S1 | Roteiro do escopo: `make verify-scope` | **Mac, implementação** | `scripts/verify_scope.py` (novo), `Makefile`, `docs/local.md` | `[core]` | C4 | opus/medium |
| V1 | Prova final do escopo no MacBook Pro M5 Pro | **Só Mac** | relatório em `docs/atlas/` | `[core]` | C3 | sonnet/medium |
| Z1 | Auditoria final do ciclo e fechamento do escopo | Nuvem | relatório, `README.md`, `docs/` | `[audit]` | C5 | opus/high |

Os caminhos sem prefixo são de `server/src/matrix_server/` ou `apps/web/src/`.

## Critério de pronto
- **D1:** cada estatística bate com o SciPy ou com valor calculado à mão; drift plantado é achado e a coluna igual não é acusada; amostra pequena não gera veredito; isolamento por projeto e papéis; migração sobe e desce em SQLite e PG; database-reviewer sem HIGH.
- **D2:** um drift gera um alerta e um só, e a volta ao normal é registrada; dois workers não rodam o mesmo monitor em dobro; depois de o Mac dormir, roda uma vez; migração sobe e desce; database-reviewer sem HIGH.
- **F1:** teste que falhava antes para cada caso; no Mac, com o compose, o worker do host e o Ollama, as rotas de leitura não devolvem `simulated=true` num projeto novo nem num com dados.
- **R1 e R2:** o alvo vulnerável é acusado em cada técnica; o alvo seguro tem no máximo 5% de falso positivo por categoria; nenhuma ferramenta é executada; a medida em modelos reais está publicada; segurança sem HIGH.
- **R3:** achado, caso e experimento de ponta a ponta com o provedor falso; repetir não duplica.
- **G1:** a divisão bate com os pesos; mesma sessão, mesmo braço; braço com erro não migra; chave limitada não alcança modelo proibido; sem piora relevante de latência para quem não usa rota; revisões sem HIGH.
- **G2:** paráfrase acerta e quase igual não acerta; nada cruza projeto nem chave com modelos diferentes; tabela do limiar publicada; Ollama fora do ar não derruba a chamada; segurança sem HIGH.
- **W1 e W2:** Vitest, Playwright e axe (incluindo `moderate`) verdes; campo ausente aparece como "—"; cor nunca é o único sinal.
- **S1:** falha plantada em cada critério é pega; rodada completa no Mac com a saída no relatório.
- **V1:** `make verify-scope` termina em OK em todos os passos; tudo no Metal, sem nuvem e sem custo.
- **Z1:** zero CRITICAL e HIGH abertos; os 6 critérios de pronto conferidos; cada linha do escopo em "Feito" ou "Não faremos"; relatório em `docs/atlas/2026-12-24-ciclo11/`.
- Em todas: CI verde e PR mesclado no minuto em que fica verde.

## Ordem
1. **Já, sem esperar o Ciclo 10.** Na nuvem: D1 e G1 primeiro, depois R1 e R3. No Mac: F1, depois G2, depois a primeira parte da S1 (critérios 2, 3 e 6).
2. R2 no Mac assim que a R1 entrar.
3. D2 depois da D1 e da U1 do Ciclo 10 (AND-124).
4. W1 (relatórios) depois da D1; W1 (monitores) depois da D2 e da W2 do Ciclo 10 (AND-127). W2 em partes, conforme R1 a R3, G1 e G2 chegam ao `main`. As duas podem andar juntas.
5. S1, segunda parte (critério 4 e Ciclo 11), quando as fases que ela percorre estiverem no `main`.
6. V1 depois de todas e das provas dos Ciclos 9 (AND-116) e 10 (AND-128).
7. Z1 por último, depois dos Z1 dos Ciclos 8, 9 e 10.

| Tarefa | Bloqueada por |
|---|---|
| D1, F1, R1, R3, G1, G2 | — |
| S1 | primeira parte: —; segunda: fases do Ciclo 10 e deste que ela percorre |
| R2 | R1 |
| D2 | D1, U1 do Ciclo 10 (AND-124) |
| W1 | D1 (relatórios); D2 e W2 do Ciclo 10 (AND-127) (monitores) |
| W2 | R1, R2, R3 (safety); G1, G2 (gateway) |
| V1 | todas as fases acima, AND-116, AND-128 |
| Z1 | V1, AND-107, AND-117 (pela AND-129), AND-129 |

**Onde as fases que podem começar já se encontram:**
- **G1 e G2** mexem em `gateway/router.py`, em pontos diferentes (resolução do modelo e ponto do cache), e em `gateway/models.py`. Quem mesclar depois traz o `main` e renumera a migração.
- **R1 e R3** mexem em `api/safety.py`: a R1 nos limites do scan, a R3 numa rota nova.
- **F1** mexe em `storage/jobs.py` e `workers/runner.py`, como a D1 do Ciclo 10 (PR #78) e a R2 do Ciclo 8 (AND-130). A **D1** deste ciclo acrescenta linhas em `app.py` e `workers/runner.py`.
- Nenhuma fase aberta do Ciclo 10 mexe em `safety/`, `api/vectors.py`, `gateway/cache.py` ou `gateway/router.py`.

## Riscos
- **Memória do Mac (24 GB):** juiz `qwen2.5:7b`, candidato e `all-minilm` carregados juntos no A/B e no red-team. A V1 mede; as rodadas pesadas ficam em série.
- **Uma sessão só no Mac:** quatro implementações e a V1 passam pela mesma sessão. A ordem do Mac é F1, G2, S1 (primeira parte), R2, S1 (segunda parte) e V1, sempre cedendo a vez às provas dos Ciclos 9 e 10, que bloqueiam os Z1.
- **Tempo do red-team:** com cerca de 0,4 chamada por segundo no 7b, um scan completo leva muitos minutos. O orçamento conta chamadas e a estimativa aparece antes.
- **Acerto errado no cache semântico:** por isso a trava de números e negações, o limiar medido e o padrão desligado.
- **`make verify-scope` depende do modelo base do fine-tune,** cujo download (1 a 2 GB) ainda espera o sim do André desde a T1 do Ciclo 9. Sem ele, o critério 3 aparece como falha e o projeto não fecha.
- **Ordem de corte:** W2 (parte do gateway), depois a D2, depois a R2. F1, S1, V1 e Z1 ficam, porque fecham o critério de pronto.

## Fora deste ciclo
- Do contrato G4: classificador de domínio, sentimento léxico, matriz de correlações, Parquet e fonte `runs_table`. O escopo aprovado não os pede.
- Do contrato G5: comparação entre scans, alvo HTTP externo e técnicas além das listadas no escopo.
- Do contrato G8: orçamento por dia ou mês e provedor pago dentro de rota.
- Tudo da lista de "não faremos" do documento de escopo.

## Pergunta em aberto para o André (fora das fases)
**Regras compostas e cooldown:** condições `AND/OR`, tempo mínimo entre alertas da mesma regra e agrupamento de alertas estão no contrato G9, mas não no escopo aprovado. Entram no Ciclo 11 ou vão para "não faremos"? Nenhuma fase depende da resposta. Se entrarem, viram uma fase própria em `rules.py`, depois da D2.

## Lista de aprovações em lote (não bloqueia o começo do ciclo)
- A pergunta acima.
- Baixar o modelo base do fine-tune, de 1 a 2 GB (já na lista do Ciclo 9): sem ele a V1 não termina.

Nenhum outro download é preciso: `qwen2.5:0.5b`, `qwen2.5:7b` e `all-minilm` já vêm no `make llm-pull`.

## Linear
Projeto **MATRIX · Ciclo 11 — drift, red-team, gateway e fechamento do escopo** (P-AND-12).

| Tarefa | Issue |
|---|---|
| D1 | AND-133 |
| D2 | AND-140 |
| F1 | AND-134 |
| R1 | AND-135 |
| R2 | AND-141 |
| R3 | AND-136 |
| G1 | AND-137 |
| G2 | AND-138 |
| W1 | AND-142 |
| W2 | AND-143 |
| S1 | AND-139 |
| V1 | AND-144 |
| Z1 | AND-145 |
