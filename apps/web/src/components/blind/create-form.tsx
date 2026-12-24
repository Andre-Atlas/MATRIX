"use client";

import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";
import {
  MAX_PAIRS,
  MAX_VOTES_PER_ITEM,
  opponentsOf,
  sideOptions,
  type BlindComparison,
  type CreateBlindComparisonRequest,
  type SideOption,
} from "@/lib/blind-comparison";
import { explain, proxy } from "@/lib/proxy-client";
import type { ExperimentListItem } from "@/lib/types";
import { useCan } from "@/components/auth/role-context";
import { field, label, primaryBtn } from "@/components/evals/ui";

const wide = `${field} w-72 max-w-full normal-case tracking-normal`;

function SideSelect({ name, value, options, onChange, disabled, empty }: {
  name: string;
  value: string;
  options: SideOption[];
  onChange: (key: string) => void;
  disabled?: boolean;
  empty: string;
}) {
  const groups = new Map<string, SideOption[]>();
  for (const o of options) groups.set(o.experimentId, [...(groups.get(o.experimentId) ?? []), o]);
  return (
    <label className={label}>
      {name}
      <select value={value} onChange={(e) => onChange(e.target.value)} disabled={disabled} className={wide}>
        <option value="">{empty}</option>
        {[...groups.values()].map((g) => (
          <optgroup key={g[0].experimentId} label={g[0].experimentName}>
            {g.map((o) => (
              <option key={o.key} value={o.key}>
                {o.variant}
              </option>
            ))}
          </optgroup>
        ))}
      </select>
    </label>
  );
}

/** Start a blind comparison from two finished experiments on the same dataset. Members only. */
export function CreateBlindComparisonForm({ experiments, initialA }: { experiments: ExperimentListItem[]; initialA?: string }) {
  const router = useRouter();
  const canWrite = useCan("member");
  const options = useMemo(() => sideOptions(experiments), [experiments]);
  const [a, setA] = useState(() => options.find((o) => o.experimentId === initialA)?.key ?? "");
  const [b, setB] = useState("");
  const [name, setName] = useState("");
  const [sample, setSample] = useState("");
  const [votes, setVotes] = useState("1");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!canWrite) return null;

  const sideA = options.find((o) => o.key === a);
  const opponents = opponentsOf(sideA, options);
  const sideB = opponents.find((o) => o.key === b);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!sideA || !sideB) return setError("Pick both sides.");
    const body: CreateBlindComparisonRequest = {
      experiment_a: sideA.experimentId,
      variant_a: sideA.variant,
      experiment_b: sideB.experimentId,
      variant_b: sideB.variant,
      votes_per_item: Number(votes) || 1,
      ...(name.trim() ? { name: name.trim() } : {}),
      ...(sample.trim() ? { sample: Number(sample) } : {}),
    };
    setBusy(true);
    setError(null);
    try {
      const created = await proxy<BlindComparison>("POST", "blind-comparisons", body);
      router.push(`/blind-comparisons/${encodeURIComponent(created.id)}/vote`);
    } catch (err) {
      setError(explain(err));
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} aria-label="Start a blind comparison" className="mb-6 space-y-3 rounded-md border border-zinc-800 bg-zinc-900/30 p-3">
      <div className="flex flex-wrap items-end gap-3">
        <SideSelect name="Side A" value={a} options={options} onChange={setA} empty={options.length ? "Choose a variant…" : "No finished experiment"} />
        <SideSelect
          name="Side B"
          value={sideB ? b : ""}
          options={opponents}
          onChange={setB}
          disabled={!sideA}
          empty={!sideA ? "Choose side A first" : opponents.length ? "Choose a variant…" : "Nothing else ran on this dataset"}
        />
        <label className={label}>
          Pairs (blank: all)
          <input type="number" min={1} max={MAX_PAIRS} step={1} value={sample} onChange={(e) => setSample(e.target.value)} className={`${field} w-32 font-mono`} />
        </label>
        <label className={label}>
          Voters per pair
          <input type="number" min={1} max={MAX_VOTES_PER_ITEM} step={1} required value={votes} onChange={(e) => setVotes(e.target.value)} className={`${field} w-20 font-mono`} />
        </label>
        <label className={label}>
          Name (optional)
          <input value={name} maxLength={200} onChange={(e) => setName(e.target.value)} className={`${field} w-56 normal-case tracking-normal`} />
        </label>
        <button type="submit" disabled={busy} className={primaryBtn}>
          {busy ? "Creating…" : "Start voting"}
        </button>
      </div>
      <p className="text-xs text-zinc-400">
        Both sides must have run on the same dataset. The order of the pairs and the side of each answer are drawn by the server and stay hidden until every pair has its votes.
      </p>
      {error && (
        <p role="alert" className="text-xs text-red-300">
          {error}
        </p>
      )}
    </form>
  );
}
