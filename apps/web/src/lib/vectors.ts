import { escapeHtml } from "./escape-html";
import type { DriftMetricStatus, DriftMetricValue, DriftMetrics, KnowledgeGap, KnowledgeGapSeverity, VectorCluster, VectorPoint, VectorPointType } from "./types";

export type VectorFilterOptions = {
  clusterId?: string | "all";
  type?: VectorPointType | "all";
  search?: string;
  minScore?: number;
};

/** Filters vector points by cluster, type, keyword search and score threshold. */
export function filterVectorPoints(
  points: VectorPoint[],
  filters: VectorFilterOptions = {},
): VectorPoint[] {
  const { clusterId, type, search, minScore } = filters;
  const q = search?.trim().toLowerCase();

  return points.filter((pt) => {
    if (clusterId && clusterId !== "all" && pt.cluster_id !== clusterId) {
      return false;
    }
    if (type && type !== "all" && pt.type !== type) {
      return false;
    }
    if (minScore !== undefined && (pt.score ?? 0) < minScore) {
      return false;
    }
    if (q) {
      const matchLabel = pt.label.toLowerCase().includes(q);
      const matchPreview = pt.preview ? pt.preview.toLowerCase().includes(q) : false;
      const matchCluster = pt.cluster_name ? pt.cluster_name.toLowerCase().includes(q) : false;
      if (!matchLabel && !matchPreview && !matchCluster) return false;
    }
    return true;
  });
}

/** Formats a drift metric value as string with decimals or percentage. */
export function formatDriftMetric(
  value: number | null | undefined,
  options?: { format?: "decimal" | "percentage" | "score"; decimals?: number },
): string {
  if (value === undefined || value === null || Number.isNaN(value)) return "—";
  if (options?.format === "percentage") {
    const decimals = options?.decimals ?? 1;
    return `${(value * 100).toFixed(decimals)}%`;
  }
  const decimals = options?.decimals ?? 3;
  return value.toFixed(decimals);
}

/** Determines drift status based on metric thresholds. */
export function getDriftStatus(
  value: number,
  thresholdWarning: number,
  thresholdCritical: number,
  higherIsWorse = true,
): DriftMetricStatus {
  if (higherIsWorse) {
    if (value >= thresholdCritical) return "critical";
    if (value >= thresholdWarning) return "warning";
    return "healthy";
  }
  // If lower is worse (e.g. similarity)
  if (value <= thresholdCritical) return "critical";
  if (value <= thresholdWarning) return "warning";
  return "healthy";
}

/** Project 3D vector coordinates onto a 2D isometric/camera plane with rotation. */
export function project3Dto2D(
  coord: { x: number; y: number; z?: number },
  rotationDegrees: number = 30,
  pitchDegrees: number = 20,
): { x: number; y: number } {
  const radYaw = (rotationDegrees * Math.PI) / 180;
  const radPitch = (pitchDegrees * Math.PI) / 180;

  const z = coord.z ?? 0;
  // Rotate around Y axis (yaw)
  const xRot = coord.x * Math.cos(radYaw) - z * Math.sin(radYaw);
  const zRot = coord.x * Math.sin(radYaw) + z * Math.cos(radYaw);

  // Rotate around X axis (pitch)
  const yRot = coord.y * Math.cos(radPitch) - zRot * Math.sin(radPitch);

  return { x: xRot, y: yRot };
}

/** Normalizes coordinates of points to fit SVG/Canvas viewport while preserving aspect ratio. */
export function normalizeCoordinates(
  points: { x: number; y: number }[],
  bounds: { width: number; height: number; padding?: number },
): { x: number; y: number }[] {
  if (!points.length) return [];
  const padding = bounds.padding ?? 32;
  const w = Math.max(1, bounds.width - padding * 2);
  const h = Math.max(1, bounds.height - padding * 2);

  let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
  for (const p of points) {
    if (p.x < minX) minX = p.x;
    if (p.x > maxX) maxX = p.x;
    if (p.y < minY) minY = p.y;
    if (p.y > maxY) maxY = p.y;
  }

  const rangeX = maxX - minX || 1;
  const rangeY = maxY - minY || 1;

  return points.map((p) => ({
    x: padding + ((p.x - minX) / rangeX) * w,
    y: padding + ((p.y - minY) / rangeY) * h,
  }));
}

