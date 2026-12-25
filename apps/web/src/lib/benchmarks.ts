import { VARIANT_COLORS } from "./mlops-tokens";
import type {
  BenchmarkCatalogTask,
  BenchmarkRun,
  BenchmarkSuite,
  BenchmarkTaskResult,
} from "./types";

export interface BenchmarkKpis {
  totalRuns: number;
  runningRuns: number;
  completedRuns: number;
  avgMmluPro: number | null;
  avgMultimodal: number | null;
  activeGpuRunners: number;
  totalGpus: number | null;
  runnerBackends: string[];
}

export interface BenchmarkFilterState {
  search: string;
  suite: "all" | BenchmarkSuite;
  eval_mode: string;
  runner: string;
  status: string;
}

export interface TaskBreakdownDetail {
  taskName: string;
  modelName: string;
  runName: string;
  runId: string;
  suite: BenchmarkSuite;
  evalMode: string;
  numFewshot: number;
  sampleCount: number | null;
  primaryMetric: string;
  primaryScore: number;
  logitsAcc: number | null;
  genAcc: number | null;
  parseErrorPct: number | null;
  sympyEquivAcc: number | null;
  latencyP50: number | null;
  latencyP95: number | null;
  allMetrics: Record<string, number>;
}

export const LM_EVAL_TASKS: { key: string; label: string; desc: string }[] = [
  { key: "mmlu_pro", label: "MMLU-Pro", desc: "Complex 14-choice professional knowledge reasoning" },
  { key: "gpqa_diamond", label: "GPQA-Diamond", desc: "Graduate-level Google-proof physics/chemistry/biology" },
  { key: "ifeval", label: "IFEval", desc: "Instruction-following with strict verifiable formatting constraints" },
  { key: "bbh", label: "BBH", desc: "Big-Bench Hard algorithmic, logical and symbolic subtasks" },
  { key: "humaneval", label: "HumanEval", desc: "Python coding benchmark (pass@1 single attempt)" },
  { key: "gsm8k", label: "GSM8K", desc: "Grade school 8-step mathematical word problems" },
];

export const VLM_EVAL_TASKS: { key: string; label: string; desc: string }[] = [
  { key: "mmmu_pro", label: "MMMU-Pro", desc: "Multimodal college-level multi-discipline visual exam" },
  { key: "mathvista", label: "MathVista", desc: "Visual math, diagrams and geometric reasoning" },
  { key: "docvqa", label: "DocVQA", desc: "Document Visual QA over scanned forms, invoices and papers" },
  { key: "chartqa", label: "ChartQA", desc: "Reasoning over visual plots, bar charts and line diagrams" },
  { key: "ocrbench", label: "OCRBench", desc: "Dense text recognition and fine-grained scene text" },
  { key: "pope", label: "POPE", desc: "Polling-based visual hallucination and object presence probing" },
  { key: "vidore", label: "ViDoRe", desc: "Visual document retrieval and ColPali embedding benchmark" },
];

export function getVariantColor(index: number): string {
  return VARIANT_COLORS[index % VARIANT_COLORS.length];
}

export function formatPercent(value: number | null | undefined, decimals = 1): string {
  if (value === null || value === undefined || Number.isNaN(value)) {
    return "—";
  }
  const pct = value <= 1.0 ? value * 100 : value;
  return `${pct.toFixed(decimals)}%`;
}

const SUMMARY_META_KEYS = new Set([
  "mean_primary_score",
  "total_tasks",
  "total_samples",
  "avg_score",
]);

/**
 * Extracts per-task numeric scores from `summary_metrics`.
 * Canonical backend runs store them under `summary_metrics.tasks` while legacy/mock
 * payloads store flat top-level task keys alongside metadata keys like `avg_score`.
 */
export function extractSummaryTaskScores(
  summaryMetrics: Record<string, unknown> | null | undefined,
): Record<string, number> {
  if (!summaryMetrics || typeof summaryMetrics !== "object") {
    return {};
  }
  const nested = summaryMetrics.tasks;
  if (nested && typeof nested === "object" && !Array.isArray(nested)) {
    const out: Record<string, number> = {};
    for (const [k, v] of Object.entries(nested as Record<string, unknown>)) {
      if (typeof v === "number" && Number.isFinite(v)) {
        out[k] = v;
      }
    }
    return out;
  }
  const out: Record<string, number> = {};
  for (const [k, v] of Object.entries(summaryMetrics)) {
    if (!SUMMARY_META_KEYS.has(k) && typeof v === "number" && Number.isFinite(v)) {
      out[k] = v;
    }
  }
  return out;
}

