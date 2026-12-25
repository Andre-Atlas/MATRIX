# Auditoria final do Ciclo 10 (Z1) — em andamento, 2026-12-25

`ATLAS · audit · auditoria · large → leitura das fases no main, correção, relatório parcial · lanes: auditoria`

**Situação: em andamento.** A parte da nuvem foi feita antes da hora, a pedido, enquanto a V1 (AND-128) termina no Mac.
O relatório só fecha com as provas do Mac (seção "O que falta para fechar") e com a triagem do Z1 do Ciclo 9 (AND-117).

Escopo: o Ciclo 10 como está no `main` em `76dcf51`: N1 (#75), C1 (#76), X1 (#77), D1 (#78), P1 (#80), U1 (#84),
N2 (#85), I1 (#87), W1 (#90, #93), W2 (#98, #101) e a parte já feita da V1 (#96). Fases do Ciclo 11 no mesmo `main` só
entram onde mudam o efeito de uma fase do Ciclo 10. O cache semântico (#105) ainda não estava no `main`.

## Resumo

**0 CRITICAL. 1 HIGH, corrigido no PR #114.** Mais 5 MEDIUM (3 corrigidos, 2 com destino) e 12 LOW com destino.

| Frente | CRITICAL | HIGH | MEDIUM | LOW |
|---|---|---|---|---|
| Trace do gateway (X1) | 0 | 0 | 0 | 5 |
| Comparação cega e playground (C1, P1, W1) | 0 | 0 | 0 | 1 |
| Métricas, `dag` e dataset sintético (N1, N2, D1) | 0 | 0 | 0 | 2 |
| Webhook das regras (U1, W2) | 0 | 0 | 1 | 2 |
| Sandbox e resultado simulado (I1, W2) | 0 | 1 | 3 | 1 |
| Worker (falha conhecida da calibração) | 0 | 0 | 1 | 1 |

## Como foi verificado, e o que não foi

- Leitura do código atual das cinco frentes que a issue pede (trace do gateway, comparação cega, nó `code`, egress do
  webhook, simulado fora do modo demo) e das métricas novas, do dataset sintético e das telas da W1 e da W2.
- Cada correção tem teste novo. Os do Z-02 e do Z-03 foram rodados no código anterior e falharam; os do Z-04 testam uma
  limpeza que não existia. As suítes vizinhas rodaram aqui em SQLite, e as dos jobs também em PostgreSQL 16. O CI
  completo de cada PR é a prova final.
- O Z-01 foi reproduzido com um `docker` de mentira que escreve sem parar: o processo chegou a cerca de 15 GB e foi morto
  pelo sistema. Com a correção, o mesmo teste termina com 116 MB.
- O Z-05 foi reproduzido pela API com um contêiner de mentira; o Z-06 foi reproduzido mandando à API o que a tela manda.
- **Não foi verificado aqui:** nada com Docker real fora do CI, nada com modelo real, nada no Mac. Também não houve um
  segundo revisor independente para cada achado LOW.

## As cinco frentes que a issue pede

| Frente | Resultado |
|---|---|
| O que o trace do gateway grava | Conteúdo só com `trace_mode` completo, e sempre pela redação; `metadata` e `off` funcionam, menos no texto de erro do provedor (Z-07). A redação deixa passar alguns formatos (Z-08) |
| Lado na comparação cega | Nenhum vazamento na API nem na tela: X/Y, ordem, modelo e nome da variante não saem antes de concluir. Os limites que existem (o administrador pode revelar, e quem abre os experimentos lê as saídas) estão documentados |
| Nó `code` da `dag` fora do sandbox | Não acontece. No servidor o código só é analisado (`ast.parse`); sem Docker o caso vira "não avaliado". Mas a saída do contêiner não tinha limite (Z-01) |
| Egress do webhook | Fechado: lista do operador, só loopback e rede privada, IP fixado, sem redirecionamento, só POST, segredo por nome de variável. Destino público é recusado |
| Simulado fora do modo demo | Juiz heurístico, provedor `fake`, `mock` do gateway, projeção de vetores e benchmarks saem rotulados. A exceção é o Z-05 |

## Corrigido

| ID | Sev. | Achado | Correção |
|---|---|---|---|
| Z-01 | HIGH | A saída de um contêiner do sandbox era guardada inteira na memória do worker. Um código que imprime sem parar (nó `code`, benchmark que roda código escrito pelo modelo, backend `docker`) derrubava o worker e, com ele, os outros jobs. | #114: leitura com teto; passou do teto, o contêiner é encerrado e o caso falha com o motivo |
| Z-02 | MEDIUM | Calibração, experimento, dataset sintético e drift gravavam o estado mesmo depois de o worker perder o job. O worker antigo podia trocar o resultado do novo por "falhou". | #110: a gravação só vale para quem ainda é dono do job |
| Z-03 | MEDIUM | A linha do tempo dos passos do sandbox ficava vazia com a API de verdade: a lista não traz passos e a tela nunca buscava o detalhe. Os dados de demonstração escondiam a falha. | #111: a tela busca o detalhe, com estados de carregando e de erro; a demonstração agora imita a API |
| Z-04 | MEDIUM | As entregas de webhook das regras nunca eram apagadas (sobra da U1). | #112: limpeza das encerradas há mais de 90 dias, sem migração |

## Aberto, com destino

Destinos propostos. O Z1 do Ciclo 11 (AND-145) é o último do projeto: lá cada linha termina em correção ou em "não
faremos", que vai ao André em lote.

| ID | Sev. | Achado | Destino |
|---|---|---|---|
| Z-05 | MEDIUM | Uma execução criada pela API ou pelo SDK com o backend `docker` e sem passos roda um roteiro fixo (`ls`, `echo`), não chama o modelo pedido, e ainda grava tokens (caracteres ÷ 4), custo (US$ 3 por milhão) e `simulated: false`. Fere o critério "nenhum simulado fora do modo demo". `scan_simulated.py` não pega, porque procura o rótulo. A tela não chega nesse caminho. | Ciclo 11, corrigir **antes** da prova final (AND-144): custo zero, só tokens informados, e sem passos a execução é recusada ou rotulada |
| Z-06 | MEDIUM | O formulário "New Sandbox Run" abre numa opção que a API recusa: datasets inventados (`ds-code-tasks`), backends `k8s` e `local_sandbox` e modelos pagos. Só a opção Inspect com modelo local funciona. | Ciclo 11: deixar só o que a API aceita |
| Z-07 | LOW | Com a chave em `metadata`, o span ainda guarda até 200 caracteres do erro do provedor, que podem repetir um trecho do pedido. | Ciclo 11 |
| Z-08 | LOW | A redação não cobre tokens `ghp_`, JWT, cartão Amex e CPF sem pontos; o nome do modelo pedido e o da função não passam por ela. | Ciclo 11 |
| Z-09 | LOW | Chamadas de ferramenta de uma resposta em streaming não entram no span. | Ciclo 11 |
| Z-10 | LOW | Quando a redação acha um segredo em texto codificado, guarda o texto já decodificado e não o original. | Não faremos (proposta): nada vaza |
| Z-11 | LOW | A fila de spans do gateway tem limite por quantidade (10 000), não por bytes. | Mesmo destino do O1-03 do Ciclo 8 |
| Z-12 | LOW | Na comparação cega, a semente aparece na resposta e um administrador pode revelar antes de concluir. | Não faremos (proposta): uso de uma pessoa, documentado |
| Z-13 | LOW | `context_entities_recall` fica lenta em textos fora do comum: 50 mil caracteres só de pedaços com hífen levaram 32 s; em texto normal, 0,5 s. | Ciclo 11: limite menor por texto ou expressões lineares |
| Z-14 | LOW | `noise_sensitivity` usa só os 30 primeiros contextos e, ao contrário das afirmações, não diz que cortou. | Ciclo 11 |
| Z-15 | LOW | A página de entregas e de anotações fica lenta em páginas muito fundas. | Não faremos (proposta): volume de uma pessoa |
| Z-16 | LOW | Entregas do webhook do registro de modelos e a auditoria de egress não têm limpeza. | Não faremos (proposta): poucas linhas por mês |
| Z-17 | LOW | O link para uma tarefa específica do sandbox (`?task=`) abre a execução, mas não a tarefa. | Ciclo 11, junto com Z-06 |
| Z-18 | LOW | A calibração trava a própria linha antes da linha do job, na ordem inversa do drift. Não achei caminho que trave os dois. | Ciclo 11, junto com qualquer mudança nesses handlers |

## O que falta para fechar

**Da V1 no Mac (AND-128):**

1. Experimento real com as quatro métricas de RAG, com o tempo por caso, e a regressão da `noise_sensitivity`.
2. Calibração do conjunto v3 com o `qwen2.5:7b`.
3. Carga do gateway com o trace ligado e desligado, com zero span perdido.
4. `trace_mode` por chave: `metadata` sem conteúdo e `off` sem span.
5. Um job real do dataset sintético com texto do André, contra a estimativa.
6. Playground a partir de um span real, com `@champion`, e votação cega na tela.
7. Regra com webhook e um receptor local de verdade, com o receptor parado para ver as 5 tentativas.
8. As cinco conferências das telas da W2. A do trace do sandbox agora também mostra os passos (#111).
9. `make verify-local`.

**Desta issue:** receber o backlog do Z1 do Ciclo 9 (AND-117, ainda aberto), dar destino a cada item, atualizar as
contagens acima e reler o que entrar no `main` até lá nas mesmas frentes (o cache semântico do #105 mexe no gateway).
