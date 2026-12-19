# W1 · Tela de operação (AND-98)

Fase W1 do Ciclo 7. Tela **Operations** na web, só para `admin` e `owner` do projeto ativo, com o estado do servidor inteiro (os números não trazem projeto, chave nem modelo).

## O que a tela mostra

- **Saúde:** `/ready` da API (banco e ClickHouse), se o `/metrics` do worker responde, há quanto tempo cada processo está de pé, requisições em andamento, vagas ocupadas.
- **Fila:** jobs `queued`, `running` e `scheduled`, a espera do job mais antigo (aviso a partir de 5 min, problema a partir de 1 h) e a fila por tipo; vagas do worker por faixa.
- **Último backup:** quando terminou e a idade (aviso depois de 1 dia, problema depois de 7; aviso também quando nenhum backup foi registrado).
- **Erros desde que cada processo subiu:** 5xx da API, falhas do gateway e das tentativas de fallback, erros e respostas ilegíveis do juiz, `not_evaluated` por motivo, jobs que falharam de vez, spans recusados ou perdidos na fila OTLP, leituras de coletor que falharam.
- **"—"** em todo valor que o servidor não informou, lido como "not reported" pelo leitor de tela. Sem token, a tela mostra só a prontidão e explica como ligar o resto.

## Como os dados chegam

- O servidor da web lê `/ready`, o `/metrics` da API e o do worker (`MATRIX_WORKER_METRICS_URL`, no compose `http://worker:9464/metrics`) com o mesmo `MATRIX_METRICS_TOKEN`. O token fica no servidor da web; nenhum componente de cliente recebe os dados crus nem o token. Cada fonte tem 3 s.
- **Último backup:** não havia onde a stack o enxergasse (a pasta `backups/` fica no host, com permissão 0700). Agora o `make backup` grava no fim uma linha `platform.backup` (sem projeto, ator `system`) no log de auditoria, e a restauração grava de novo a do backup restaurado. A API expõe a mais nova em `matrix_backup_last_success_timestamp_seconds` (coletor `backup`, lido a cada scrape). As linhas `platform.backup` ficam fora das contagens do manifesto, para `backup-verify LIVE=1` e a restauração continuarem batendo.

## Itens do Z1 do Ciclo 6 que vieram para cá

| Item | O que mudou |
|---|---|
| W-L2 | `e2e/u2-visual-shots.cjs` captura também 9 telas de detalhe (o primeiro item de cada lista), a tela de operação, o foco do teclado (Tab em `/runs`) e um modal aberto (nova execução de sandbox). Tela com 404 na base é pulada, não falha. O job continua só anotando, como decidido na U2. |
| W-L2 | `review-form.tsx`: o `mb-1` da legenda ganhava do `space-y-2` no Tailwind 4 (8 → 4 px); sem ele, volta a 8 px. |
| W-L2 | `pdf-visual-preview.tsx`: `my-3` virou `mt-2 mb-3`, a mesma conta do Tailwind 3 (8 px em cima, 12 embaixo). |
| W-L2 | O range de online-evals volta a ter o fundo do navegador (`[type="range"] { background-color: Field }` na camada base). |
| W-L3 | Drift: lista `sr-only` com o JS e o PSI de cada dia, e "—" visível no lugar da barra de um valor ausente; as barras ficam `aria-hidden`. |
| W-N1 | Docstring de `vectorBusyInfo` de volta acima da função. |
| W-N2 | Comentário de `security-headers.ts` sem "Next 15" e com os nomes atuais (`next.config.ts`, `src/proxy.ts`). |

## Testes

- Vitest: `lib/operations.test.ts` (parser, soma entre API e worker, "nada informado" contra "zero", alertas, formatos) e `components/operations/operations-view.test.tsx` (tela completa, "—", métricas desligadas, token recusado, sem backup). Suíte inteira: 701 testes.
- Playwright + axe (`e2e/operations.spec.ts`, no job `e2e`): dono abre pelo menu e vê os quatro blocos; viewer não vê a entrada nem os números; axe com WCAG 2.2 AA e best-practice, contando `moderate`.
- Servidor: gauge do último backup em SQLite e PostgreSQL, scrape que sobrevive a uma leitura que falha, documentação em sincronia; SQL do registro do backup contra PostgreSQL real e contagens sem as linhas `platform.backup`.

## Fora desta fase

- Os contadores zeram quando o processo reinicia; taxas e histórico ficam para o Prometheus (P1 do Ciclo 8).
- A prova no compose real (backup registrado aparecendo na tela) fica para a V1 no Mac.
