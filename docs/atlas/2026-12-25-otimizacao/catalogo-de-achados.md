# Catálogo de achados

Medido no Mac em 2026-12-26, no `main` em `10239caf`, com 5 rodadas, flame graph e uma repetição sem mudar nada ([`medidas/`](medidas/LEIAME.md)). As vertentes estão em ordem de peso medido, e cada uma tem sua issue no Linear.

- **Medido:** o número é do Mac.
- **Descartado:** era hipótese, e o número do Mac mostrou que não pesa.
- **Medir melhor:** o número do Mac tem ruído de 25 % ou mais; não serve de prova. A seção "O que precisa de medição melhor" diz como resolver.
- **Certo:** defeito de uso visível no código, não depende de medição.

Uma melhora só conta quando as faixas do antes e do depois não se tocam, a mediana muda 5 % ou mais e a métrica está fora da lista de instáveis. Os ganhos medidos na nuvem servem para escolher o caminho; o que vale é a comparação no Mac (AND-156).

## Ordem de trabalho

| Ordem | Vertente | Issue | Peso medido no Mac | O que foi feito |
|---:|---|---|---|---|
| 1 | A. Gateway sob carga | AND-147 | teto de 457 req/s com 16 clientes; 31 ms por chamada, 21,6 deles na fila de uma linha do banco | PR #156 |
| 2 | B. Gravação de traces e métricas | AND-148 | 219 ms por envio com 16 clientes; 79 % do tempo da API gravando | PR #157 |
| 3 | J. Primeira pintura | AND-157 | 336 e 352 ms até o conteúdo de `Overview` e `Traces`, com os dados prontos em menos de 40 | PR #158 |
| 4 | F. Worker | AND-152 | 473 ms parados antes de cada tarefa | PR #160 |
| 5 | D. Chamadas por tela | AND-150 | `Training` com 21 chamadas, 551 ms somados | PR #159 |
| 6 | C. Leituras do banco | AND-149 | sessão em 46 ms, `Overview` em 38 | PR #161 |
| 7 | E. Peso das telas | AND-151 | 180 KB em toda tela, 265 em `Models`; HTML de até 383 KB | PR #163 |

## A. Gateway sob carga

