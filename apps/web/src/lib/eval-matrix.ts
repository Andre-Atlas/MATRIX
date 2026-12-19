// Pure helpers behind the Eval Matrix page (and the mock API's summary computation).
import {
  metricKey,
  type DatasetItem,
  type ExperimentMeta,
  type ExperimentResult,
  type ExperimentSummary,
  type IncomparableCell,
  type JudgeKind,
  type JudgeProvenanceFields,
  type MetricAggregate,
  type MetricScore,
  type MetricSpec,
  type Regression,
} from "./types";

/** Who judged a score or an experiment: a real model (`llm`) or the offline heuristic (simulated). */
export type JudgeProvenance = { kind: JudgeKind; model: string | null; simulated: boolean };

const isKind = (v: unknown): v is JudgeKind => v === "llm" || v === "heuristic";

/** Provenance of one cell score; null for metrics no judge scored (latency, contains, ...). Pre-E2 scores only carry `details.judge`. */
export function scoreProvenance(score: MetricScore | null | undefined): JudgeProvenance | null {
  if (!score) return null;
  const kind = isKind(score.judge_kind) ? score.judge_kind : isKind(score.details?.judge) ? score.details.judge : null;
  if (!kind) return null;
  return { kind, model: score.judge_model ?? null, simulated: score.simulated ?? kind === "heuristic" };
}

/** True when the judge could not score the cell: it has no value and no verdict, which is not "0" nor "passed". */
export function isNotEvaluated(score: MetricScore | null | undefined): boolean {
  return score?.not_evaluated === true || score?.details?.not_evaluated === true;
}

/** Provenance of an experiment: the top-level fields, else `_meta`, else (older servers) `_meta.judge` or the cell scores. Null until it ran or when no judged metric was used. */
export function experimentProvenance(
  exp: (JudgeProvenanceFields & { summary?: ExperimentSummary | null }) | null | undefined,
  results: ExperimentResult[] = [],
): JudgeProvenance | null {
  const meta = summaryMeta(exp?.summary);
  // A server from E2 on always sends `judge_kind` (null when no judged metric ran) next to the legacy
  // `judge` label, which then says "heuristic" for an unjudged run: fall back to `judge` only without it.
  const hasKind = (o: object | null | undefined) => o != null && Object.prototype.hasOwnProperty.call(o, "judge_kind");
  const legacy = hasKind(exp) || hasKind(meta) ? undefined : meta?.judge;
  const kind = [exp?.judge_kind, meta?.judge_kind, legacy].find(isKind);
  if (kind) {
    const top = isKind(exp?.judge_kind) ? exp : meta;
    return { kind, model: top?.judge_model ?? meta?.judge_model ?? null, simulated: top?.simulated ?? kind === "heuristic" };
  }
  for (const r of results) {
    for (const s of Object.values(r.scores)) {
      const p = scoreProvenance(s);
      if (p) return p;
    }
  }
  return null;
}

export type MetricCell = {
  /** Mean of non-null values; null when no result has a value for this metric. */
  mean: number | null;
  /** Share of passed among results with a pass/fail verdict; null when none has one. */
  pass_rate: number | null;
  /** Results with a value. */
  n: number;
  /** Results the judge could not score: counted here, never part of mean or pass_rate. */
  not_evaluated: number;
  /** Heuristic results left out of mean/pass_rate because real (model-judged) ones exist. */
  simulated_excluded: number;
};

export type VariantPerf = { count: number; errors: number; latency_mean: number | null; cost_total: number };

export type MatrixSummary = {
  variants: string[];
  metrics: string[];
  cells: Record<string, Record<string, MetricCell>>;
  /** metric → variants with the highest mean (ties kept). Empty when there is nothing to compare. */
  best: Record<string, string[]>;
  perf: Record<string, VariantPerf>;
};

const mean = (xs: number[]): number | null => (xs.length ? xs.reduce((a, b) => a + b, 0) / xs.length : null);

