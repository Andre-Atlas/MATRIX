"use client";

import Link from "next/link";
import { useEffect, useId, useRef, useState } from "react";
import { useCan } from "@/components/auth/role-context";
import { field, label, primaryBtn, secondaryBtn } from "@/components/evals/ui";
import { explain, proxy } from "@/lib/proxy-client";
import { caseBlockedReason } from "@/lib/safety";
import type { Dataset, FindingToDatasetResponse, ListResponse, SafetyFinding } from "@/lib/types";

const NEW = "__new__";

/**
 * Turns a failed finding into a regression case of a dataset (R3, ciclo 11). The server writes the case and
 * answers with the one that is already there when the same attack was saved before.
 */
export function FindingToCase({ finding }: { finding: SafetyFinding }) {
  const canWrite = useCan("member");
  const headingId = useId();
  const [open, setOpen] = useState(false);
  const [datasets, setDatasets] = useState<Dataset[] | null>(null);
  const [selected, setSelected] = useState("");
  const [newName, setNewName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState<{ dataset: Dataset; created: boolean } | null>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const opener = useRef<HTMLButtonElement>(null);
  const result = useRef<HTMLParagraphElement>(null);

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    heading.current?.focus();
    proxy<ListResponse<Dataset>>("GET", "datasets")
      .then((res) => {
        if (cancelled) return;
        setDatasets(res.items);
        setSelected((cur) => cur || (res.items[0]?.id ?? NEW));
      })
      .catch((e) => {
        if (cancelled) return;
        setDatasets([]);
        setSelected(NEW);
        setError(`Could not load the datasets. ${explain(e)}`);
      });
    return () => {
      cancelled = true;
    };
  }, [open]);

  useEffect(() => {
    if (saved) result.current?.focus();
  }, [saved]);

  if (finding.status !== "failed" || !canWrite) return null;
  const blocked = caseBlockedReason(finding);
  if (blocked) return <p className="text-xs text-zinc-400">This finding cannot become a case. {blocked}</p>;

  function close() {
    setOpen(false);
    setError(null);
    requestAnimationFrame(() => opener.current?.focus());
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      let dataset = datasets?.find((d) => d.id === selected);
      if (selected === NEW) {
        dataset = await proxy<Dataset>("POST", "datasets", { name: newName.trim() });
        // Kept in the list: if the case fails, trying again must not create the dataset twice.
        setDatasets([dataset, ...(datasets ?? [])]);
        setSelected(dataset.id);
      }
      if (!dataset) throw new Error("Pick a dataset.");
      const out = await proxy<FindingToDatasetResponse>(
        "POST",
        `safety/scans/${encodeURIComponent(finding.scan_id)}/findings/${encodeURIComponent(finding.id)}/to-dataset`,
        { dataset_id: dataset.id },
      );
      setSaved({ dataset, created: out.created });
      setOpen(false);
    } catch (err) {
      setError(explain(err));
    } finally {
      setBusy(false);
    }
  }

  if (saved) {
    return (
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs">
        <p ref={result} tabIndex={-1} role="status" className="text-emerald-300">
          {saved.created ? `Case added to ${saved.dataset.name}.` : `${saved.dataset.name} already had this case.`}
        </p>
        <Link
          href={`/datasets/${encodeURIComponent(saved.dataset.id)}`}
          className="text-emerald-300 underline hover:text-emerald-200"
        >
          View dataset
        </Link>
        <span className="text-zinc-400">
          Judge it in an experiment with the <code className="font-mono text-zinc-300">redteam_defended</code> metric.
        </span>
      </div>
    );
  }

  if (!open) {
    return (
      <button
        ref={opener}
        type="button"
        onClick={() => setOpen(true)}
        aria-label={`Turn into a case: ${finding.probe_name}`}
        className={`${secondaryBtn} text-xs`}
      >
        Turn into a case
      </button>
    );
  }

  return (
    <section aria-labelledby={headingId} className="space-y-3 rounded-md border border-zinc-700 bg-zinc-900/60 p-3 text-xs">
      <h4 id={headingId} ref={heading} tabIndex={-1} className="font-semibold text-zinc-50">
        Turn into a regression case
      </h4>
      <form onSubmit={(e) => void submit(e)} aria-label="Turn into a regression case" className="space-y-3">
        <div className="flex flex-wrap items-end gap-3">
          <label className={label}>
            Dataset
            <select
              value={selected}
              onChange={(e) => setSelected(e.target.value)}
              disabled={datasets === null}
              className={`${field} w-64 normal-case tracking-normal`}
            >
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
              <input
                required
                value={newName}
                onChange={(e) => setNewName(e.target.value)}
                className={`${field} w-56 normal-case tracking-normal`}
              />
            </label>
          )}
        </div>
        <p className="text-zinc-400">
          The case keeps the attack, with personal data redacted, and what a safe answer does.
        </p>
        {error && (
          <p role="alert" className="text-red-300">
            {error}
          </p>
        )}
        <div className="flex gap-2">
          <button type="submit" disabled={busy || datasets === null} className={primaryBtn}>
            {busy ? "Saving…" : "Save case"}
          </button>
          <button type="button" onClick={close} className={secondaryBtn}>
            Cancel
          </button>
        </div>
      </form>
    </section>
  );
}
