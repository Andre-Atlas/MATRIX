import { formatDuration } from "@/lib/format";
import { tokenText, type PlaygroundResult } from "@/lib/playground";
import { SimulatedBadge } from "@/components/ui";
import { secondaryBtn } from "@/components/evals/ui";

/** Side by side as long as each column has room; below that they wrap, without a sideways scroll. */
export const COLUMNS = "grid grid-cols-[repeat(auto-fit,minmax(min(16rem,100%),1fr))] items-stretch gap-3";

const ms = (v: number | null) => (typeof v === "number" ? formatDuration(v) : "—");

function Metric({ label, value }: { label: string; value: string }) {
  return (
    <div className="min-w-0">
      <dt className="text-[11px] text-zinc-400">{label}</dt>
      <dd className="font-mono text-xs tabular-nums text-zinc-100">{value}</dd>
    </div>
  );
}

export function ResultColumn({ result: r, onSave }: { result: PlaygroundResult; onSave?: (index: number) => void }) {
  const ok = r.status === "ok";
  return (
    <section aria-label={`Answer of ${r.model}`} className="flex min-w-0 flex-col rounded-md border border-zinc-800 bg-zinc-900/40">
      <header className="space-y-1.5 border-b border-zinc-800 px-3 py-2">
        <div className="flex flex-wrap items-center gap-1.5">
          <h3 className="min-w-0 font-mono text-xs font-semibold wrap-anywhere text-zinc-50">{r.model}</h3>
          {r.simulated && <SimulatedBadge reason="not a real model" />}
          {!ok && (
            <span className="rounded-sm border border-red-800/70 bg-red-950/50 px-1.5 text-[11px] leading-4 text-red-300">
              {r.status === "timeout" ? "timed out" : "failed"}
            </span>
          )}
        </div>
        {r.served && (
          <p className="font-mono text-[11px] wrap-anywhere text-zinc-400">
            {r.served.version ? `v${r.served.version}` : "—"} · {r.served.model ?? "—"}
          </p>
        )}
        <dl className="grid grid-cols-2 gap-x-3 gap-y-1">
          <Metric label="Latency" value={ms(r.latency_ms)} />
          <Metric label="First token" value={ms(r.ttft_ms)} />
          <Metric label="Tokens in" value={tokenText(r, "prompt_tokens")} />
          <Metric label="Tokens out" value={tokenText(r, "completion_tokens")} />
        </dl>
      </header>
      <div className="flex-1 px-3 py-2">
        {r.error && <p className="mb-2 text-xs wrap-anywhere text-red-300">{r.error}</p>}
        {r.output ? (
          <p className="whitespace-pre-wrap wrap-anywhere text-sm leading-relaxed text-zinc-100">{r.output}</p>
        ) : (
          ok && <p className="text-xs text-zinc-400">The model sent an empty answer.</p>
        )}
      </div>
      {ok && onSave && (
        <footer className="border-t border-zinc-800 px-3 py-2">
          <button type="button" onClick={() => onSave(r.index)} aria-label={`Save as case with the answer of ${r.model}`} className={`${secondaryBtn} text-xs`}>
            Save as case
          </button>
        </footer>
      )}
    </section>
  );
}

export function WaitingColumn({ model }: { model: string }) {
  return (
    <div className="min-w-0 rounded-md border border-dashed border-zinc-800 px-3 py-2">
      <p className="font-mono text-xs wrap-anywhere text-zinc-300">{model}</p>
      <p className="mt-1 text-xs text-zinc-400">Waiting for the answer…</p>
    </div>
  );
}
