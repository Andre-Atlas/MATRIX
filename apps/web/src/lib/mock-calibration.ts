// In-memory judge calibrations for MATRIX_MOCK=1 (J4). Mirrors server/src/matrix_server/api/judge_calibrations.py
// closely enough for the UI; contract docs/atlas/2026-12-19-ciclo5/contracts/j1-calibracao-juiz.md.
import { ApiError } from "./api-error";
import {
  CALIBRATION_METRICS,
  type CalibrationAgreement,
  type CalibrationCaseRow,
  type CalibrationMetric,
  type JudgeCalibration,
} from "./types";

export const MOCK_STARTER_DATASET_ID = "ds_judge_starter";
const STARTER_COMMIT = "c0ffee000000000000000000starter1";
const HOUR = 3_600_000;

type Store = { calibrations: JudgeCalibration[]; starterCreated: boolean; seq: number };

const iso = (ms: number) => new Date(ms).toISOString();
const band = (v: number) => Math.min(Math.floor(v * 5), 4);

const REASON: Record<CalibrationMetric, string> = {
  faithfulness: "2/2 statements supported by context",
  answer_relevancy: "the answer addresses the question asked",
  context_precision: "relevant contexts ranked first",
  g_eval: "judge score against the criteria: clear and complete",
};

/** Deterministic 24-case set with human labels and a judge that is right most of the time. */
function cases(judgeFor: (human: number, i: number, metric: CalibrationMetric) => number | null, ms: number): CalibrationCaseRow[] {
  const humans = [1, 0, 1, 0.5, 1, 0.5, 1, 1, 0.75, 0.25, 0, 1, 0.33, 1, 1, 0.33, 1, 0, 1, 0, 1, 0, 1, 0.5];
  const out: CalibrationCaseRow[] = [];
  humans.forEach((human, i) => {
    for (const metric of CALIBRATION_METRICS) {
      const judge = judgeFor(human, i, metric);
      const row: CalibrationCaseRow = {
        item_key: `case-${String(i + 1).padStart(2, "0")}`,
        metric,
        human,
        judge,
        not_evaluated: judge === null && i % 7 === 3,
        error: judge === null && i % 7 !== 3,
        ms: ms + (i % 5) * 37,
        reason: judge === null ? (i % 7 === 3 ? "not evaluated: judge output could not be parsed (no JSON found in judge output)" : "error: ProviderError: ollama request failed (status 500)") : REASON[metric],
      };
      if (judge !== null) Object.assign(row, { abs_error: Math.abs(judge - human), human_band: band(human), judge_band: band(judge) });
      out.push(row);
    }
  });
  return out;
}

function agreement(rows: CalibrationCaseRow[], simulated: boolean, values: Partial<CalibrationAgreement>): CalibrationAgreement {
  const labeled = rows.length;
  const pairs = rows.filter((r) => r.judge !== null);
  const ne = rows.filter((r) => r.not_evaluated).length;
  return {
    labeled,
    pairs: pairs.length,
    not_evaluated: ne,
    not_evaluated_rate: labeled ? ne / labeled : null,
    errors: rows.filter((r) => r.error).length,
    not_applicable: 0,
    spearman: null,
    weighted_kappa: null,
    mae: pairs.length ? pairs.reduce((a, r) => a + (r.abs_error ?? 0), 0) / pairs.length : null,
    mean_ms_per_case: labeled ? rows.reduce((a, r) => a + r.ms, 0) / labeled : null,
    simulated,
    ...values,
  };
}

function calibration(
  id: string,
  createdAt: number,
  judge: { kind: "llm" | "heuristic"; model: string | null },
  rows: CalibrationCaseRow[],
  stats: Record<CalibrationMetric, Partial<CalibrationAgreement>>,
): JudgeCalibration {
  const simulated = judge.kind === "heuristic";
  const summary: NonNullable<JudgeCalibration["summary"]> = {
    _meta: { cases: 24, pairs_total: rows.length, draft_cases: 24, invalid_labels: 0, embedder: simulated ? "HashingEmbedder" : "OllamaEmbedder" },
  };
  for (const m of CALIBRATION_METRICS) summary[m] = agreement(rows.filter((r) => r.metric === m), simulated, stats[m]);
  return {
    id,
    name: `judge-calibration-starter @ ${STARTER_COMMIT.slice(0, 8)}`,
    status: "done",
    error: null,
    set: { dataset_id: MOCK_STARTER_DATASET_ID, commit_id: STARTER_COMMIT, tree_hash: "9f2c41d0b7a1e3c5d6f708192a3b4c5d6e7f80910a1b2c3d4e5f60718293a4b5", draft: true, case_count: 24 },
    metrics: [...CALIBRATION_METRICS],
    judge_requested: simulated ? { provider: "fake", name: null } : { provider: "ollama", name: judge.model },
    judge_kind: judge.kind,
    judge_model: judge.model,
    prompt_hash: simulated ? "3b1f0c9a8e7d6c5b4a3928170605f4e3d2c1b0a9f8e7d6c5b4a39281706f5e4d" : "a41c9e27b8d3f6051e2c7b9a4d8f3e6c1b5a9d2e7f4c8b3a6e1d9f2c5b8a7e4d",
    simulated,
    summary,
    created_by: "demo@example.com",
    created_at: iso(createdAt),
    started_at: iso(createdAt + 2_000),
    finished_at: iso(createdAt + 90_000),
    cases: rows,
  };
}

