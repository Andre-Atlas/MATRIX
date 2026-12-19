// Pure helpers for the judge calibration screens (J4). Contract: docs/atlas/2026-12-19-ciclo5/contracts/j1-calibracao-juiz.md.
import type { JudgeProvenance } from "./eval-matrix";
import {
  CALIBRATION_METRICS,
  type CalibrationAgreement,
  type CalibrationCaseRow,
  type CalibrationMetric,
  type JudgeCalibration,
} from "./types";

export const METRIC_LABEL: Record<CalibrationMetric, string> = {
  faithfulness: "Faithfulness",
  answer_relevancy: "Answer relevancy",
  context_precision: "Context precision",
  g_eval: "G-Eval",
};

/** A number with fixed digits, or null when the server sent none (the UI shows "—"). */
export function fixed(v: number | null | undefined, digits = 2): string | null {
  return typeof v === "number" && Number.isFinite(v) ? v.toFixed(digits) : null;
}

/** A 0..1 share as a percentage, or null. */
export function percent(v: number | null | undefined, digits = 0): string | null {
  return typeof v === "number" && Number.isFinite(v) ? `${(v * 100).toFixed(digits)}%` : null;
}

/** Milliseconds per case, in ms or s, or null. */
export function perCase(ms: number | null | undefined): string | null {
  if (typeof ms !== "number" || !Number.isFinite(ms)) return null;
  return ms >= 1000 ? `${(ms / 1000).toFixed(1)} s` : `${Math.round(ms)} ms`;
}

/**
 * Words for a rank correlation, so the number is not read on colour alone. The strength comes from |rho|
 * (0.7 strong, 0.4 moderate, 0.2 weak, else none); "inverse" is added only when a negative correlation is
 * itself at least weak, so a rho of −0.05 reads "none", not "inverse" (Z1 do ciclo 5).
 */
export function agreementWord(rho: number | null | undefined): string | null {
  if (typeof rho !== "number" || !Number.isFinite(rho)) return null;
  const r = Math.abs(rho);
  const strength = r >= 0.7 ? "strong" : r >= 0.4 ? "moderate" : r >= 0.2 ? "weak" : "none";
  return rho < 0 && strength !== "none" ? `${strength} inverse` : strength;
}

export type MetricRow = {
  metric: CalibrationMetric;
  label: string;
  agreement: CalibrationAgreement | null;
  /** Who judged this metric, with the metric's own `simulated` (null before the run). */
  judge: JudgeProvenance | null;
};

/** One row per metric the calibration measured, in the contract's order; absent summaries give null. */
export function metricRows(cal: Pick<JudgeCalibration, "metrics" | "summary" | "judge_kind" | "judge_model" | "simulated">): MetricRow[] {
  return CALIBRATION_METRICS.filter((m) => cal.metrics.includes(m)).map((metric) => ({
    metric,
    label: METRIC_LABEL[metric],
    agreement: cal.summary?.[metric] ?? null,
    judge: metricJudge(cal, metric),
  }));
}

/**
 * The judge as the shared JudgeBadge expects it; null before the calibration ran. The heuristic is always
 * simulated; for an LLM judge without the server's `simulated` it is null (unknown), never assumed real.
 */
export function calibrationJudge(cal: Pick<JudgeCalibration, "judge_kind" | "judge_model" | "simulated">): JudgeProvenance | null {
  if (!cal.judge_kind) return null;
  const simulated = cal.judge_kind === "heuristic" ? true : typeof cal.simulated === "boolean" ? cal.simulated : null;
  return { kind: cal.judge_kind, model: cal.judge_model, simulated };
}

/**
 * The judge of one metric. The calibration's `simulated` is true when any metric was simulated (an LLM
 * judge with the lexical embedder simulates only the metrics that need it), so the metric's own
 * `summary[m].simulated` decides. Without it: the calibration's `false` holds for every metric (none was
 * simulated); otherwise it is unknown (null).
 */
export function metricJudge(
  cal: Pick<JudgeCalibration, "judge_kind" | "judge_model" | "simulated" | "summary">,
  metric: CalibrationMetric,
): JudgeProvenance | null {
  const base = calibrationJudge(cal);
  if (!base || base.kind === "heuristic") return base;
  const own = cal.summary?.[metric]?.simulated;
  return { ...base, simulated: typeof own === "boolean" ? own : base.simulated === false ? false : null };
}

/**
 * Where judge and human disagree most: scored pairs by absolute error (largest first), then the pairs the
 * judge could not score (not evaluated or errored), which are always worth a look. Ties keep the server order.
 */
export function divergentCases(cases: CalibrationCaseRow[] | undefined, limit = 20, metric?: CalibrationMetric): CalibrationCaseRow[] {
  const rows = (cases ?? []).filter((c) => !metric || c.metric === metric);
  const scored = rows
    .map((c, i) => ({ c, i, err: c.judge === null ? null : (c.abs_error ?? Math.abs(c.judge - c.human)) }))
    .filter((x) => x.err !== null && x.err > 0)
    .sort((a, b) => (b.err as number) - (a.err as number) || a.i - b.i)
    .map((x) => x.c);
  const unscored = rows.filter((c) => c.judge === null && (c.not_evaluated || c.error));
  return [...scored, ...unscored].slice(0, Math.max(0, limit));
}

/** One row of the "by judge model" comparison: one metric of one calibration, with that metric's provenance. */
export type ModelComparison = {
  key: string;
  metric: CalibrationMetric;
  judge: JudgeProvenance;
  calibration: Pick<JudgeCalibration, "id" | "name" | "created_at" | "set">;
  agreement: CalibrationAgreement;
};

const provenanceKey = (p: JudgeProvenance) => (p.simulated === true ? "simulated" : p.simulated === false ? "real" : "unknown");

/**
 * The latest finished calibration of each judge on each set version, per metric, newest first: the rows of
 * the "by judge model" comparison. The key holds the metric's own provenance (real, simulated or unknown),
 * so an LLM calibration whose lexical embedder simulated some metrics and a heuristic one on the same
 * commit never merge into one row, and a simulated metric is never shown as the model's real agreement.
 */
export function latestByJudge(cals: JudgeCalibration[]): ModelComparison[] {
  const seen = new Map<string, ModelComparison>();
  const done = cals.filter((c) => c.status === "done" && c.judge_kind).sort((a, b) => b.created_at.localeCompare(a.created_at));
  for (const c of done) {
    for (const metric of CALIBRATION_METRICS) {
      const agreement = c.summary?.[metric];
      const judge = metricJudge(c, metric);
      if (!agreement || !judge) continue;
      const key = [metric, c.set.commit_id, judge.kind, judge.model ?? "", provenanceKey(judge)].join("|");
      if (seen.has(key)) continue;
      seen.set(key, { key, metric, judge, calibration: { id: c.id, name: c.name, created_at: c.created_at, set: c.set }, agreement });
    }
  }
  return [...seen.values()];
}

/** The first characters of a hash or id, for display (the full value goes in a title/aria label). */
export function short(value: string | null | undefined, n = 8): string | null {
  return value ? value.slice(0, n) : null;
}
