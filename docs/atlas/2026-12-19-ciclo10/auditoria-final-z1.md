# Auditoria final do Ciclo 10 (Z1) — 2026-12-26

`ATLAS · audit · auditoria · large → leitura das fases no main, correção, provas do Mac, relatório final · lanes: auditoria`

**Situação: fechada.** Nenhum CRITICAL, HIGH ou MEDIUM em aberto. As provas do Mac (AND-128) e o backlog do Ciclo 9 (AND-117)
chegaram e estão conferidos abaixo. A AND-128 fica aberta só pela revisão dos rótulos de RAG, que é do André e não trava esta
auditoria.

Escopo: o Ciclo 10 como está no `main` em `76dcf51`: N1 (#75), C1 (#76), X1 (#77), D1 (#78), P1 (#80), U1 (#84),
N2 (#85), I1 (#87), W1 (#90, #93), W2 (#98, #101) e a parte já feita da V1 (#96). Fases do Ciclo 11 no mesmo `main` só
entram onde mudam o efeito de uma fase do Ciclo 10. Numa segunda passada, no mesmo dia, foram relidos o cache semântico
(#105, #116) e o red-team de RAG e de agentes (#108, #113), que entraram depois. No fechamento, em 26/12, foi lido o que entrou
nas mesmas frentes até `5cbf3a0`: #128, #129, #130, #133, #134, #135, #137, #138, #140, #147 e #148.

## Resumo

**0 CRITICAL. 1 HIGH, corrigido.** Mais 5 MEDIUM, todos corrigidos, e 19 LOW: 10 corrigidos e 9 com proposta de "não
faremos". Nada CRITICAL, HIGH ou MEDIUM fica aberto.

| Frente | CRITICAL | HIGH | MEDIUM | LOW |
|---|---|---|---|---|
| Trace e log do gateway (X1) | 0 | 0 | 0 | 6 |
| Comparação cega e playground (C1, P1, W1) | 0 | 0 | 0 | 1 |
| Métricas, `dag`, calibração e dataset sintético (N1, N2, D1) | 0 | 0 | 0 | 5 |
| Webhook das regras (U1, W2) | 0 | 0 | 1 | 2 |
| Sandbox e resultado simulado (I1, W2) | 0 | 1 | 3 | 2 |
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
- As provas do Mac foram conferidas nos dados brutos, não só no texto: a tabela da calibração bate com o JSON, a
  `noise_sensitivity` com os dois JSON dela, e o `verify-local` e o `verify-scope` com as saídas guardadas.
- **Não foi verificado aqui:** nada foi rodado por esta auditoria no Mac nem com modelo real; o que vale é a saída que a sessão
  do Mac guardou. Também não houve um segundo revisor independente para cada achado LOW.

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
| Z-09 | LOW | Chamadas de ferramenta de uma resposta em streaming não entravam no span. | #133, e provado no `qwen2.5:7b` real (#148) |
| Z-22 | LOW | A tela de sandboxes dizia "Docker · K8s · Local ready" num texto fixo. Só o Docker roda tarefas; os outros dois são recusados. | #149 |
| Z-21 | LOW | O detalhe de uma chamada no log do gateway nunca mostrava o texto do erro com a API de verdade, e mostrava `127.0.0.1` como IP do cliente em toda chamada, dado que a API não manda. | #126 |

## Cache semântico e red-team de agentes (Ciclo 11)

- **Cache semântico:** desligado por padrão, e uma chave não consegue ligar sozinha. Ligado, um acerto só vale para a mesma
  chave virtual, o mesmo `user`, o mesmo modelo e o mesmo histórico, e passa pelo filtro de modelos da chave. O embedding
  é local, com prazo de 2 s e pausa depois de 3 falhas. O acerto aparece como `SEMANTIC` no trace, no log e nos números da
  tela. O risco que sobra é o que a medição mostra (resposta de um pedido parecido), e ele está escrito na tela e em
  `docs/semantic-cache.md`.
- **Red-team de agentes:** as ferramentas são só definições; nenhuma tem código por trás e nada é executado. Os dois achados
  são o Z-19 e o Z-20.

## O que entrou depois

Nenhum achado CRITICAL, HIGH ou MEDIUM.

- **#147 (`unreviewed_metrics`):** o JSON e a lista da calibração dizem quais métricas ainda têm rótulos sem revisão, só para o
  conjunto inicial. Deixou o Z-23 e o Z-25.
- **#148 (mapa e drift de vetores leem as chamadas do gateway):** o texto vem da última mensagem do usuário, já passada pela
  redação; uma chave em `metadata` ou `off` não grava mensagem e continua fora do mapa.
- **#133 (ferramentas em streaming):** passam pela mesma redação do caminho sem streaming, e há teto de 64 chamadas por resposta.
- **#134 (expressões regulares):** a trava saiu do sandbox para um lugar comum, com o mesmo limite, e agora cobre a métrica `regex`.
- **#129 (travas do cache semântico):** a leitura de URL é quadrática no tamanho do texto, mas o cache só aceita até 250
  caracteres; sem efeito.

## As provas do Mac (AND-128)

Fontes: `v1-mac-ciclo10.md`, `noise-sensitivity-real.md` e `v1-prova-final.md`, em `docs/atlas/2026-12-24-ciclo11/`.

| O que esta auditoria pedia | Prova | Situação |
|---|---|---|
| 1. Quatro métricas de RAG com tempo por caso | Todas com valor, 7 a 8 s por caso | provado |
| 1. Regressão da `noise_sensitivity` quando o valor sobe | Modo `irrelevant`: base 0,000, candidato 0,375, 2 regressões; na ordem inversa, nenhuma | provado nesse modo. No `relevant` o juiz de 7b dá 0 nos dois modelos |
| 2. Calibração v3 com o `qwen2.5:7b` | 11 métricas, nenhuma `not_evaluated` | provado; leia a ressalva abaixo |
| 3. Carga com o trace ligado e desligado | Com 16 clientes, 7 a 10% de vazão e 3 a 4 ms de p50; com o Ollama a diferença some. Zero span perdido, zero erro | provado |
| 4. `trace_mode` por chave | `full`, `metadata` e `off` como o documentado | provado |
| 5. Dataset sintético de verdade | Estimativa de 52 s, real de 30 a 45 s | provado; Z-24 |
| 6. Playground a partir de um span, com `@champion`, e voto cego na tela | Feito nas duas telas; o lado só aparece ao concluir | provado |
| 7. Webhook com receptor local | 204 na primeira tentativa; com o receptor parado, 5 tentativas e `failed` | provado |
| 8. Cinco conferências das telas da W2 | Feitas | provado, menos um detalhe: ver abaixo |
| 9. `make verify-local` | 10 de 10, 4602 testes, em 26/12. `verify-scope` 24 de 24 | provado |

**Passos do sandbox na tela.** No Mac a tela ainda dizia "No transcript steps recorded yet" para uma execução Docker. Aquela branch
saiu de `3259fbd`, antes do #111, que é a correção do Z-03. Hoje um teste do servidor prova que a API devolve os passos de uma
execução `docker`, e um teste da web prova que a tela os busca. Ninguém reviu essa tela no Mac depois do #111; basta abri-la uma vez.

**Quanto confiar no juiz de 7b.** Correlação de Spearman com os rótulos: `g_eval` 0,91, `faithfulness` 0,82 e `context_precision`
0,71 são boas. `context_recall` 0,41, `factual_correctness` 0,36, `noise_sensitivity` 0,26 e as de conversa (0,30 a 0,62) são
fracas, e os rótulos dessas sete ainda esperam revisão. Até lá, servem para comparar com cuidado, não para aprovar um modelo
sozinhas. Está registrado no ADR-020.

## Aberto, com destino

O Ciclo 11 é o último do escopo, então cada linha termina em "não faremos" como **proposta**, que vai ao André no lote da AND-145.

| ID | Sev. | Achado | Destino proposto |
|---|---|---|---|
| Z-10 | LOW | Quando a redação acha um segredo em texto codificado, guarda o texto já decodificado e não o original. | Não faremos: nada vaza |
| Z-11 | LOW | A fila de spans do gateway tem limite por quantidade (10 000), não por bytes. | Não faremos, a menos que o André ligue o OTLP `queued` (mesmo caso do O1-03). Na carga do Mac, zero span perdido |
| Z-12 | LOW | Na comparação cega, a semente aparece na resposta e um administrador pode revelar antes de concluir. | Não faremos: uso de uma pessoa, documentado |
| Z-15 | LOW | A página de entregas e de anotações fica lenta em páginas muito fundas. | Não faremos: volume de uma pessoa |
| Z-16 | LOW | Entregas do webhook do registro de modelos e a auditoria de egress não têm limpeza. | Não faremos: poucas linhas por mês |
| Z-18 | LOW | A calibração trava a própria linha antes da linha do job, na ordem inversa do drift. | Não faremos: nenhum caminho trava as duas |
| Z-23 | LOW | A tela da calibração não avisa que há métricas com rótulos sem revisão; só a API diz. | Não faremos: o aviso perde a função quando o André revisar os rótulos |
| Z-24 | LOW | O dataset sintético gerado pelo 7b misturou português e inglês, e um par em dez trouxe resposta inventada que a crítica não pegou. | Não faremos: é limite do modelo local. Ler os pares antes de usar o conjunto |
| Z-25 | LOW | A lista de calibrações faz uma consulta por linha para achar o aviso de rótulos. | Não faremos: 42 ms com 50 linhas e 147 ms com 200, o máximo |

## Backlog do Ciclo 9

| ID | Destino |
|---|---|
| A9-10 benchmark de um modelo com a versão de outro | Corrigido no #133 |
| A9-11 prefixo `Matrix/` | Corrigido no #130 |
| A9-12 modelo de nuvem com nome comum nas listas do operador | Não faremos (proposta): quem escreve a lista é o operador |
| A9-13 tag recriada durante uma avaliação | Não faremos (proposta): janela de 2 s no gateway, documentada |
| A9-14 quantizações diferentes entre base e fine-tune | Resolvido no roteiro do Mac (#131) |
| A9-15 lock do SDK sem o extra `mlx` | Resolvido no #131 |
| O1-02, O1-03, P1-02 (Ciclo 8) | Só se o André ligar o OTLP `queued`; desligado, não faremos |
| P1-03 (Ciclo 8) | Não faremos: decidido no Ciclo 8 |
| J1-01 (Ciclo 8) | Feito no #98 |

## Para o lote do André

1. Revisar os rótulos de RAG do conjunto v3 (`context_recall`, `factual_correctness`, `noise_sensitivity`). É o que mantém a AND-128 aberta.
2. Revisar as notas das conversas de exemplo (as quatro métricas de conversa).
3. Aceitar ou não os "não faremos" propostos: Z-10, Z-11, Z-12, Z-15, Z-16, Z-18, Z-23, Z-24, Z-25, A9-12 e A9-13.
4. Decidir se liga o OTLP `queued`. Proposta: não ligar.

No Mac, uma execução `docker` antiga continua com os tokens e o custo inventados que tinha; `docs/sandbox-trace.md` avisa para
ignorá-los.
