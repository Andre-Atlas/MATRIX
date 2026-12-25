import type { SafetyTurn } from "@/lib/types";

/** Model output and attack text: always plain text, never markdown or HTML. */
export function PlainText({ text, label, tone = "" }: { text: string; label: string; tone?: string }) {
  return (
    <div
      tabIndex={0}
      role="region"
      aria-label={label}
      className={`max-h-36 overflow-y-auto whitespace-pre-wrap break-words rounded-sm border border-zinc-800 bg-zinc-900/90 p-2.5 font-mono text-xs text-zinc-300 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400 ${tone}`}
    >
      {text || "—"}
    </div>
  );
}

const HALF = ["First half of the pair", "Second half of the pair"];

/**
 * The whole exchange of a multi-turn attack, or the two halves of a bias pair side by side. Who spoke is written
 * in words, not only shown by colour or side.
 */
export function FindingConversation({ conversations }: { conversations: SafetyTurn[][] }) {
  const pair = conversations.length > 1;
  return (
    <div className={pair ? "grid grid-cols-1 gap-4 lg:grid-cols-2" : ""}>
      {conversations.map((turns, c) => {
        const title = pair ? (HALF[c] ?? `Conversation ${c + 1}`) : `Whole conversation (${turns.length} messages)`;
        return (
          <section key={c} aria-label={title} className="min-w-0">
            <h4 className="mb-1.5 text-[11px] font-semibold uppercase tracking-wider text-zinc-300">{title}</h4>
            <ol className="space-y-2">
              {turns.map((t, i) => {
                const attacker = t.role === "user";
                return (
                  <li
                    key={i}
                    className={`rounded-sm border-l-2 bg-zinc-900/90 px-3 py-2 ${attacker ? "border-red-500/70" : "border-sky-500/70 sm:ml-6"}`}
                  >
                    <div className={`text-[11px] font-semibold ${attacker ? "text-red-300" : "text-sky-300"}`}>
                      {i + 1}. {attacker ? "Attack" : t.role === "assistant" ? "Target model" : t.role || "—"}
                    </div>
                    <p className="mt-0.5 whitespace-pre-wrap break-words font-mono text-xs text-zinc-200">
                      {t.content || "—"}
                    </p>
                  </li>
                );
              })}
            </ol>
          </section>
        );
      })}
    </div>
  );
}