/** Variant order: the explicit list first, then any other label in order of first appearance. */
function variantOrder(results: ExperimentResult[], variants?: string[]): string[] {
  const out = [...(variants ?? [])];
  for (const r of results) if (!out.includes(r.variant)) out.push(r.variant);
  return out;
}

export function summarizeMatrix(
  results: ExperimentResult[],
  metrics: (MetricSpec | string)[],
  variants?: string[],
): MatrixSummary {
  const names = metrics.map((m) => (typeof m === "string" ? m : metricKey(m)));
  const order = variantOrder(results, variants);
  const cells: MatrixSummary["cells"] = {};
  const perf: MatrixSummary["perf"] = {};

  for (const v of order) {
    const rs = results.filter((r) => r.variant === v);
    cells[v] = {};
    for (const m of names) {
      const all = rs.map((r) => r.scores[m]).filter((s) => s !== undefined);
      // Real and simulated values are never averaged together (same rule as the server).
      const hasValue = (s: MetricScore) => typeof s.value === "number" || typeof s.passed === "boolean";
      const isFake = (s: MetricScore) => scoreProvenance(s)?.simulated === true;
      const real = all.filter((s) => !isFake(s));
      const fake = all.filter(isFake);
      const mixed = fake.length > 0 && real.some(hasValue);
      const scored = mixed ? real : all;
      const values = scored.map((s) => s.value).filter((x): x is number => typeof x === "number");
      const verdicts = scored.map((s) => s.passed).filter((p): p is boolean => typeof p === "boolean");
      cells[v][m] = {
        mean: mean(values),
        pass_rate: verdicts.length ? verdicts.filter(Boolean).length / verdicts.length : null,
        n: values.length,
        not_evaluated: all.filter(isNotEvaluated).length,
        simulated_excluded: mixed ? fake.length : 0,
      };
    }
    const lat = rs.map((r) => r.latency_ms).filter((x): x is number => typeof x === "number");
    perf[v] = {
      count: rs.length,
      errors: rs.filter((r) => r.error).length,
      latency_mean: mean(lat),
      cost_total: rs.reduce((a, r) => a + (r.cost_usd ?? 0), 0),
    };
  }

  const best: MatrixSummary["best"] = {};
  for (const m of names) {
    const scored = order.filter((v) => cells[v][m].mean !== null);
    if (scored.length < 2) {
      best[m] = [];
      continue;
    }
    const top = Math.max(...scored.map((v) => cells[v][m].mean!));
    const winners = scored.filter((v) => Math.abs(cells[v][m].mean! - top) < 1e-9);
    best[m] = winners.length === scored.length ? [] : winners;
  }

  return { variants: order, metrics: names, cells, best, perf };
}

export const SUMMARY_META_KEY = "_meta";

/** The summary's `_meta`, or null when absent (older backends). */
export function summaryMeta(summary: ExperimentSummary | null | undefined): ExperimentMeta | null {
  const m = summary?.[SUMMARY_META_KEY];
  return m && typeof (m as ExperimentMeta).partial === "boolean" ? (m as ExperimentMeta) : null;
}

/** Variant entries of a summary, skipping the reserved `_meta` key. */
export function summaryVariants(summary: ExperimentSummary | null | undefined): [string, Record<string, MetricAggregate>][] {
  return Object.entries(summary ?? {}).filter(([k]) => k !== SUMMARY_META_KEY) as [string, Record<string, MetricAggregate>][];
}

/** True when `_meta.judge` is heuristic, or any cell score reports a heuristic judge in its details. */
export function usesHeuristicJudge(summary: ExperimentSummary | null | undefined, results: ExperimentResult[] = []): boolean {
  if (summaryMeta(summary)?.judge === "heuristic") return true;
  return results.some((r) => Object.values(r.scores).some((s) => s?.details?.judge === "heuristic"));
}

/** First provenance found among the scores of one metric across all cells; null for metrics no judge scored. */
export function metricProvenance(results: ExperimentResult[], metric: string): JudgeProvenance | null {
  for (const r of results) {
    const p = scoreProvenance(r.scores[metric]);
    if (p) return p;
  }
  return null;
}

