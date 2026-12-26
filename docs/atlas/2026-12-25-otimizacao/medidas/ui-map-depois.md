- Itens no menu principal: **19**, em 4 grupos.
- Telas: **55**.
- Ligações entre áreas diferentes do menu: **59**.
- Áreas sem nenhuma saída para outra área (0): —.
- Áreas a que só se chega pelo menu (0): —.

| Área do menu | Leva a | Chega-se de |
|---|---|---|
| `/alerts` | `/drift`, `/traces` | `/annotations`, `/drift` |
| `/annotations` | `/alerts`, `/datasets`, `/judge`, `/playground`, `/traces` | `/traces` |
| `/benchmarks` | `/datasets`, `/models` | `/lineage`, `/models`, `/runs` |
| `/data-sets` | `/runs` | `/drift`, `/lineage`, `/models`, `/runs` |
| `/datasets` | `/experiments` | `/annotations`, `/benchmarks`, `/drift`, `/experiments`, `/judge`, `/lineage`, `/models`, `/playground`, `/runs`, `/safety`, `/traces`, `/vectors` |
| `/drift` | `/alerts`, `/data-sets`, `/datasets`, `/traces`, `/vectors` | `/alerts`, `/vectors` |
| `/experiments` | `/datasets`, `/judge`, `/playground`, `/prompts` | `/datasets`, `/lineage`, `/models`, `/prompts`, `/runs` |
| `/gateway` | `/playground`, `/traces` | `/traces` |
| `/judge` | `/datasets` | `/annotations`, `/experiments` |
| `/lineage` | `/benchmarks`, `/data-sets`, `/datasets`, `/experiments`, `/models`, `/runs`, `/safety` | `/models`, `/runs` |
| `/models` | `/benchmarks`, `/data-sets`, `/datasets`, `/experiments`, `/lineage`, `/runs`, `/safety` | `/benchmarks`, `/lineage`, `/playground`, `/runs` |
| `/playground` | `/datasets`, `/models`, `/prompts`, `/traces` | `/annotations`, `/experiments`, `/gateway`, `/prompts`, `/traces` |
| `/prompts` | `/experiments`, `/playground` | `/experiments`, `/playground` |
| `/runs` | `/benchmarks`, `/data-sets`, `/datasets`, `/experiments`, `/lineage`, `/models`, `/safety` | `/data-sets`, `/lineage`, `/models` |
| `/safety` | `/datasets` | `/lineage`, `/models`, `/runs` |
| `/sandboxes` | `/traces` | `/traces` |
| `/traces` | `/annotations`, `/datasets`, `/gateway`, `/playground`, `/sandboxes` | `/alerts`, `/annotations`, `/drift`, `/gateway`, `/playground`, `/sandboxes` |
| `/vectors` | `/datasets`, `/drift` | `/drift` |

| Tela | Rotas da API que o código dela cita |
|---|---|
| `/` | `stats/overview` |
| `/alerts` | `alerts`, `online-evals`, `rules` |
| `/alerts/online-evals` | `alerts`, `online-evals` |
| `/alerts/rules` | `datasets`, `drift/monitors`, `rules` |
| `/alerts/rules/*` | `rules`, `rules/*/deliveries` |
| `/annotations` | `annotations` |
| `/annotations/*` | `annotations`, `annotations/*/complete`, `datasets`, `traces/*` |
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
| `/drift/embeddings` | `vectors/drift` |
| `/drift/monitors/*` | `datasets`, `drift/monitors/*`, `drift/reports`, `rules` |
| `/drift/monitors/new` | `data-sets/*/versions`, `data-sets/*/versions/*`, `datasets/*/commits`, `drift/monitors` |
| `/drift/new` | `data-sets/*/versions`, `data-sets/*/versions/*`, `datasets/*/commits`, `drift/reports` |
| `/experiments` | `datasets`, `experiments` |
| `/experiments/*` | `datasets`, `datasets/*`, `experiments`, `experiments/*`, `experiments/*/rejudge` |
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
| `/runs/*` | `lineage`, `runs/*`, `runs/*/metrics` |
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
| `/traces/*` | `annotations`, `datasets`, `traces/*` |
| `/training` | `mlops/models`, `mlops/models/*/versions`, `runs`, `runs/*/metric-keys`, `runs/*/metrics`, `runs/reports` |
| `/vectors` | `datasets`, `vectors/projection` |