export function computeBenchmarkKpis(runs: BenchmarkRun[]): BenchmarkKpis {
  const totalRuns = runs.length;
  const runningRuns = runs.filter((r) => r.status === "running").length;
  const completedRuns = runs.filter((r) => r.status === "completed").length;

  // Avg MMLU-Pro
  const mmluScores: number[] = [];
  // Avg Multimodal (MMMU/DocVQA/MathVista/ChartQA/OCRBench/POPE/ViDoRe)
  const multimodalScores: number[] = [];

  const backendsSet = new Set<string>();
  let activeGpus = 0;
  let configuredTotalGpus: number | null = null;

  for (const r of runs) {
    if (r.runner_backend) {
      backendsSet.add(r.runner_backend);
    }

    const totalGpusCfg = r.runner_config?.total_gpus;
    if (typeof totalGpusCfg === "number" && Number.isFinite(totalGpusCfg) && totalGpusCfg > 0) {
      configuredTotalGpus = Math.max(configuredTotalGpus ?? 0, totalGpusCfg);
    }

    const tpRaw = r.runner_config?.tensor_parallel_size;
    const tp = typeof tpRaw === "number" && Number.isFinite(tpRaw) && tpRaw > 0 ? tpRaw : 1;
    if (r.status === "running") {
      activeGpus += tp;
    }

    if (r.status === "completed") {
      if (r.task_results && r.task_results.length > 0) {
        for (const tr of r.task_results) {
          if (tr.task_name === "mmlu_pro") {
            mmluScores.push(tr.primary_score);
          }
          if (tr.modality === "multimodal" || r.suite === "vlmevalkit") {
            multimodalScores.push(tr.primary_score);
          }
        }
      } else if (r.summary_metrics) {
        const taskScores = extractSummaryTaskScores(
          r.summary_metrics as Record<string, unknown>,
        );
        if (typeof taskScores.mmlu_pro === "number") {
          mmluScores.push(taskScores.mmlu_pro);
        }
        if (r.suite === "vlmevalkit") {
          for (const v of Object.values(taskScores)) {
            multimodalScores.push(v);
          }
        }
      }
    }
  }

  const avgMmluPro =
    mmluScores.length > 0
      ? mmluScores.reduce((acc, s) => acc + s, 0) / mmluScores.length
      : null;

  const avgMultimodal =
    multimodalScores.length > 0
      ? multimodalScores.reduce((acc, s) => acc + s, 0) / multimodalScores.length
      : null;

  const runnerBackends = Array.from(backendsSet);

  return {
    totalRuns,
    runningRuns,
    completedRuns,
    avgMmluPro,
    avgMultimodal,
    activeGpuRunners: activeGpus,
    totalGpus: configuredTotalGpus,
    runnerBackends,
  };
}

export function filterBenchmarkRuns(
  runs: BenchmarkRun[],
  filters: Partial<BenchmarkFilterState>,
): BenchmarkRun[] {
  return runs.filter((run) => {
    if (filters.suite && filters.suite !== "all" && run.suite !== filters.suite) {
      return false;
    }
    if (filters.eval_mode && filters.eval_mode !== "all") {
      if (run.eval_mode !== filters.eval_mode) {
        // Also check task_results eval_mode
        const hasMatchingTask = run.task_results?.some(
          (t) => t.eval_mode === filters.eval_mode,
        );
        if (!hasMatchingTask) return false;
      }
    }
    if (filters.runner && filters.runner !== "all") {
      const b = (run.runner_backend || "").toLowerCase();
      const target = filters.runner.toLowerCase();
      if (!b.includes(target) && target !== b) return false;
    }
    if (filters.status && filters.status !== "all" && run.status !== filters.status) {
      return false;
    }
    if (filters.search && filters.search.trim()) {
      const q = filters.search.trim().toLowerCase();
      const nameMatch = run.name.toLowerCase().includes(q);
      const modelMatch = run.target_model.toLowerCase().includes(q);
      const taskMatch = run.tasks.some((t) => t.toLowerCase().includes(q));
      if (!nameMatch && !modelMatch && !taskMatch) return false;
    }
    return true;
  });
}