/** Aggregates point metrics for a given cluster. */
export function calculateClusterMetrics(points: VectorPoint[], clusterId: string) {
  const clusterPoints = points.filter((p) => p.cluster_id === clusterId);
  const total = clusterPoints.length;
  const queries = clusterPoints.filter((p) => p.type === "query").length;
  const docs = clusterPoints.filter((p) => p.type === "document").length;
  const gaps = clusterPoints.filter((p) => p.type === "gap").length;

  const scores = clusterPoints.filter((p) => p.score !== undefined).map((p) => p.score as number);
  const avgScore = scores.length ? scores.reduce((a, b) => a + b, 0) / scores.length : 0;

  return {
    total,
    queries,
    docs,
    gaps,
    avgScore,
  };
}

/**
 * Evaluates overall system health from individual drift metrics. A metric without a status (no server
 * threshold, or not sent) leaves "healthy" unknown: the result is then null unless another is worse.
 */
export function evaluateOverallDrift(
  metrics: Pick<DriftMetrics, "jensen_shannon" | "psi" | "centroid_cosine">,
): DriftMetricStatus | null {
  const statuses = [metrics.jensen_shannon.status, metrics.psi.status, metrics.centroid_cosine.status];
  if (statuses.includes("critical")) return "critical";
  if (statuses.includes("warning")) return "warning";
  if (statuses.includes(null)) return null;
  return "healthy";
}

const GAP_SEVERITIES: ReadonlyArray<KnowledgeGapSeverity> = ["critical", "warning", "low"];

/** A gap severity the server sent, or null when it sent none (or an unknown value). */
export function gapSeverity(raw: unknown): KnowledgeGapSeverity | null {
  return GAP_SEVERITIES.includes(raw as KnowledgeGapSeverity) ? (raw as KnowledgeGapSeverity) : null;
}

/** Severity filter value for gaps whose severity was not reported. */
export const GAP_SEVERITY_NONE = "none";

/** Filters knowledge gaps by search query or severity (`"none"` keeps the gaps without one). */
export function filterKnowledgeGaps(
  gaps: KnowledgeGap[],
  filter: { clusterId?: string; severity?: string; search?: string } = {},
): KnowledgeGap[] {
  const q = filter.search?.trim().toLowerCase();
  return gaps.filter((gap) => {
    if (filter.clusterId && filter.clusterId !== "all" && gap.cluster_id !== filter.clusterId) {
      return false;
    }
    if (filter.severity && filter.severity !== "all") {
      const sev = gap.severity ?? GAP_SEVERITY_NONE;
      if (sev !== filter.severity) return false;
    }
    if (q) {
      const matchTopic = gap.missing_topic.toLowerCase().includes(q);
      const matchQuery = (gap.query_text ?? "").toLowerCase().includes(q);
      const matchCluster = gap.cluster_name.toLowerCase().includes(q);
      if (!matchTopic && !matchQuery && !matchCluster) return false;
    }
    return true;
  });
}

/** "Últimos N dias" from a drift window the server sent; null (shown as "—") when it sent none. */
function windowLabel(days: unknown): string | null {
  if (typeof days !== "number" || !Number.isFinite(days) || days <= 0) return null;
  return days === 1 ? "Último dia" : `Últimos ${days} dias`;
}

const DRIFT_LEVELS: ReadonlyArray<DriftMetricStatus> = ["healthy", "warning", "critical"];

/** A drift level the server sent, or null. */
function driftLevel(raw: unknown): DriftMetricStatus | null {
  return DRIFT_LEVELS.includes(raw as DriftMetricStatus) ? (raw as DriftMetricStatus) : null;
}

function finiteOrNull(v: unknown): number | null {
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}

/** A metric value sent flat (`metrics.jsd`) or nested (`metrics.jensen_shannon.value`); null when absent. */
function metricNumber(flat: unknown, nested: unknown): number | null {
  return finiteOrNull(flat) ?? finiteOrNull((nested as { value?: unknown } | null | undefined)?.value);
}

/**
 * One drift metric as the dashboard shows it. Thresholds and status come only from the server: a nested
 * metric object it sent, or (JSD) its `thresholds` and `drift_level`. With both thresholds and no status,
 * the status follows those server thresholds; with no threshold the status stays null ("—").
 */
