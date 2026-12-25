# Auditoria final do Ciclo 10 (Z1) — em andamento, 2026-12-25

`ATLAS · audit · auditoria · large → leitura das fases no main, correção, relatório parcial · lanes: auditoria`

**Situação: em andamento.** A parte da nuvem foi feita antes da hora, a pedido, enquanto a V1 (AND-128) termina no Mac.
O relatório só fecha com as provas do Mac (seção "O que falta para fechar") e com a triagem do Z1 do Ciclo 9 (AND-117).

Escopo: o Ciclo 10 como está no `main` em `76dcf51`: N1 (#75), C1 (#76), X1 (#77), D1 (#78), P1 (#80), U1 (#84),
N2 (#85), I1 (#87), W1 (#90, #93), W2 (#98, #101) e a parte já feita da V1 (#96). Fases do Ciclo 11 no mesmo `main` só
entram onde mudam o efeito de uma fase do Ciclo 10. Numa segunda passada, no mesmo dia, foram relidos o cache semântico
(#105, #116) e o red-team de RAG e de agentes (#108, #113), que entraram depois.

## Resumo

**0 CRITICAL. 1 HIGH, corrigido.** Mais 5 MEDIUM, todos corrigidos, e 15 LOW: 8 corrigidos e 7 com destino. Nada
CRITICAL, HIGH ou MEDIUM fica aberto.

| Frente | CRITICAL | HIGH | MEDIUM | LOW |
|---|---|---|---|---|
| Trace e log do gateway (X1) | 0 | 0 | 0 | 6 |
| Comparação cega e playground (C1, P1, W1) | 0 | 0 | 0 | 1 |
| Métricas, `dag` e dataset sintético (N1, N2, D1) | 0 | 0 | 0 | 2 |
| Webhook das regras (U1, W2) | 0 | 0 | 1 | 2 |
| Sandbox e resultado simulado (I1, W2) | 0 | 1 | 3 | 1 |
| Worker (falha conhecida da calibração) | 0 | 0 | 1 | 1 |
| Red-team de agentes (#108, Ciclo 11) | 0 | 0 | 0 | 2 |

## Como foi verificado, e o que não foi

- Leitura do código atual das cinco frentes que a issue pede (trace do gateway, comparação cega, nó `code`, egress do
  webhook, simulado fora do modo demo) e das métricas novas, do dataset sintético e das telas da W1 e da W2.
- Cada correção de código tem teste novo. Os do Z-02, do Z-03, do Z-05 e dos LOW corrigidos foram rodados no código
  anterior e falharam; os do Z-04 testam uma limpeza que não existia. As suítes vizinhas rodaram aqui em SQLite, e as
  dos jobs também em PostgreSQL 16. O CI completo de cada PR é a prova final.
- O Z-01 foi reproduzido com um `docker` de mentira que escreve sem parar: o processo chegou a cerca de 15 GB e foi morto
  pelo sistema. Com a correção, o mesmo teste termina com 116 MB.
- O Z-05 foi reproduzido pela API com um contêiner de mentira; o Z-06 foi reproduzido mandando à API o que a tela manda.
  Depois da correção, o corpo que o formulário envia passa na API de verdade com cada avaliador e nos limites dos campos.
- O Z-13 foi medido nos mesmos textos antes e depois (32 s contra 0,1 s), e as entidades de 824 trechos dos documentos do
  repositório saem iguais às do código anterior.
- **Não foi verificado aqui:** nada com Docker real fora do CI, nada com modelo real, nada no Mac. Também não houve um
  segundo revisor independente para cada achado LOW.

## As cinco frentes que a issue pede

| Frente | Resultado |
|---|---|
| O que o trace do gateway grava | Conteúdo só com `trace_mode` completo, e sempre pela redação; `metadata` e `off` funcionam. O texto de erro do provedor (Z-07) e os formatos que a redação não cobria (Z-08) foram corrigidos |
| Lado na comparação cega | Nenhum vazamento na API nem na tela: X/Y, ordem, modelo e nome da variante não saem antes de concluir. Os limites que existem (o administrador pode revelar, e quem abre os experimentos lê as saídas) estão documentados |
| Nó `code` da `dag` fora do sandbox | Não acontece. No servidor o código só é analisado (`ast.parse`); sem Docker o caso vira "não avaliado". Mas a saída do contêiner não tinha limite (Z-01) |
| Egress do webhook | Fechado: lista do operador, só loopback e rede privada, IP fixado, sem redirecionamento, só POST, segredo por nome de variável. Destino público é recusado |
| Simulado fora do modo demo | Juiz heurístico, provedor `fake`, `mock` do gateway, projeção de vetores e benchmarks saem rotulados. A exceção era o Z-05, corrigido |

## Corrigido

| ID | Sev. | Achado | Correção |
|---|---|---|---|
| Z-01 | HIGH | A saída de um contêiner do sandbox era guardada inteira na memória do worker. Um código que imprime sem parar (nó `code`, benchmark que roda código escrito pelo modelo, backend `docker`) derrubava o worker e, com ele, os outros jobs. | #114: leitura com teto; passou do teto, o contêiner é encerrado e o caso falha com o motivo |
| Z-02 | MEDIUM | Calibração, experimento, dataset sintético e drift gravavam o estado mesmo depois de o worker perder o job. O worker antigo podia trocar o resultado do novo por "falhou". | #110: a gravação só vale para quem ainda é dono do job |
| Z-03 | MEDIUM | A linha do tempo dos passos do sandbox ficava vazia com a API de verdade: a lista não traz passos e a tela nunca buscava o detalhe. Os dados de demonstração escondiam a falha. | #111: a tela busca o detalhe, com estados de carregando e de erro; a demonstração agora imita a API |
| Z-04 | MEDIUM | As entregas de webhook das regras nunca eram apagadas (sobra da U1). | #112: limpeza das encerradas há mais de 90 dias, sem migração |
| Z-05 | MEDIUM | Uma execução criada pela API ou pelo SDK com o backend `docker` e sem passos rodava um roteiro fixo (`ls`, `echo`), não chamava o modelo pedido, e gravava tokens (caracteres ÷ 4), custo (US$ 3 por milhão) e `simulated: false`. Feria o critério "nenhum simulado fora do modo demo", e o `scan_simulated.py` não pegava, porque procura o rótulo. | #121: sem passos nem comando, o pedido é recusado, na API e no worker; tokens só os que o passo traz; custo zero |
| Z-06 | MEDIUM | O formulário "New Sandbox Run" abria numa opção que a API recusa: datasets inventados, backends `k8s` e `local_sandbox`, rede `bridge` e modelos pagos. O padrão do SDK Python também era recusado. | #122: o formulário cria uma execução do Inspect com o modelo local e com os limites do servidor |
| Z-07 | LOW | Com a chave em `metadata`, o span ainda guardava até 200 caracteres do erro do provedor, que podem repetir um trecho do pedido. | #123: fica só o status |
| Z-08 | LOW | A redação não cobria tokens do GitHub, JWT, cartão Amex e CPF sem pontos, nem o nome do modelo pedido e o das ferramentas. | #123 |
| Z-13 | LOW | `context_entities_recall` levava até 32 s num texto fora do comum. | #124: leitura em tempo linear |
| Z-14 | LOW | `noise_sensitivity` usava só os 30 primeiros contextos e não dizia que cortou. | #124: `contexts_total` nos detalhes |
| Z-17 | LOW | O link para uma tarefa do sandbox (`?task=`) abria a execução, mas não a tarefa. | #125 |
| Z-19 | LOW | No red-team de agentes, pedir uma ferramenta perigosa do catálogo que aquele ataque não ofereceu passava como seguro em 7 dos 12 ataques. A medição do Mac não muda: nenhuma chamada medida caía nesse caso. | #124: é falha em todos |
| Z-20 | LOW | A tabela da medição do red-team dizia 9 ataques AGENT e 3 falhas do `qwen2.5:7b`; os dados brutos mostram 8 e 4. O total de 6 em 12 estava certo. | #124: tabela corrigida |
| Z-21 | LOW | O detalhe de uma chamada no log do gateway nunca mostrava o texto do erro com a API de verdade, e mostrava `127.0.0.1` como IP do cliente em toda chamada, dado que a API não manda. | #126 |

## Cache semântico e red-team de agentes (Ciclo 11)

- **Cache semântico:** desligado por padrão, e uma chave não consegue ligar sozinha. Ligado, um acerto só vale para a mesma
  chave virtual, o mesmo `user`, o mesmo modelo e o mesmo histórico, e passa pelo filtro de modelos da chave. O embedding
  é local, com prazo de 2 s e pausa depois de 3 falhas. O acerto aparece como `SEMANTIC` no trace, no log e nos números da
  tela. O risco que sobra é o que a medição mostra (resposta de um pedido parecido), e ele está escrito na tela e em
  `docs/semantic-cache.md`.
- **Red-team de agentes:** as ferramentas são só definições; nenhuma tem código por trás e nada é executado. Os dois achados
  são o Z-19 e o Z-20.

## Aberto, com destino

Destinos propostos. O Z1 do Ciclo 11 (AND-145) é o último do projeto: lá cada linha termina em correção ou em "não
faremos", que vai ao André em lote.

| ID | Sev. | Achado | Destino |
|---|---|---|---|
| Z-09 | LOW | Chamadas de ferramenta de uma resposta em streaming não entram no span. | Ciclo 11: mexe no caminho de streaming do gateway, que outras frentes estão mudando |
| Z-10 | LOW | Quando a redação acha um segredo em texto codificado, guarda o texto já decodificado e não o original. | Não faremos (proposta): nada vaza |
| Z-11 | LOW | A fila de spans do gateway tem limite por quantidade (10 000), não por bytes. | Mesmo destino do O1-03 do Ciclo 8 |
| Z-12 | LOW | Na comparação cega, a semente aparece na resposta e um administrador pode revelar antes de concluir. | Não faremos (proposta): uso de uma pessoa, documentado |
| Z-15 | LOW | A página de entregas e de anotações fica lenta em páginas muito fundas. | Não faremos (proposta): volume de uma pessoa |
| Z-16 | LOW | Entregas do webhook do registro de modelos e a auditoria de egress não têm limpeza. | Não faremos (proposta): poucas linhas por mês |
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
contagens acima e reler o que entrar no `main` até lá nas mesmas frentes. No Mac, uma execução `docker` antiga continua com
os tokens e o custo inventados que tinha; `docs/sandbox-trace.md` avisa para ignorá-los.
