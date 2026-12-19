import { isNotEvaluated, scoreProvenance, type JudgeProvenance } from "@/lib/eval-matrix";
import type { ExperimentStatus, MetricScore } from "@/lib/types";
import { SimulatedBadge } from "@/components/ui";

export const field =
  "h-7 rounded-sm border border-zinc-700 bg-zinc-900 px-2 text-zinc-100 placeholder:text-zinc-600 hover:border-zinc-600 disabled:opacity-50";
export const area =
  "w-full rounded-sm border border-zinc-700 bg-zinc-900 px-2 py-1.5 font-mono text-xs leading-relaxed text-zinc-100 placeholder:text-zinc-600 hover:border-zinc-600";
export const label = "flex flex-col gap-1 text-[11px] uppercase tracking-wider text-zinc-400";
export const primaryBtn =
  "h-7 rounded-sm border border-emerald-700/70 bg-emerald-900/40 px-3 text-emerald-200 hover:bg-emerald-900/70 disabled:cursor-not-allowed disabled:opacity-50";
export const secondaryBtn =
  "h-7 rounded-sm border border-zinc-700 bg-zinc-800/60 px-3 text-zinc-200 hover:bg-zinc-700 disabled:cursor-not-allowed disabled:opacity-50";

/** Categorical palette for variants; avoids the emerald/red/amber status hues. */
export const VARIANT_COLORS = ["#38bdf8", "#a78bfa", "#fb923c", "#f472b6", "#22d3ee", "#facc15", "#94a3b8", "#c084fc"];
export const variantColor = (i: number) => VARIANT_COLORS[i % VARIANT_COLORS.length];

export function VariantSwatch({ index }: { index: number }) {
  return <span aria-hidden className="inline-block h-2 w-2 shrink-0 rounded-xs" style={{ background: variantColor(index) }} />;
}

const STATUS_STYLE: Record<ExperimentStatus, { cls: string; dot: string }> = {
  queued: { cls: "border-zinc-700 bg-zinc-900 text-zinc-300", dot: "bg-zinc-500" },
  running: { cls: "border-sky-800/70 bg-sky-950/40 text-sky-300", dot: "bg-sky-400 animate-pulse" },
  done: { cls: "border-emerald-800/60 bg-emerald-950/40 text-emerald-300", dot: "bg-emerald-400" },
  failed: { cls: "border-red-800/70 bg-red-950/50 text-red-300", dot: "bg-red-400" },
};

export function ExperimentStatusBadge({ status }: { status: ExperimentStatus }) {
  const s = STATUS_STYLE[status] ?? STATUS_STYLE.queued;
  return (
    <span className={`inline-flex items-center gap-1 rounded-sm border px-1.5 text-[11px] leading-4 ${s.cls}`}>
      <span aria-hidden className={`h-1.5 w-1.5 rounded-full ${s.dot}`} />
      {status}
    </span>
  );
}

/**
 * Label and reason of a simulated provenance. The heuristic judge is simulated as a whole; an LLM judge is
 * simulated when the metric also needed the embedder and it was the lexical one (ADR-018 §3): then the model
 * did judge, and the badge says so instead of calling it the heuristic judge (Z1-L16).
 */
/** The judge's own justification (`details.judge_text`, cleaned by the server), marked as model output. */
export function judgeTextTitle(score: MetricScore | null | undefined): string {
  const text = score?.details?.judge_text;
  return typeof text === "string" && text ? ` · judge's text (model output): ${text}` : "";
}

export function simulatedJudgeText(p: JudgeProvenance): { label: string; reason: string } {
  if (p.kind === "llm") {
    const who = p.model ? `model ${p.model}` : "a model (name not recorded)";
    return {
      label: "Simulated · lexical embedder",
      reason: `${who} judged with the lexical embedder (simulated), not a real embedding model`,
    };
  }
  return { label: "Simulated · heuristic judge", reason: "lexical scores for tests and demos, not from a model" };
}

/**
 * Who judged: a real model (name shown) or a simulated score ("Simulated"). Distinguished by icon and
 * words, never by colour alone. Renders nothing when no judge scored (provenance null).
 */