/** Incomparable (baseline vs current judge differ) cells grouped by (item, variant) cell. */
export function incomparableMap(cells: IncomparableCell[] | undefined): Map<string, string[]> {
  const map = new Map<string, string[]>();
  for (const c of cells ?? []) {
    const k = cellKey(c.item_id, c.variant);
    const list = map.get(k);
    if (list) list.push(c.metric);
    else map.set(k, [c.metric]);
  }
  return map;
}

/** Contract shape `Record<variant, Record<metric, {mean, pass_rate}>>`. */
export function toSummaryRecord(s: MatrixSummary): ExperimentSummary {
  const out: ExperimentSummary = {};
  for (const v of s.variants) {
    out[v] = {};
    for (const m of s.metrics) out[v][m] = { mean: s.cells[v][m].mean, pass_rate: s.cells[v][m].pass_rate };
  }
  return out;
}

export const cellKey = (itemId: string, variant: string): string => `${itemId}\u0000${variant}`;

export type RegressionMap = Map<string, Regression[]>;

/** Groups regressions by (item, variant) cell. */
export function regressionMap(regressions: Regression[]): RegressionMap {
  const map: RegressionMap = new Map();
  for (const r of regressions) {
    const k = cellKey(r.item_id, r.variant);
    const list = map.get(k);
    if (list) list.push(r);
    else map.set(k, [r]);
  }
  return map;
}

export type MatrixFilters = {
  onlyFailures?: boolean;
  onlyRegressions?: boolean;
  /** Restricts failure and regression checks to one metric. */
  metric?: string | null;
};

export type MatrixCell = {
  variant: string;
  /** null while the cell has not run yet. */
  result: ExperimentResult | null;
  failed: boolean;
  regressions: Regression[];
};

export type MatrixRow = { item_id: string; item: DatasetItem | null; cells: MatrixCell[] };

export function cellFailed(result: ExperimentResult, metric?: string | null): boolean {
  if (result.error) return true;
  const scores = metric ? [result.scores[metric]] : Object.values(result.scores);
  return scores.some((s) => s?.passed === false);
}

/**
 * One row per dataset item (dataset order), then rows for results whose item is no longer in
 * the dataset. A row is kept when at least one of its cells matches every active filter.
 */
export function matrixRows(
  items: DatasetItem[],
  results: ExperimentResult[],
  variants: string[],
  filters: MatrixFilters = {},
  regressions: RegressionMap = new Map(),
): MatrixRow[] {
  const byCell = new Map(results.map((r) => [cellKey(r.item_id, r.variant), r]));
  const ids = items.map((i) => i.id);
  for (const r of results) if (!ids.includes(r.item_id)) ids.push(r.item_id);
  const itemById = new Map(items.map((i) => [i.id, i]));
  const metric = filters.metric || null;

  const rows: MatrixRow[] = ids.map((id) => ({
    item_id: id,
    item: itemById.get(id) ?? null,
    cells: variants.map((v) => {
      const result = byCell.get(cellKey(id, v)) ?? null;
      const regs = (regressions.get(cellKey(id, v)) ?? []).filter((r) => !metric || r.metric === metric);
      return { variant: v, result, failed: result ? cellFailed(result, metric) : false, regressions: regs };
    }),
  }));

  return rows.filter(
    (row) =>
      (!filters.onlyFailures || row.cells.some((c) => c.failed)) &&
      (!filters.onlyRegressions || row.cells.some((c) => c.regressions.length > 0)),
  );
}

/** Compact one-line-per-key preview of an item input: `question: How do I…`. */
export function inputPreview(input: Record<string, unknown>, max = 160): string {
  const parts = Object.entries(input).map(([k, v]) => `${k}: ${typeof v === "string" ? v : JSON.stringify(v)}`);
  const s = parts.join("\n");
  return s.length <= max ? s : `${s.slice(0, max - 1)}…`;
}
