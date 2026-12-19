# ADR-019: calibração do juiz contra rótulos humanos

Status: aceito · 2026-12-19

## Contexto
Desde o ADR-018 o juiz local (`qwen2.5:1.5b` no Ollama) dá notas reais nos experimentos e nas avaliações online, com proveniência (`judge_kind`, `judge_model`, `simulated`). Mas não existia nenhuma medida de quanto essas notas concordam com uma pessoa. A sonda do ledger do ciclo 4 (um caso certo e um inventado) é um exemplo, não uma avaliação do juiz. Sem um conjunto rotulado e um número de concordância, não há como decidir se o juiz serve, nem comparar dois modelos de juiz (J2).

## Decisão
1. **O conjunto de calibração é um dataset comum, versionado por commit.** Não há tabela nova para o conjunto. Cada caso é um item de dataset com:
   - `input` (a pergunta), `expected_output` (a referência) e `context` (os trechos recuperados), como nos experimentos;
   - `metadata.calibration = {output, labels, criteria?, draft?}`: `output` é a resposta que está sendo julgada; `labels` traz o rótulo humano de cada métrica de juiz (`faithfulness`, `answer_relevancy`, `context_precision`, `g_eval`), na mesma escala da métrica (0 a 1); `criteria` é o critério do G-Eval daquele caso (sem ele vale um critério padrão fixo); `draft: true` marca rótulo que não foi revisado por uma pessoa.
   - A versão do conjunto é um commit do dataset (`dataset_commits`), que é imutável. Uma calibração fixa o commit (o pedido pode dar um; sem ele, vale a cabeça do branch padrão). Rótulo inválido (fora de 0..1, não numérico, métrica desconhecida) não entra e é contado em `invalid_labels`; nada é convertido.
2. **Job `judge.calibrate` e o que ele grava.** O job roda o juiz configurado sobre cada par (caso, métrica) que tem rótulo, em sequência, com os mesmos prazos do ADR-018 (`MATRIX_JUDGE_CELL_TIMEOUT_S` por par, `MATRIX_JUDGE_JOB_TIMEOUT_S` por calibração) e a mesma parada quando o lease do job se perde. Sequencial de propósito: o tempo por caso é o tempo do juiz, não uma fatia de um pool, e com um juiz determinístico as linhas saem iguais a cada execução. Por métrica grava:
   - `spearman` (correlação de postos, com empates pela média dos postos);
   - `weighted_kappa` (kappa de Cohen com pesos quadráticos sobre 5 faixas da escala 0..1: [0; 0,2), [0,2; 0,4), [0,4; 0,6), [0,6; 0,8), [0,8; 1]);
   - `mae` (erro absoluto médio);
   - `not_evaluated_rate` e as contagens `labeled`, `pairs`, `not_evaluated`, `errors`, `not_applicable`;
   - `mean_ms_per_case` (tempo médio do juiz por caso).
   As estatísticas usam só os pares em que o juiz deu valor. Um par `not_evaluated`, com erro ou não aplicável é contado à parte e nunca vira número. Spearman e kappa com menos de 3 pares, ou com um dos lados constante, saem `null` (indefinidos, não zero). Cada par também fica guardado (`cases`: rótulo humano, valor do juiz, faixas, erro absoluto, tempo, motivo curto), para a J4 mostrar onde juiz e humano divergem.
