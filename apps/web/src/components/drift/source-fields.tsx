"use client";

import { useEffect, useState } from "react";
import { emptySource, isTablePath, type SourceDraft, type SourceType } from "@/lib/drift";
import { ENDING_CHOICES, LAST_CHOICES, minutesText } from "@/lib/drift-monitors";
import { formatTimestamp } from "@/lib/format";
import { explain, proxy } from "@/lib/proxy-client";
import type { DatasetCommit, Dataset, DataSetSummary, DataSetVersionDetail, DataSetVersionsListResponse } from "@/lib/types";
import { field, label } from "@/components/evals/ui";

const wide = `${field} w-full normal-case tracking-normal`;

type Loaded<T> = { key: string; items: T[]; more?: boolean; error?: string };

/** Loads a list each time `key` changes; the answer of an older key is dropped. Empty key: nothing to load. */
function useList<T>(key: string, load: () => Promise<{ items: T[]; more?: boolean }>): Loaded<T> | null {
  const [state, setState] = useState<Loaded<T> | null>(null);
  useEffect(() => {
    if (!key) return;
    let current = true;
    load()
      .then((got) => current && setState({ key, ...got }))
      .catch((e) => current && setState({ key, items: [], error: explain(e) }));
    return () => {
      current = false;
    };
    // `load` only depends on what is in the key.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  return state?.key === key ? state : null;
}

function Problem({ children }: { children: React.ReactNode }) {
  return (
    <p role="status" className="text-xs text-amber-200">
      {children}
    </p>
  );
}

function DataSetFields({ value, set, dataSets, monitor }: { value: SourceDraft; set: (over: Partial<SourceDraft>) => void; dataSets: DataSetSummary[]; monitor: boolean }) {
  const enc = encodeURIComponent(value.dataSet);
  const versions = useList(value.dataSet, async () => {
    const got = await proxy<DataSetVersionsListResponse>("GET", `data-sets/${enc}/versions?limit=200`);
    return { items: got.items, more: got.next_cursor !== null };
  });
  const latest = versions?.items[0]?.version;
  const version = value.version || (latest === undefined ? "" : String(latest));
  const files = useList(value.dataSet && version ? `${value.dataSet}@${version}` : "", async () => {
    const got = await proxy<DataSetVersionDetail>("GET", `data-sets/${enc}/versions/${version}?limit=1000`);
    return { items: got.files.items.map((f) => f.path).filter(isTablePath), more: got.files.next_cursor !== null };
  });
  const error = versions?.error ?? files?.error;
  return (
    <>
      <label className={label}>
        Data set
        <select value={value.dataSet} onChange={(e) => set({ dataSet: e.target.value, version: "", path: "" })} className={wide}>
          <option value="">{dataSets.length ? "Choose a data set…" : "No data set in this project"}</option>
          {dataSets.map((d) => (
            <option key={d.id} value={d.name}>
              {d.name}
            </option>
          ))}
        </select>
      </label>
      <label className={label}>
        Version
        <select value={value.version} onChange={(e) => set({ version: e.target.value, path: "" })} disabled={!value.dataSet} className={wide}>
          <option value="">{monitor ? "Newest at each run" : latest === undefined ? "Latest" : `Latest (v${latest})`}</option>
          {versions?.items.map((v) => (
            <option key={v.id} value={String(v.version)}>
              v{v.version}
              {v.tags.length ? ` (${v.tags.join(", ")})` : ""}
            </option>
          ))}
        </select>
      </label>
      {files && files.items.length > 1 && (
        <label className={label}>
          File
          <select required value={value.path} onChange={(e) => set({ path: e.target.value })} className={wide}>
            <option value="">Choose a file…</option>
            {files.items.map((path) => (
              <option key={path} value={path}>
                {path}
              </option>
            ))}
          </select>
        </label>
      )}
      {files && files.items.length === 1 && <p className="truncate font-mono text-xs text-zinc-300">{files.items[0]}</p>}
      {files && !files.error && files.items.length === 0 && <Problem>This version has no CSV, TSV or JSONL file to compare.</Problem>}
      {files?.more && <Problem>Only the tables among the first 1,000 files are listed.</Problem>}
      {error && <Problem>Could not list the versions or the files. {error}</Problem>}
    </>
  );
}

function GoldenFields({ value, set, datasets, monitor }: { value: SourceDraft; set: (over: Partial<SourceDraft>) => void; datasets: Dataset[]; monitor: boolean }) {
  const commits = useList(value.dataset, () => proxy<{ items: DatasetCommit[] }>("GET", `datasets/${encodeURIComponent(value.dataset)}/commits`));
  return (
    <>
      <label className={label}>
        Golden dataset
        <select value={value.dataset} onChange={(e) => set({ dataset: e.target.value, commit: "" })} className={wide}>
          <option value="">{datasets.length ? "Choose a dataset…" : "No dataset in this project"}</option>
          {datasets.map((d) => (
            <option key={d.id} value={d.id}>
              {d.name} ({d.item_count} {d.item_count === 1 ? "item" : "items"})
            </option>
          ))}
        </select>
      </label>
      <label className={label}>
        Items
        <select value={value.commit} onChange={(e) => set({ commit: e.target.value })} disabled={!value.dataset} className={wide}>
          <option value="">{monitor ? "As they are at each run" : "As they are now"}</option>
          {commits?.items.map((c) => (
            <option key={c.id} value={c.id}>
              Commit of {formatTimestamp(c.created_at)}: {c.message}
            </option>
          ))}
        </select>
      </label>
      {commits?.error && <Problem>Could not list the commits. {commits.error}</Problem>}
    </>
  );
}

/** `monitor`: the window can move with each run, which is what a schedule usually wants. */
function TraceFields({ value, set, monitor }: { value: SourceDraft; set: (over: Partial<SourceDraft>) => void; monitor: boolean }) {
  return (
    <>
      <label className={label}>
        Trace name (blank: all)
        <input value={value.traceName} maxLength={500} onChange={(e) => set({ traceName: e.target.value })} className={wide} />
      </label>
      {monitor && (
        <label className={label}>
          Window
          <select value={value.rolling ? "rolling" : "fixed"} onChange={(e) => set({ rolling: e.target.value === "rolling" })} className={wide}>
            <option value="rolling">Moves with each run</option>
            <option value="fixed">Always the same</option>
          </select>
        </label>
      )}
      {value.rolling ? (
        <div className="grid gap-3 sm:grid-cols-2">
          <label className={label}>
            Length
            <select value={value.last} onChange={(e) => set({ last: e.target.value })} className={wide}>
              {LAST_CHOICES.map((n) => (
                <option key={n} value={n}>
                  {minutesText(n)}
                </option>
              ))}
            </select>
          </label>
          <label className={label}>
            Ends
            <select value={value.ending} onChange={(e) => set({ ending: e.target.value })} className={wide}>
              {ENDING_CHOICES.map((n) => (
                <option key={n} value={n}>
                  {n ? `${minutesText(n)} before the run` : "when it runs"}
                </option>
              ))}
            </select>
          </label>
        </div>
      ) : (
        <div className="grid gap-3 sm:grid-cols-2">
          <label className={label}>
            From (UTC)
            <input type="datetime-local" required value={value.from} onChange={(e) => set({ from: e.target.value })} className={wide} />
          </label>
          <label className={label}>
            {monitor ? "Until (UTC)" : "Until (UTC, blank: now)"}
            <input type="datetime-local" required={monitor} value={value.to} onChange={(e) => set({ to: e.target.value })} className={wide} />
          </label>
        </div>
      )}
    </>
  );
}

const TYPES: [SourceType, string][] = [
  ["traces", "Window of traces"],
  ["dataset_version", "Data set version"],
  ["golden_dataset", "Golden dataset"],
];

/** One side of the comparison. */
export function SourceFields({ legend, hint, value, onChange, dataSets, datasets, monitor = false }: {
  legend: string;
  hint: string;
  value: SourceDraft;
  onChange: (next: SourceDraft) => void;
  dataSets: DataSetSummary[];
  datasets: Dataset[];
  monitor?: boolean;
}) {
  const set = (over: Partial<SourceDraft>) => onChange({ ...value, ...over });
  return (
    <fieldset className="min-w-0 space-y-3 rounded-md border border-zinc-800 bg-zinc-900/30 p-3">
      <legend className="px-1 text-sm font-semibold text-zinc-100">{legend}</legend>
      <p className="text-xs text-zinc-400">{hint}</p>
      <label className={label}>
        Source
        <select value={value.type} onChange={(e) => onChange({ ...emptySource(e.target.value as SourceType), rolling: monitor })} className={wide}>
          {TYPES.map(([type, name]) => (
            <option key={type} value={type}>
              {name}
            </option>
          ))}
        </select>
      </label>
      {value.type === "dataset_version" && <DataSetFields value={value} set={set} dataSets={dataSets} monitor={monitor} />}
      {value.type === "golden_dataset" && <GoldenFields value={value} set={set} datasets={datasets} monitor={monitor} />}
      {value.type === "traces" && <TraceFields value={value} set={set} monitor={monitor} />}
    </fieldset>
  );
}