export function JudgeBadge({ provenance, className = "" }: { provenance: JudgeProvenance | null; className?: string }) {
  if (!provenance) return null;
  if (provenance.simulated === null) {
    // The server did not say whether this LLM score is real or simulated: neither label is claimed.
    const who = provenance.model ? `model ${provenance.model}` : "a model (name not recorded)";
    const full = `Judge: ${who}; real or simulated not reported by the server`;
    return (
      <span
        title={full}
        className={`inline-flex shrink-0 items-center gap-1 rounded-sm border border-zinc-600 bg-zinc-900 px-1.5 py-0.5 text-[11px] font-semibold leading-4 text-zinc-200 ${className}`}
      >
        <span aria-hidden="true" className="font-mono text-zinc-400">
          ?
        </span>
        <span aria-hidden="true" className="max-w-[16rem] truncate">
          {provenance.model ? `Judge · ${provenance.model} · real/simulated —` : "Judge · real/simulated —"}
        </span>
        <span className="sr-only">{full}</span>
      </span>
    );
  }
  if (provenance.simulated) {
    const { label: text, reason } = simulatedJudgeText(provenance);
    return <SimulatedBadge label={text} reason={reason} className={className} />;
  }
  const text = provenance.model ? `Model judge · ${provenance.model}` : "Model judge";
  const full = provenance.model ? `Judge: real model ${provenance.model}` : "Judge: real model (name not recorded)";
  // The full text is sr-only content (the visible one may be truncated); `title` is only a mouse tooltip (Z1-M10).
  return (
    <span
      title={full}
      className={`inline-flex shrink-0 items-center gap-1 rounded-sm border border-sky-600/70 bg-sky-950/70 px-1.5 py-0.5 text-[11px] font-semibold leading-4 text-sky-100 ${className}`}
    >
      <svg aria-hidden="true" viewBox="0 0 16 16" fill="currentColor" className="h-3 w-3 shrink-0 text-sky-300">
        <path d="M5 1.5A1.5 1.5 0 0 1 6.5 3v.5h3V3a1.5 1.5 0 1 1 1.6 1.5c.5.3.9.8.9 1.5v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6c0-.7.4-1.2.9-1.5A1.5 1.5 0 0 1 5 1.5ZM6 8a1 1 0 1 0 0 2 1 1 0 0 0 0-2Zm4 0a1 1 0 1 0 0 2 1 1 0 0 0 0-2Z" />
      </svg>
      <span aria-hidden="true" className="max-w-[16rem] truncate">
        {text}
      </span>
      <span className="sr-only">{full}</span>
    </span>
  );
}

export function PartialBadge({ meta }: { meta: { cells_failed: number; cells_total: number } }) {
  return (
    <span className="inline-flex items-center rounded-sm border border-red-800/70 bg-red-950/50 px-1.5 text-[11px] leading-4 text-red-300">
      parcial: {meta.cells_failed} de {meta.cells_total} células com erro
    </span>
  );
}

function provenanceTitle(score: MetricScore | undefined): string {
  const p = scoreProvenance(score);
  if (!p) return "";
  if (p.simulated === null) return ` · judged by ${p.model ?? "a model"} (real or simulated not reported)`;
  if (!p.simulated) return ` · judged by ${p.model ?? "a model"}`;
  return p.kind === "llm"
    ? ` · simulated (${p.model ?? "a model"} judged with the lexical embedder)`
    : " · simulated (heuristic judge)";
}

/** A metric value with 2 decimals, or "—" when there is none (never a made-up or "n/a" value). */
export function formatMetricValue(v: number | null | undefined): string {
  return typeof v === "number" && Number.isFinite(v) ? v.toFixed(2) : "—";
}

/** Green pass / red fail / grey n/a. Shows the value with 2 decimals. A cell the judge could not score reads "not evaluated", never 0 or pass. */
export function MetricChip({ name, score, dim = false }: { name: string; score: MetricScore | undefined; dim?: boolean }) {
  if (isNotEvaluated(score)) {
    return (
      <span
        title={`${name}: not evaluated${score?.reason ? ` — ${score.reason}` : ""}`}
        className={`inline-flex items-center gap-1 rounded-sm border border-zinc-600 bg-zinc-900 px-1 text-[10px] leading-4 text-zinc-300 ${dim ? "opacity-40" : ""}`}
      >
        <span aria-hidden className="font-mono text-zinc-400">
          ⊘
        </span>
        <span className="max-w-28 truncate">{name}</span>
        <span>not evaluated</span>
      </span>
    );
  }
  const passed = score?.passed;
  const cls =
    passed === true
      ? "border-emerald-800/60 bg-emerald-950/40 text-emerald-300"
      : passed === false
        ? "border-red-800/70 bg-red-950/50 text-red-300"
        : "border-zinc-700/80 bg-zinc-800/50 text-zinc-400";
  const verdict = passed === true ? "pass" : passed === false ? "fail" : "n/a";
  return (
    <span
      title={`${name}: ${formatMetricValue(score?.value)} (${verdict})${score?.reason ? ` — ${score.reason}` : ""}${judgeTextTitle(score)}${provenanceTitle(score)}`}
      className={`inline-flex items-center gap-1 rounded-sm border px-1 text-[10px] leading-4 ${cls} ${dim ? "opacity-40" : ""}`}
    >
      {passed !== null && passed !== undefined && (
        <span aria-hidden className="font-mono">
          {passed ? "✓" : "✗"}
        </span>
      )}
      <span className="max-w-28 truncate">{name}</span>
      <span className="font-mono tabular-nums">{formatMetricValue(score?.value)}</span>
      <span className="sr-only">{`, ${verdict}${provenanceTitle(score).replace(" · ", ", ")}`}</span>
    </span>
  );
}

/** Marks trace scores that came from the offline heuristic judge, so a simulated number is not read as a model's. */
export function SimulatedScoresMark({ names }: { names: string[] | undefined }) {
  if (!names || names.length === 0) return null;
  return <SimulatedBadge label="Simulated" reason={`${names.join(", ")}: scored by the heuristic judge, not a model`} />;
}