function seed(now: number): Store {
  const qwenRows = cases((h, i, m) => {
    if (i % 7 === 3 && m === "faithfulness") return null; // not evaluated
    if (i === 9 && m === "g_eval") return null; // provider error
    if (i % 6 === 1) return h >= 0.5 ? 0 : 1; // a confident disagreement
    return m === "g_eval" ? Math.round(h * 4) / 4 : h;
  }, 1400);
  const heurRows = cases((h, i) => (i % 3 === 0 ? 1 - h : Math.min(1, h + 0.25)), 4);
  const failed: JudgeCalibration = {
    ...calibration("cal_failed", now - 30 * HOUR, { kind: "llm", model: "qwen2.5:1.5b" }, [], {
      faithfulness: {}, answer_relevancy: {}, context_precision: {}, g_eval: {},
    }),
    status: "failed",
    error: "all 24 judge calls failed: error: ProviderError: ollama request failed (status 500): model server failure",
    summary: null,
    cases: [],
    judge_kind: null,
    judge_model: null,
    prompt_hash: null,
    simulated: null,
    metrics: ["g_eval"],
    finished_at: iso(now - 30 * HOUR + 5_000),
  };
  return {
    seq: 0,
    starterCreated: true,
    calibrations: [
      calibration("cal_qwen", now - 3 * HOUR, { kind: "llm", model: "qwen2.5:1.5b" }, qwenRows, {
        faithfulness: { spearman: 0.62, weighted_kappa: 0.55 },
        answer_relevancy: { spearman: 0.41, weighted_kappa: 0.33 },
        context_precision: { spearman: 0.71, weighted_kappa: 0.68 },
        g_eval: { spearman: 0.58, weighted_kappa: 0.49 },
      }),
      calibration("cal_heur", now - 20 * HOUR, { kind: "heuristic", model: null }, heurRows, {
        faithfulness: { spearman: 0.18, weighted_kappa: 0.09 },
        answer_relevancy: { spearman: -0.05, weighted_kappa: null },
        context_precision: { spearman: 0.22, weighted_kappa: 0.12 },
        g_eval: { spearman: 0.11, weighted_kappa: 0.04 },
      }),
      failed,
    ],
  };
}

function store(): Store {
  const g = globalThis as unknown as { __matrixCalibrationStore?: Store };
  g.__matrixCalibrationStore ??= seed(Date.now());
  return g.__matrixCalibrationStore;
}

export function resetMockCalibrations() {
  (globalThis as unknown as { __matrixCalibrationStore?: Store }).__matrixCalibrationStore = undefined;
}

const bad = (detail: string, status = 422) => {
  throw new ApiError(status, JSON.stringify({ detail }));
};

const listView = ({ cases: _cases, ...rest }: JudgeCalibration) => rest;

export function calibrationGet(p: string, params: Record<string, string | number | undefined> = {}): unknown {
  const s = store();
  if (p === "/api/v1/judge/calibrations") {
    const limit = Math.min(200, Math.max(1, Number(params.limit ?? 50)));
    const items = s.calibrations
      .filter((c) => !params.dataset_id || c.set.dataset_id === params.dataset_id)
      .sort((a, b) => b.created_at.localeCompare(a.created_at))
      .slice(0, limit)
      .map(listView);
    return { items };
  }
  const m = /^\/api\/v1\/judge\/calibrations\/([^/]+)$/.exec(p);
  if (m) {
    const c = s.calibrations.find((x) => x.id === m[1]);
    if (!c) throw new ApiError(404, JSON.stringify({ detail: "calibration not found" }));
    return { ...c, cases: c.cases ?? [] };
  }
  return undefined;
}

export function calibrationSend(method: string, p: string, body: unknown): unknown {
  const s = store();
  if (method === "POST" && p === "/api/v1/judge/calibration-sets/starter") {
    const created = !s.starterCreated;
    s.starterCreated = true;
    return { dataset_id: MOCK_STARTER_DATASET_ID, commit_id: STARTER_COMMIT, case_count: 24, draft: true, created };
  }
  if (method === "POST" && p === "/api/v1/judge/calibrations") {
    const b = (body ?? {}) as { dataset_id?: unknown; judge?: { provider?: unknown; name?: unknown } | null; metrics?: unknown };
    if (typeof b.dataset_id !== "string" || !b.dataset_id) bad("dataset_id is required");
    if (b.dataset_id !== MOCK_STARTER_DATASET_ID) bad("no labeled case in this set version: items need metadata.calibration with an output and labels");
    if (b.judge && b.judge.provider !== "ollama" && b.judge.provider !== "fake") bad("judge.provider must be ollama or fake");
    const open = s.calibrations.filter((c) => c.status === "queued" || c.status === "running").length;
    if (open >= 2) throw new ApiError(429, JSON.stringify({ detail: { code: "calibration_quota_exceeded", message: `${open} calibrations already queued or running`, limit: 2 } }));
    s.seq += 1;
    const base = s.calibrations.find((c) => c.id === "cal_qwen")!;
    const queued: JudgeCalibration = {
      ...base,
      id: `cal_new_${s.seq}`,
      status: "queued",
      judge_requested: b.judge ? { provider: b.judge.provider as "ollama" | "fake", name: typeof b.judge.name === "string" && b.judge.name ? b.judge.name : null } : null,
      judge_kind: null,
      judge_model: null,
      prompt_hash: null,
      simulated: null,
      summary: null,
      cases: [],
      created_at: iso(Date.now()),
      started_at: null,
      finished_at: null,
    };
    s.calibrations.push(queued);
    return { id: queued.id, status: queued.status };
  }
  return undefined;
}
