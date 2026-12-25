"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { useCan } from "@/components/auth/role-context";
import { explain, proxy } from "@/lib/proxy-client";
import { primaryBtn, secondaryBtn } from "./ui";

/**
 * Score the stored outputs of a finished experiment again with the judge configured now, as a new experiment
 * (`POST /experiments/{id}/rejudge`, ADR-021). It takes judge time, so it asks once before starting.
 */
export function RejudgeButton({ experimentId, cells }: { experimentId: string; cells: number }) {
  const router = useRouter();
  const canWrite = useCan("member");
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (!canWrite) return null;

  async function start() {
    setBusy(true);
    setError(null);
    try {
      const created = await proxy<{ id: string }>("POST", `experiments/${encodeURIComponent(experimentId)}/rejudge`, {});
      router.push(`/experiments/${encodeURIComponent(created.id)}`);
    } catch (e) {
      setError(explain(e));
      setBusy(false);
    }
  }

  if (!asking) {
    return (
      <button type="button" onClick={() => setAsking(true)} className={secondaryBtn}>
        Judge again
      </button>
    );
  }
  return (
    <div role="group" aria-label="Judge again" className="flex max-w-xl flex-wrap items-center gap-2 rounded-sm border border-zinc-700 bg-zinc-900 px-2 py-1.5 text-xs text-zinc-300">
      <p className="min-w-0 flex-1 basis-64">
        Scores the {cells} stored {cells === 1 ? "output" : "outputs"} with the judge configured now, as a new experiment. The variants are not called again.
      </p>
      <button type="button" onClick={start} disabled={busy} autoFocus className={primaryBtn}>
        {busy ? "Queuing…" : "Start"}
      </button>
      <button type="button" onClick={() => { setAsking(false); setError(null); }} disabled={busy} className={secondaryBtn}>
        Cancel
      </button>
      {error && (
        <p role="alert" className="basis-full text-red-300">
          {error}
        </p>
      )}
    </div>
  );
}