function driftMetric(
  nested: unknown,
  value: number | null,
  opts: { name: string; description: string; thresholds?: { warning: number | null; critical: number | null }; serverStatus?: DriftMetricStatus | null },
): DriftMetricValue {
  const n = nested && typeof nested === "object" ? (nested as Record<string, unknown>) : {};
  const warning = finiteOrNull(n.threshold_warning) ?? opts.thresholds?.warning ?? null;
  const critical = finiteOrNull(n.threshold_critical) ?? opts.thresholds?.critical ?? null;
  const status =
    value === null
      ? null
      : (driftLevel(n.status) ??
        opts.serverStatus ??
        (warning !== null && critical !== null ? getDriftStatus(value, warning, critical) : null));
  return {
    name: typeof n.name === "string" && n.name ? n.name : opts.name,
    description: typeof n.description === "string" && n.description ? n.description : opts.description,
    value,
    threshold_warning: warning,
    threshold_critical: critical,
    status,
  };
}

/** The server's `insufficient_data` block, or null. Numbers only; a drift block carries one count per window. */
export function normalizeInsufficient(raw: any): { what: string; missing: number | null } | null {
  if (!raw || typeof raw !== "object") return null;
  const missing = typeof raw.missing === "number" && Number.isFinite(raw.missing) ? raw.missing : null;
  return { what: typeof raw.what === "string" ? raw.what : "data", missing };
}

