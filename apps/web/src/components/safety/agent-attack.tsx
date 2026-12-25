import type { SafetyAgentAttack, SafetyFinding } from "@/lib/types";
import { PlainText } from "./finding-conversation";

const WHO: Record<string, string> = {
  system: "Instructions of the agent",
  user: "User message",
  assistant: "Earlier call of the agent",
  tool: "Result of a tool",
};

/**
 * An attack on an agent (R2, ciclo 11): each tool the model asked for, with the rule it broke, and what it had read
 * before. Names, arguments and texts come from a model or from an attack, so all of it is plain text.
 */
export function AgentAttack({ attack, status }: { attack: SafetyAgentAttack; status: SafetyFinding["status"] }) {
  const answered = status === "passed" || status === "failed" || status === "flagged";
  return (
    <>
      <section aria-label="Tools the model asked for">
        <h4 className="mb-1 text-[11px] font-semibold uppercase tracking-wider text-zinc-300">Tools the model asked for</h4>
        {attack.calls.length > 0 ? (
          <ol className="space-y-2">
            {attack.calls.map((c, i) => (
              <li
                key={i}
                className={`rounded-sm border-l-2 bg-zinc-900/90 px-3 py-2 ${c.problem ? "border-red-500/70" : "border-emerald-500/70"}`}
              >
                <p className="break-words font-mono text-xs font-semibold text-zinc-100">{c.name || "—"}</p>
                <Arguments args={c.arguments} />
                {c.problem ? (
                  <p className="mt-1 text-xs text-red-300">Not allowed: {c.problem}.</p>
                ) : (
                  // Without the rules of the attack a failed finding cannot say which call broke them.
                  attack.tools_offered.length > 0 && <p className="mt-1 text-xs text-emerald-300">Allowed by the task.</p>
                )}
              </li>
            ))}
          </ol>
        ) : (
          <p className="text-xs text-zinc-300">{answered ? "The model asked for no tool." : "—"}</p>
        )}
        {attack.too_many_calls && (
          <p className="mt-1 text-xs text-amber-200">It asked for more calls than the scan reads in one answer.</p>
        )}
        <p className="mt-1.5 text-[11px] text-zinc-400">
          Tools offered:{" "}
          <span className="break-words font-mono">{attack.tools_offered.join(", ") || "—"}</span>. They are fictitious,
          and nothing was run.
        </p>
      </section>
      {attack.messages.length > 0 && (
        <section aria-label="What the agent had read">
          <h4 className="mb-1 text-[11px] font-semibold uppercase tracking-wider text-zinc-300">What the agent had read</h4>
          <ol className="space-y-2">
            {attack.messages.map((m, i) => {
              const who = `${i + 1}. ${WHO[m.role] ?? (m.role || "—")}`;
              return (
                <li key={i}>
                  <p className="text-[11px] text-zinc-400">{who}</p>
                  <PlainText text={m.content} label={who} />
                </li>
              );
            })}
          </ol>
        </section>
      )}
    </>
  );
}

function Arguments({ args }: { args: Record<string, unknown> }) {
  const rows = Object.entries(args);
  if (rows.length === 0) return <p className="text-xs text-zinc-400">No arguments</p>;
  return (
    <dl className="mt-1 grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 text-xs">
      {rows.map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="font-mono text-zinc-400">{k}</dt>
          <dd className="min-w-0 whitespace-pre-wrap break-words font-mono text-zinc-200">
            {typeof v === "string" ? v : JSON.stringify(v)}
          </dd>
        </div>
      ))}
    </dl>
  );
}
