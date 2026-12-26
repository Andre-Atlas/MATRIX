"use client";

import { useRouter } from "next/navigation";
import { useTransition } from "react";
import type { VectorBusy } from "@/lib/vectors";

/**
 * Shown when a vector route answered 429: the local embedding model (or the project's vector lane) is busy.
 * Nothing is computed or invented; the user retries when the server has room.
 */
export function VectorsBusy({ busy, what: subject }: { busy: VectorBusy; what: "projection" | "drift" }) {
  const router = useRouter();
  const [pending, startTransition] = useTransition();
  const what =
    busy.code === "local_model_busy"
      ? "The local embedding model is busy with other requests for this project or server."
      : `The server is busy (${busy.code}).`;
  return (
    <div role="status" className="max-w-xl rounded-md border border-amber-800/70 bg-amber-950/30 p-4">
      <h2 className="font-medium text-amber-200">{subject === "drift" ? "Embedding drift is busy" : "Vector projection is busy"}</h2>
      <p className="mt-1 text-zinc-300">
        {what} The {subject} was not computed.{" "}
        {busy.retryAfter != null ? `Try again in about ${busy.retryAfter} s.` : "Try again in a few seconds."}
      </p>
      {busy.message && <p className="mt-1 font-mono text-xs text-zinc-400">{busy.message}</p>}
      <button
        type="button"
        disabled={pending}
        onClick={() => startTransition(() => router.refresh())}
        className="mt-3 rounded-sm border border-zinc-700 bg-zinc-800 px-3 py-1 text-zinc-100 hover:bg-zinc-700 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400 disabled:opacity-60"
      >
        {pending ? "Retrying…" : "Try again"}
      </button>
    </div>
  );
}
