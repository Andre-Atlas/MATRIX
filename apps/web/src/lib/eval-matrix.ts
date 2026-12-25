// Pure helpers behind the Eval Matrix page (and the mock API's summary computation).
import { lowerIsBetter } from "./metric-details";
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

/**
 * Who judged a score or an experiment: a real model (`llm`) or the offline heuristic (simulated).
 * `simulated` is null when the server did not say for an LLM judge: the score may be real or simulated
 * (lexical embedder), so it is shown as unknown ("—"), never assumed real (Z1 do ciclo 5, item 7).
 */
export type JudgeProvenance = { kind: JudgeKind; model: string | null; simulated: boolean | null };

const isKind = (v: unknown): v is JudgeKind => v === "llm" || v === "heuristic";

/** Provenance of one cell score; null for metrics no judge scored (latency, contains, ...). Pre-E2 scores only carry `details.judge`. */
export function scoreProvenance(score: MetricScore | null | undefined): JudgeProvenance | null {
  if (!score) return null;
  const kind = isKind(score.judge_kind) ? score.judge_kind : isKind(score.details?.judge) ? score.details.judge : null;
  if (!kind) return null;
  return { kind, model: score.judge_model ?? null, simulated: score.simulated ?? (kind === "heuristic" ? true : null) };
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
    return { kind, model: top?.judge_model ?? meta?.judge_model ?? null, simulated: top?.simulated ?? (kind === "heuristic" ? true : null) };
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
  /**
   * Who judged the values behind this variant × metric: the server's `summary[variant][metric]` provenance
   * when it sends one, else derived from the scores that entered the mean. Null for unjudged metrics.
   */
  provenance: JudgeProvenance | null;
};

export type VariantPerf = { count: number; errors: number; latency_mean: number | null; cost_total: number };

export type MatrixSummary = {
  variants: string[];
  metrics: string[];
  cells: Record<string, Record<string, MetricCell>>;
  /**
   * metric → variants with the best mean (ties kept): the highest, or the lowest where lower is better.
   * Empty when there is nothing to compare, and when the means come from different provenances (a real mean is never ranked against a simulated one).
   */
  best: Record<string, string[]>;
  /** metric → true when its variant means mix real and simulated provenance (so no "best" is marked). */
  mixed_provenance: Record<string, boolean>;
  /** metric → true when a smaller value is the better one (noise_sensitivity). */
  lower_is_better: Record<string, boolean>;
  perf: Record<string, VariantPerf>;
};

const mean = (xs: number[]): number | null => (xs.length ? xs.reduce((a, b) => a + b, 0) / xs.length : null);

/** Variant order: the explicit list first, then any other label in order of first appearance. */
function variantOrder(results: ExperimentResult[], variants?: string[]): string[] {
  const out = [...(variants ?? [])];
  for (const r of results) if (!out.includes(r.variant)) out.push(r.variant);
  return out;
}

/** Provenance of the scores that entered one mean (same rule as the server's `_aggregate`). */
function poolProvenance(scores: MetricScore[]): JudgeProvenance | null {
  const ps = scores.map(scoreProvenance).filter((p): p is JudgeProvenance => p !== null);
  if (!ps.length) return null;
  const kinds = new Set(ps.map((p) => p.kind));
  const models = new Set(ps.map((p) => p.model));
  // All simulated → simulated; any score of unknown provenance → unknown (never concluded real).
  const simulated = ps.every((p) => p.simulated === true) ? true : ps.some((p) => p.simulated === null) ? null : false;
  // Mixed kinds only survive when no real value exists; the simulated side then decides the label.
  const kind = kinds.size === 1 ? ps[0].kind : simulated === true ? "heuristic" : "llm";
  return { kind, model: models.size === 1 ? ps[0].model : null, simulated };
}

/**
 * The server's provenance for `summary[variant][metric]`, when it sends one with a judge kind (E2 on).
 * Null otherwise: no aggregate, an unjudged metric, an older server, or `judge_kind: null` (mixed kinds),
 * in which cases the caller derives it from the cell scores.
 */
