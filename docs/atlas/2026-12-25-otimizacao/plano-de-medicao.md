# Otimização do MATRIX: plano de medição

Pedido do André (2026-12-25): "Após a finalização do escopo vamos criar um Flame graph do matrix buscando otimizar o sistema, catalogue os achados e crie um to do de cada vertente de melhora encontrada, faça um benchmark antes e depois, metrificando a melhora, análise tb questões como usabilidade e conectividade entre os componentes de modo que grupos claramente conectados não fiquem dispersos em menus desatrelados."

Este documento diz como medir. Os achados estão em [`catalogo-de-achados.md`](catalogo-de-achados.md), o mapa das telas em [`mapa-de-telas.md`](mapa-de-telas.md) e a proposta de menus em [`proposta-de-menus.md`](proposta-de-menus.md).

**Situação em 2026-12-26:** o antes está medido no Mac ([`medidas/`](medidas/LEIAME.md)) as melhorias entraram uma vertente por PR e o depois foi medido no mesmo dia (AND-156). O resultado por vertente está no [catálogo](catalogo-de-achados.md#antes-e-depois-por-vertente).

## 1. O comando do Mac

```bash
git switch main && git pull
make up                                                          # em outro terminal; espere a stack subir
docker compose -f deploy/compose.yaml stop web api worker        # ficam só o PostgreSQL e o ClickHouse
make perf-baseline
```

`make perf-baseline` mede o antes, repete a medição sem mudar nada e compara as duas. Depois das melhorias:

```bash
make perf LABEL=depois
make perf-compare A=antes B=depois
```

### O depois precisa das mesmas condições do antes

O antes foi medido com o Mac em uso por fora: Spotlight indexando e a VM do Docker ligada, carga inicial de 3,5. Para a comparação valer:

1. **Mesmo navegador:** `export MATRIX_CHROMIUM=<caminho do Chromium do Playwright, revisão 1255>`. Outra revisão muda os números de `navegador.*`. Se ela não estiver mais no cache, essas métricas ficam fora da comparação.
2. **Mesmas versões:** Python 3.14.9, Node 22.24.0 e as mesmas imagens do PostgreSQL e do ClickHouse.
3. **Mesma preparação:** na tomada, sem pouca energia, `ollama ps` vazio, web, api e worker do compose parados e os outros contêineres de apoio ligados.
4. **Carga inicial parecida:** esperar o Spotlight acalmar. Se a carga inicial passar de 4, anotar.
5. **O antes de novo, no mesmo dia:** com 64 clientes o ruído foi alto demais. Num worktree em `10239caf`, com as duas edições da ferramenta, medir só a carga alternando com o `main`: `make perf LABEL=antes-c64 PERF_ARGS="--flows carga --rounds 15 --no-profile"`, e o mesmo com `LABEL=depois-c64` no `main`.
6. **As leituras com mais dados:** `PERF_ARGS="--flows leituras --scale 4 --no-profile"` nos dois códigos (`LABEL=antes-x4` e `depois-x4`), para ver quanto as listas crescem com o volume.

Preparação da máquina, igual no antes e no depois: na tomada, sem modo de pouca energia, navegador e outros aplicativos fechados, Ollama sem modelo carregado (`ollama ps` vazio). O script segura o sono do Mac com `caffeinate`, avisa quando está na bateria e quando a máquina já começa ocupada, e confere antes de gastar tempo se faltam pacotes ou o Chromium do Playwright. Ele não instala nada.

Com o Ollama nativo, use no `stop` os mesmos arquivos do compose do `make up` (veja `docs/local.md`).

## 2. O que entra na medição

| Fluxo | O que faz | Métricas |
|---|---|---|
| Gravação | 4 000 traces de 8 spans por OTLP, 40 runs de 1 000 pontos, 2 datasets de 120 casos | spans/s, pontos/s, ms por caso |
| Leituras | 21 rotas que as telas usam, 30 vezes cada | p50 e p95 |
| Telas | 27 telas da web de produção, com a API real | tempo até o HTML inteiro (p50), JavaScript em KB gzip |
| Navegador | 10 telas no Chromium | primeira pintura, maior elemento, salto de layout, CPU de script e de layout, nós do DOM |
| Worker | uma fila pronta de drift e experimentos, depois jobs avulsos | ms por job, segundos até esvaziar a fila, espera para começar |
| SDK | spans e métricas em Python e TypeScript | µs por chamada |
| Carga | os 4 cenários do Ciclo 7 (`scripts/load_gateway_otlp.py`), com 1, 16 e 64 clientes | req/s, p50, p99, erros |
| Memória | API, worker e web no fim do fluxo; partida da API | MB, segundos |

Os modelos locais ficam de fora: o tempo do Ollama é do modelo, não do MATRIX, e esconderia o resto. `/vectors` também fica de fora, porque depende dele. O gateway é medido com o provedor falso, como na linha de base do Ciclo 7.

Os dados são os mesmos em toda rodada (semente fixa). Cada rodada começa de bancos vazios e processos novos.

## 3. Bancos

Só o banco `matrix_perf`, no PostgreSQL e no ClickHouse do compose, criado e apagado pelo script. Ele recusa outro nome e recusa banco fora desta máquina. Os dados do dia a dia (`matrix`) não são lidos nem escritos.

## 4. Como sai o flame graph

A passada de perfil é separada das rodadas. Nenhum tempo dela entra no antes e depois.

| Parte | Como | Saída em `medidas/<rótulo>/flame/` |
|---|---|---|
| API e gateway | amostrador próprio no processo (`scripts/perf/flame.py`), um gráfico por fase | `gravacao`, `leituras`, `telas`, `worker`, `carga-*` |
| Worker | o mesmo amostrador | `processo-worker` |
| Web no servidor | `node --cpu-prof` | `web` |
| Web no navegador | perfil do Chromium | `navegador` |
| Tudo junto | soma por componente, em ms | `matrix` |
| Bancos | contagem, total e maior tempo de cada comando, com a fase | tabela em `resultado.md` |

Os HTML abrem sem internet, com zoom e busca. A comparação gera também o gráfico da diferença: vermelho é o que passou a pesar mais, azul o que passou a pesar menos.

**Por que um amostrador próprio.** `py-spy` e `austin` pedem `sudo` no macOS e não são dependências do projeto. O nosso usa só a biblioteca padrão e funciona no Python 3.14. Limites: vê funções Python, não o que acontece dentro de uma biblioteca em C (aparece como tempo da função que chamou); vê o tempo esperado pelo banco, não o que o banco faz por dentro.

**Opcionais, não instalados.** Se um achado cair dentro de código nativo, há dois caminhos: `sample <pid>`, que já vem no macOS, ou `py-spy`, que o André precisaria autorizar e instalar no Mac.

## 5. Quando uma melhora conta

- 5 rodadas por lado. O número de cada métrica é a mediana; o ruído é a faixa entre a menor e a maior rodada.
- **Melhorou** ou **piorou** só quando as faixas dos dois lados não se tocam **e** a mediana muda 5 % ou mais. O resto sai como "dentro do ruído". Com menos de 3 rodadas de um lado, o veredito é "rodadas insuficientes".
- São mais de 200 métricas, e com 5 rodadas por lado duas faixas iguais se separam por acaso em cerca de 0,8 % das vezes. Uma ou duas "melhoras" soltas podem ser sorte: conta o que se repete em métricas vizinhas. É para isso que serve a medição `antes-bis`: a métrica que "muda" sem nada ter mudado não serve de prova.
- A comparação sai como **não comparável** se mudarem a máquina, a memória, o Python, o Node, os bancos, a escala ou a versão da ferramenta.
- Só vale a medição completa no Mac com os bancos do compose. Qualquer outra sai marcada como teste da ferramenta.

## 6. Ciclo de cada melhoria

1. Escolher no catálogo o achado com maior peso medido no antes.
2. Fazer a mudança num PR só dela, com os testes de sempre.
3. Medir o fluxo afetado antes e depois, por exemplo `make perf LABEL=regras-depois PERF_ARGS="--flows leituras,carga"`, e colar a tabela no PR.
4. Sem melhora fora do ruído, o PR não entra, e o achado fica no catálogo como descartado, com o número. Quando o Mac não está livre, o PR entra com a medição da nuvem e o depois confirma: o que não melhorar no Mac é explicado ou desfeito.
5. No fim, `make perf LABEL=depois` completo e a comparação com o antes.

Uma melhora numa parte não pode piorar outra: qualquer "piorou" na comparação completa é explicado ou desfeito.

## 7. Usabilidade e ligações

Não há flame graph para menu. O antes e depois usa `make ui-map`, que lê o código da web, mais uma contagem de cliques:

| Medida | Antes | Alvo | Depois |
|---|---:|---:|---:|
| Itens numa lista só, sem grupo | 23 | 0 (Overview e 5 grupos) | 0 |
| Itens no menu | 23 | 19 | 19 |
| Ligações entre áreas diferentes | 37 | acompanhar: juntar telas também diminui este número | 59 |
| Áreas sem saída para outra área | 6 | 0 | 0 |
| Áreas a que só se chega pelo menu | 5 | 0 | 0 |
| Ligações desenhadas mas desligadas na tela de uma run | 3 | 0 | 0 |
| Percursos comuns sem caminho por link (de 8) | 6 | 0 | 0 |

As cinco primeiras linhas saem do `make ui-map` no Mac. As duas últimas foram conferidas no código e nos testes de clique. Os 8 percursos estão na [proposta](proposta-de-menus.md).

## 8. O que já foi provado da ferramenta

Uma rodada curta passa na nuvem com SQLite, e o CI roda duas rodadas curtas com PostgreSQL, ClickHouse e Chromium reais, mais a comparação. Esses números não valem como antes.
