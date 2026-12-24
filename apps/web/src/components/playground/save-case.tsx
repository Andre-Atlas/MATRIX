"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { buildCaseRequest, type PlaygroundRun } from "@/lib/playground";
import { explain, proxy } from "@/lib/proxy-client";
import type { Dataset, DatasetItem, ListResponse } from "@/lib/types";
import { area, field, label, primaryBtn, secondaryBtn } from "@/components/evals/ui";

const NEW = "__new__";

/** Save a run as a dataset item. The answer picked is the expected one, and can be edited before saving. */
export function SaveCase({ run, pick, onClose }: { run: PlaygroundRun; pick: number; onClose: () => void }) {
  const [datasets, setDatasets] = useState<Dataset[] | null>(null);
  const [selected, setSelected] = useState("");
  const [newName, setNewName] = useState("");
  const [expected, setExpected] = useState(() => run.results.find((r) => r.index === pick)?.output ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState<Dataset | null>(null);
  const heading = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    heading.current?.focus();
    proxy<ListResponse<Dataset>>("GET", "datasets")
      .then((res) => {
        setDatasets(res.items);
        setSelected((cur) => cur || (res.items[0]?.id ?? NEW));
      })
      .catch((e) => {
        setDatasets([]);
        setSelected(NEW);
        setError(`Could not load the datasets. ${explain(e)}`);
      });
  }, []);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      let dataset = datasets?.find((d) => d.id === selected);
      if (selected === NEW) {
        dataset = await proxy<Dataset>("POST", "datasets", { name: newName.trim() });
        setDatasets([dataset, ...(datasets ?? [])]);
        setSelected(dataset.id);
      }
      if (!dataset) throw new Error("Pick a dataset.");
      await proxy<DatasetItem>("POST", `playground/runs/${encodeURIComponent(run.id)}/cases`, buildCaseRequest(dataset.id, run, pick, expected));
      setSaved(dataset);
    } catch (err) {
      setError(explain(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-labelledby="save-case-h" className="max-w-3xl space-y-3 rounded-md border border-zinc-700 bg-zinc-900/60 p-4">
      <h2 id="save-case-h" ref={heading} tabIndex={-1} className="text-sm font-semibold text-zinc-50">
        Save as case
      </h2>
      {saved ? (
        <div className="flex flex-wrap items-center gap-3">
          <p role="status" className="text-emerald-300">
            Saved to {saved.name}.
          </p>
          <Link href={`/datasets/${encodeURIComponent(saved.id)}`} className="text-emerald-300 underline hover:text-emerald-200">
            View dataset
          </Link>
          <button type="button" onClick={onClose} className={secondaryBtn}>
            Close
          </button>
        </div>
      ) : (
        <form onSubmit={submit} aria-label="Save as case" className="space-y-3">
          <div className="flex flex-wrap items-end gap-3">
            <label className={label}>
              Dataset
              <select value={selected} onChange={(e) => setSelected(e.target.value)} disabled={datasets === null} className={`${field} w-64 normal-case tracking-normal`}>
                {datasets === null && <option value="">Loading…</option>}
                {datasets?.map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.name} ({d.item_count})
                  </option>
                ))}
                <option value={NEW}>New dataset…</option>
              </select>
            </label>
            {selected === NEW && (
              <label className={label}>
                New dataset name
                <input required value={newName} onChange={(e) => setNewName(e.target.value)} className={`${field} w-56 normal-case tracking-normal`} />
              </label>
            )}
          </div>
          <label className={label}>
            Expected answer (leave blank for none)
            <textarea value={expected} onChange={(e) => setExpected(e.target.value)} rows={5} className={`${area} normal-case tracking-normal`} />
          </label>
          {error && (
            <p role="alert" className="text-xs text-red-300">
              {error}
            </p>
          )}
          <div className="flex gap-2">
            <button type="submit" disabled={busy || datasets === null} className={primaryBtn}>
              {busy ? "Saving…" : "Save case"}
            </button>
            <button type="button" onClick={onClose} className={secondaryBtn}>
              Cancel
            </button>
          </div>
        </form>
      )}
    </section>
  );
}
