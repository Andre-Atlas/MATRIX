import { ExperimentStatusBadge } from "@/components/evals/ui";
import { SimulatedBadge } from "@/components/ui";
import { secondsText, type SyntheticEstimate, type SyntheticJob } from "@/lib/synthetic";

/** Same four states and colours as an experiment. */
export const SyntheticStatusBadge = ExperimentStatusBadge;

export function GeneratorName({ job }: { job: Pick<SyntheticJob, "simulated" | "generator_model"> }) {
  return (
    <span className="inline-flex flex-wrap items-center gap-1.5">
      {job.simulated ? (
        <SimulatedBadge reason="pairs made by a fixed rule for tests, not by a model" />
      ) : (
        <span className="font-mono text-xs text-zinc-200">{job.generator_model ?? "—"}</span>
      )}
    </span>
  );
}

export function Facts({ items }: { items: [string, React.ReactNode][] }) {
  return (
    <dl className="flex flex-wrap gap-x-6 gap-y-2 text-xs">
      {items.map(([k, v]) => (
        <div key={k}>
          <dt className="text-[11px] text-zinc-400">{k}</dt>
          <dd className="font-mono tabular-nums text-zinc-100">{v}</dd>
        </div>
      ))}
    </dl>
  );
}

/** Calls and time before starting. The simulated generator calls no model, so it has no time to estimate. */
export function EstimateFacts({ estimate, simulated }: { estimate: SyntheticEstimate; simulated: boolean }) {
  return (
    <Facts
      items={[
        ["Model calls expected", estimate.calls_expected],
        ["At most", estimate.calls_max],
        ["Time expected", simulated ? "—" : secondsText(estimate.seconds_expected)],
        ["Time at most", simulated ? "—" : secondsText(estimate.seconds_max)],
        ["Passages read", estimate.chunks],
      ]}
    />
  );
}
