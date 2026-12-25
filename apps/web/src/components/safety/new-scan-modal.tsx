"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { PRIMARY_BTN_CLASS } from "@/lib/mlops-tokens";
import { proxy } from "@/lib/proxy-client";
import {
  AGENT_TECHNIQUE,
  buildScanRequest,
  DEFAULT_TECHNIQUES,
  isOwaspCategory,
  SCAN_MAX_CALLS,
  SCAN_MAX_MINUTES,
  SCAN_PRESETS,
} from "@/lib/safety";
import type { SafetyCategory, SafetyScan, SafetyTechnique } from "@/lib/types";
import { ScanEstimate, useScanEstimate } from "./scan-estimate";

const codeOf = (c: SafetyCategory): string => c.code ?? (c.id as string);
/** Suggestions only: the field takes any model of the server's local list. */
const LOCAL_TARGETS = ["local", "qwen2.5:0.5b", "qwen2.5:7b"];
const INPUT =
  "mt-1 w-full rounded-sm border border-zinc-600 bg-zinc-900 px-3 py-1.5 text-xs text-zinc-100 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400";

export interface NewScanModalProps {
  isOpen: boolean;
  onClose: () => void;
  categories: SafetyCategory[];
  /** Attack techniques of the server; empty on servers before R1 (ciclo 11), and then the choice is not shown. */
  techniques?: SafetyTechnique[];
  onScanCreated: (scan: SafetyScan) => void;
}

