# Catálogo de achados

Medido no Mac em 2026-12-26, no `main` em `10239caf`, com 5 rodadas, flame graph e uma repetição sem mudar nada ([`medidas/`](medidas/LEIAME.md)). As vertentes estão em ordem de peso medido, e cada uma tem sua issue no Linear.

- **Medido:** o número é do Mac.
- **Descartado:** era hipótese, e o número do Mac mostrou que não pesa.
- **Resolvido:** o depois no Mac confirma o ganho, com o número ao lado.
- **Adiado:** existe, mas não compensa agora; o motivo está ao lado.

Uma melhora só conta quando as faixas do antes e do depois não se tocam, a mediana muda 5 % ou mais e a métrica está fora da lista de instáveis. Os ganhos medidos na nuvem servem para escolher o caminho; o que vale é a comparação no Mac (AND-156).

**Fechado em 2026-12-26**, com o depois medido no Mac em `dd42f8a`: 49 métricas melhoraram, 153 ficaram no ruído e 17 saíram como piores. A carga foi repetida depois de corrigir o gerador (#167). As 17 estão explicadas em [O que saiu como pior](#o-que-saiu-como-pior).

## Antes e depois por vertente

Medianas no Mac. O ruído é a faixa entre a menor e a maior rodada, antes / depois. As linhas com número de clientes vêm da carga repetida com o gerador corrigido (bloco 2 de 3; os três blocos ficam a menos de 3 % um do outro em req/s).

| Ordem | Vertente | Issue | PR | Medida | Antes | Depois | Ganho | Ruído |
|---:|---|---|---|---|---:|---:|---:|---:|
| 1 | A. Gateway sob carga | AND-147 | #156 | chat com 1 cliente | 205 req/s | 342 req/s | +67 % | 9 % / 2 % |
| | | | | chat com 16 clientes | 465 req/s | 866 req/s | +86 % | 2 % / 1 % |
| | | | | chat com 64 clientes | 449 req/s | 753 req/s | +68 % | 2 % / 1 % |
| | | | | p99 do chat com 64 clientes | 234 ms | 143 ms | -39 % | 5 % / 4 % |
| 2 | B. Gravação | AND-148 | #157 | spans por segundo | 7 889 | 17 872 | +127 % | 24 % / 9 % |
| | | | | pontos de métrica por segundo | 3 514 | 13 962 | +297 % | 4 % / 4 % |
| | | | | envios de traces, 16 clientes | 74 req/s | 234 req/s | +214 % | 2 % / 3 % |
| | | | | envios de traces, 64 clientes | 172 req/s | 451 req/s | +163 % | 3 % / 2 % |
| 3 | J. Primeira pintura | AND-157 | #158 | conteúdo de `Overview` | 336 ms | 60 ms | -82 % | 1 % / 27 % |
| | | | | conteúdo de `Traces` | 352 ms | 100 ms | -72 % | 0 % / 8 % |
| 4 | F. Worker | AND-152 | #160 | espera para uma tarefa começar | 473 ms | 24 ms | -95 % | 3 % / 32 % |
| 5 | D. Chamadas por tela | AND-150 | #159 | HTML de `Training` | 75,0 ms | 46,0 ms | -39 % | 5 % / 1 % |
| | | | | chamadas de `Training` à API | 21 | 9 | -57 % | contagem |
| 6 | C. Leituras do banco | AND-149 | #161 | abrir uma sessão | 45,8 ms | 25,9 ms | -43 % | 5 % / 2 % |
| | | | | dados de `Overview` | 37,5 ms | 22,9 ms | -39 % | 7 % / 6 % |
| | | | | abrir uma sessão, 4 vezes mais dados | 86,7 ms | 32,4 ms | -63 % | 1 % / 2 % |
| 7 | E. Peso das telas | AND-151 | #163 | JavaScript de `Models` | 265 KB | 212 KB | -20 % | 0 % / 0 % |
| | | | | JavaScript de um trace | 251 KB | 199 KB | -21 % | 0 % / 0 % |
| | | | | JavaScript de `Lineage` | 247 KB | 192 KB | -22 % | 0 % / 0 % |

## A. Gateway sob carga

| Id | Achado | Número do Mac | Estado |
|---|---|---|---|
| A1 | A vazão para de crescer em 16 clientes: 213 req/s com 1, 457 com 16, 442 com 64 | `carga.chat-miss` | Resolvido: 342, 866 e 753 req/s |
| A2 | Todas as chamadas do projeto disputam a mesma linha da janela de limite. Com 16 clientes, a entrada espera 13,2 ms e o acerto 8,4 ms, de 31 ms por chamada | tabela de comandos, `gateway_rate_windows` | Resolvido: 0,9 ms cada um |
| A3 | A resposta que vem do cache custa o mesmo que a que não vem: 464 contra 457 req/s com 16 clientes. O tempo está nas escritas, não no modelo | `carga.chat-hit`, `carga.chat-miss` | As escritas ficaram mais baratas e as duas subiram juntas: 909 e 866 req/s. O cache continua poupando o modelo, não o MATRIX |
| A4 | 42,5 % do tempo das threads é espera por uma conexão livre do banco, consequência da fila da linha | flame graph `carga-*` | Resolvido com A2 |
| A5 | Um terço da CPU monta comandos do ORM que são sempre iguais; 15 % procura a rota entre todas as da API | flame graph `carga-*` | Resolvido no PR #156: comandos montados uma vez, rotas do gateway na frente |
| A6 | O trace automático custa de 7 a 10 % da vazão com 16 clientes | medição do Ciclo 10 (PR #138) | Fica como está: é o custo de ter o trace |

## B. Gravação de traces e métricas

| Id | Achado | Número do Mac | Estado |
|---|---|---|---|
| B1 | Cada envio espera o ClickHouse juntar e gravar o lote: p50 de 66 ms com 1 cliente, 219 com 16, 431 com 64. Nos runs, 3 514 pontos/s, com 160 gravações de 62 ms | `carga.otlp`, `gravacao.metricas` | Resolvido: 16, 68 e 136 ms; 13 962 pontos/s |
| B2 | As regras do projeto são lidas a cada envio, em três idas ao banco, mesmo sem regra nenhuma | tabela de comandos | Resolvido no PR #157 |
| B3 | Converter cada span para JSON | 0,57 % da CPU da gravação | Descartado |

A fila de gravação (`MATRIX_OTLP_QUEUE`) resolveria B1 de outro jeito, mas ela responde antes de gravar. Ligar ou não é decisão do André e continua desligada; o que foi feito aqui não muda a garantia de que a resposta só sai com o dado gravado.

## J. Primeira pintura (vertente nova, apareceu na medição)

| Id | Achado | Número do Mac | Estado |
|---|---|---|---|
| J1 | `Overview` e `Traces` pintam um esqueleto em 44 ms e só mostram o conteúdo em 336 e 352 ms, embora o HTML inteiro esteja pronto em 30 e 35 ms. O React segura na tela por 300 ms um esqueleto que já apareceu | `navegador.overview.lcp`, `navegador.traces.lcp` (ruído de 1,2 % e 0 %) | Resolvido: 60 e 100 ms |

As sessões e as cinco telas de configurações usam o mesmo desenho e foram junto, embora não estejam entre as 10 telas medidas no navegador.

## F. Worker

| Id | Achado | Número do Mac | Estado |
|---|---|---|---|
| F1 | O worker olha a fila uma vez por segundo, e cada tarefa espera em média 473 ms para começar | `worker.espera_para_comecar.media` (ruído de 3,4 %) | Resolvido: 24 ms |
| F2 | A partida do worker gasta boa parte do tempo importando bibliotecas | flame graph `processo-worker` | Medido, peso baixo: acontece uma vez por partida, não por tarefa |

## D. Chamadas e tempo por tela

| Id | Achado | Número do Mac | Estado |
|---|---|---|---|
| D1 | `Training` faz 21 chamadas à API: 12 pedem os relatórios de uma run cada. São 551 ms somados, 52 comandos no banco e 75 ms até o HTML | `tela.training.p50` (ruído de 4,5 %), tabela por tela | Resolvido: 9 chamadas, 46 ms |
| D2 | `Annotations` faz 7 chamadas em 13,7 ms, e `AI Gateway` 5 em 9,5 ms | `tela.annotations`, `tela.gateway` | Medido, peso baixo: fica como está |
| D3 | `Benchmarks` lento por conferir os motores a cada visita | 9 ms | Descartado: era efeito da máquina da nuvem |

## C. Leituras do banco

| Id | Achado | Número do Mac | Estado |
|---|---|---|---|
| C1 | Abrir uma sessão agrega os traces de todas as sessões do projeto, em duas consultas seguidas: 41 dos 46 ms | `leitura.sessao.p50` (ruído de 4,5 %) | Resolvido: 25,9 ms; com 4 vezes mais dados, 86,7 viraram 32,4 |
| C2 | `Overview` faz duas consultas seguidas ao ClickHouse: 35 dos 38 ms | `leitura.visao-geral.p50` (ruído de 7,2 %) | Resolvido: 22,9 ms |
| C3 | As listas de traces (28 ms) e de sessões (19 ms) agregam o projeto inteiro antes de cortar a página | `leitura.traces.p50`, `leitura.sessoes.p50` | Adiado: com 4 vezes mais dados as listas vão a 44 e 40 ms, iguais no antes e no depois. Crescem menos que o volume e continuam rápidas para o uso pessoal |
| C4 | Toda chamada confere a sessão e o papel com 2 comandos | `leitura.auth-me.p50`, 3,7 ms no total | Medido, peso baixo: fica como está |

## E. Peso das telas

| Id | Achado | Número do Mac | Estado |
|---|---|---|---|
| E1 | Toda tela carrega pelo menos 180 KB de JavaScript comprimido; `Models` 265, um trace 251, `Lineage` 247 | `tela.*.js` (ruído de 0 %) | Resolvido nas três telas: 212, 199 e 192 KB. Os 180 KB comuns a todas ficam como estão |
| E2 | HTML de 383 KB em `Training`, 321 num dataset, 290 em `Traces`, 155 em `Sessions` e 120 em `Runs` | tabela por tela | Medido, peso baixo: é texto que se repete e chega comprimido cerca de 10 vezes menor (118 KB viram 11 em `Traces`, na nuvem). Fica como está |

O excesso de E1 nas três telas era a biblioteca de grafos, carregada mesmo sem grafo aberto. O PR #163 passou a buscá-la só quando há grafo na tela.

O tempo de script e de layout no navegador ficou entre 4 e 10 ms por tela e com muito ruído. Nesta máquina o peso custa pouco tempo; por isso a vertente é a última.

## G. Menus

| Id | Achado | Evidência | Estado | Ganho esperado | Como medir |
|---|---|---|---|---|---|
| G1 | 23 itens numa lista, sem grupo | `app/(app)/layout.tsx:12` | Resolvido (AND-153) | 5 grupos, 19 itens: medido 19 | `make ui-map` |
| G2 | Oito assuntos espalhados ou repetidos em menus diferentes | [`proposta-de-menus.md`](proposta-de-menus.md) | Resolvido (AND-153) | cada assunto num lugar | tabela da proposta |

## H. Ligações entre telas

| Id | Achado | Evidência | Estado | Ganho esperado | Como medir |
|---|---|---|---|---|---|
| H1 | Dataset, sweep e modelo aparecem desligados na tela da run | `components/runs/ui.tsx:36`; `app/(app)/runs/[id]/page.tsx:168`, `:169`, `:173` | Resolvido (AND-154) | 3 ligações | percursos da proposta |
| H2 | 6 áreas sem saída e 5 sem entrada além do menu | [`mapa-de-telas.md`](mapa-de-telas.md) | Resolvido (AND-154) | 0 e 0: medido 0 e 0, com 59 ligações entre áreas em vez de 37 | `make ui-map` |
| H3 | 6 de 8 percursos comuns não têm caminho por link | [`proposta-de-menus.md`](proposta-de-menus.md) | Resolvido (AND-154) | 0 | percursos da proposta |

## I. Nomes e idioma

| Id | Achado | Evidência | Estado | Ganho esperado | Como medir |
|---|---|---|---|---|---|
| I1 | Trechos em português numa interface em inglês | `app/(app)/safety/page.tsx:52`; `components/gateway/gateway-dashboard.tsx:92`; `components/vectors/cluster-gap-list.tsx:141` | Resolvido (AND-155) | nenhum | busca no código da web |
| I2 | Nome no menu diferente do título da tela: `Training` e "Training Studio", `Models` e "Model & LoRA Registry", `Vector Space` e "Vector Space & Drift Observatory" | `page.tsx` de cada área | Resolvido (AND-155) | iguais | revisão das telas |
| I3 | `Datasets` e `Data Sets` são coisas diferentes com nomes quase iguais | `app/(app)/layout.tsx:18`, `:19` | Resolvido (AND-155) | nomes distintos | revisão das telas |

## O que saiu como pior

| Métrica | Antes | Depois | Explicação |
|---|---:|---:|---|
| 10 métricas de `carga.*` com 16 e 64 clientes | até 448 req/s, p99 de 91 a 511 ms | até 197 req/s, p99 de 141 a 2 040 ms | Defeito do gerador de carga, não do MATRIX. Os clientes simulados dividiam um pool do httpx, que olha todas as conexões paradas a cada pedido; com o servidor mais rápido, ele não dava conta. Com uma conexão por cliente (#167), as mesmas métricas melhoram de 36 a 166 % nos três blocos, sem erro e sem rodada lenta |
| `navegador.traces.fcp` e `navegador.overview.fcp` | 44 e 44 ms | 100 e 60 ms | De propósito. O primeiro traço na tela era o esqueleto vazio; agora ele já vem com o conteúdo, que chega 252 e 276 ms antes |
| `navegador.lineage.fcp` e `navegador.lineage.lcp` | 36 ms | 44 ms | A medida anda em degraus de 4 ms e o antes já variava 33 %. A tela baixa 55 KB a menos. Não serve de prova |
| `navegador.experiments.dom` | 84 nós | 94 nós | As ligações novas entre as telas |
| `tela.run.p50` | 12,9 ms | 13,7 ms | Uma chamada a mais, a que busca o dataset, o sweep e o modelo ligados à run. Custa 0,8 ms |
| `carga.chat-miss.c1.p99` | 10,3 ms | 10,9 ms | Diferença de 0,6 ms. Na carga repetida, saiu como pior em um bloco e no ruído nos outros dois |

## Como as medidas instáveis foram tratadas

59 das 219 métricas variaram 25 % ou mais sem nada ter mudado. A lista completa está em [`medidas/LEIAME.md`](medidas/LEIAME.md). Nenhuma foi usada sozinha como prova de ganho.

| Onde | Por quê | Como ficou |
|---|---|---|
| A, com 64 clientes (`carga.*.c64`) | uma ou duas rodadas em cinco travaram: o p99 variou 677 % | só a carga, 15 rodadas de cada lado, alternando os códigos, com o gerador corrigido: ruído de até 5 % em req/s |
| A, com 1 cliente em streaming | variou 40 % na repetição | junto com a anterior: ruído de até 10 % |
| B, spans por segundo e tempo por caso de dataset | 24 e 46 % | usar `carga.otlp` como prova; as duas ficam só de acompanhamento |
| C3 | uma escala só, não mostra o crescimento | leituras com `--scale 4` nos dois códigos: sem mudança nas listas, ganho na sessão e no `Overview` |
| C, rotas de 2 a 4 ms | a variação é maior que o tempo | não valem como prova; não há trabalho nelas |
| E, script e layout no navegador | menos de 10 ms, com variação de até 1 160 % | usar os KB, que não variam |
| F, `worker.drift.ms` | 38 % na repetição | usar a espera para começar |