export function getTaskResultFromRun(
  run: BenchmarkRun,
  taskName: string,
): BenchmarkTaskResult | null {
  if (run.task_results && run.task_results.length > 0) {
    const found = run.task_results.find(
      (t) => t.task_name.toLowerCase() === taskName.toLowerCase(),
    );
    if (found) return found;
  }
  // Check summary metrics (canonical nested `summary_metrics.tasks` or flat legacy keys)
  const taskScores = extractSummaryTaskScores(
    run.summary_metrics as Record<string, unknown> | undefined,
  );
  const matchedKey = Object.keys(taskScores).find(
    (k) => k.toLowerCase() === taskName.toLowerCase(),
  );
  if (matchedKey !== undefined) {
    const score = taskScores[matchedKey];
    return {
      id: `synth-${run.id}-${taskName}`,
      project_id: run.project_id,
      benchmark_run_id: run.id,
      task_name: taskName,
      modality: run.suite === "vlmevalkit" ? "multimodal" : "text",
      eval_mode: run.eval_mode,
      num_fewshot: run.num_fewshot,
      sample_count: null,
      primary_metric: "score",
      primary_score: score,
      metrics: { score },
      latency_ms_p50: null,
      latency_ms_p95: null,
      created_at: run.created_at,
    };
  }
  return null;
}

export function extractTaskBreakdown(
  run: BenchmarkRun,
  taskName: string,
): TaskBreakdownDetail {
  const tr = getTaskResultFromRun(run, taskName);
  const metrics = tr?.metrics ?? {};

  const logitsAcc =
    typeof metrics.logits_acc === "number"
      ? metrics.logits_acc
      : typeof metrics.acc_norm === "number"
        ? metrics.acc_norm
        : null;

  const genAcc =
    typeof metrics.gen_acc === "number"
      ? metrics.gen_acc
      : typeof metrics.acc === "number"
        ? metrics.acc
        : tr && tr.eval_mode !== "loglikelihood"
          ? tr.primary_score
          : null;

  const parseErrorPct =
    typeof metrics.parse_error_pct === "number"
      ? metrics.parse_error_pct
      : null;

  const sympyEquivAcc =
    typeof metrics.sympy_equiv_acc === "number"
      ? metrics.sympy_equiv_acc
      : null;

  return {
    taskName,
    modelName: run.target_model,
    runName: run.name,
    runId: run.id,
    suite: run.suite,
    evalMode: tr?.eval_mode ?? run.eval_mode,
    numFewshot: tr?.num_fewshot ?? run.num_fewshot,
    sampleCount: tr?.sample_count ?? null,
    primaryMetric: tr?.primary_metric ?? "score",
    primaryScore: tr?.primary_score ?? 0,
    logitsAcc,
    genAcc,
    parseErrorPct,
    sympyEquivAcc,
    latencyP50: tr?.latency_ms_p50 ?? null,
    latencyP95: tr?.latency_ms_p95 ?? null,
    allMetrics: metrics,
  };
}

// ── Pure SVG Radar & Grouped Bar Math ───────────────────────────────────────

export interface RadarPoint {
  x: number;
  y: number;
  angle: number;
  task: string;
  score: number;
}

export function polarToCartesian(
  centerX: number,
  centerY: number,
  radius: number,
  angleInRadians: number,
): { x: number; y: number } {
  return {
    // rounded: the server (Node) and the browser can differ in the last digits of sin/cos, and a text
    // attribute that differs by one digit fails hydration (React #418)
    x: Math.round((centerX + radius * Math.sin(angleInRadians)) * 100) / 100,
    y: Math.round((centerY - radius * Math.cos(angleInRadians)) * 100) / 100,
  };
}

export function getRadarAxisPoints(
  tasks: { key: string; label: string }[],
  centerX: number,
  centerY: number,
  radius: number,
): { key: string; label: string; x: number; y: number; angle: number }[] {
  const n = tasks.length;
  if (n === 0) return [];
  const step = (2 * Math.PI) / n;
  return tasks.map((t, i) => {
    const angle = i * step;
    const pt = polarToCartesian(centerX, centerY, radius, angle);
    return { ...t, ...pt, angle };
  });
}

export function calculateRadarPolygon(
  tasks: { key: string; label: string }[],
  run: BenchmarkRun,
  centerX: number,
  centerY: number,
  maxRadius: number,
): { pointsString: string; points: RadarPoint[] } {
  const n = tasks.length;
  if (n === 0) return { pointsString: "", points: [] };
  const step = (2 * Math.PI) / n;

  const points: RadarPoint[] = tasks.map((task, i) => {
    const angle = i * step;
    const tr = getTaskResultFromRun(run, task.key);
    const score = tr ? tr.primary_score : 0;
    const clamped = Math.max(0, Math.min(1, score));
    const r = clamped * maxRadius;
    const { x, y } = polarToCartesian(centerX, centerY, r, angle);
    return { x, y, angle, task: task.label, score };
  });

  const pointsString = points.map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(" ");
  return { pointsString, points };
}