export function serverCellProvenance(
  summary: ExperimentSummary | null | undefined,
  variant: string,
  metric: string,
): (JudgeProvenance & { simulated_excluded: number | null }) | null {
  if (variant === SUMMARY_META_KEY) return null;
  const agg = (summary?.[variant] as Record<string, MetricAggregate> | undefined)?.[metric];
  if (!agg || typeof agg !== "object" || !isKind(agg.judge_kind)) return null;
  return {
    kind: agg.judge_kind,
    model: agg.judge_model ?? null,
    // Without the server's flag an LLM mean is not concluded real: null (unknown); the heuristic is always simulated.
    simulated: typeof agg.simulated === "boolean" ? agg.simulated : agg.judge_kind === "heuristic" ? true : null,
    simulated_excluded: typeof agg.simulated_excluded === "number" ? agg.simulated_excluded : null,
  };
}

/** Provenance class used to decide whether two means can be ranked against each other. */
const provenanceClass = (p: JudgeProvenance | null): "none" | "real" | "simulated" | "unknown" =>
  p === null ? "none" : p.simulated === true ? "simulated" : p.simulated === false ? "real" : "unknown";

export function summarizeMatrix(
  results: ExperimentResult[],
  metrics: (MetricSpec | string)[],
  variants?: string[],
  /** The experiment's server summary: its per variant × metric provenance wins over the derived one. */
  serverSummary?: ExperimentSummary | null,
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
      const server = serverCellProvenance(serverSummary, v, m);
      cells[v][m] = {
        mean: mean(values),
        pass_rate: verdicts.length ? verdicts.filter(Boolean).length / verdicts.length : null,
        n: values.length,
        not_evaluated: all.filter(isNotEvaluated).length,
        simulated_excluded: server?.simulated_excluded ?? (mixed ? fake.length : 0),
        provenance: server ? { kind: server.kind, model: server.model, simulated: server.simulated } : poolProvenance(scored),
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
  const mixedProvenance: MatrixSummary["mixed_provenance"] = {};
  const types = new Map(metrics.map((m): [string, string] => (typeof m === "string" ? [m, m] : [metricKey(m), m.type])));
  const lower = Object.fromEntries(names.map((m) => [m, lowerIsBetter(types.get(m) ?? m, results.map((r) => r.scores[m]))]));
  for (const m of names) {
    const scored = order.filter((v) => cells[v][m].mean !== null);
    const classes = new Set(scored.map((v) => provenanceClass(cells[v][m].provenance)));
    // A mean of unknown provenance may be simulated: it is not ranked against any other either.
    mixedProvenance[m] = (classes.has("simulated") || classes.has("unknown")) && classes.size > 1;
    if (scored.length < 2 || mixedProvenance[m]) {
      best[m] = [];
      continue;
    }
    const means = scored.map((v) => cells[v][m].mean!);
    const top = lower[m] ? Math.min(...means) : Math.max(...means);
    const winners = scored.filter((v) => Math.abs(cells[v][m].mean! - top) < 1e-9);
    best[m] = winners.length === scored.length ? [] : winners;
  }

  return { variants: order, metrics: names, cells, best, mixed_provenance: mixedProvenance, lower_is_better: lower, perf };
}

const sameProvenance = (a: JudgeProvenance, b: JudgeProvenance) =>
  a.kind === b.kind && a.model === b.model && a.simulated === b.simulated;

/**
 * The one provenance shared by every variant of a metric column (shown once in its header), or "per-cell"
 * when the variants differ (each cell then shows its own badge). Null when no cell was judged.
 */
export function columnProvenance(summary: MatrixSummary, metric: string): JudgeProvenance | "per-cell" | null {
  const ps = summary.variants
    .map((v) => summary.cells[v]?.[metric]?.provenance ?? null)
    .filter((p): p is JudgeProvenance => p !== null);
  if (!ps.length) return null;
  return ps.every((p) => sameProvenance(p, ps[0])) ? ps[0] : "per-cell";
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