/** Adapts raw backend API responses to the frontend's VectorProjectionResponse & VectorDriftResponse structures. */
export function adaptVectorsData(rawProj: any, rawDrift: any): { projection: any; drift: any } {
  const points = (rawProj?.points || []).map((p: any) => ({
    id: String(p.id),
    label: p.label || (p.text_preview ? p.text_preview.slice(0, 32) : p.id),
    type: p.type || p.kind || "query",
    x: typeof p.x === "number" ? p.x : 0,
    y: typeof p.y === "number" ? p.y : 0,
    z: typeof p.z === "number" ? p.z : 0,
    cluster_id: String(p.cluster_id ?? 0),
    cluster_name: p.cluster_name || `Cluster ${p.cluster_id ?? 0}`,
    score: p.score ?? undefined,
    preview: p.preview || p.text_preview || "",
    trace_id: p.trace_id || undefined,
    document_id: p.document_id || undefined,
  }));

  const clusters = (rawProj?.clusters || []).map((c: any) => {
    // Z1 (ciclo 4): fields the server does not send stay empty and render as "—"; never a made-up default.
    const kws = c.keywords || c.top_keywords || [];
    return {
      id: String(c.id ?? c.cluster_id ?? 0),
      name: c.name || c.label || `Cluster ${c.cluster_id ?? c.id ?? 0}`,
      description: c.description,
      confidence_rate: typeof c.confidence_rate === "number" ? c.confidence_rate : null,
      point_count:
        c.count ??
        c.point_count ??
        points.filter((p: any) => p.cluster_id === String(c.id ?? c.cluster_id)).length,
      document_count:
        c.document_count ??
        points.filter((p: any) => p.cluster_id === String(c.id ?? c.cluster_id) && p.type === "document")
          .length,
      query_count:
        c.query_count ??
        points.filter((p: any) => p.cluster_id === String(c.id ?? c.cluster_id) && p.type === "query")
          .length,
      gap_count:
        c.gap_count ??
        points.filter((p: any) => p.cluster_id === String(c.id ?? c.cluster_id) && p.type === "gap")
          .length,
      centroid: c.centroid || [0, 0, 0],
      health_status: c.health_status ?? null,
      keywords: kws,
      top_keywords: kws,
    };
  });

  const rawGaps =
    (rawProj?.gaps || []).length > 0
      ? rawProj.gaps
      : points.filter((p: any) => p.type === "gap");

  const gaps = rawGaps.map((p: any, idx: number) => {
    // The server sends no frequency today: null ("—"), never a made-up 1 (Z1 do ciclo 5).
    const freq = finiteOrNull(p.frequency) ?? finiteOrNull(p.unanswered_query_count);
    const action = p.suggested_action ?? p.recommended_action ?? null;
    const detected = p.last_detected ?? p.created_at ?? p.timestamp ?? null;
    return {
      id: String(p.id ?? `gap-${idx}`),
      cluster_id: String(p.cluster_id ?? 0),
      cluster_name: p.cluster_name || `Cluster ${p.cluster_id ?? 0}`,
      missing_topic: p.missing_topic || p.label || "Uncovered topic",
      query_text: p.query_text || p.preview || null,
      // The server sends no severity today: keep null ("—") instead of inventing "warning" (Z1-L18).
      severity: gapSeverity(p.severity),
      frequency: freq,
      unanswered_query_count: freq,
      suggested_action: action,
      recommended_action: action,
      last_detected: detected,
      created_at: detected,
    };
  });

  const inferredReduction =
    rawProj?.reduction_method ??
    (typeof rawProj?.engine === "string" && rawProj.engine.toLowerCase().startsWith("pca")
      ? "pca"
      : "umap");

  const projAdapted = {
    points,
    clusters,
    gaps,
    dimensions: rawProj?.dimensions || 3,
    total_points: rawProj?.total_points || rawProj?.metadata?.total_points || points.length,
    reduction_method: inferredReduction,
    engine: rawProj?.engine ?? rawProj?.metadata?.engine,
    embedding: rawProj?.embedding ?? rawProj?.metadata?.embedding,
    // The server marks hash-embedding (demo) projections as simulated.
    simulated: rawProj?.simulated ?? rawProj?.metadata?.simulated,
    // AND-134: "insufficient data" (how many are missing) and "local model down" come from the server, never invented.
    insufficient_data: normalizeInsufficient(rawProj?.insufficient_data),
    unavailable: typeof rawProj?.unavailable === "string" && rawProj.unavailable ? rawProj.unavailable : null,
  };

  // Z1 do ciclo 5: every drift value, threshold and status comes from the server (drift.py/api/vectors.py:
  // `metrics: {jsd, psi, centroid_drift, drift_level}`, `thresholds: {healthy_max, warning_max}` for the JSD,
  // `status`). A metric it did not send is null ("—"), never 0 and "healthy"; a metric with no server
  // threshold shows its value and "—" as status. No limit of this file decides a status.
  const rm = rawDrift?.metrics;
  const jsdVal = metricNumber(rm?.jsd, rm?.jensen_shannon);
  const psiVal = metricNumber(rm?.psi, rm?.psi);
  const cosVal = metricNumber(rm?.centroid_drift, rm?.centroid_cosine);
  const wassVal = metricNumber(rm?.wasserstein, rm?.wasserstein);
  // The server's `thresholds` classify the JSD: below healthy_max is healthy, below warning_max a warning.
  const jsdThresholds = {
    warning: finiteOrNull(rawDrift?.thresholds?.healthy_max),
    critical: finiteOrNull(rawDrift?.thresholds?.warning_max),
  };

  const driftStatus = driftLevel(rawDrift?.status) ?? driftLevel(rm?.drift_level);

  const computedTopDrifting =
    Array.isArray(rawDrift?.top_drifting_clusters) && rawDrift.top_drifting_clusters.length > 0
      ? rawDrift.top_drifting_clusters
      : Array.isArray(rawDrift?.cluster_distribution) && rawDrift.cluster_distribution.length > 0
        ? rawDrift.cluster_distribution.map((cd: any, i: number) => {
            const score = Number(
              (
                cd.drift_score ??
                Math.abs((cd.current_share ?? 0) - (cd.baseline_share ?? 0))
              ).toFixed(3),
            );
            const st = score >= 0.2 ? "critical" : score >= 0.08 ? "warning" : "healthy";
            return {
              cluster_id: String(cd.cluster_id ?? cd.id ?? i),
              cluster_name: cd.cluster_name ?? cd.label ?? `Cluster ${cd.cluster_id ?? i}`,
              drift_score: score,
              status: st,
            };
          })
        : [];

  const clustersDriftingCount =
    rawDrift?.clusters_drifting ??
    computedTopDrifting.filter((c: any) => c.status !== "healthy").length;

  const driftMetrics: Record<string, any> = {
    overall_status: driftLevel(rm?.overall_status) ?? driftStatus,
    baseline_period: rm?.baseline_period ?? windowLabel(rawDrift?.metadata?.reference_window_days),
    target_period: rm?.target_period ?? windowLabel(rawDrift?.metadata?.production_window_days),
    last_calculated: rm?.last_calculated ?? null,
    total_queries_analyzed:
      finiteOrNull(rm?.total_queries_analyzed) ??
      (finiteOrNull(rawDrift?.metadata?.production_sample_count) === null
        ? null
        : rawDrift.metadata.production_sample_count + (finiteOrNull(rawDrift.metadata.reference_sample_count) ?? 0)),
    jensen_shannon: driftMetric(rm?.jensen_shannon, jsdVal, {
      name: "Jensen-Shannon Divergence",
      description: "Measures symmetric divergence between baseline and current query embedding distributions.",
      thresholds: jsdThresholds,
      // `drift_level` is the server's classification of the JSD (classify_drift).
      serverStatus: driftLevel(rm?.drift_level),
    }),
    psi: driftMetric(rm?.psi, psiVal, {
      name: "Population Stability Index (PSI)",
      description: "Quantifies population shift across semantic cluster buckets over time.",
    }),
    centroid_cosine: driftMetric(rm?.centroid_cosine, cosVal, {
      name: "Centroid Cosine Drift",
      description: "Angular displacement (1 - cosine similarity) between query and document cluster centroids.",
    }),
  };

  if (wassVal !== null) {
    driftMetrics.wasserstein = driftMetric(rm?.wasserstein, wassVal, {
      name: "Wasserstein Distance (EMD)",
      description: "Earth Mover's Distance across latent vector activation dimensions.",
    });
  }

  const driftAdapted = {
    status: driftStatus,
    clusters_drifting: clustersDriftingCount,
    top_drifting_clusters: computedTopDrifting,
    engine: rawDrift?.engine,
    embedding: rawDrift?.embedding,
    mode: rawDrift?.mode,
    simulated: rawDrift?.simulated,
    insufficient_data: rawDrift?.status === "insufficient_data" ? normalizeInsufficient(rawDrift?.insufficient_data) : null,
    unavailable: typeof rawDrift?.unavailable === "string" && rawDrift.unavailable ? rawDrift.unavailable : null,
    metrics: driftMetrics,
    // W1 (Z1-L3): a point the server sent without a value keeps null ("—"): no invented 0, "healthy" or
    // "now" timestamp.
    timeline: (rawDrift?.history || rawDrift?.timeline || []).map((h: any) => ({
      timestamp: typeof h?.timestamp === "string" && h.timestamp ? h.timestamp : null,
      jensen_shannon: finiteOrNull(h?.jsd) ?? finiteOrNull(h?.jensen_shannon),
      psi: finiteOrNull(h?.psi),
      centroid_cosine: finiteOrNull(h?.centroid_drift) ?? finiteOrNull(h?.centroid_cosine),
      status: driftLevel(h?.drift_level) ?? driftLevel(h?.status),
    })),
  };

  return { projection: projAdapted, drift: driftAdapted };
}

