"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { proxy } from "@/lib/proxy-client";
import { useCan } from "@/components/auth/role-context";
import type { Dataset } from "@/lib/types";
import { field, label, primaryBtn, secondaryBtn } from "@/components/evals/ui";

type Provider = "" | "ollama" | "fake";

/** Start a calibration of the judge on a labeled dataset, or create the starter set. Members only. */
export function CalibrationForm({ datasets, starterId }: { datasets: Dataset[]; starterId: string | null }) {
  const router = useRouter();
  const canWrite = useCan("member");
  const [datasetId, setDatasetId] = useState(starterId ?? datasets[0]?.id ?? "");
  const [provider, setProvider] = useState<Provider>("");
  const [model, setModel] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  if (!canWrite) return null;

  async function run(fn: () => Promise<string>) {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      setNotice(await fn());
      router.refresh();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const start = (e: React.FormEvent) => {
    e.preventDefault();
    if (!datasetId) return setError("Pick a dataset with labeled cases.");
    const body: Record<string, unknown> = { dataset_id: datasetId };
    // A model name only goes with the local model: the heuristic takes none (and the server may refuse it).
    if (provider) body.judge = provider === "ollama" && model.trim() ? { provider, name: model.trim() } : { provider };
    void run(async () => {
      await proxy("POST", "judge/calibrations", body);
      return "Calibration queued.";
    });
  };

  const starter = () =>
    run(async () => {
      const out = await proxy<{ dataset_id: string; created: boolean; case_count: number; draft?: boolean }>("POST", "judge/calibration-sets/starter");
      setDatasetId(out.dataset_id);
      // `draft` comes from the set's cases: version 2 of the starter set has reviewed labels.
      const kind = out.draft ? "draft starter set" : "starter set";
      return out.created ? `${kind[0].toUpperCase()}${kind.slice(1)} created (${out.case_count} cases).` : `The ${kind} already exists.`;
    });

  return (
    <form onSubmit={start} aria-label="Start a calibration" className="mb-6 space-y-3 rounded-md border border-zinc-800 bg-zinc-900/30 p-3">
      <div className="flex flex-wrap items-end gap-2">
        <label className={label}>
          Calibration set
          <select value={datasetId} onChange={(e) => setDatasetId(e.target.value)} className={`${field} w-64 normal-case tracking-normal`}>
            {!datasetId && <option value="">Choose a dataset…</option>}
            {starterId && !datasets.some((d) => d.id === starterId) && <option value={starterId}>judge-calibration-starter</option>}
            {datasets.map((d) => (
              <option key={d.id} value={d.id}>
                {d.name}
              </option>
            ))}
          </select>
        </label>
        <label className={label}>
          Judge
          <select value={provider} onChange={(e) => setProvider(e.target.value as Provider)} className={`${field} normal-case tracking-normal`}>
            <option value="">Server default</option>
            <option value="ollama">Local model (Ollama)</option>
            <option value="fake">Heuristic (simulated)</option>
          </select>
        </label>
        {provider === "ollama" && (
          <label className={label}>
            Model
            <input value={model} onChange={(e) => setModel(e.target.value)} placeholder="qwen2.5:1.5b" className={`${field} w-44 font-mono normal-case tracking-normal`} />
          </label>
        )}
        <button type="submit" disabled={busy} className={primaryBtn}>
          Calibrate
        </button>
        <button type="button" disabled={busy} onClick={() => void starter()} className={secondaryBtn}>
          Create starter set
        </button>
      </div>
      <p className="text-xs text-zinc-400">
        Uses the latest commit of the set. Items need <code className="font-mono">metadata.calibration</code> with the judged answer and a human label per metric.
      </p>
      <div aria-live="polite" className="text-xs">
        {error && <p role="alert" className="text-red-300">{error}</p>}
        {notice && <p className="text-emerald-300">{notice}</p>}
      </div>
    </form>
  );
}
