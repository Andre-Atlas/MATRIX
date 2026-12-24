"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  choiceForKey,
  inputText,
  MAX_COMMENT_CHARS,
  type BlindPair,
  type BlindProgress,
  type VoteChoice,
  type VoteResponse,
} from "@/lib/blind-comparison";
import { explain, proxy, ProxyError } from "@/lib/proxy-client";
import { useCan } from "@/components/auth/role-context";
import { Skeleton } from "@/components/ui";
import { field, primaryBtn, secondaryBtn } from "@/components/evals/ui";
import { ProgressBar } from "./ui";

/** A vote is final (the API has no undo), so a second key press right after a new pair shows is ignored. */
export const SETTLE_MS = 350;

type State =
  | { at: "loading" }
  | { at: "pair"; pair: BlindPair }
  | { at: "finished"; done: boolean }
  | { at: "error"; message: string };

const BUTTONS: { choice: VoteChoice; key: string; arrow: string; text: string }[] = [
  { choice: "x", key: "ArrowLeft", arrow: "←", text: "X is better" },
  { choice: "tie", key: "ArrowDown", arrow: "↓", text: "Tie" },
  { choice: "y", key: "ArrowRight", arrow: "→", text: "Y is better" },
];

function Answer({ letter, text }: { letter: "X" | "Y"; text: string }) {
  return (
    <section aria-label={`Answer ${letter}`} className="min-w-0 rounded-md border border-zinc-800 bg-zinc-900/40">
      <h2 className="border-b border-zinc-800 px-4 py-2 font-mono text-sm font-semibold text-zinc-100">{letter}</h2>
      <div className="whitespace-pre-wrap wrap-break-word px-4 py-3 text-sm leading-relaxed text-zinc-100">{text}</div>
    </section>
  );
}

/**
 * The voting screen. It only knows what `GET /{id}/next` sends: the item and two answers called X and Y. The
 * compared experiments, variants and models are never passed in, so nothing here can show or hint a side.
 */