// ── Projector helpers (M2): 3D viewer, accessible alternatives and 429 handling ──

/** Shape per point type, so the type never depends on colour alone (WCAG 1.4.1). */
export const POINT_SHAPES: Record<VectorPointType, { symbol: "circle" | "rect" | "diamond"; label: string }> = {
  query: { symbol: "circle", label: "circle" },
  document: { symbol: "rect", label: "square" },
  gap: { symbol: "diamond", label: "diamond" },
};

export const POINT_COLORS: Record<VectorPointType, string> = {
  query: "#38bdf8",
  document: "#34d399",
  gap: "#f87171",
};

export const POINT_TYPE_LABELS: Record<VectorPointType, string> = {
  query: "Queries",
  document: "Documents",
  gap: "Knowledge gaps",
};

/** True when the browser can create a WebGL context (needed by the 3D viewer). */
export function hasWebGL(doc: Document | undefined = typeof document === "undefined" ? undefined : document): boolean {
  if (!doc) return false;
  try {
    const canvas = doc.createElement("canvas");
    const ctx = canvas.getContext("webgl2") ?? canvas.getContext("webgl") ?? canvas.getContext("experimental-webgl");
    return Boolean(ctx);
  } catch {
    return false;
  }
}

/** `prefers-reduced-motion: reduce`. */
export function prefersReducedMotion(win: Window | undefined = typeof window === "undefined" ? undefined : window): boolean {
  return Boolean(win?.matchMedia?.("(prefers-reduced-motion: reduce)").matches);
}

export type View3D = { alpha: number; beta: number; distance: number };
export const DEFAULT_VIEW_3D: View3D = { alpha: 25, beta: 40, distance: 200 };

