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
- **Último backup:** a primeira versão deste PR gravava o backup no log de auditoria e o expunha no `/metrics` da API. A P1 do Ciclo 8 (PR #51) entrou antes com o mesmo nome de métrica, vindo de um arquivo (`deploy/observability/textfile/matrix_backup.prom`, servido pelo `backup-status`). Para não ter duas fontes nem duas séries com o mesmo nome no Prometheus, a W1 passou a ler esse mesmo arquivo: o compose monta a pasta só para leitura no `web` (`MATRIX_BACKUP_STATUS_DIR`). Funciona com ou sem o perfil `observability`. Sem a pasta, o cartão diz "Unknown"; com a pasta e sem arquivo, "None recorded".
- **Token no `web`:** a P1 deixou o `check_compose` recusar `MATRIX_METRICS_TOKEN` fora de `api` e `worker` (o Prometheus lê por `secret`). O `web` também lê o `/metrics`, então passou a ser permitido. Pelo `secret` seria mais fechado, mas o compose recusa subir um serviço cujo `secret` vem de uma variável ausente, e o `web` está no perfil padrão: um `deploy/.env` sem a linha `MATRIX_METRICS_TOKEN=` (anterior à M1) pararia o `make up`. O token fica no ambiente do `web`, como já fica no da `api` e do `worker`; o teste do `check_compose` agora usa outro serviço (`migrate`) para provar a recusa.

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

- Vitest: `lib/operations.test.ts` (parser, soma entre API e worker, "nada informado" contra "zero", alertas, formatos) e `components/operations/operations-view.test.tsx` (tela completa, "—", métricas desligadas, token recusado, sem backup). 
- Playwright + axe (`e2e/operations.spec.ts`, no job `e2e`): dono abre pelo menu e vê os quatro blocos; viewer não vê a entrada nem os números; axe com WCAG 2.2 AA e best-practice, contando `moderate`.
- `lib/operations-fetch.test.ts`: o token vai só para a API e o worker (o `/ready` não recebe), token curto deixa tudo desligado, 401 vira "Token refused", leitura do arquivo de backup (sem pasta, sem arquivo, arquivo grande demais).
- `test_check_compose.py`: o token continua recusado em qualquer serviço fora de `api`, `worker` e `web`.

## Fora desta fase

- Os contadores zeram quando o processo reinicia; taxas e histórico ficam para o Prometheus (P1 do Ciclo 8).
- A prova no compose real (backup registrado aparecendo na tela) fica para a V1 no Mac.