export function BlindVoting({ comparisonId }: { comparisonId: string }) {
  const canVote = useCan("member");
  const base = `blind-comparisons/${encodeURIComponent(comparisonId)}`;
  const [state, setState] = useState<State>({ at: "loading" });
  const [progress, setProgress] = useState<BlindProgress | null>(null);
  const [busy, setBusy] = useState(false);
  const [comment, setComment] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState("");
  const region = useRef<HTMLDivElement>(null);
  const shownAt = useRef(0);
  const sending = useRef(false);

  const loadNext = useCallback(
    async (done = false, saved = "") => {
      try {
        const pair = done ? null : await proxy<BlindPair | null>("GET", `${base}/next`);
        if (!pair) {
          setState({ at: "finished", done });
          setStatus(`${saved}No pairs left for you.`);
          return;
        }
        shownAt.current = Date.now();
        setState({ at: "pair", pair });
        setProgress(pair.progress);
        setStatus(`${saved}Pair ${pair.progress.my_votes + 1} is ready.`);
        window.scrollTo?.({ top: 0 });
      } catch (e) {
        setState({ at: "error", message: explain(e) });
      }
    },
    [base],
  );

  useEffect(() => {
    if (canVote) void loadNext();
  }, [canVote, loadNext]);

  const pair = state.at === "pair" ? state.pair : null;

  const vote = useCallback(
    async (choice: VoteChoice) => {
      if (!pair || sending.current || Date.now() - shownAt.current < SETTLE_MS) return;
      sending.current = true;
      setBusy(true);
      setError(null);
      try {
        const out = await proxy<VoteResponse>("POST", `${base}/votes`, {
          item_id: pair.item_id,
          choice,
          ...(comment.trim() ? { comment: comment.trim() } : {}),
        });
        setComment("");
        setProgress(out.progress);
        await loadNext(out.status === "done", "Vote saved. ");
      } catch (e) {
        // 409: this pair no longer takes the vote (voted in another tab, or it is full). Move on to the next one.
        if (e instanceof ProxyError && e.status === 409) {
          setComment("");
          setError(`That vote was not counted: ${e.message}.`);
          await loadNext();
        } else {
          setError(`The vote was not saved. ${explain(e)}`);
        }
      } finally {
        sending.current = false;
        setBusy(false);
      }
    },
    [pair, base, comment, loadNext],
  );

  // Arrow keys vote while nothing else on the page has the focus. Text fields and the menus outside keep theirs.
  useEffect(() => {
    if (!pair) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.defaultPrevented) return;
      const target = e.target instanceof HTMLElement ? e.target : null;
      if (target?.closest("input, textarea, select, [contenteditable]")) return;
      if (target && target !== document.body && target !== document.documentElement && target.id !== "main" && !region.current?.contains(target)) return;
      const choice = choiceForKey(e);
      if (!choice) return;
      e.preventDefault(); // ↓ would scroll the page too
      void vote(choice);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [pair, vote]);

  if (!canVote) {
    return <p className="rounded-md border border-dashed border-zinc-800 px-4 py-5 text-zinc-300">Voting needs the member role in this project.</p>;
  }

  const back = `/blind-comparisons/${encodeURIComponent(comparisonId)}`;

  return (
    <div ref={region} className="space-y-4">
      {progress && <ProgressBar progress={progress} />}
      <p role="status" className="sr-only">
        {status}
      </p>
      {error && (
        <p role="alert" className="rounded-md border border-red-800/70 bg-red-950/40 px-3 py-2 text-xs text-red-200">
          {error}
        </p>
      )}

      {state.at === "loading" && (
        <div aria-hidden className="space-y-4">
          <Skeleton className="h-16 w-full" />
          <div className="grid gap-4 lg:grid-cols-2">
            <Skeleton className="h-48 w-full" />
            <Skeleton className="h-48 w-full" />
          </div>
        </div>
      )}

      {state.at === "error" && (
        <div role="alert" className="flex flex-wrap items-center gap-3 rounded-md border border-red-800/70 bg-red-950/40 px-4 py-3 text-red-200">
          <span>Could not load the next pair. {state.message}</span>
          <button
            type="button"
            className={secondaryBtn}
            onClick={() => {
              setState({ at: "loading" });
              void loadNext();
            }}
          >
            Try again
          </button>
        </div>
      )}

      {state.at === "finished" && (
        <div className="rounded-md border border-zinc-800 bg-zinc-900/40 px-6 py-8 text-center">
          <h2 className="text-sm font-semibold text-zinc-50">{state.done ? "Every pair has its votes" : "No pairs left for you"}</h2>
          <p className="mt-1 text-zinc-300">
            {state.done ? "The sides can be shown now." : "The result shows up once every pair has all its votes."}
          </p>
          <Link href={back} className={`${primaryBtn} mt-4 inline-block leading-7`}>
            {state.done ? "See the result" : "See the progress"}
          </Link>
        </div>
      )}

      {pair && (
        <>
          <section aria-label="Item" className="rounded-md border border-zinc-800 bg-zinc-900/20 px-4 py-3">
            <h2 className="mb-1 text-[11px] font-medium uppercase tracking-wider text-zinc-400">Input · pair {pair.progress.my_votes + 1}</h2>
            <div className="whitespace-pre-wrap wrap-break-word text-sm leading-relaxed text-zinc-100">{inputText(pair.input)}</div>
            <div className="mt-2 flex flex-wrap gap-x-6 gap-y-1 text-xs text-zinc-300">
              <details>
                <summary className="cursor-pointer text-zinc-300 hover:text-zinc-100">Reference answer</summary>
                <p className="mt-1 whitespace-pre-wrap wrap-break-word leading-relaxed">{pair.expected_output || "—"}</p>
              </details>
              <details>
                <summary className="cursor-pointer text-zinc-300 hover:text-zinc-100">Context ({pair.context.length})</summary>
                {pair.context.length === 0 ? (
                  <p className="mt-1">—</p>
                ) : (
                  <ol className="mt-1 list-decimal space-y-1 pl-5 leading-relaxed">
                    {pair.context.map((c, i) => (
                      <li key={i} className="whitespace-pre-wrap wrap-break-word">
                        {c}
                      </li>
                    ))}
                  </ol>
                )}
              </details>
            </div>
          </section>

          <div className="grid items-start gap-4 lg:grid-cols-2">
            <Answer letter="X" text={pair.x} />
            <Answer letter="Y" text={pair.y} />
          </div>

          <div className="sticky bottom-0 -mx-6 space-y-2 border-t border-zinc-800 bg-zinc-950 px-6 py-3">
            <div role="group" aria-label="Your vote" className="grid grid-cols-3 gap-2">
              {BUTTONS.map((b) => (
                <button
                  key={b.choice}
                  type="button"
                  // Not `disabled`: the button keeps the focus while the vote is sent and the next pair loads.
                  aria-disabled={busy}
                  aria-keyshortcuts={b.key}
                  onClick={() => void vote(b.choice)}
                  className="min-h-11 rounded-md border border-zinc-600 bg-zinc-800/70 px-3 text-sm font-medium text-zinc-50 hover:border-zinc-500 hover:bg-zinc-700 aria-disabled:cursor-wait aria-disabled:opacity-60"
                >
                  <kbd aria-hidden className="mr-2 rounded-sm border border-zinc-600 bg-zinc-900 px-1.5 font-mono text-xs text-zinc-200">
                    {b.arrow}
                  </kbd>
                  {b.text}
                </button>
              ))}
            </div>
            <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
              <label className="flex min-w-60 flex-1 items-center gap-2 text-xs text-zinc-300">
                Comment (optional)
                <input
                  value={comment}
                  maxLength={MAX_COMMENT_CHARS}
                  onChange={(e) => setComment(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Escape" || e.key === "Enter") e.currentTarget.blur();
                  }}
                  className={`${field} min-w-0 flex-1`}
                />
              </label>
              <p className="text-xs text-zinc-400">The arrow keys vote at once, and a vote is final. They pause while you type a comment.</p>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