| Id | Achado | Número do Mac | Estado |
|---|---|---|---|
| A1 | A vazão para de crescer em 16 clientes: 213 req/s com 1, 457 com 16, 442 com 64 | `carga.chat-miss` | Medido (o de 64, medir melhor) |
| A2 | Todas as chamadas do projeto disputam a mesma linha da janela de limite. Com 16 clientes, a entrada espera 13,2 ms e o acerto 8,4 ms, de 31 ms por chamada | tabela de comandos, `gateway_rate_windows` | Medido, maior peso de todos |
| A3 | A resposta que vem do cache custa o mesmo que a que não vem: 464 contra 457 req/s com 16 clientes. O tempo está nas escritas, não no modelo | `carga.chat-hit`, `carga.chat-miss` | Medido |
| A4 | 42,5 % do tempo das threads é espera por uma conexão livre do banco, consequência da fila da linha | flame graph `carga-*` | Medido |
| A5 | Um terço da CPU monta comandos do ORM que são sempre iguais; 15 % procura a rota entre todas as da API | flame graph `carga-*` | Medido |
| A6 | O trace automático custa de 7 a 10 % da vazão com 16 clientes | medição do Ciclo 10 (PR #138) | Medido |

Na nuvem, o PR #156 levou 16 clientes de 133 para 239 req/s e o p99 de 309 para 105 ms.

## B. Gravação de traces e métricas

| Id | Achado | Número do Mac | Estado |
|---|---|---|---|
| B1 | Cada envio espera o ClickHouse juntar e gravar o lote: p50 de 66 ms com 1 cliente, 219 com 16, 431 com 64. Nos runs, 3 514 pontos/s, com 160 gravações de 62 ms | `carga.otlp`, `gravacao.metricas` | Medido |
| B2 | As regras do projeto são lidas a cada envio, em três idas ao banco, mesmo sem regra nenhuma | tabela de comandos | Medido |
| B3 | Converter cada span para JSON | 0,57 % da CPU da gravação | Descartado |

A fila de gravação (`MATRIX_OTLP_QUEUE`) resolveria B1 de outro jeito, mas ela responde antes de gravar. Ligar ou não é decisão do André e continua desligada; o que foi feito aqui não muda a garantia de que a resposta só sai com o dado gravado.

## J. Primeira pintura (vertente nova, apareceu na medição)

| Id | Achado | Número do Mac | Estado |
|---|---|---|---|
| J1 | `Overview` e `Traces` pintam um esqueleto em 44 ms e só mostram o conteúdo em 336 e 352 ms, embora o HTML inteiro esteja pronto em 30 e 35 ms. O React segura na tela por 300 ms um esqueleto que já apareceu | `navegador.overview.lcp`, `navegador.traces.lcp` (ruído de 1,2 % e 0 %) | Medido |

As sessões e as cinco telas de configurações usam o mesmo desenho e foram junto, embora não estejam entre as 10 telas medidas no navegador.

## F. Worker

| Id | Achado | Número do Mac | Estado |
|---|---|---|---|
| F1 | O worker olha a fila uma vez por segundo, e cada tarefa espera em média 473 ms para começar | `worker.espera_para_comecar.media` (ruído de 3,4 %) | Medido |
| F2 | A partida do worker gasta boa parte do tempo importando bibliotecas | flame graph `processo-worker` | Medido, peso baixo: acontece uma vez por partida, não por tarefa |

Na nuvem, o PR #160 levou a espera de 498 para 14 ms.

## D. Chamadas e tempo por tela

| Id | Achado | Número do Mac | Estado |
|---|---|---|---|
| D1 | `Training` faz 21 chamadas à API: 12 pedem os relatórios de uma run cada. São 551 ms somados, 52 comandos no banco e 75 ms até o HTML | `tela.training.p50` (ruído de 4,5 %), tabela por tela | Medido |
| D2 | `Annotations` faz 7 chamadas em 13,7 ms, e `AI Gateway` 5 em 9,5 ms | `tela.annotations`, `tela.gateway` | Medido, peso baixo: fica como está |
| D3 | `Benchmarks` lento por conferir os motores a cada visita | 9 ms | Descartado: era efeito da máquina da nuvem |

## C. Leituras do banco

| Id | Achado | Número do Mac | Estado |
|---|---|---|---|
| C1 | Abrir uma sessão agrega os traces de todas as sessões do projeto, em duas consultas seguidas: 41 dos 46 ms | `leitura.sessao.p50` (ruído de 4,5 %) | Medido |
| C2 | `Overview` faz duas consultas seguidas ao ClickHouse: 35 dos 38 ms | `leitura.visao-geral.p50` (ruído de 7,2 %) | Medido |
| C3 | As listas de traces (28 ms) e de sessões (19 ms) agregam o projeto inteiro antes de cortar a página | `leitura.traces.p50`, `leitura.sessoes.p50` | Medido nesta escala; quanto cresce com o volume, medir melhor |
| C4 | Toda chamada confere a sessão e o papel com 2 comandos | `leitura.auth-me.p50`, 3,7 ms no total | Medido, peso baixo: fica como está |

## E. Peso das telas

| Id | Achado | Número do Mac | Estado |
|---|---|---|---|
| E1 | Toda tela carrega pelo menos 180 KB de JavaScript comprimido; `Models` 265, um trace 251, `Lineage` 247 | `tela.*.js` (ruído de 0 %) | Medido |
| E2 | HTML de 383 KB em `Training`, 321 num dataset, 290 em `Traces`, 155 em `Sessions` e 120 em `Runs` | tabela por tela | Medido, peso baixo: é texto que se repete e chega comprimido cerca de 10 vezes menor (118 KB viram 11 em `Traces`, na nuvem). Fica como está |

O excesso de E1 nas três telas era a biblioteca de grafos, carregada mesmo sem grafo aberto. Com o PR #163, `Models` cai para 211 KB, o trace para 198 e `Lineage` para 192.

O tempo de script e de layout no navegador ficou entre 4 e 10 ms por tela e com muito ruído. Nesta máquina o peso custa pouco tempo; por isso a vertente é a última.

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

## O que precisa de medição melhor

59 das 219 métricas variaram 25 % ou mais sem nada ter mudado. A lista completa está em [`medidas/LEIAME.md`](medidas/LEIAME.md).

| Onde | Por quê | Como medir |
|---|---|---|
| A, com 64 clientes (`carga.*.c64`) | uma ou duas rodadas em cinco travaram: o p99 variou 677 % | só a carga, 15 rodadas de cada lado, alternando o código de antes e o de depois na mesma hora, com o Spotlight parado |
| A, com 1 cliente em streaming | variou 40 % na repetição | junto com a anterior |
| B, spans por segundo e tempo por caso de dataset | 24 e 46 % | usar `carga.otlp` como prova; as duas ficam só de acompanhamento |
| C3 | uma escala só, não mostra o crescimento | leituras com `--scale 4` nos dois códigos |
| C, rotas de 2 a 4 ms | a variação é maior que o tempo | não valem como prova; não há trabalho nelas |
| E, script e layout no navegador | menos de 10 ms, com variação de até 1 160 % | usar os KB, que não variam |
| F, `worker.drift.ms` | 38 % na repetição | usar a espera para começar |
