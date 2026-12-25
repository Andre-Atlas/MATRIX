# Mapa das telas

Tirado do código por `make ui-map` em 2026-12-25 (commit `5c23e55` do `main`), antes de qualquer mudança de menu. É leitura estática: segue os componentes que cada tela importa e procura links e chamadas à API. Um link conta para a área inteira (lista e detalhe).

Conferido à mão nas áreas sem saída e nas que só têm entrada pelo menu.

- Itens no menu principal: **23**, numa lista só.
- Telas: **52**.
- Ligações entre áreas diferentes do menu: **37**.
- Áreas sem nenhuma saída para outra área (6): `/benchmarks`, `/data-sets`, `/judge`, `/lineage`, `/runs`, `/vectors`.
- Áreas a que só se chega pelo menu (5): `/gateway`, `/judge`, `/sandboxes`, `/sweeps`, `/vectors`.

| Área do menu | Leva a | Chega-se de |
|---|---|---|
| `/alerts` | `/annotations`, `/traces` | `/annotations` |
| `/annotations` | `/alerts`, `/datasets`, `/drift`, `/playground`, `/traces` | `/alerts`, `/drift`, `/traces` |
| `/benchmarks` | — | `/models` |
| `/blind-comparisons` | `/experiments` | `/experiments` |
| `/data-sets` | — | `/drift` |
| `/datasets` | `/experiments` | `/annotations`, `/drift`, `/experiments`, `/playground`, `/safety`, `/traces` |
| `/drift` | `/annotations`, `/data-sets`, `/datasets`, `/traces` | `/annotations` |
| `/experiments` | `/blind-comparisons`, `/datasets`, `/playground` | `/blind-comparisons`, `/datasets`, `/models` |
| `/gateway` | `/traces` | — |
| `/judge` | — | — |
| `/lineage` | — | `/models`, `/sweeps` |
| `/models` | `/benchmarks`, `/experiments`, `/lineage`, `/safety`, `/training` | `/playground`, `/training` |
| `/playground` | `/datasets`, `/models`, `/prompts`, `/traces` | `/annotations`, `/experiments`, `/prompts`, `/traces` |
| `/prompts` | `/playground` | `/playground` |
| `/runs` | — | `/sweeps` |
| `/safety` | `/datasets` | `/models` |
| `/sandboxes` | `/traces` | — |
| `/sessions` | `/traces` | `/traces` |
| `/sweeps` | `/lineage`, `/runs` | — |
| `/traces` | `/annotations`, `/datasets`, `/playground`, `/sessions` | `/alerts`, `/annotations`, `/drift`, `/gateway`, `/playground`, `/sandboxes`, `/sessions` |
| `/training` | `/models` | `/models` |
| `/vectors` | — | — |

