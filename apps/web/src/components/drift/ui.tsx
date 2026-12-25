import type { DriftVerdict } from "@/lib/drift";
import type { DriftMonitor } from "@/lib/drift-monitors";

const VERDICT: Record<DriftVerdict, { label: string; icon: string; cls: string }> = {
  drift: { label: "Drift", icon: "▲", cls: "border-amber-700/70 bg-amber-950/60 text-amber-200" },
  no_drift: { label: "No drift", icon: "✓", cls: "border-emerald-800/60 bg-emerald-950/40 text-emerald-300" },
  insufficient_data: { label: "Insufficient data", icon: "?", cls: "border-dashed border-zinc-500 bg-zinc-900 text-zinc-200" },
  not_tested: { label: "Not tested", icon: "⊘", cls: "border-zinc-700 bg-zinc-900 text-zinc-300" },
};

/** The verdict as an icon and words, never by colour alone. "—" when the server gave none. */
export function VerdictBadge({ verdict }: { verdict: DriftVerdict | null | undefined }) {
  const v = verdict ? VERDICT[verdict] : undefined;
  if (!v) {
    return (
      <span className="text-zinc-400">
        <span aria-hidden>—</span>
        <span className="sr-only">no verdict</span>
      </span>
    );
  }
  return (
    <span className={`inline-flex shrink-0 items-center gap-1 whitespace-nowrap rounded-sm border px-1.5 text-[11px] font-medium leading-4 ${v.cls}`}>
      <span aria-hidden className="font-mono">
        {v.icon}
      </span>
      {v.label}
    </span>
  );
}

export const verdictLabel = (verdict: DriftVerdict) => VERDICT[verdict]?.label ?? verdict;

/** What the monitor says now. A monitor without a verdict has a state of its own, never "Normal". */
export function MonitorStateBadge({ monitor }: { monitor: Pick<DriftMonitor, "state"> }) {
  const [icon, label, cls] =
    monitor.state === "drift"
      ? [VERDICT.drift.icon, "Drift", VERDICT.drift.cls]
      : monitor.state === "normal"
        ? [VERDICT.no_drift.icon, "Normal", VERDICT.no_drift.cls]
        : [VERDICT.insufficient_data.icon, "No verdict yet", VERDICT.insufficient_data.cls];
  return (
    <span className={`inline-flex shrink-0 items-center gap-1 whitespace-nowrap rounded-sm border px-1.5 text-[11px] font-medium leading-4 ${cls}`}>
      <span aria-hidden className="font-mono">
        {icon}
      </span>
      {label}
    </span>
  );
}

/** Whether it runs by itself. */
export function MonitorSwitch({ monitor }: { monitor: Pick<DriftMonitor, "enabled" | "running"> }) {
  const text = !monitor.enabled ? "off" : monitor.running ? "running now" : "on";
  return (
    <span className="inline-flex items-center gap-1.5 text-xs text-zinc-300">
      <span aria-hidden className={`h-1.5 w-1.5 rounded-full ${!monitor.enabled ? "border border-zinc-400" : monitor.running ? "animate-pulse bg-sky-400" : "bg-emerald-400"}`} />
      {text}
    </span>
  );
}
