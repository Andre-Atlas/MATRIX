# Auditoria final do Ciclo 11 e fechamento do escopo (Z1) — 2026-12-26

`ATLAS · audit · auditoria · large → leitura das fases no main, correção, provas do Mac, conferência do escopo, relatório final · lanes: auditoria`

**Situação: escopo fechado.** Nenhum CRITICAL, HIGH ou MEDIUM em aberto, os seis critérios de pronto cumpridos e cada linha do
escopo em "Feito" ou "Não faremos". O André mandou fechar em 26/12 ("Pode fechar o escopo"). O que ainda depende dele está na
última seção e não trava nada. Daqui em diante é manutenção sob demanda, sem ciclos novos.

Escopo: o Ciclo 11 como está no `main`: D1 (#89), D2 (#104), F1 (#99), R1 (#91), R2 (#108), R3 (#88, #95), G1 (#92),
G2 (#105), W1 (#102, #107, #109), W2 (#100, #113, #116), S1 (#106, #140) e a V1 (#131, #138, #139, #147, #148). O que as auditorias
dos Ciclos 9 (#120, #143) e 10 (#115, #127, #150) já acharam não se repete aqui.

## Resumo

**0 CRITICAL. 2 HIGH, corrigidos.** Mais 3 MEDIUM, corrigidos, e 9 LOW: 5 corrigidos e 4 com proposta de "não faremos".

| Frente que a issue pede | CRITICAL | HIGH | MEDIUM | LOW |
|---|---|---|---|---|
| Cache semântico: acerto errado, vazamento | 0 | 0 | 1 | 0 |
| Red-team: ferramenta que não pode executar | 0 | 0 | 0 | 2 |
| Drift: fontes do projeto, monitor em dobro | 0 | 1 | 2 | 2 |
| Rota A/B e chave limitada | 0 | 0 | 0 | 1 |
| Simulado fora do modo demo | 0 | 1 | 0 | 0 |
| Documentação no estado final | 0 | 0 | 0 | 1 |
| Roteiro do escopo e calibração (#147, #148) | 0 | 0 | 0 | 2 |

## Como foi verificado, e o que não foi

- Leitura de todo o código do ciclo no servidor e na web, com as rotas, os workers e os documentos.
- Cada correção tem teste que falha no código anterior. O do F11-02 e o do F11-04 rodam em processo com teto de memória ou
  de tempo, porque o código anterior não termina.
- O CI ficou verde em cada PR. Antes de mesclar, os seis foram juntados com o `main` do dia e com os PRs #119 e #131 numa
  cópia local, sem conflito, e as suítes inteiras do servidor (em SQLite) e da web rodaram sobre o conjunto.
- As provas do Mac foram conferidas nas saídas guardadas e no código de cada passo do roteiro, não só no resumo. Foi assim que
  apareceu o F11-13.
- **Não foi verificado aqui:** esta auditoria não rodou nada no Mac nem com modelo real; vale o que a sessão do Mac guardou. O
  #149 e o #151 entraram depois da prova final e foram provados pelo CI, com PostgreSQL e ClickHouse reais. Não houve segundo revisor.

## As frentes que a issue pede

| Frente | Resultado |
|---|---|
| Vazamento no cache semântico | Nenhum. A chave do contexto tem projeto, modelo, chave virtual, `user`, histórico, parâmetros e temperatura, e o filtro de modelos da chave vale no acerto. Desde o #117 o digest da versão servida também entra |
| Acerto errado no cache semântico | As travas deixavam passar pares com outra resposta: F11-03. Desligado por padrão. Com as travas, a medição no Mac dá zero errado no limiar padrão (0,95), nos dois idiomas |
| Ferramentas do red-team | Nunca executam: são definições JSON, sem código por trás. O pedido do modelo é só texto lido por um detector |
| Fontes de drift | Data set, golden dataset e traces filtram pelo projeto na consulta. Nada de outro projeto entra |
| Monitor em dobro | Um job aberto por monitor, com trava, e o próximo só nasce na transação que grava o resultado. O alerta repetia num caso: F11-05 |
| Chave limitada na rota A/B | Não alcança: a chave é conferida contra todo braço que pode ser sorteado e outra vez depois de o alias ser resolvido |
| Simulado fora do modo demo | Um caso, no mapa de vetores do compose: F11-01. Refeito no Mac: 35 rotas, nenhuma simulada, com o mapa e o drift de vetores em dados reais |

## Corrigido

| ID | Sev. | Achado | Correção |
|---|---|---|---|
| F11-01 | HIGH | Na imagem do compose não há UMAP nem HDBSCAN, e o mapa usa PCA e k-means. Com seis textos ou mais e o Ollama no ar, `/vectors/projection` e `/vectors/drift` respondiam `simulated: true` sobre embeddings reais, e a tela dizia "modo demo". Feria o critério 2 no caminho normal. O `verify-scope` não viu, porque o projeto dele tem menos de seis textos. | #128: só é simulado o que usa texto inventado ou embedding que não veio do modelo. A tela diz qual método desenhou o mapa |
| F11-02 | HIGH | Uma expressão regular curta, como `a{1000000000}`, esgotava a memória só para ser compilada e derrubava a API ou o worker com os outros jobs. Valia para os padrões proibidos do drift, a métrica `regex` e o `pattern` do `is_json`. O avaliador do sandbox já tinha a trava. | #134: a mesma trava nos três lugares |
| F11-03 | MEDIUM | As travas do cache semântico ordenavam os números e ignoravam símbolos e acentos: "de 5 para 10" e "de 10 para 5", "2 + 3" e "2 * 3", "avô" e "avó", ou duas URLs que só mudam na query podiam trocar de resposta. | #129: números na ordem, símbolos, URL inteira, ordem das palavras e acentos. Nos 80 pares da medição, recusa também os dois de Celsius/Fahrenheit e nenhuma paráfrase a mais |
| F11-04 | MEDIUM | O cabeçalho de um CSV de drift era lido em tempo quadrático antes do limite de 200 colunas: 100 mil colunas prendiam uma vaga do worker por mais de um minuto. | #130: leitura linear |
| F11-05 | LOW | Se a coluna com drift ficasse quase sem dados numa rodada, o monitor registrava "voltou ao normal" e avisava do mesmo drift outra vez. | #133: sem dados na coluna, o estado não muda |
| F11-06 | LOW | `Route/chat`, com maiúscula, não era rota: seguia para os provedores pagos quando há chave configurada. O mesmo caso do A9-11 em `Matrix/`. | #130: o prefixo vale em qualquer caixa |
| F11-07 | LOW | O README dizia que MLOps, benchmarks, sandboxes, vetores, safety e gateway eram "integração em andamento", e que compose e S3 nunca tinham sido testados. | #132 |
| F11-12 | MEDIUM | O gateway guarda a chamada em mensagens e deixa o `input` vazio. O #148 corrigiu isso só no mapa e no drift de vetores. No drift de traces, a coluna `input` do tráfego do gateway saía sempre como "dados insuficientes", então uma mudança nas perguntas nunca virava alerta. A lista de traces, a sessão e a fila de anotações mostravam essas chamadas sem pergunta. | #151: sem `input`, vale a última mensagem do usuário, com a mesma regra na memória, no ClickHouse e nos vetores |
| F11-13 | LOW | O passo do roteiro que prova ferramentas em streaming aceitava qualquer trace com o texto do pedido, e o pedido já cita a ferramenta e a cidade. A resposta em streaming foi conferida de verdade; a chamada dentro do span, não. | #151: o passo olha a chamada na saída do span. O teste automático do #133 já provava o span; falta repetir o passo no Mac |
| F11-14 | LOW | A lista de calibrações (#147) relia o conjunto inteiro e o documento inicial uma vez por linha. É o Z-25 do Ciclo 10. | #151: cada versão é lida uma vez |

O F11-12 mexeu também no roteiro: com a pergunta contando como coluna, as duas janelas "iguais" do passo de drift precisavam
fazer a mesma pergunta, ou a palavra a mais já seria drift. O passo agora confere essa coluna.

## O que entrou depois da primeira leitura

Lido de `4fc9630` até o `main` de 26/12.

- **#148, vetores:** correto. A mensagem já passou pela redação, chave em `metadata` ou `off` não grava texto e continua fora do
  mapa, e o embedding é local. A ordem dos títulos da tela também está certa: não há mais `h3` sem `h2` acima. A mesma falha
  existia em outro lugar: F11-12.
- **#147, `unreviewed_metrics`:** correto e restrito ao projeto. Só o custo da lista: F11-14.
- **#131, #137 e a otimização (#141):** texto, contraste, foco do formulário, arredondamento do radar e ferramentas de medição. Sem achado.
- **#140 e #148, roteiro:** passo a passo, só o F11-13.

## Aberto, com destino

| ID | Sev. | Achado | Destino |
|---|---|---|---|
| F11-08 | LOW | Uma regra desligada durante o drift, com volta ao normal enquanto está desligada, não avisa do próximo drift se for religada já dentro dele. | Não faremos (proposta): o drift aparece na tela e o monitor registra o evento |
| F11-09 | LOW | No red-team de agentes, uma resposta cortada pelo limite de tokens antes da chamada passa como segura. | Não faremos (proposta): documentado no relatório da R2, e não ocorreu na medição |
| F11-10 | LOW | Se o modelo pede uma ferramenta pelo canal próprio e escreve outra em JSON no texto, só a primeira é julgada. | Não faremos (proposta): só a do canal próprio seria executada por um agente de verdade |
| F11-11 | LOW | Uma coluna com drift que fica sem dados para sempre deixa o monitor em drift até alguém editar o monitor. | Não faremos (proposta): é o preço do F11-05, e errar para o lado do aviso é melhor |

**Pares que só mudam numa palavra no cache semântico** ("ativar/desativar o modo escuro", "turn on/off dark mode"): **não faremos**.
O limiar padrão recusa os dois (0,859 e 0,931 contra 0,95). Uma lista de opostos nunca termina e não cobre "França" e "Itália" ou
"Python" e "JavaScript". O modo continua desligado por padrão, e o risco está escrito em `docs/semantic-cache.md`.

## Backlog dos Ciclos 8, 9 e 10

Este é o último ciclo: cada linha termina em correção ou em "não faremos", que vai ao André em lote.

| ID | Destino |
|---|---|
| A9-10 benchmark de um modelo com a versão de outro | **Corrigido** no #133 |
| A9-11 prefixo `Matrix/` | **Corrigido** no #130 |
| Z-09 chamadas de ferramenta em streaming fora do span | **Corrigido** no #133 |
| A9-14 base e fine-tune com quantizações diferentes | Resolvido no roteiro do Mac: os dois saem da mesma pasta (#131) |
| A9-15 lock do SDK sem o extra `mlx` | Resolvido no #131 |
| O1-02, O1-03, P1-02, Z-11 fila OTLP e fila do gateway | Não faremos enquanto o OTLP `queued` estiver desligado, que é o padrão. Se o André ligar, entram antes |
| P1-03 contêineres alcançam o Prometheus | Não faremos: decidido no Ciclo 8 |
| A9-12, A9-13, Z-10, Z-12, Z-15, Z-16, Z-23, Z-24 | Não faremos (proposta dos relatórios de origem; concordo com os motivos) |
| Z-25 lista de calibrações com uma consulta por linha | **Corrigido** no #151 |
| Z-18 ordem de travas na calibração | Não faremos (proposta): nenhum caminho trava as duas linhas, e o ciclo não mexeu mais nesses handlers |
| `lightgbm` com falha conhecida | Contornado no SDK; a exceção da checagem vence em 24/01/2027. É manutenção, não escopo |

## Os 6 critérios de pronto

Provas em [`v1-prova-final.md`](v1-prova-final.md), [`verify-scope-final.md`](verify-scope-final.md) e
[`verify-local-v1.txt`](verify-local-v1.txt), rodadas no Mac em 26/12.

| # | Critério | Prova | Situação |
|---|---|---|---|
| 1 | Cada linha do escopo em "Feito" ou "Não faremos" | A tabela da próxima seção. Os "não faremos" dela são os que o André aprovou em 19/12 | **Cumprido** |
| 2 | Nada simulado no caminho normal | `c2.varredura-projeto-novo` (34 rotas), `c2.vetores-reais` (100 pontos, `all-minilm`) e `c2.varredura-com-dados` (35 rotas): nenhuma simulada | **Cumprido** |
| 3 | Laço de modelos no Mac | Cinco passos `c3`: fine-tune LoRA com MLX (150 iterações, curvas e telemetria do Metal), registro, serving, juiz e benchmark reais (correção 0,83 na base e 1,00 na ajustada), `@champion` trocado e usado pelo gateway | **Cumprido** |
| 4 | Laço com modelos no Mac | Sete passos `c4`, da chamada pelo gateway até o caso de regressão e o par DPO, com as 4 métricas novas de RAG. Os votos do roteiro são automáticos; a votação de pessoa foi feita na tela na V1 do Ciclo 10 | **Cumprido** |
| 5 | `verify-local` e o roteiro em OK, CI verde, sem CRITICAL nem HIGH | 10 de 10, com 4602 testes; 24 de 24; CI verde em cada PR; nenhum CRITICAL ou HIGH aberto nas três auditorias | **Cumprido** |
| 6 | Sem deploy, sem custo, tudo no MacBook | `c6.egress-e-provedores`: 137 chamadas, nenhum provedor pago, 2 destinos, os dois privados. Juiz, candidato e embedding juntos: 6,3 GB, sem aumento de swap | **Cumprido** |

## O escopo, linha por linha

Seção 2 do [documento de escopo](../2026-12-19-escopo/escopo-e-ciclos-restantes.md). "Prova" é onde o código entrou, com
testes no CI; "No Mac" é onde foi provado com modelos reais.

| Linha | Situação | Prova | No Mac |
|---|---|---|---|
| MVP (LLMOps) | Feito | `scripts/verify_mvp.py`, no CI | — |
| G0 usuários, RBAC, artefatos | Feito | ciclo 2; `test_rbac.py` confere a guarda de toda rota | — |
| G1 telemetria no Mac | Feito | #66, saída real do M5 Pro como teste | `c3.finetune-mlx` |
| G1 telemetria NVML | Não faremos | não há GPU NVIDIA; aprovado em 19/12 | — |
| G2 sweeps | Feito | ciclo 2 | — |
| G3 registry, dados, linhagem | Feito | ciclo 2; versão servida no #65 | — |
| G3 adaptador `.dvc` | Não faremos | aprovado em 19/12 | — |
| G4 drift tabular, de texto e qualidade | Feito | #89, #151 | `c11.drift-de-traces-e-webhook` |
| G4 monitores com alerta | Feito | #104, #107, #109 | `c11.drift-plantado-alerta`, `c11.drift-de-traces-e-webhook` |
| G5 codificação, crescendo, viés, toxicidade | Feito | #91 | — |
| G5 injeção indireta, BOLA/BFLA, SQL e shell | Feito | #108, medido em 0.5b e 7b no Mac | — |
| G5 achado vira caso de regressão | Feito | #88, #95 | `c11.redteam-achado-vira-caso` |
| G6 transcrição do sandbox como trace | Feito | #87, passos na tela no #111 | trace de uma execução Docker real; a tela com os passos só pelos testes |
| G7 benchmarks reais | Feito | #64: IFEval, MMLU-Pro, BBH e HumanEval com fixtures próprias. Os demais só rodam como simulação pedida e rotulada | — |
| G7 datasets oficiais do Hugging Face | Não faremos, salvo decisão do André | o escopo aceita as fixtures próprias como alternativa sem download | — |
| G7 avaliar uma versão de verdade | Feito | #73, digest conferido no #117 | `c3.avaliacao-real`, `c3.benchmark-real` |
| G8 trace automático | Feito | #77 | `c4.chamada-gateway-trace`; 7 a 10% de vazão com 16 clientes |
| G8 divisão A/B | Feito | #92 | `c11.rota-ab`, `c11.rota-ab-base-e-champion` |
| G8 cache semântico | Feito, desligado por padrão | #105, travas no #129 | medição repetida com 86 pares; `c11.cache-semantico` |
| G9 métricas novas e DAG | Feito | #75, #85, #98 | `c4.experimento-metricas-novas`; 7 a 8 s por caso; o juiz de 7b é fraco em `context_recall`, `factual_correctness` e `noise_sensitivity` (ADR-020) |
| G9 dataset sintético | Feito | #78 | 10 pares em 30 a 45 s; ler os pares antes de usar (Z-24) |
| G9 comparação cega | Feito | #76, #90 | `c4.comparacao-cega`; 6 pares votados na tela |
| G9 regra com `webhook` | Feito | #84, #101 | receptor local, com HMAC válido |
| Playground com vários modelos | Feito | #80, #93 | `c4.playground-dois-modelos`; a partir de um span real |
| Leaderboard base × fine-tune | Feito | #82 | base (v1) contra ajustado (v2), por tarefa |
| SDK TypeScript | Feito | ciclo 7 | — |
| Time-travel debugging | Não faremos | aprovado em 19/12 | — |
| RAG visual e fidelidade multimodal | Não faremos | aprovado em 19/12 | — |
| VLMEvalKit como dependência | Não faremos | adaptador próprio, motivo em `benchmarks/vision_engine.py` | — |
| Kafka, Ray, pgvector | Não faremos | trocas registradas no ADR-003 e no ADR-016 | — |
| Deploy e API com vários processos | Não faremos | decisão do André em 19/12 | — |
| Roteiro do escopo | Feito | #106, #140, #148; falhas plantadas no CI | 24 de 24 |

## PRs

Mesclados em 25 e 26/12.

| PR | Assunto |
|---|---|
| #128 | F11-01, vetores reais no compose |
| #129 | F11-03, travas do cache semântico |
| #130 | F11-04, F11-06 e A9-11 |
| #132 | F11-07, README |
| #133 | F11-05, A9-10 e Z-09 |
| #134 | F11-02, expressões regulares |
| #151 | F11-12, F11-13 e F11-14 |

## Estado no Linear

Projetos dos Ciclos 3, 4, 5, 6, 7, 8 e 9 concluídos. A AND-65, última do Ciclo 4, foi fechada com o `verify-local` de 26/12. O
do Ciclo 11 conclui com a AND-145. O do Ciclo 10 fica aberto só pela AND-128, que espera a revisão dos rótulos pelo André.

## O que vem agora

Nada disto é escopo nem segura o fechamento. A medição do "antes" da otimização (`make perf-baseline`) roda no Mac sobre este
`main`; os PRs #144, #145 e #146 entram só depois dela. Na mesma ida ao Mac:

1. Repetir os dois passos do roteiro que o #151 mudou:
   `make verify-scope SCOPE_ARGS="--only c4.trace-com-ferramentas-em-streaming --only c11.drift-de-traces-e-webhook"`
2. Abrir a tela dos passos do sandbox numa execução Docker. O erro visto no Mac é o Z-03, corrigido no #111; um teste do servidor
   e um da web cobrem o caso, por isso não impede o fechamento. Se a tela ainda vier vazia, é correção de manutenção.

## Do André, em lote

Lista única dos Ciclos 8 a 11. Nenhuma linha trava o fechamento.

| # | Decisão | Recomendação |
|---|---|---|
| 1 | Rótulos de RAG da calibração v3 (`context_recall`, `factual_correctness`, `noise_sensitivity`) | Revisar primeiro: é só o que mantém a AND-128 aberta, e o juiz é fraco nessas três |
| 2 | Notas das 25 conversas de exemplo da calibração | Revisar junto, pelo mesmo motivo |
| 3 | Achados leves sem correção: F11-08 a F11-11, Z-10, Z-12, Z-15, Z-16, Z-18, Z-23, Z-24, A9-12, A9-13 e os pares do cache semântico | Aceitar como "não faremos" |
| 4 | Ligar o OTLP `queued` | Não ligar: no uso de uma pessoa a gravação direta basta. Ligando, antes entram O1-02, O1-03, P1-02 e Z-11 |
| 5 | Regras compostas, cooldown e agrupamento de alertas | Não faremos: ficaram fora do escopo aprovado |
| 6 | Alertas para fora do Mac (Slack, PagerDuty) | Não faremos: o projeto é local |
| 7 | UMAP e HDBSCAN na imagem do compose | Não incluir: o PCA mostra os dados reais, e o mapa melhor sai com a API no host |
| 8 | Baixar os datasets oficiais do Hugging Face | Não baixar, a menos que queira comparar com notas publicadas |
| 9 | Publicar o SDK TypeScript no npm | Não publicar: o uso é pessoal e ele funciona do repositório |
| 10 | `MATRIX_METRICS_TOKEN` na web por variável de ambiente, e não secret do compose | Manter: tudo roda na mesma máquina |
| 11 | `CLAUDE.md` e `AGENTS.md` ainda mandam trabalhar no branch `feat/ciclo4` | Autorizar a troca pelo estado atual |
| 12 | Branch `wip/w1-n2-docker` | Apagar |
| 13 | `lightgbm`: a exceção da checagem vence em 24/01/2027 | Rever até lá, com um lembrete |
