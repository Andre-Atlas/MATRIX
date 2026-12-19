# T3 (AND-81) — motores ao vivo: job `engines` e resíduo do V3

## Job `engines` do CI

Disparado em 2026-12-19 por `workflow_dispatch` no `main` (fccf5bb), com o OK do André no chat. Execução [50478030979](https://github.com/Andre-Atlas/MATRIX/actions/runs/50478030979), conclusão **success** em todos os jobs (`engines`, `server`, `server-s3`, `migrations` em SQLite e PostgreSQL, `web`, `sdk`, `deploy`).

O job `engines` rodou em 5 min 27 s: sobe PostgreSQL, ClickHouse e Ollama, baixa os modelos locais de CPU, constrói a imagem do Inspect e roda os testes reais de motores, vetores, sandbox Inspect, gateway ao vivo, segurança real e juiz ao vivo: **177 passaram, 0 pulados, `check_skips --strict-local` com 0 inesperados**. Era a primeira vez que esse job rodava; não houve falha a registrar como issue.

## Testes `engines` no Mac

Os mesmos testes ao vivo rodaram no Mac dentro do `make verify-local` da V1 ([v1-relatorio.md](v1-relatorio.md)): 2996 passaram, 2 pulados permitidos, 0 inesperados, com Ollama, Docker, PostgreSQL, ClickHouse e RustFS reais.

## Resíduo do V3: OpenMP em processo de produção no Mac

O conflito (duas runtimes OpenMP: libomp do Homebrew no xgboost/lightgbm, libomp embutido no sklearn) foi contornado no V3 com `OMP_NUM_THREADS=1` no `conftest.py` do SDK, só no darwin. Nesta fase:

- **O servidor não importa xgboost nem lightgbm.** Só o SDK (extras de ML) os usa, então o processo de produção do servidor não tem os três juntos.
- Uma sonda no Mac (sklearn `RandomForest` com `n_jobs=4`, xgboost, lightgbm e xgboost de novo, no mesmo processo, em 3 execuções) terminou sem falha, com e sem `OMP_NUM_THREADS=1`. O travamento não reproduziu nesta máquina e nesta ordem de importação.
- **Decisão: documentar, não contornar no código.** `docs/local.md` (PR da V1) diz que o conflito não reproduziu na sonda e que quem rodar os três no mesmo processo e travar deve exportar `OMP_NUM_THREADS=1`. O contorno no `conftest.py` do SDK continua como está.

O que não foi verificado: a sonda é pequena (dados sintéticos, 2000 linhas) e não prova que o conflito nunca aparece; só que ele não apareceu aqui.