| Tela | Rotas da API que o código dela cita |
|---|---|
| `/` | `stats/overview` |
| `/alerts` | `alerts`, `online-evals`, `rules` |
| `/annotations` | `alerts`, `annotations`, `datasets`, `drift/monitors`, `online-evals`, `rules` |
| `/annotations/*` | `annotations`, `annotations/*/complete`, `datasets`, `datasets/*/items/from-span`, `traces/*` |
| `/annotations/rules/*` | `rules`, `rules/*/deliveries` |
| `/benchmarks` | `benchmarks/catalog`, `benchmarks/engines`, `benchmarks/runs`, `benchmarks/runs/*`, `benchmarks/runs/*/cancel` |
| `/blind-comparisons` | `blind-comparisons`, `experiments` |
| `/blind-comparisons/*` | `blind-comparisons/*`, `experiments` |
| `/blind-comparisons/*/vote` | `blind-comparisons/*` |
| `/data-sets` | `data-sets` |
| `/data-sets/*` | `data-sets/*`, `data-sets/*/tags/*`, `data-sets/*/versions`, `data-sets/*/versions/*`, `data-sets/*/versions/*/diff/*` |
| `/datasets` | `datasets` |
| `/datasets/*` | `datasets/*`, `datasets/*/branches`, `datasets/*/commits`, `datasets/*/commits/*/items`, `datasets/*/diff`, `datasets/*/items`, `datasets/*/items/*`, `datasets/*/merge`, `datasets/*/revert` |
| `/datasets/synthetic` | `datasets`, `synthetic/jobs` |
| `/datasets/synthetic/*` | `datasets`, `synthetic/jobs/*` |
| `/drift` | `drift/monitors`, `drift/reports` |
| `/drift/*` | `drift/reports/*` |
| `/drift/monitors/*` | `datasets`, `drift/monitors/*`, `drift/reports`, `rules` |
| `/drift/monitors/new` | `data-sets/*/versions`, `data-sets/*/versions/*`, `datasets/*/commits`, `drift/monitors` |
| `/drift/new` | `data-sets/*/versions`, `data-sets/*/versions/*`, `datasets/*/commits`, `drift/reports` |
| `/experiments` | `datasets`, `experiments` |
| `/experiments/*` | `datasets`, `datasets/*`, `datasets/*/items/from-span`, `experiments`, `experiments/*`, `experiments/*/rejudge` |
| `/experiments/new` | `datasets`, `experiments` |
| `/gateway` | `gateway/logs`, `gateway/providers`, `gateway/routes`, `gateway/routes/*`, `gateway/routes/*/results`, `gateway/rules`, `gateway/stats` |
| `/judge` | `datasets`, `judge/calibration-sets/starter`, `judge/calibrations` |
| `/judge/*` | `judge/calibrations/*` |
| `/lineage` | `lineage` |
| `/models` | `artifacts`, `benchmarks/runs`, `benchmarks/runs/*`, `datasets`, `experiments/*`, `lineage`, `mlops/models`, `mlops/models/*`, `mlops/models/*/lineage`, `mlops/models/*/versions`, `models/*/aliases/*`, `models/*/history`, `models/*/versions/*/evaluate`, `models/*/versions/*/stage`, `models/*/webhooks`, `models/*/webhooks/*`, `models/*/webhooks/*/deliveries` |
| `/operations` | — |
| `/playground` | `datasets`, `gateway/providers`, `mlops/models`, `playground/runs`, `playground/runs/*/cases`, `prompts/*/versions`, `serving/resolve`, `traces/*` |
| `/projects` | `projects` |
| `/prompts` | `prompts` |
| `/prompts/*` | `prompts/*/labels`, `prompts/*/versions` |
| `/prompts/new` | `prompts`, `prompts/*` |
| `/runs` | `runs` |
| `/runs/*` | `runs/*`, `runs/*/metrics` |
| `/runs/compare` | `runs/*`, `runs/*/metrics`, `runs/compare` |
| `/safety` | `datasets`, `safety/categories`, `safety/scans`, `safety/scans/*`, `safety/scans/*/cancel`, `safety/scans/*/findings/*/to-dataset`, `safety/scans/estimate` |
| `/sandboxes` | `sandboxes/runs`, `sandboxes/runs/*`, `sandboxes/runs/*/cancel`, `sandboxes/runs/*/transcripts`, `sandboxes/runs/*/transcripts/*` |
| `/sessions` | `sessions` |
| `/sessions/*` | `sessions/*` |
| `/settings` | `auth/password`, `auth/sessions`, `auth/sessions/*` |
| `/settings/audit` | `projects/*` |
| `/settings/egress` | `projects/*/egress-hosts` |
| `/settings/keys` | `projects/*/keys` |
| `/settings/members` | `projects/*/members` |
| `/sweeps` | `sweeps`, `sweeps/*` |
| `/sweeps/*` | `sweeps/*` |
| `/traces` | `traces` |
| `/traces/*` | `annotations`, `datasets`, `datasets/*/items/from-span`, `traces/*` |
| `/training` | `mlops/models`, `mlops/models/*/versions`, `runs`, `runs/*`, `runs/*/metric-keys`, `runs/*/metrics`, `runs/*/reports`, `sweeps`, `sweeps/*` |
| `/vectors` | `vectors/drift`, `vectors/projection` |
