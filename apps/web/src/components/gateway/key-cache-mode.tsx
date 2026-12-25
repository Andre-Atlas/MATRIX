"use client";

import { useEffect, useId, useRef, useState } from "react";
import { cacheModeEffect, cacheModeLabel, extractGatewayErrorMessage } from "@/lib/gateway";
import type { GatewayCacheMode, GatewaySemanticCacheState, GatewayVirtualKey } from "@/lib/types";

const SELECT =
  "min-h-9 rounded-md border border-zinc-600 bg-zinc-900 px-2 py-1 text-xs text-zinc-100 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400";
const SMALL_BTN =
  "min-h-8 rounded-sm border border-zinc-600 px-2 py-1 text-[11px] text-zinc-200 hover:bg-zinc-800 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400 disabled:opacity-50";

/** The three modes. `semantic` cannot be picked while the server has it off: the API would refuse it. */
export function CacheModeOptions({ semantic }: { semantic: GatewaySemanticCacheState }) {
  return (
    <>
      <option value="exact">{cacheModeLabel("exact")}</option>
      <option value="off">{cacheModeLabel("off")}</option>
      <option value="semantic" disabled={!semantic.enabled}>
        {cacheModeLabel("semantic")}
        {semantic.enabled ? "" : " (off on this server)"}
      </option>
    </>
  );
}

/** What the semantic cache is on this server: off and why, or on and what it risks. */
export function SemanticCacheNote({ semantic, id }: { semantic: GatewaySemanticCacheState; id?: string }) {
  return semantic.enabled ? (
    <p id={id} className="text-xs text-amber-200">
      The semantic cache is on. A prompt at least {Math.round(semantic.threshold * 100)}% similar gets the stored answer
      of the other one, which can be the wrong answer: &ldquo;turn on&rdquo; and &ldquo;turn off&rdquo; are close to each other.
    </p>
  ) : (
    <p id={id} className="text-xs text-zinc-400">
      <strong className="font-medium text-zinc-200">The semantic cache is off on this server.</strong> {semantic.reason}
    </p>
  );
}

/** Cache mode of one key, changed with an explicit Save: picking an option alone sends nothing. */
export function KeyCacheMode({
  virtualKey: k,
  semantic,
  onSaved,
}: {
  virtualKey: GatewayVirtualKey;
  semantic: GatewaySemanticCacheState;
  onSaved: (key: GatewayVirtualKey) => void;
}) {
  const current = k.cache_mode ?? "exact";
  const errorId = useId();
  /** `null` while nothing was picked: the select then follows the key. */
  const [draft, setDraft] = useState<GatewayCacheMode | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const effect = cacheModeEffect(current, semantic);
  const changed = draft !== null && draft !== current;
  const select = useRef<HTMLSelectElement>(null);

  // Save disappears once it worked: the focus goes back to the choice instead of to the top of the page.
  useEffect(() => {
    if (saved) select.current?.focus();
  }, [saved]);

  async function save() {
    setSaving(true);
    setError(null);
    try {
      const res = await fetch(`/api/proxy/gateway/keys/${encodeURIComponent(k.id)}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ cache_mode: draft }),
      });
      if (!res.ok) throw new Error(extractGatewayErrorMessage(await res.json().catch(() => null), res.status));
      onSaved(((await res.json()) as { key: GatewayVirtualKey }).key);
      setDraft(null);
      setSaved(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to change the cache mode.");
    } finally {
      setSaving(false);
    }
  }

  if (k.status !== "active") return <span>{cacheModeLabel(current)}</span>;
  return (
    <div className="space-y-1">
      <div className="flex flex-wrap items-center gap-1.5">
        <select
          ref={select}
          value={draft ?? current}
          aria-label={`Cache mode of ${k.name}`}
          aria-describedby={error ? errorId : undefined}
          aria-invalid={error ? true : undefined}
          disabled={saving}
          onChange={(e) => {
            setDraft(e.target.value as GatewayCacheMode);
            setError(null);
            setSaved(false);
          }}
          className={SELECT}
        >
          <CacheModeOptions semantic={semantic} />
        </select>
        {changed && (
          <>
            <button type="button" disabled={saving} aria-label={`Save cache mode of ${k.name}`} onClick={() => void save()} className={SMALL_BTN}>
              {saving ? "Saving…" : "Save"}
            </button>
            <button
              type="button"
              disabled={saving}
              aria-label={`Undo cache mode of ${k.name}`}
              onClick={() => {
                setDraft(null);
                setError(null);
                select.current?.focus();
              }}
              className={SMALL_BTN}
            >
              Undo
            </button>
          </>
        )}
      </div>
      {effect && <p className="max-w-56 text-[11px] text-amber-200">{effect}</p>}
      {error && (
        <p id={errorId} role="alert" className="max-w-72 text-[11px] text-red-300">
          {error}
        </p>
      )}
      <span role="status" className="sr-only">
        {saved && !changed ? `Cache mode of ${k.name} saved: ${cacheModeLabel(current)}.` : ""}
      </span>
    </div>
  );
}
