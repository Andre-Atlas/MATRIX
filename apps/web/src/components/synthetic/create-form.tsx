"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { explain, proxy } from "@/lib/proxy-client";
import {
  buildSyntheticRequest,
  EMPTY_FORM,
  EVOLUTION_HELP,
  EVOLUTIONS,
  MAX_CHUNK_CHARS,
  MAX_CHUNKS,
  MAX_NUM_SAMPLES,
  MAX_SEED,
  MIN_CHUNK_CHARS,
  type SyntheticDryRun,
  type SyntheticForm,
} from "@/lib/synthetic";
import type { Dataset } from "@/lib/types";
import { useCan } from "@/components/auth/role-context";
import { area, field, label, primaryBtn, secondaryBtn } from "@/components/evals/ui";
import { SimulatedBadge } from "@/components/ui";
import { EstimateFacts } from "./ui";

const plain = "normal-case tracking-normal";

/**
 * Two steps: the estimate first (`dry_run`, nothing is queued), then the start. The estimate is kept with the
 * request it was made for, so any change in the form takes the start button away until a new estimate.
 */
export function CreateSyntheticForm({ datasets }: { datasets: Dataset[] }) {
  const router = useRouter();
  const canWrite = useCan("member");
  const [form, setForm] = useState<SyntheticForm>(EMPTY_FORM);
  const [estimate, setEstimate] = useState<{ key: string; result: SyntheticDryRun } | null>(null);
  const [busy, setBusy] = useState<"estimate" | "start" | null>(null);
  const [error, setError] = useState<string | null>(null);
  if (!canWrite) return null;

  const set = <K extends keyof SyntheticForm>(key: K, value: SyntheticForm[K]) => setForm((f) => ({ ...f, [key]: value }));
  const built = buildSyntheticRequest(form);
  const current = "body" in built && estimate?.key === JSON.stringify(built.body) ? estimate.result : null;

  async function runEstimate(e: React.FormEvent) {
    e.preventDefault();
    if ("error" in built) return setError(built.error);
    setBusy("estimate");
    setError(null);
    try {
      const result = await proxy<SyntheticDryRun>("POST", "synthetic/jobs", { ...built.body, dry_run: true });
      setEstimate({ key: JSON.stringify(built.body), result });
    } catch (err) {
      setError(explain(err));
    } finally {
      setBusy(null);
    }
  }

  async function start() {
    if ("error" in built || !current) return;
    setBusy("start");
    setError(null);
    try {
      // The seed the estimate drew, so the job is the one that was estimated.
      const job = await proxy<{ id: string }>("POST", "synthetic/jobs", { ...built.body, seed: current.params.seed });
      router.push(`/datasets/synthetic/${encodeURIComponent(job.id)}`);
    } catch (err) {
      setError(explain(err));
      setBusy(null);
    }
  }

  const datasetOptions = datasets.map((d) => (
    <option key={d.id} value={d.id}>
      {d.name} · {d.item_count} items
    </option>
  ));

  return (
    <form onSubmit={runEstimate} noValidate aria-label="Generate a synthetic dataset" className="mb-6 space-y-4 rounded-md border border-zinc-800 bg-zinc-900/30 p-3">
      <div className="space-y-2">
        <label className={`${label} w-fit`}>
          Source
          <select value={form.sourceType} onChange={(e) => set("sourceType", e.target.value as SyntheticForm["sourceType"])} className={`${field} w-64 ${plain}`}>
            <option value="texts">Pasted text</option>
            <option value="dataset_version">A dataset (last commit)</option>
            <option value="artifact">A text artifact</option>
          </select>
        </label>
        {form.sourceType === "texts" && (
          <label className={label}>
            Text
            <textarea
              value={form.text}
              onChange={(e) => set("text", e.target.value)}
              rows={6}
              placeholder="Paste the documentation, policy or notes the questions should come from."
              className={`${area} ${plain}`}
            />
          </label>
        )}
        {form.sourceType === "dataset_version" && (
          <label className={`${label} w-fit`}>
            Source dataset
            <select value={form.sourceDataset} onChange={(e) => set("sourceDataset", e.target.value)} className={`${field} w-72 ${plain}`}>
              <option value="">{datasets.length ? "Choose a dataset…" : "No datasets"}</option>
              {datasetOptions}
            </select>
          </label>
        )}
        {form.sourceType === "artifact" && (
          <label className={`${label} w-fit`}>
            Artifact id
            <input value={form.artifact} maxLength={32} onChange={(e) => set("artifact", e.target.value)} className={`${field} w-80 font-mono ${plain}`} />
          </label>
        )}
      </div>

      <fieldset>
        <legend className="mb-1 text-[11px] uppercase tracking-wider text-zinc-400">Kinds of question</legend>
        <div className="flex flex-wrap gap-x-6 gap-y-2">
          {EVOLUTIONS.map((ev) => (
            <label key={ev} className="flex cursor-pointer items-start gap-2">
              <input
                type="checkbox"
                checked={form.evolutions.includes(ev)}
                onChange={(e) => set("evolutions", e.target.checked ? [...form.evolutions, ev] : form.evolutions.filter((x) => x !== ev))}
                className="mt-0.5 accent-emerald-500"
              />
              <span>
                <span className="font-mono text-xs text-zinc-100">{ev}</span>
                <span className="block text-[11px] text-zinc-400">{EVOLUTION_HELP[ev]}</span>
              </span>
            </label>
          ))}
        </div>
      </fieldset>

      <div className="flex flex-wrap items-end gap-3">
        <label className={label}>
          Pairs
          <input type="number" min={1} max={MAX_NUM_SAMPLES} value={form.samples} onChange={(e) => set("samples", e.target.value)} className={`${field} w-24 font-mono`} />
        </label>
        <label className={label}>
          Save in
          <select value={form.output} onChange={(e) => set("output", e.target.value as SyntheticForm["output"])} className={`${field} w-44 ${plain}`}>
            <option value="new">A new dataset</option>
            <option value="existing">An existing dataset</option>
          </select>
        </label>
        {form.output === "new" ? (
          <label className={label}>
            Dataset name (optional)
            <input value={form.outputName} maxLength={200} onChange={(e) => set("outputName", e.target.value)} className={`${field} w-56 ${plain}`} />
          </label>
        ) : (
          <label className={label}>
            Target dataset
            <select value={form.targetDataset} onChange={(e) => set("targetDataset", e.target.value)} className={`${field} w-64 ${plain}`}>
              <option value="">Choose a dataset…</option>
              {datasetOptions}
            </select>
          </label>
        )}
        <label className={label}>
          Generator
          <select value={form.generator} onChange={(e) => set("generator", e.target.value as SyntheticForm["generator"])} className={`${field} w-52 ${plain}`}>
            <option value="ollama">Local model (Ollama)</option>
            <option value="fake">Simulated (for tests)</option>
          </select>
        </label>
        {form.generator === "ollama" && (
          <label className={label}>
            Model (blank: server default)
            <input value={form.model} maxLength={200} onChange={(e) => set("model", e.target.value)} placeholder="qwen2.5:7b" className={`${field} w-52 font-mono ${plain}`} />
          </label>
        )}
      </div>

      <details>
        <summary className="w-fit cursor-pointer text-xs text-zinc-300 hover:text-zinc-100">More options</summary>
        <div className="mt-2 flex flex-wrap items-end gap-3">
          <label className={label}>
            Passage size (characters)
            <input type="number" min={MIN_CHUNK_CHARS} max={MAX_CHUNK_CHARS} value={form.chunkChars} onChange={(e) => set("chunkChars", e.target.value)} className={`${field} w-32 font-mono`} />
          </label>
          <label className={label}>
            Passages at most
            <input type="number" min={1} max={MAX_CHUNKS} value={form.maxChunks} onChange={(e) => set("maxChunks", e.target.value)} className={`${field} w-28 font-mono`} />
          </label>
          <label className={label}>
            Seed (blank: drawn)
            <input type="number" min={0} max={MAX_SEED} value={form.seed} onChange={(e) => set("seed", e.target.value)} className={`${field} w-36 font-mono`} />
          </label>
        </div>
      </details>

      <div className="flex flex-wrap items-center gap-3">
        <button type="submit" disabled={busy !== null} className={current ? secondaryBtn : primaryBtn}>
          {busy === "estimate" ? "Estimating…" : "Estimate calls"}
        </button>
        <p className="text-xs text-zinc-400">Nothing starts before you see how many calls it takes.</p>
      </div>

      <div aria-live="polite">
        {current && (
          <section aria-label="Estimate" className="space-y-3 rounded-sm border border-zinc-700 bg-zinc-950/60 p-3">
            <div className="flex flex-wrap items-center gap-2 text-xs text-zinc-300">
              {current.simulated ? (
                <SimulatedBadge reason="pairs made by a fixed rule for tests, not by a model" />
              ) : (
                <span>
                  Generator <span className="font-mono text-zinc-100">{current.generator.name ?? "—"}</span>
                </span>
              )}
              <span>
                Seed <span className="font-mono text-zinc-100">{current.params.seed}</span>
              </span>
            </div>
            <EstimateFacts estimate={current.estimate} simulated={current.simulated} />
            {!current.simulated && (
              <p className="text-[11px] text-zinc-400">
                Time assumes {current.estimate.assumed_requests_per_second} calls per second, the speed measured on the Mac with qwen2.5:7b.
              </p>
            )}
            {current.estimate.chunks_truncated && (
              <p className="text-[11px] text-amber-200">The source is longer than {current.params.max_chunks} passages: the rest is left out.</p>
            )}
            <button type="button" onClick={start} disabled={busy !== null} className={primaryBtn}>
              {busy === "start" ? "Queuing…" : "Start generation"}
            </button>
          </section>
        )}
      </div>
      {error && (
        <p role="alert" className="text-xs text-red-300">
          {error}
        </p>
      )}
    </form>
  );
}
