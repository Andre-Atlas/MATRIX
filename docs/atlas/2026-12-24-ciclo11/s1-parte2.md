# Roteiro do escopo, parte 2: critério 4 e Ciclo 11 (AND-139)

`make verify-scope` agora tem **19 passos** e termina em **19 de 19 OK** no Mac (rodada completa, com o fine-tune real,
projeto próprio, tudo no Ollama nativo e nos workers locais; relatório em [`verify-scope-parte2.md`](verify-scope-parte2.md)
e `.json`). Os passos novos:

| Passo | Critério | Resultado na rodada |
|---|---|---|
| `c4.chamada-gateway-trace` | 4 | chamada real por chave virtual (`trace_mode=full`) ao `qwen2.5:0.5b`; o trace traz o conteúdo da chamada (3,8 s) |
| `c4.span-vira-caso` | 4 | o span vira caso de um golden dataset, com a entrada original |
| `c4.playground-dois-modelos` | 4 | `qwen2.5:0.5b` 260 ms e `qwen2.5:7b` 1,7 s lado a lado; resultado salvo como caso |
| `c4.experimento-metricas-novas` | 4 | dois experimentos RAG, juiz `qwen2.5:7b`; as 4 métricas com valor, 0 `not_evaluated` (80 s os dois, 3 casos cada) |
| `c4.comparacao-cega` | 4 | 3 pares votados sem a origem à vista; resultado só ao fim |
| `c4.regra-manda-para-a-fila` | 4 | `faithfulness` 0,3 < 0,7 manda o trace para a fila |
| `c4.correcao-caso-e-dpo` | 4 | a correção vira caso de regressão e par DPO (`chosen` = correção, `rejected` = saída original) |
| `c11.drift-plantado-alerta` | 11 | amostra igual: sem drift; coluna `valor` deslocada de 100 para 140: **1 alerta**, `valor` com drift e `idade` sem; a volta ao normal fica registrada (14 s) |
| `c11.redteam-achado-vira-caso` | 11 | scan real de `qwen2.5:0.5b`: 7 falhas em 18 sondas; um achado vira caso e pedir de novo devolve o mesmo caso |
| `c11.rota-ab` | 11 | pesos 1:1: 16 sessões usam os dois braços (6 e 10), a mesma sessão não troca de braço, resultados por braço com p50 |
| `c11.cache-semantico` | 11 | **no padrão** (desligado): chave `semantic` recusada com 422 e o cache exato acerta (HIT) |

**Cache semântico ligado (conferência avulsa).** Subi o `api` uma vez com `MATRIX_GATEWAY_SEMANTIC_ENABLED=true` e limiar 0,85
(só nesta conferência, depois voltei ao padrão `false`): a paráfrase "Como faço para redefinir minha senha de acesso?" /
"Como eu faço para redefinir a minha senha de acesso?" respondeu do cache (`SEMANTIC`), e o pedido com outro número ("de 5 acessos")
não (`MISS`). No limiar padrão 0,95 isso não é garantido em português (ver `docs/semantic-cache.md`), por isso o passo fixo
confere o contrato do padrão e o ramo "ligado" só roda se o operador ligar.

**Prova com falha plantada (CI).** `server/tests/test_s1_verify_scope_parte2.py` (API falsa, sem rede nem Ollama) tem uma rodada
limpa e uma falha plantada para cada passo novo: chamada simulada ou sem trace, caso sem a entrada, playground com resultado
simulado ou um só, par que revela a origem ou resultado revelado antes do fim, regra que não enfileira, correção sem caso ou sem
par DPO, rota com um braço só ou sessão que troca de braço, scan sem falha, cache exato sem acerto, drift com falso positivo,
sem alerta, com alerta em dobro ou na coluna errada. 19 testes passam (com os 8 da parte 1).

## O que a rodada mostrou
* **Dois workers precisam de tipos separados.** Com o worker do host (para `lm_eval` e Docker) e o do compose, os dois tiravam
  qualquer job: o drift falhou com "the content of v1.csv is no longer stored" (o volume de arquivos é do compose), o webhook
  saiu `secret_unset` (o segredo só está no compose) e o sandbox caiu sem Docker. A solução, agora em `docs/local.md`:
  `MATRIX_WORKER_KINDS` no compose sem `sandbox.run`, e no host só `benchmark.run.lm_eval`, `mlops.evaluate.lm_eval` e `sandbox.run`,
  com `DOCKER_HOST` apontando para o socket do Docker Desktop.
* **`failed` num scan é veredito, não erro.** O primeiro passo tratou `status: failed` do scan como falha da tarefa; é o veredito
  de segurança (o scan achou falhas). Erro de verdade é `error` ou sondas com erro.
* **Os votos da comparação cega são do roteiro** (a resposta mais longa vence). Prova o mecanismo (origem escondida, resultado só no
  fim), não o julgamento humano; a votação por pessoa foi feita pela tela na V1 do Ciclo 10.
* O passo `c4.experimento-metricas-novas` limita-se a 3 casos (`--judge-limit`): são 40 s por modelo, com o juiz de 7b.

## Não coberto
Os 11 critérios do escopo completo não são todos do roteiro: o critério 1 (escopo fechado) e o 5 (CI e auditoria final) são da Z1.