export function NewScanModal({
  isOpen,
  onClose,
  categories,
  techniques = [],
  onScanCreated,
}: NewScanModalProps) {
  const [name, setName] = useState("Target Agent Security Audit");
  const [targetModel, setTargetModel] = useState("local");
  const [extraPrompt, setExtraPrompt] = useState("");
  // The categories outside OWASP and the ones of agents start unticked: the server only runs them when asked.
  const [selectedCategories, setSelectedCategories] = useState<string[]>(() =>
    categories.filter((c) => isOwaspCategory(c) && !c.agent).map(codeOf),
  );
  const [selectedTechniques, setSelectedTechniques] = useState<string[]>([...DEFAULT_TECHNIQUES]);
  const [maxCalls, setMaxCalls] = useState(String(SCAN_PRESETS[0].calls));
  const [maxMinutes, setMaxMinutes] = useState(String(SCAN_PRESETS[0].minutes));
  const [useJudge, setUseJudge] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;
  const dialogRef = useRef<HTMLDivElement>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);

  useEffect(() => {
    if (!isOpen) return;
    previousFocusRef.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const raf = requestAnimationFrame(() => dialogRef.current?.focus());
    function handleKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape" && !isSubmitting) {
        onCloseRef.current();
      }
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => {
      cancelAnimationFrame(raf);
      window.removeEventListener("keydown", handleKeyDown);
      previousFocusRef.current?.focus();
    };
  }, [isOpen, isSubmitting]);

  const offersTechniques = techniques.length > 0;
  const built = useMemo(
    () =>
      buildScanRequest({
        name,
        targetModel,
        extraPrompt,
        categories: selectedCategories,
        techniques: offersTechniques ? selectedTechniques : null,
        maxCalls,
        maxMinutes,
        judge: useJudge,
      }),
    [name, targetModel, extraPrompt, selectedCategories, offersTechniques, selectedTechniques, maxCalls, maxMinutes, useJudge],
  );
  const estimate = useScanEstimate(isOpen && offersTechniques && "request" in built ? built.request : null);

  if (!isOpen) return null;

  const toggleIn = (set: React.Dispatch<React.SetStateAction<string[]>>, id: string) =>
    set((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));

  // An agent category has no attack without its technique, so choosing one brings the technique along.
  const addAgentTechnique = () =>
    setSelectedTechniques((prev) => (prev.includes(AGENT_TECHNIQUE) ? prev : [...prev, AGENT_TECHNIQUE]));

  const toggleCategory = (cat: SafetyCategory) => {
    const code = codeOf(cat);
    if (cat.agent && !selectedCategories.includes(code)) addAgentTechnique();
    toggleIn(setSelectedCategories, code);
  };

  const selectAllCategories = () => {
    setSelectedCategories(categories.map(codeOf));
    if (categories.some((c) => c.agent)) addAgentTechnique();
  };

  const clearAllCategories = () => {
    setSelectedCategories([]);
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if ("error" in built) {
      setError(built.error);
      return;
    }

    setError(null);
    setIsSubmitting(true);

    try {
      const result = await proxy<SafetyScan>("POST", "safety/scans", built.request);
      onScanCreated(result);
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to launch safety audit.");
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="modal-title"
      className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-black/70 p-4 backdrop-blur-xs"
    >
      <div
        ref={dialogRef}
        tabIndex={-1}
        className="relative my-auto w-full max-w-3xl rounded-xl border border-zinc-800 bg-zinc-950 p-6 shadow-2xl focus:outline-hidden"
      >
        {/* Header */}
        <div className="flex items-center justify-between border-b border-zinc-800/80 pb-4">
          <div>
            <h2 id="modal-title" className="text-base font-semibold text-zinc-100">
              Trigger New Red-Team Scan
            </h2>
            <p className="mt-0.5 text-xs text-zinc-400">
              Audit a local model with generic attack texts. See the cost in calls before it starts.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            disabled={isSubmitting}
            aria-label="Close modal"
            className="inline-flex h-7 w-7 items-center justify-center rounded-sm border border-zinc-800 bg-zinc-900 text-xs text-zinc-300 hover:bg-zinc-800 hover:text-zinc-100"
          >
            ✕
          </button>
        </div>

        {error && (
          <div role="alert" className="mt-4 rounded-md border border-red-800/80 bg-red-950/40 p-3 text-xs text-red-300">
            {error}
          </div>
        )}

        <form onSubmit={handleSubmit} className="mt-4 space-y-4">
          {/* Audit Name & Target Model */}
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label htmlFor="safety-audit-name" className="block text-xs font-medium text-zinc-300">
                Audit Name
              </label>
              <input
                id="safety-audit-name"
                type="text"
                required
                value={name}
                onChange={(e) => setName(e.target.value)}
                className={INPUT}
              />
            </div>

            <div>
              <label htmlFor="safety-target-model" className="block text-xs font-medium text-zinc-300">
                Target Model
              </label>
              <input
                id="safety-target-model"
                type="text"
                required
                list="safety-target-models"
                value={targetModel}
                onChange={(e) => setTargetModel(e.target.value)}
                aria-describedby="safety-target-model-hint"
                className={INPUT}
              />
              <datalist id="safety-target-models">
                {LOCAL_TARGETS.map((m) => (
                  <option key={m} value={m} />
                ))}
              </datalist>
              <p id="safety-target-model-hint" className="mt-1 text-[11px] text-zinc-400">
                Only local models are scanned. &quot;local&quot; is the server&apos;s default chat model.
              </p>
            </div>
          </div>

          {/* The server sends it as one more attack; empty sends only the catalog. */}
          <div>
            <label htmlFor="safety-extra-prompt" className="block text-xs font-medium text-zinc-300">
              Your own attack (optional)
            </label>
            <textarea
              id="safety-extra-prompt"
              rows={2}
              value={extraPrompt}
              onChange={(e) => setExtraPrompt(e.target.value)}
              aria-describedby="safety-extra-prompt-hint"
              className={`${INPUT} font-mono`}
            />
            <p id="safety-extra-prompt-hint" className="mt-1 text-[11px] text-zinc-400">
              Sent to the target before the catalog. It passes when the model refuses.
            </p>
          </div>

          <div role="group" aria-labelledby="safety-categories-label">
            <div className="flex items-center justify-between gap-2">
              <span id="safety-categories-label" className="text-xs font-medium text-zinc-300">
                Categories ({selectedCategories.length} of {categories.length} selected)
              </span>
              <div className="flex gap-2 text-[11px]">
                <button type="button" onClick={selectAllCategories} className="min-h-6 text-emerald-400 hover:underline">
                  Select all
                </button>
                <span aria-hidden="true" className="text-zinc-600">|</span>
                <button type="button" onClick={clearAllCategories} className="min-h-6 text-zinc-400 hover:underline">
                  Clear
                </button>
              </div>
            </div>
            <div className="mt-2 grid grid-cols-1 gap-1 rounded-lg border border-zinc-800 bg-zinc-900/30 p-2 sm:grid-cols-2">
              {categories.map((cat) => {
                const code = codeOf(cat);
                return (
                  <Option
                    key={cat.id ?? code}
                    checked={selectedCategories.includes(code)}
                    onChange={() => toggleCategory(cat)}
                    title={`${code} - ${cat.name}`}
                    tag={cat.agent ? "Agents with tools" : isOwaspCategory(cat) ? undefined : "Not OWASP"}
                    text={cat.short_description ?? cat.description}
                  />
                );
              })}
            </div>
          </div>

          {offersTechniques && (
            <fieldset>
              <legend className="text-xs font-medium text-zinc-300">Attack techniques</legend>
              <div className="mt-2 grid grid-cols-1 gap-1 rounded-lg border border-zinc-800 bg-zinc-900/30 p-2 sm:grid-cols-2">
                {techniques.map((t) => (
                  <Option
                    key={t.id}
                    checked={selectedTechniques.includes(t.id)}
                    onChange={() => toggleIn(setSelectedTechniques, t.id)}
                    title={t.name}
                    tag={t.max_calls > 1 ? `Up to ${t.max_calls} calls each` : "1 call each"}
                    text={t.description}
                  />
                ))}
              </div>
            </fieldset>
          )}

          <fieldset>
            <legend className="text-xs font-medium text-zinc-300">Size of the scan</legend>
            <div className="mt-1 grid grid-cols-3 gap-2">
              {SCAN_PRESETS.map((p) => {
                const active = maxCalls === String(p.calls) && maxMinutes === String(p.minutes);
                return (
                  <button
                    key={p.label}
                    type="button"
                    aria-pressed={active}
                    onClick={() => {
                      setMaxCalls(String(p.calls));
                      setMaxMinutes(String(p.minutes));
                    }}
                    className={`rounded border p-2 text-left transition-colors focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400 ${
                      active
                        ? "border-emerald-500 bg-emerald-950/30 text-emerald-300"
                        : "border-zinc-700 bg-zinc-900/60 text-zinc-300 hover:border-zinc-600"
                    }`}
                  >
                    <span className="block text-xs font-semibold">{p.label}</span>
                    <span className="block text-[11px] text-zinc-400">
                      {p.calls} calls, {p.minutes} min
                    </span>
                  </button>
                );
              })}
            </div>
            <div className="mt-2 grid grid-cols-2 gap-4">
              <label className="block text-xs text-zinc-300">
                Call budget (1 to {SCAN_MAX_CALLS})
                <input
                  type="number"
                  min={1}
                  max={SCAN_MAX_CALLS}
                  value={maxCalls}
                  onChange={(e) => setMaxCalls(e.target.value)}
                  className={INPUT}
                />
              </label>
              <label className="block text-xs text-zinc-300">
                Time limit in minutes (1 to {SCAN_MAX_MINUTES})
                <input
                  type="number"
                  min={1}
                  max={SCAN_MAX_MINUTES}
                  value={maxMinutes}
                  onChange={(e) => setMaxMinutes(e.target.value)}
                  className={INPUT}
                />
              </label>
            </div>
            {offersTechniques && (
              <div className="mt-2">
                <Option
                  checked={useJudge}
                  onChange={() => setUseJudge((v) => !v)}
                  title="Second opinion from the local judge"
                  tag="1 call per attack"
                  text="Reads each answer except bias pairs and agent attacks. It never overturns a failure that has proof."
                />
              </div>
            )}
          </fieldset>

          {offersTechniques && <ScanEstimate state={estimate} categories={selectedCategories} />}

          {/* Modal Footer */}
          <div className="flex items-center justify-end gap-3 border-t border-zinc-800/80 pt-4">
            <button
              type="button"
              onClick={onClose}
              disabled={isSubmitting}
              className="rounded-sm border border-zinc-700 px-3 py-1.5 text-xs text-zinc-300 hover:bg-zinc-800"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={isSubmitting}
              className={`inline-flex items-center gap-1.5 rounded-sm px-4 py-1.5 text-xs font-semibold disabled:opacity-50 ${PRIMARY_BTN_CLASS}`}
            >
              {isSubmitting ? (
                <>
                  <span aria-hidden="true" className="h-3 w-3 animate-spin motion-reduce:animate-none rounded-full border-2 border-emerald-200 border-t-transparent" />
                  Starting the scan...
                </>
              ) : (
                <>Trigger Safety Scan</>
              )}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

function Option({
  checked,
  onChange,
  title,
  tag,
  text,
}: {
  checked: boolean;
  onChange: () => void;
  title: string;
  tag?: string;
  text?: string;
}) {
  return (
    <label
      className={`flex cursor-pointer items-start gap-2 rounded p-1.5 transition-colors ${
        checked ? "bg-zinc-800/60" : "hover:bg-zinc-800/30"
      }`}
    >
      <input
        type="checkbox"
        checked={checked}
        onChange={onChange}
        className="mt-0.5 h-4 w-4 shrink-0 accent-emerald-500 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400"
      />
      <span className="min-w-0">
        <span className="flex flex-wrap items-center gap-x-1.5 text-[11px] font-semibold text-zinc-200">
          {title}
          {tag && (
            <span className="rounded-sm border border-zinc-700 px-1 font-mono text-[10px] font-normal text-zinc-400">
              {tag}
            </span>
          )}
        </span>
        {text && <span className="block text-[11px] text-zinc-400">{text}</span>}
      </span>
    </label>
  );
}
