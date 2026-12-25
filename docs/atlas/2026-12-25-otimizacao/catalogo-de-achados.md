# Catálogo de achados

Começo do catálogo, de 2026-12-25, antes da medição no Mac. As linhas são do `main` em `5c23e55`.

- **Medido:** já existe número do Mac.
- **Hipótese:** vem da leitura do código ou do teste da ferramenta na nuvem. Os números da nuvem mostram contagem (quantas chamadas, quantos comandos), nunca tempo que valha como antes. Só vira trabalho se o flame graph do Mac confirmar.
- **Certo:** defeito de uso visível no código, não depende de medição.

O ganho esperado é **estimativa**.

## A. Gateway sob carga

| Id | Achado | Evidência | Estado | Ganho esperado | Como medir |
|---|---|---|---|---|---|
| A1 | A vazão cai quando a carga cresce: 500 req/s com 16 clientes, 280 com 64, p99 de 1,39 s | [`c1-carga-mac.md`](../2026-12-19-ciclo7/c1-carga-mac.md) | Medido | não cair entre 16 e 64 clientes | `carga.chat-*`, `carga.stream` |
| A2 | Cada pedido faz três escritas no banco (janela de limite, registro, acerto da janela), também quando a resposta vem do cache | `gateway/router.py:1518`, `:1644`, `:2781`; comandos mais frequentes no teste | Hipótese | 20 a 40 % menos tempo no acerto de cache | `carga.chat-hit`, tabela de comandos |
| A3 | O trace automático custa de 7 a 10 % da vazão com 16 clientes | medição do Ciclo 10 no Mac (PR #138, ainda aberto) | Medido | metade desse custo | `carga.*` com e sem o trace |

## B. Ingestão OTLP

| Id | Achado | Evidência | Estado | Ganho esperado | Como medir |
|---|---|---|---|---|---|
| B1 | A gravação síncrona espera o ClickHouse descarregar: p50 de 221 ms com 16 clientes. Com fila, 1,7 ms | [`v1-mac-medidas.md`](../2026-12-19-ciclo8/v1-mac-medidas.md); `storage/spans.py:635` | Medido | já conhecido: ligar a fila está no lote de aprovações do André | `carga.otlp` |
| B2 | As regras do projeto são lidas do banco em todo pedido, mesmo sem regra nenhuma; a avaliação online já usa cache | `rules.py:337`; no teste, 878 leituras de regras contra 3 da avaliação online | Hipótese | um comando a menos por pedido | tabela de comandos, `carga.otlp` |
| B3 | Cada span é convertido inteiro para JSON antes de gravar, e depois as colunas são tiradas dele | `storage/spans.py:521` | Hipótese | 10 a 20 % da CPU da gravação | `gravacao.otlp`, flame graph da ingestão |

## C. Leituras do banco

| Id | Achado | Evidência | Estado | Ganho esperado | Como medir |
|---|---|---|---|---|---|
| C1 | A lista de traces agrupa e remove repetidos de todos os spans do projeto antes de cortar a página | `storage/spans.py:734`, `:762` | Hipótese | cresce com o volume; alvo é o tempo não depender do total | `leitura.traces`, repetir com `--scale 4` |
| C2 | A visão geral faz a agregação por trace duas vezes quando há período | `storage/spans.py:1053` | Hipótese | perto de metade do tempo da rota | `leitura.visao-geral` |
| C3 | A lista de sessões agrega tudo antes do corte | `storage/spans.py:983` | Hipótese | como C1 | `leitura.sessoes` |
| C4 | Toda chamada busca de novo a sessão e o papel no projeto: 2 comandos | contagem por rota no teste | Hipótese | 1 a 2 ms por chamada | `leitura.auth-me`, tabela por rota |

## D. Chamadas e tempo por tela

| Id | Achado | Evidência | Estado | Ganho esperado | Como medir |
|---|---|---|---|---|---|
| D1 | `Training` faz 13 chamadas à API com 4 runs, em três etapas que esperam uma pela outra, e pode chegar a cerca de 21 | `app/(app)/training/page.tsx:39` a `:94` | Hipótese | uma ou duas chamadas; metade do tempo da tela | `tela.training`, tabela por tela |
| D2 | `Annotations` faz 7 chamadas e `AI Gateway` 5 | tabela por tela no teste | Hipótese | menor | `tela.annotations`, `tela.gateway` |
| D3 | `Benchmarks` gasta de 77 a 262 ms de API numa lista vazia; suspeita: conferir os motores a cada visita | teste na nuvem | Hipótese | quase todo esse tempo | `tela.benchmarks` |

## E. Peso das telas

| Id | Achado | Evidência | Estado | Ganho esperado | Como medir |
|---|---|---|---|---|---|
| E1 | Toda tela carrega pelo menos 181 KB de JavaScript comprimido; `Models` 266, um trace 252, `Lineage` 248 | tamanho dos arquivos, igual em qualquer máquina | Hipótese (o tempo) | 50 a 80 KB nas três mais pesadas | `tela.*.js`, `navegador.*.script` |
| E2 | HTML de 308 KB em `Training`, 290 KB em `Traces` e 154 KB em `Sessions`, para 50 linhas | tabela por tela no teste | Hipótese | de 3 a 5 vezes menor | tabela por tela, `navegador.*.lcp` |

## F. Worker

| Id | Achado | Evidência | Estado | Ganho esperado | Como medir |
|---|---|---|---|---|---|
| F1 | O worker procura trabalho a cada 1 s: um job espera em média meio segundo ou mais antes de começar | `workers/runner.py:272`, `:371`; cerca de 0,8 s no teste | Hipótese | quase zero com aviso do PostgreSQL (`LISTEN`/`NOTIFY`) | `worker.espera_para_comecar` |
| F2 | A partida do worker gasta boa parte do tempo importando bibliotecas | flame graph do worker no teste | Hipótese | menor | `processo-worker` |

## G. Menus

| Id | Achado | Evidência | Estado | Ganho esperado | Como medir |
|---|---|---|---|---|---|
| G1 | 23 itens numa lista, sem grupo | `app/(app)/layout.tsx:12` | Certo | 5 grupos, 19 itens | `make ui-map` |
| G2 | Oito assuntos espalhados ou repetidos em menus diferentes | [`proposta-de-menus.md`](proposta-de-menus.md) | Certo | cada assunto num lugar | tabela da proposta |

## H. Ligações entre telas

| Id | Achado | Evidência | Estado | Ganho esperado | Como medir |
|---|---|---|---|---|---|
| H1 | Dataset, sweep e modelo aparecem desligados na tela da run | `components/runs/ui.tsx:36`; `app/(app)/runs/[id]/page.tsx:168`, `:169`, `:173` | Certo | 3 ligações | percursos da proposta |
| H2 | 6 áreas sem saída e 5 sem entrada além do menu | [`mapa-de-telas.md`](mapa-de-telas.md) | Certo | 0 e 0 | `make ui-map` |
| H3 | 6 de 8 percursos comuns não têm caminho por link | [`proposta-de-menus.md`](proposta-de-menus.md) | Certo | 0 | percursos da proposta |

## I. Nomes e idioma

| Id | Achado | Evidência | Estado | Ganho esperado | Como medir |
|---|---|---|---|---|---|
| I1 | Trechos em português numa interface em inglês | `app/(app)/safety/page.tsx:52`; `components/gateway/gateway-dashboard.tsx:92`; `components/vectors/cluster-gap-list.tsx:141` | Certo | nenhum | busca no código da web |
| I2 | Nome no menu diferente do título da tela: `Training` e "Training Studio", `Models` e "Model & LoRA Registry", `Vector Space` e "Vector Space & Drift Observatory" | `page.tsx` de cada área | Certo | iguais | revisão das telas |
| I3 | `Datasets` e `Data Sets` são coisas diferentes com nomes quase iguais | `app/(app)/layout.tsx:18`, `:19` | Certo | nomes distintos | revisão das telas |

## Depois do antes

O flame graph do Mac pode derrubar hipóteses e mostrar vertentes que não estão aqui. As novas entram com o mesmo formato e ganham sua issue.
