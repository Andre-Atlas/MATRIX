# Prova do `make start`/`make stop` e do perfil leve (Mac, 26 e 27/12/2026)

MacBook Pro M5 Pro, 24 GB, Docker Desktop (VM de 15 CPUs e 7,7 GiB), na tomada, `ollama ps` vazio, `MATRIX_OLLAMA=native`. Só leitura de dados: nenhum volume, imagem ou dado foi apagado, e o `deploy/.env` não foi editado. Os opcionais (Prometheus, RustFS, backup-status) ficam desligados depois de cada `make stop` e foram religados no fim. O `top` mostra a memória do processo `com.apple.Virtualization.VirtualMachine`.

## `make start` e `make stop`

- `make stop` desliga tudo, e a VM parou sozinha: com 7 min a VM já não existia; nas duas medições "do zero" ela parou em cerca de 330 s (5,5 min), sem nada segurando.
- Tempos que o `make start` imprimiu: 21 s (VM parada), 19 s (logo depois de um `make stop`), 14 s (depois de perf, padrão), 14 s (perfil leve, 1,5 GiB), 21 s (padrão, VM parada), 11 s (leve, VM parada), 9 s (leve, depois do perf), 21 s (volta ao padrão).

## Memória (antes de o limite subir para 3 GB, perfil leve com 1,5 GiB)

| Medida | VM | Memória livre | ClickHouse (5 amostras) |
|---|---:|---:|---|
| Ligado, com opcionais | 8 250 MB | 78 % | 1,82 a 1,85 GiB, 806 PIDs |
| Parado há 7 min | VM parada | 83 % | desligado |
| Padrão, 3 min depois do `make start` | 7 954 MB | 83 % | 1,72 a 1,84 GiB, 801 PIDs |
| Leve (1,5 GiB), logo depois do `make start` | não medida | não medida | 445 MiB de 1,5 GiB, 138 PIDs |

O `make perf` do perfil leve com 1,5 GiB falhou na rodada 3 de 5: a API respondeu 503 em `/v1/traces` e o log do ClickHouse tinha `Code: 241, Memory limit (total) exceeded: would use 1.43 GiB` em merges de fundo. Sem OOM e sem reinício do contêiner. Por isso o limite subiu para 3 GB.

## Memória com o limite de 3 GB, desde o zero (VM parada, `make start`, 5 min sem mexer)

| Medida | VM | Memória livre | ClickHouse (5 amostras) | CPU do ClickHouse | PIDs |
|---|---:|---:|---|---|---:|
| 3. Padrão, 5 min | 3 940 MB | 84 % | 1,49 a 1,56 GiB (de 7,75 GiB) | 2,0 % a 7,0 % | 709 |
| 4. Leve, 5 min | 2 972 MB | 83 % | 849 MiB (de 3 GiB, limite 3 221 225 472 bytes) | 1,5 % a 3,2 % | 150 |
| 5. Leve, 3 min depois do `perf` e de `make start` | 5 364 MB | 84 % | 1,057 GiB (de 3 GiB) | 1,6 % a 1,8 % | 198 |

- **Linhas "Memory limit" no log do ClickHouse** desde o passo 4 (inclui todo o `perf`): 0. Sem OOM, sem reinício.
- O `perf` do perfil leve com 3 GB terminou sem erro: 5 rodadas, `gravacao,leituras,telas,carga`, `--no-profile --skip-build`.
- No fim, `MATRIX_LIGHT` desligado, `make start`, opcionais religados, `http://localhost:3000` abre (307 para o login) e o ClickHouse voltou sem limite (`Memory` = 0).

## Desempenho: `perfil-padrao` contra `perfil-leve` (`perfil-padrao-contra-perfil-leve/comparacao.md`)

141 dentro do ruído, **9 melhoraram, 0 pioraram**. Erros de carga: 0 nos dois. As 9 melhoras são todas leituras e telas de 5 % a 10 %, perto do limite do critério: `leitura.auth-me.p95` 5,0 → 4,5 ms (+9,7 %, ruído 18 % / 33 %), `leitura.run-metricas.p50` 11,5 → 10,7 ms (+7,1 %), `leitura.sessao.p50` 25,7 → 24,1 ms (+6,3 %), `leitura.traces.p50` 27,2 → 25,6 ms (+5,9 %), `leitura.runs.p50` 13,3 → 12,5 ms (+5,8 %), `leitura.visao-geral.p50` 23,2 → 21,9 ms (+5,7 %), `leitura.sessoes.p50` 18,5 → 17,5 ms (+5,4 %), `tela.session.p50` 28,4 → 26,4 ms (+6,8 %), `tela.runs.p50` 15,9 → 15,0 ms (+5,7 %). Gravação e carga ficaram iguais dentro do ruído: OTLP 16 871 → 17 569 spans/s, métricas 13 387 → 13 429 pontos/s, chat com 64 clientes 785 → 790 req/s, OTLP com 64 clientes 454 → 453 req/s.

## Ressalvas

- O `perfil-padrao` foi medido no commit `7b2a699` e o `perfil-leve` em `6b46a6d`; a diferença entre os dois são só arquivos do perfil leve, CI e docs (o código do MATRIX é o mesmo).
- O `perfil-padrao` e o `perfil-leve` foram medidos em momentos diferentes, com 5 rodadas cada e a mesma ferramenta.
- Em todas as medidas "ligado" os opcionais estavam desligados, menos na primeira linha da primeira tabela.
