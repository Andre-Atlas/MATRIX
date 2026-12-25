"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import type { DriftMonitor } from "@/lib/drift-monitors";
import { explain, proxy } from "@/lib/proxy-client";
import { useCan } from "@/components/auth/role-context";
import { secondaryBtn } from "@/components/evals/ui";

const dangerBtn = "h-7 rounded-sm border border-red-800/70 bg-red-950/50 px-3 text-red-200 hover:bg-red-900/60 disabled:cursor-not-allowed disabled:opacity-50";

/** Turn a monitor on or off and delete it. Admins only, as in the API. */
export function MonitorActions({ monitor }: { monitor: Pick<DriftMonitor, "id" | "enabled"> }) {
  const router = useRouter();
  const isAdmin = useCan("admin");
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (!isAdmin) return null;
  const path = `drift/monitors/${encodeURIComponent(monitor.id)}`;

  async function run(action: () => Promise<unknown>, then: () => void) {
    setBusy(true);
    setError(null);
    try {
      await action();
      then();
    } catch (e) {
      setError(explain(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex flex-col items-end gap-1">
      <div className="flex flex-wrap items-center justify-end gap-2">
        {asking ? (
          <div role="group" aria-label="Delete this monitor" className="flex flex-wrap items-center gap-2">
            <span className="text-xs text-zinc-300">Its reports go too and the rules on it are turned off. The alerts stay.</span>
            <button type="button" autoFocus disabled={busy} onClick={() => setAsking(false)} className={secondaryBtn}>
              Keep it
            </button>
            <button type="button" disabled={busy} onClick={() => run(() => proxy("DELETE", path), () => router.push("/drift"))} className={dangerBtn}>
              {busy ? "Deleting…" : "Delete monitor"}
            </button>
          </div>
        ) : (
          <>
            <button type="button" disabled={busy} onClick={() => run(() => proxy("PATCH", path, { enabled: !monitor.enabled }), () => router.refresh())} className={secondaryBtn}>
              {monitor.enabled ? "Turn off" : "Turn on"}
            </button>
            <button type="button" disabled={busy} onClick={() => setAsking(true)} className={secondaryBtn}>
              Delete…
            </button>
          </>
        )}
      </div>
      {error && (
        <p role="alert" className="text-xs text-red-300">
          {error}
        </p>
      )}
    </div>
  );
}
