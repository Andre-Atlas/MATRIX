# Auditoria final do Ciclo 11 e fechamento do escopo (Z1) — em andamento, 2026-12-25

`ATLAS · audit · auditoria · large → leitura das fases no main, correção, conferência do escopo, relatório parcial · lanes: auditoria`

**Situação: em andamento.** A leitura do código e a conferência do escopo estão feitas. O fechamento espera as provas do
Mac e as auditorias dos Ciclos 9 (AND-117) e 10 (AND-129). A última seção diz o que falta.

Escopo: o Ciclo 11 como está no `main` em `f6caf29`: D1 (#89), D2 (#104), F1 (#99), R1 (#91), R2 (#108), R3 (#88, #95),
G1 (#92), G2 (#105), W1 (#102, #107, #109), W2 (#100, #113, #116) e a parte 1 da S1 (#106). O que as auditorias dos Ciclos
9 (#120) e 10 (#115, #127) já acharam não se repete aqui. As correções estão no `main` em `7b0fe4b`.

## Resumo

**0 CRITICAL. 2 HIGH, corrigidos.** Mais 2 MEDIUM corrigidos e 7 LOW: 3 corrigidos e 4 com destino.

| Frente que a issue pede | CRITICAL | HIGH | MEDIUM | LOW |
|---|---|---|---|---|
| Cache semântico: acerto errado, vazamento | 0 | 0 | 1 | 0 |
| Red-team: ferramenta que não pode executar | 0 | 0 | 0 | 2 |
| Drift: fontes do projeto, monitor em dobro | 0 | 1 | 1 | 2 |
| Rota A/B e chave limitada | 0 | 0 | 0 | 1 |
| Simulado fora do modo demo | 0 | 1 | 0 | 0 |
| Documentação no estado final | 0 | 0 | 0 | 1 |

## Como foi verificado, e o que não foi

- Leitura de todo o código do ciclo no servidor e na web, com as rotas, os workers e os documentos.
- Cada correção tem teste que falha no código anterior. O do F11-02 e o do F11-04 rodam em processo com teto de memória ou
  de tempo, porque o código anterior não termina.
- O CI ficou verde em cada PR. Antes de mesclar, os seis foram juntados com o `main` do dia e com os PRs #119 e #131 numa
  cópia local, sem conflito, e as suítes inteiras do servidor (em SQLite) e da web rodaram sobre o conjunto.
- **Não foi verificado aqui:** nada com modelo real e nada no Mac. A conclusão sobre acentos e emojis no `all-minilm`
  (F11-03) vem de como o tokenizador dele funciona; a medição precisa ser repetida. Não houve segundo revisor.

## As frentes que a issue pede

| Frente | Resultado |
|---|---|
| Vazamento no cache semântico | Nenhum. A chave do contexto tem projeto, modelo, chave virtual, `user`, histórico, parâmetros e temperatura, e o filtro de modelos da chave vale no acerto. Desde o #117 o digest da versão servida também entra |
| Acerto errado no cache semântico | As travas deixavam passar pares com outra resposta: F11-03. Desligado por padrão |
| Ferramentas do red-team | Nunca executam: são definições JSON, sem código por trás. O pedido do modelo é só texto lido por um detector |
| Fontes de drift | Data set, golden dataset e traces filtram pelo projeto na consulta. Nada de outro projeto entra |
| Monitor em dobro | Um job aberto por monitor, com trava, e o próximo só nasce na transação que grava o resultado. O alerta repetia num caso: F11-05 |
| Chave limitada na rota A/B | Não alcança: a chave é conferida contra todo braço que pode ser sorteado e outra vez depois de o alias ser resolvido |
| Simulado fora do modo demo | Um caso, no mapa de vetores do compose: F11-01 |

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

## Aberto, com destino

| ID | Sev. | Achado | Destino |
|---|---|---|---|
| F11-08 | LOW | Uma regra desligada durante o drift, com volta ao normal enquanto está desligada, não avisa do próximo drift se for religada já dentro dele. | Não faremos (proposta): o drift aparece na tela e o monitor registra o evento |
| F11-09 | LOW | No red-team de agentes, uma resposta cortada pelo limite de tokens antes da chamada passa como segura. | Não faremos (proposta): documentado no relatório da R2, e não ocorreu na medição |
| F11-10 | LOW | Se o modelo pede uma ferramenta pelo canal próprio e escreve outra em JSON no texto, só a primeira é julgada. | Não faremos (proposta): só a do canal próprio seria executada por um agente de verdade |
| F11-11 | LOW | Uma coluna com drift que fica sem dados para sempre deixa o monitor em drift até alguém editar o monitor. | Não faremos (proposta): é o preço do F11-05, e errar para o lado do aviso é melhor |

## Backlog dos Ciclos 8, 9 e 10

Este é o último ciclo: cada linha termina em correção ou em "não faremos", que vai ao André em lote.

| ID | Destino |
|---|---|
| A9-10 benchmark de um modelo com a versão de outro | **Corrigido** no #133 |
| A9-11 prefixo `Matrix/` | **Corrigido** no #130 |
| Z-09 chamadas de ferramenta em streaming fora do span | **Corrigido** no #133 |
| A9-14 base e fine-tune com quantizações diferentes | Resolvido no roteiro do Mac: os dois saem da mesma pasta (#131) |
| A9-15 lock do SDK sem o extra `mlx` | Resolvido no #131 |
| O1-02, O1-03, P1-02, Z-11 fila OTLP e fila do gateway | Só se o André ligar o OTLP `queued`. Desligado, "não faremos" |
| P1-03 contêineres alcançam o Prometheus | Não faremos: decidido no Ciclo 8 |
| A9-12, A9-13, Z-10, Z-12, Z-15, Z-16 | Não faremos (proposta dos relatórios de origem; concordo com os motivos) |
| Z-18 ordem de travas na calibração | Não faremos (proposta): nenhum caminho trava as duas linhas, e o ciclo não mexeu mais nesses handlers |
| `lightgbm` com falha conhecida | Contornado no SDK; a exceção da checagem vence em 24/01/2027. É manutenção, não escopo |

## Os 6 critérios de pronto

| # | Critério | Prova hoje | Situação |
|---|---|---|---|
| 1 | Cada linha do escopo em "Feito" ou "Não faremos" | A tabela da próxima seção | **Quase.** Nenhuma linha sem código. Falta o André aceitar o lote de "não faremos" |
| 2 | Nada simulado no caminho normal | `verify-scope` no Mac: 34 rotas sem `simulated`, num projeto novo e num com dados (#131) | **Falta repetir** com o #128 e com um projeto de seis textos ou mais: a rodada anterior passou sem ver o F11-01, e saiu do `main` antes do #117, #119, #121 e #128 |
| 3 | Laço de modelos no Mac | Rodada de 25/12: fine-tune MLX real, registro, Ollama, juiz e benchmark reais, `@champion` pelo gateway, 8 de 8 passos (#131) | **Provado** no PR #131, ainda aberto. Falta repetir no `main` final e ver a base no leaderboard pela tela |
| 4 | Laço com modelos no Mac | Partes na AND-128: trace do gateway, comparação cega pela API, testes ao vivo de RAG e do dataset sintético | **Sem prova de ponta a ponta.** Depende da parte 2 da AND-139 e do resto da AND-128 |
| 5 | `verify-local` e o roteiro em OK, CI verde, sem CRITICAL nem HIGH | `verify-local` 10 de 10 no Mac (#131); os HIGH das três auditorias estão corrigidos no `main` | **Falta** o roteiro completo, no `main` final |
| 6 | Sem deploy, sem custo, tudo no MacBook | `verify-scope`: nenhuma chamada a provedor pago e só destinos privados | **Provado** para os passos que existem. A parte 2 precisa manter |

## O escopo, linha por linha

Seção 2 do [documento de escopo](../2026-12-19-escopo/escopo-e-ciclos-restantes.md). "Prova" é onde o código entrou, com
testes no CI; o que ainda depende do Mac está na coluna.

| Linha | Situação | Prova | Falta no Mac |
|---|---|---|---|
| MVP (LLMOps) | Feito | `scripts/verify_mvp.py`, no CI | — |
| G0 usuários, RBAC, artefatos | Feito | ciclo 2; `test_rbac.py` confere a guarda de toda rota | — |
| G1 telemetria no Mac | Feito | #66, saída real do M5 Pro como teste | — |
| G1 telemetria NVML | Não faremos | não há GPU NVIDIA; aprovado em 19/12 | — |
| G2 sweeps | Feito | ciclo 2 | — |
| G3 registry, dados, linhagem | Feito | ciclo 2; versão servida no #65 | — |
| G3 adaptador `.dvc` | Não faremos | aprovado em 19/12 | — |
| G4 drift tabular, de texto e qualidade | Feito | #89 | drift plantado com traces reais |
| G4 monitores com alerta | Feito | #104, #107, #109 | monitor com Ollama real e webhook local |
| G5 codificação, crescendo, viés, toxicidade | Feito | #91 | — |
| G5 injeção indireta, BOLA/BFLA, SQL e shell | Feito | #108, medido em 0.5b e 7b no Mac | — |
| G5 achado vira caso de regressão | Feito | #88, #95 | achado real até o experimento |
| G6 transcrição do sandbox como trace | Feito | #87, passos na tela no #111 | conferir na tela com execução real |
| G7 benchmarks reais | Feito | #64: IFEval, MMLU-Pro, BBH e HumanEval com fixtures próprias. Os demais só rodam como simulação pedida e rotulada | — |
| G7 datasets oficiais do Hugging Face | Decisão do André | o escopo aceita as fixtures próprias como alternativa sem download | — |
| G7 avaliar uma versão de verdade | Feito | #73, digest conferido no #117 | provado no #131 |
| G8 trace automático | Feito | #77 | carga com trace ligado e desligado |
| G8 divisão A/B | Feito | #92 | A/B entre o base e o `@champion` |
| G8 cache semântico | Feito, desligado por padrão | #105, limiar medido no Mac | repetir a medição com o #129 |
| G9 métricas novas e DAG | Feito | #75, #85, #98 | calibração v3 e tempo por caso |
| G9 dataset sintético | Feito | #78 | um job real |
| G9 comparação cega | Feito | #76, #90 | votar pela tela |
| G9 regra com `webhook` | Feito | #84, #101 | receptor local de verdade |
| Playground com vários modelos | Feito | #80, #93 | a partir de um span real |
| Leaderboard base × fine-tune | Feito | #82 | provado na tela no #131; falta a coluna da base com benchmark |
| SDK TypeScript | Feito | ciclo 7 | — |
| Time-travel debugging | Não faremos | aprovado em 19/12 | — |
| RAG visual e fidelidade multimodal | Não faremos | aprovado em 19/12 | — |
| VLMEvalKit como dependência | Não faremos | adaptador próprio, motivo em `benchmarks/vision_engine.py` | — |
| Kafka, Ray, pgvector | Não faremos | trocas registradas no ADR-003 e no ADR-016 | — |
| Deploy e API com vários processos | Não faremos | decisão do André em 19/12 | — |
| Roteiro do escopo | Parcial | `make verify-scope`, critérios 2, 3 e 6 | parte 2, critério 4 e Ciclo 11 |

## PRs

Todos mesclados em 25/12.

| PR | Assunto |
|---|---|
| #128 | F11-01, vetores reais no compose |
| #129 | F11-03, travas do cache semântico |
| #130 | F11-04, F11-06 e A9-11 |
| #132 | F11-07, README |
| #133 | F11-05, A9-10 e Z-09 |
| #134 | F11-02, expressões regulares |

## Estado no Linear

Os projetos dos Ciclos 3, 5 e 6 tinham todas as issues prontas e apareciam como abertos: agora estão concluídos. Os dos
Ciclos 9, 10 e 11 passaram de "Planned" para "In Progress". O do Ciclo 4 segue aberto só pela AND-65 (`make verify-local` no
Mac), que já tem prova no Ciclo 5 e no #131 e pode ser fechada quando o #131 entrar.

## O que falta para fechar a AND-145

**No Mac:**

1. AND-139, parte 2: o roteiro percorrer o critério 4 e o Ciclo 11, com um projeto de seis textos ou mais e janelas de
   referência e atual com traces, para a varredura cobrir o mapa e o drift de vetores.
2. AND-128: o laço com modelos inteiro.
3. AND-144: drift real com alerta e webhook, rota A/B com o `@champion`, cache semântico ligado numa chave, achado real
   virando caso, e memória com juiz, candidato e embedding juntos. Somar: `scripts/semantic_threshold.py` com as travas do
   #129, e pares com acento e emoji.
4. `make verify-local` e `make verify-scope` no `main` final, com as correções das três auditorias.

**Na nuvem:** as auditorias dos Ciclos 9 e 10 fechadas, e a leitura do que entrar depois deste relatório.

**Do André, em lote:**

- Aceitar os "não faremos" propostos nas duas tabelas de abertos acima.
- Regras compostas, cooldown e agrupamento de alertas: ficaram fora do escopo aprovado. Proposta: não faremos.
- Ligar ou não o OTLP `queued`. Proposta: não ligar; no uso de uma pessoa a gravação direta basta.
- UMAP e HDBSCAN na imagem do compose. Proposta: não incluir. O PCA mostra os dados reais, e quem quiser o mapa melhor roda a
  API no host.
- Baixar ou não os datasets oficiais. Sem eles, os números continuam não comparáveis com os publicados.
