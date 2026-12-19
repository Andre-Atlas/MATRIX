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
 * Words for a rank correlation, so the number is not read on colour alone. The cut-offs are the usual
 * reading of |rho| (0.7 strong, 0.4 moderate, 0.2 weak); a negative rho is named as such.
 */
export function agreementWord(rho: number | null | undefined): string | null {
  if (typeof rho !== "number" || !Number.isFinite(rho)) return null;
  if (rho < 0) return "inverse";
  if (rho >= 0.7) return "strong";
  if (rho >= 0.4) return "moderate";
  if (rho >= 0.2) return "weak";
  return "none";
}

export type MetricRow = { metric: CalibrationMetric; label: string; agreement: CalibrationAgreement | null };

/** One row per metric the calibration measured, in the contract's order; absent summaries give null. */
export function metricRows(cal: Pick<JudgeCalibration, "metrics" | "summary">): MetricRow[] {
  return CALIBRATION_METRICS.filter((m) => cal.metrics.includes(m)).map((metric) => ({
    metric,
    label: METRIC_LABEL[metric],
    agreement: cal.summary?.[metric] ?? null,
  }));
}

/** The judge as the shared JudgeBadge expects it; null before the calibration ran. */
export function calibrationJudge(cal: Pick<JudgeCalibration, "judge_kind" | "judge_model" | "simulated">): JudgeProvenance | null {
  if (!cal.judge_kind) return null;
  return { kind: cal.judge_kind, model: cal.judge_model, simulated: cal.simulated ?? cal.judge_kind === "heuristic" };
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

export type ModelComparison = {
  key: string;
  judge: JudgeProvenance;
  calibration: Pick<JudgeCalibration, "id" | "name" | "created_at" | "set">;
  metrics: Partial<Record<CalibrationMetric, CalibrationAgreement>>;
};

/**
 * The latest finished calibration of each judge on each set version, newest first: the rows of the
 * "by judge model" comparison. Simulated (heuristic) runs stay apart from real ones by their own key.
 */
export function latestByJudge(cals: JudgeCalibration[]): ModelComparison[] {
  const seen = new Map<string, ModelComparison>();
  const done = cals.filter((c) => c.status === "done" && c.judge_kind).sort((a, b) => b.created_at.localeCompare(a.created_at));
  for (const c of done) {
    const judge = calibrationJudge(c);
    if (!judge) continue;
    const key = `${c.set.commit_id}|${judge.simulated ? "heuristic" : (judge.model ?? "llm")}`;
    if (seen.has(key)) continue;
    const metrics: Partial<Record<CalibrationMetric, CalibrationAgreement>> = {};
    for (const m of CALIBRATION_METRICS) {
      const agreement = c.summary?.[m];
      if (agreement) metrics[m] = agreement;
    }
    seen.set(key, { key, judge, calibration: { id: c.id, name: c.name, created_at: c.created_at, set: c.set }, metrics });
  }
  return [...seen.values()];
}

/** The first characters of a hash or id, for display (the full value goes in a title/aria label). */
export function short(value: string | null | undefined, n = 8): string | null {
  return value ? value.slice(0, n) : null;
}