3. **Nenhum número sem proveniência.** Cada calibração guarda a versão do conjunto (`dataset_id`, `commit_id`, `tree_hash` do commit, `draft`), `judge_kind`, `judge_model`, `prompt_hash` e `simulated`. `prompt_hash` é o SHA-256 do que o juiz recebe: a mensagem de sistema, os prompts de cada passo, os parâmetros do pedido (`format`, `max_tokens`, temperatura), as retentativas e o critério padrão do G-Eval. O nome do modelo fica fora do hash (está em `judge_model`), para que dois modelos com o mesmo prompt tenham o mesmo hash. Com o `HeuristicJudge`, o hash é das suas faixas de corte e a calibração sai sempre `simulated=true`; a relevância da resposta sai `simulated=true` também quando o embedder é o `HashingEmbedder`, como no ADR-018 §3.
4. **Quem escolhe o juiz.** Sem `judge` no pedido, calibra-se o juiz configurado (a mesma resolução de experimentos e avaliações online, `evals.runner.resolve_judge_deps`). O pedido pode escolher `{provider, name}`, mas só com `provider` `ollama` ou `fake`: endereço e chave nunca vêm do pedido (ADR-018), e uma calibração não aponta para um provedor pago que o operador não configurou. O nome do modelo continua passando pela lista do operador (`allowed_local_judge_models`); modelo fora dela falha sem nenhuma chamada.
5. **Conjunto inicial em rascunho.** O André não rotulou casos ainda. A J1 entrega o mecanismo e um conjunto inicial de 24 casos em português (`evals/calibration_starter.json`), com rótulo para as 4 métricas em cada caso, todos com `draft: true`: os rótulos foram escritos pelo Claude, não por uma pessoa. `POST /api/v1/judge/calibration-sets/starter` cria esse dataset com um commit no projeto (idempotente pelo nome). O rótulo de `context_precision` é a fórmula da Ragas sobre a relevância de cada trecho, anotada em `chunk_relevance`. Uma calibração sobre ele sai com `set.draft=true`, e esse número não deve ser lido como concordância com um humano. A J2 fica esperando rótulos revisados.
6. **Limites.** Até 500 itens por versão do conjunto e até 2 calibrações em fila ou rodando por projeto (429 `calibration_quota_exceeded`); o job também conta na cota geral de jobs abertos (`judge.calibrate` entrou em `QUOTA_KINDS`).

## Ruling: migração 0013
O plano do ciclo 5 dizia que só a D1 abriria a revisão 0013 e que as outras tarefas entregariam fragmentos. Isso pressupunha um branch único do ciclo, mesclado no fim. Desde 2026-12-19 o André pediu que cada fase entre no `main` sozinha, por PR, quando o CI passa. Um modelo novo sem revisão quebraria o CI de qualquer PR (os testes comparam o schema da cadeia com os modelos, em SQLite e em PostgreSQL). Por isso a J1 abriu a 0013 como **compositora do ciclo 5** (como a 0011 do ciclo 4), com o fragmento `j1_judge_calibration` como primeiro da lista. A D1 continua dona do restante: acrescenta os seus fragmentos em `_FRAGMENTS` da 0013 em vez de abrir outra revisão. Um banco de desenvolvimento que já aplicou a 0013 só com a J1 faz `alembic downgrade 0012 && alembic upgrade head` depois da D1 (nada do ciclo 5 está em produção). Alternativas descartadas: guardar as calibrações em `experiments` (misturaria resultados de juiz na lista e na linhagem dos experimentos, com outro formato de `summary`) ou num JSON no armazenamento de artefatos (sem consulta, sujeito a cota e mais difícil de listar).

## Alternativas consideradas
- **Calibração como script avulso** fora do produto: rápido, mas os números ficariam sem proveniência e sem histórico, e a J2 e a J4 não teriam de onde ler. Rejeitado pelo plano do ciclo.
- **Tabela própria para os casos do conjunto**: duplicaria o versionamento que os datasets já têm (commits imutáveis, diff, merge). Rejeitado.
- **Kappa sem pesos**: trata "0,8 contra 1,0" igual a "0,0 contra 1,0". Com pesos quadráticos, desacordos pequenos pesam pouco, o que combina com notas contínuas.
- **Pearson em vez de Spearman**: sensível a escala e a valores extremos; as métricas do juiz têm distribuições bem diferentes (G-Eval anda em passos de 0,25, fidelidade em frações). Spearman só olha a ordem. O MAE cobre o erro na escala.
- **Rodar em paralelo**: mais rápido, mas o tempo por caso viraria uma fatia do pool e o Ollama em CPU serializa as chamadas de qualquer jeito.

## Consequências
- Qualquer projeto calibra o juiz com um `POST` e lê o resultado com um `GET`; a J2 só precisa de rótulos humanos e de um modelo maior (com o OK do André para o download).
- Os números saem com tudo o que é preciso para reproduzi-los: a versão do conjunto, o modelo, o hash do prompt e se é simulado.
- O conjunto inicial é rascunho: os números sobre ele medem o mecanismo, não o juiz. O padrão do juiz só muda com dado de rótulo humano (plano do ciclo 5, decisão 3).
- As chamadas do juiz na calibração seguem o ADR-018: vão para o log de saída local, não para a tabela de auditoria (a linha de auditoria por chamada é da J3).