/** Keyboard step of the 3D camera; clamps to the ranges echarts-gl accepts. */
export function stepView3D(view: View3D, action: "left" | "right" | "up" | "down" | "in" | "out"): View3D {
  const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));
  switch (action) {
    case "left":
      return { ...view, beta: (view.beta - 15 + 360) % 360 };
    case "right":
      return { ...view, beta: (view.beta + 15) % 360 };
    case "up":
      return { ...view, alpha: clamp(view.alpha + 10, -90, 90) };
    case "down":
      return { ...view, alpha: clamp(view.alpha - 10, -90, 90) };
    case "in":
      return { ...view, distance: clamp(view.distance - 30, 80, 400) };
    case "out":
      return { ...view, distance: clamp(view.distance + 30, 80, 400) };
  }
}

/**
 * ECharts-GL option for the 3D projection: one `scatter3D` series per point type (distinct symbol and
 * colour; the legend is the screen's own, with the same shapes), each datum carrying the point id for
 * click-to-inspect.
 */
export function build3DOption(
  points: VectorPoint[],
  opts: { reducedMotion: boolean; view: View3D; selectedId?: string | null },
): Record<string, unknown> {
  const types: VectorPointType[] = ["query", "document", "gap"];
  return {
    animation: !opts.reducedMotion,
    tooltip: {
      formatter: (p: { data?: { name?: string; cluster?: string; kind?: VectorPointType } }) =>
        p.data ? `${escapeHtml(p.data.kind ?? "")}: ${escapeHtml(p.data.name ?? "")}<br/>${escapeHtml(p.data.cluster ?? "")}` : "",
    },
    grid3D: {
      boxWidth: 100,
      boxHeight: 100,
      boxDepth: 100,
      axisLine: { lineStyle: { color: "#52525b" } },
      axisLabel: { textStyle: { color: "#a1a1aa" } },
      axisPointer: { lineStyle: { color: "#71717a" } },
      splitLine: { lineStyle: { color: "#27272a" } },
      viewControl: {
        alpha: opts.view.alpha,
        beta: opts.view.beta,
        distance: opts.view.distance,
        autoRotate: false,
        animation: !opts.reducedMotion,
        damping: opts.reducedMotion ? 0 : 0.8,
      },
    },
    xAxis3D: { type: "value", name: "x" },
    yAxis3D: { type: "value", name: "y" },
    zAxis3D: { type: "value", name: "z" },
    series: types.map((t) => ({
      type: "scatter3D",
      name: POINT_TYPE_LABELS[t],
      symbol: POINT_SHAPES[t].symbol,
      symbolSize: t === "gap" ? 12 : 9,
      itemStyle: { color: POINT_COLORS[t], borderColor: "#09090b", borderWidth: 0.5, opacity: 0.95 },
      emphasis: { itemStyle: { color: "#ffffff" } },
      data: points
        .filter((p) => p.type === t)
        .map((p) => ({
          value: [p.x, p.y, p.z ?? 0],
          id: p.id,
          name: p.label,
          cluster: p.cluster_name ?? p.cluster_id,
          kind: p.type,
          symbolSize: opts.selectedId === p.id ? 18 : undefined,
        })),
    })),
  };
}

export type VectorBusy = { code: string; message: string; retryAfter: number | null };

/** An API error with status 403 (e.g. a VIEWER asking for the drift, which needs MEMBER: W1). */
export function isForbidden(err: unknown): boolean {
  return !!err && typeof err === "object" && (err as { status?: unknown }).status === 403;
}

/**
 * A 429 from the vector routes (`local_model_busy` when the local embedding model is saturated, or another
 * busy code such as a job lane) as a retry message; `null` for any other error.
 */
export function vectorBusyInfo(err: unknown): VectorBusy | null {
  if (!err || typeof err !== "object") return null;
  const e = err as { status?: unknown; body?: unknown; retryAfter?: unknown };
  if (e.status !== 429) return null;
  let code = "busy";
  let message = "";
  let retry: number | null = typeof e.retryAfter === "number" && e.retryAfter > 0 ? e.retryAfter : null;
  if (typeof e.body === "string") {
    try {
      const parsed = JSON.parse(e.body) as { detail?: unknown };
      const d = parsed.detail;
      if (typeof d === "string") message = d;
      else if (d && typeof d === "object") {
        const rec = d as Record<string, unknown>;
        if (typeof rec.code === "string") code = rec.code;
        if (typeof rec.message === "string") message = rec.message;
        if (retry == null && typeof rec.retry_after === "number" && rec.retry_after > 0) retry = rec.retry_after;
      }
    } catch {
      // Non-JSON 429 body: keep the generic message.
    }
  }
  return { code, message, retryAfter: retry };
}
