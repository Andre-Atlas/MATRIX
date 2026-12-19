# Contrato J1 — calibração do juiz

Fonte única para backend, SDK e web (J4). Decisão: [ADR-019](../../../adr/019-calibracao-do-juiz.md). Onde o backend divergir deste texto por motivo técnico, o backend vale e o desvio é registrado no ADR.

## 1. Conjunto de calibração

Um dataset comum (`POST /api/v1/datasets`, itens em `POST /api/v1/datasets/{id}/items`), versionado por commit (`POST /api/v1/datasets/{id}/commits`). Um item é caso de calibração quando traz `metadata.calibration`:

```ts
type CalibrationBlock = {
  output: string;                       // a resposta que está sendo julgada
  labels: Partial<Record<JudgeMetric, number>>; // rótulo humano, 0..1, na escala da métrica
  criteria?: string;                    // critério do G-Eval deste caso (até 2000 caracteres)
  draft?: boolean;                      // true: rótulo ainda não revisado por uma pessoa
  chunk_relevance?: (0|1)[];            // opcional, só registro: relevância de cada trecho de `context`
};
type JudgeMetric = "faithfulness" | "answer_relevancy" | "context_precision" | "g_eval";
```

O item usa `input` (pergunta), `expected_output` (referência) e `context` (trechos) como nos experimentos. `metadata.item_key` dá a chave estável do caso no commit. Rótulo fora de 0..1, não numérico ou de métrica desconhecida não entra (contado em `summary._meta.invalid_labels`).

### `POST /api/v1/judge/calibration-sets/starter` (member)
Cria no projeto o conjunto inicial em rascunho (`judge-calibration-starter`, 24 casos, rótulos escritos pelo Claude) com um commit no branch `main`.
- `201 {dataset_id, commit_id, case_count, draft: true, created: true}`
- `200` com `created: false` quando o projeto já tem o conjunto (devolve a versão atual).

## 2. Calibrações

```ts
type Calibration = {
  id: string;
  name: string;
  status: "queued" | "running" | "done" | "failed";
  error: string | null;                 // texto saneado, nunca traceback
  set: { dataset_id: string; commit_id: string; tree_hash: string; draft: boolean; case_count: number };
  metrics: JudgeMetric[];
  judge_requested: { provider: "ollama" | "fake"; name: string | null } | null;
  judge_kind: "llm" | "heuristic" | null;   // null até rodar
  judge_model: string | null;
  prompt_hash: string | null;           // SHA-256 do que o juiz recebe (ADR-019 §3)
  simulated: boolean | null;            // true sempre com a heurística
  summary: (Record<JudgeMetric, MetricAgreement> & { _meta: SummaryMeta }) | null;
  created_by: string | null;
  created_at: string; started_at: string | null; finished_at: string | null;
  cases?: CaseRow[];                    // só no GET por id
};
type MetricAgreement = {
  labeled: number;                      // pares (caso, métrica) com rótulo humano
  pairs: number;                        // pares em que o juiz deu valor
  not_evaluated: number; not_evaluated_rate: number | null;
  errors: number; not_applicable: number;
  spearman: number | null;              // null com < 3 pares ou um lado constante
  weighted_kappa: number | null;        // pesos quadráticos, 5 faixas de 0,2
  mae: number | null;
  mean_ms_per_case: number | null;
  simulated: boolean;
};
type SummaryMeta = { cases: number; pairs_total: number; draft_cases: number; invalid_labels: number; embedder: string | null };
type CaseRow = {
  item_key: string; metric: JudgeMetric;
  human: number; judge: number | null;
  not_evaluated: boolean; error: boolean;
  ms: number; reason: string;           // motivo do juiz, até 200 caracteres
  abs_error?: number; human_band?: number; judge_band?: number; // só quando judge != null
};
```

### `POST /api/v1/judge/calibrations` (member)
Corpo (campos extras são recusados):
```ts
{ dataset_id: string; commit_id?: string; name?: string; metrics?: JudgeMetric[];
  judge?: { provider: "ollama" | "fake"; name?: string } }
```
- Sem `commit_id`: cabeça do branch padrão do dataset. Sem `metrics`: as métricas que têm rótulo na versão. Sem `judge`: o juiz configurado no servidor.
- `201 {id, status: "queued"}` e um job `judge.calibrate`.
- `404` dataset de outro projeto ou inexistente; commit que não é deste dataset.
- `422` dataset sem commit; versão sem caso rotulado; métrica pedida sem rótulo; mais de 500 itens; `provider` fora de `ollama`/`fake`; campo desconhecido.
- `429` `{detail: {code: "calibration_quota_exceeded", message, limit}}` com 2 calibrações em fila ou rodando no projeto; `429 job_quota_exceeded` pela cota geral de jobs.

### `GET /api/v1/judge/calibrations?limit=50&dataset_id=` (viewer)
`{items: Calibration[]}` sem `cases`, mais novas primeiro (`limit` de 1 a 200).

### `GET /api/v1/judge/calibrations/{id}` (viewer)
`Calibration` com `cases`. `404` fora do projeto.

## 3. Job `judge.calibrate`
Payload `{calibration_id}`. Roda em sequência os pares rotulados, ordenados por `item_key`, com os prazos do ADR-018. Calibração `done` é pulada. Se todas as chamadas do juiz falharem, a calibração termina `failed` com `"all N judge calls failed: <motivo>"` (sem nova tentativa). Erro sistêmico: a calibração volta a `queued` e o job tenta de novo; na última tentativa vira `failed`. Lease perdido: nada é gravado.
