"use client";

import React, { useEffect, useRef, useState } from "react";
import { PRIMARY_BTN_CLASS } from "@/lib/mlops-tokens";
import { proxy } from "@/lib/proxy-client";
import type { CreateSandboxRunRequest, SandboxRun } from "@/lib/types";

type NewSandboxModalProps = {
  open: boolean;
  onClose: () => void;
  onCreated: (newRun: SandboxRun) => void;
};

const FIELD =
  "mt-1 w-full rounded-sm border border-zinc-700/80 bg-zinc-900 px-3 py-1.5 text-xs text-zinc-100 placeholder-zinc-400 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400";
const LABEL = "block text-xs font-medium text-zinc-300";
const SECTION = "rounded-md border border-zinc-800/80 bg-zinc-900/40 p-4";

/** The scorers of the `inspect` backend (INSPECT_SCORERS in server/src/matrix_server/sandboxes/runner.py). */
const SCORERS = [
  { value: "includes", label: "includes (expected answer is in the output)" },
  { value: "match", label: "match (output ends with the expected answer)" },
  { value: "exact", label: "exact (same text, normalized)" },
  { value: "regex", label: "regex (output matches a pattern)" },
  { value: "llm_judge", label: "llm_judge (graded by the local model)" },
] as const;
type ScorerName = (typeof SCORERS)[number]["value"];

/**
 * Starts an `inspect` run: an agent on the operator's local model, in one container without network. It is the only
 * backend a form can start, because `docker` needs the steps to run and comes from the API or the SDKs. The limits are
 * the server's (`SandboxPolicy`, `validate_inspect_config`); the model is left out so the server uses the operator's.
 */
export function NewSandboxModal({ open, onClose, onCreated }: NewSandboxModalProps) {
  const [name, setName] = useState("");
  const [prompt, setPrompt] = useState("");
  const [expected, setExpected] = useState("");
  const [maxTokens, setMaxTokens] = useState(256);
  const [cpus, setCpus] = useState(2);
  const [memoryMb, setMemoryMb] = useState(2048);
  const [timeoutSeconds, setTimeoutSeconds] = useState(600);
  const [scorer, setScorer] = useState<ScorerName>("includes");
  const [pattern, setPattern] = useState("");
  const [rubric, setRubric] = useState("");

  // Status
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const dialogRef = useRef<HTMLDivElement>(null);
  const firstInputRef = useRef<HTMLInputElement>(null);
  const previousActiveElement = useRef<HTMLElement | null>(null);

  useEffect(() => {
    if (open) {
      previousActiveElement.current = document.activeElement as HTMLElement | null;
      firstInputRef.current?.focus(); // now, not on a timer: a late focus sends what is being typed to this field
    } else {
      if (previousActiveElement.current && typeof previousActiveElement.current.focus === "function") {
        previousActiveElement.current.focus();
      }
    }
  }, [open]);

  useEffect(() => {
    if (!open) return;
    function handleKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") {
        e.stopPropagation();
        onClose();
      } else if (e.key === "Tab") {
        if (!dialogRef.current) return;
        const focusables = dialogRef.current.querySelectorAll<HTMLElement>(
          'button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])',
        );
        if (!focusables.length) return;
        const first = focusables[0];
        const last = focusables[focusables.length - 1];
        if (e.shiftKey && document.activeElement === first) {
          e.preventDefault();
          last.focus();
        } else if (!e.shiftKey && document.activeElement === last) {
          e.preventDefault();
          first.focus();
        }
      }
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [open, onClose]);

  if (!open) return null;

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    const missing = !name.trim()
      ? "Please specify a sandbox run name."
      : !prompt.trim()
        ? "Please write the task prompt."
        : scorer === "regex"
          ? pattern.trim()
            ? null
            : "Please write the pattern the output must match."
          : expected.trim()
            ? null
            : "Please write the expected answer.";
    if (missing) {
      setError(missing);
      if (!name.trim()) firstInputRef.current?.focus();
      return;
    }
    setSubmitting(true);
    setError(null);

    const payload: CreateSandboxRunRequest = {
      name: name.trim(),
      runner_backend: "inspect",
      solver_config: {
        tasks: [
          {
            task_key: "task-1",
            prompt: prompt.trim(),
            ...(expected.trim() ? { expected_output: expected.trim() } : {}),
          },
        ],
        max_tokens: maxTokens,
      },
      scorer_config: {
        name: scorer,
        ...(scorer === "regex" ? { pattern: pattern.trim() } : {}),
        ...(scorer === "llm_judge" && rubric.trim() ? { rubric: rubric.trim() } : {}),
      },
      sandbox_policy: { timeout_seconds: timeoutSeconds, memory_mb: memoryMb, cpus },
    };

    try {
      const created = await proxy<SandboxRun>("POST", "sandboxes/runs", payload);
      onCreated(created);
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to launch sandbox run.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-xs"
      role="presentation"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby="new-sandbox-run-title"
        className="relative max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded-lg border border-zinc-800 bg-zinc-950 p-6 shadow-2xl"
      >
        <div className="flex items-start justify-between gap-4 border-b border-zinc-800/80 pb-4">
          <div>
            <h2 id="new-sandbox-run-title" className="text-base font-semibold text-zinc-100">
              New Sandbox Run
            </h2>
            <p className="mt-1 text-xs text-zinc-400">
              Inspect AI runs the task on the local model, in a hardened container without network. Runs with your own
              steps (the docker backend) start from the API or the SDKs.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close dialog"
            className="rounded-sm p-1 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-200 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400"
          >
            <span aria-hidden="true" className="text-lg leading-none">
              ×
            </span>
          </button>
        </div>

        {error && (
          <div
            role="alert"
            className="my-4 rounded-md border border-red-800/70 bg-red-950/40 p-3 text-xs text-red-200"
          >
            {error}
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-5">
          <fieldset className={SECTION}>
            <legend className="px-1 text-xs font-semibold uppercase tracking-wider text-emerald-400">1. Task</legend>
            <div className="mt-2 space-y-3">
              <div>
                <label htmlFor="sb-run-name" className={LABEL}>
                  Run Name <span className="text-emerald-400">*</span>
                </label>
                <input
                  ref={firstInputRef}
                  id="sb-run-name"
                  type="text"
                  required
                  maxLength={200}
                  placeholder="e.g. Arithmetic check #4"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  className={FIELD}
                />
              </div>
              <div>
                <label htmlFor="sb-prompt" className={LABEL}>
                  Task Prompt <span className="text-emerald-400">*</span>
                </label>
                <textarea
                  id="sb-prompt"
                  required
                  rows={3}
                  placeholder="e.g. What is 17 + 25? Reply with only the number."
                  value={prompt}
                  onChange={(e) => setPrompt(e.target.value)}
                  className={FIELD}
                />
              </div>
            </div>
          </fieldset>

          <fieldset className={SECTION}>
            <legend className="px-1 text-xs font-semibold uppercase tracking-wider text-violet-400">2. Scorer</legend>
            <div className="mt-2 grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div>
                <label htmlFor="sb-scorer-type" className={LABEL}>
                  Scorer
                </label>
                <select
                  id="sb-scorer-type"
                  value={scorer}
                  onChange={(e) => setScorer(e.target.value as ScorerName)}
                  className={FIELD}
                >
                  {SCORERS.map((s) => (
                    <option key={s.value} value={s.value}>
                      {s.label}
                    </option>
                  ))}
                </select>
              </div>
              {scorer === "regex" ? (
                <div>
                  <label htmlFor="sb-pattern" className={LABEL}>
                    Pattern <span className="text-emerald-400">*</span>
                  </label>
                  <input
                    id="sb-pattern"
                    type="text"
                    required
                    maxLength={512}
                    spellCheck={false}
                    value={pattern}
                    onChange={(e) => setPattern(e.target.value)}
                    className={`${FIELD} font-mono`}
                  />
                </div>
              ) : (
                <div>
                  <label htmlFor="sb-expected" className={LABEL}>
                    Expected Answer <span className="text-emerald-400">*</span>
                  </label>
                  <input
                    id="sb-expected"
                    type="text"
                    required
                    value={expected}
                    onChange={(e) => setExpected(e.target.value)}
                    className={FIELD}
                  />
                </div>
              )}
              {scorer === "llm_judge" && (
                <div className="sm:col-span-2">
                  <label htmlFor="sb-rubric" className={LABEL}>
                    Rubric (optional)
                  </label>
                  <textarea
                    id="sb-rubric"
                    rows={2}
                    maxLength={8000}
                    value={rubric}
                    onChange={(e) => setRubric(e.target.value)}
                    className={FIELD}
                  />
                </div>
              )}
            </div>
          </fieldset>

          <fieldset className={SECTION}>
            <legend className="px-1 text-xs font-semibold uppercase tracking-wider text-sky-400">3. Limits</legend>
            <div className="mt-2 grid grid-cols-2 gap-3 sm:grid-cols-4">
                <div>
                  <label htmlFor="sb-max-tokens" className={LABEL}>
                    Answer Tokens
                  </label>
                  <input
                    id="sb-max-tokens"
                    type="number"
                    required
                    min={1}
                    max={2048}
                    step={1}
                    value={maxTokens}
                    onChange={(e) => setMaxTokens(Number(e.target.value))}
                    className={`${FIELD} font-mono`}
                  />
                </div>
                <div>
                  <label htmlFor="sb-cpus" className={LABEL}>
                    CPUs
                  </label>
                  <input
                    id="sb-cpus"
                    type="number"
                    required
                    min={1}
                    max={4}
                    step={1}
                    value={cpus}
                    onChange={(e) => setCpus(Number(e.target.value))}
                    className={`${FIELD} font-mono`}
                  />
                </div>
                <div>
                  <label htmlFor="sb-memory-mb" className={LABEL}>
                    Memory (MB)
                  </label>
                  <input
                    id="sb-memory-mb"
                    type="number"
                    required
                    min={512}
                    max={8192}
                    step={256}
                    value={memoryMb}
                    onChange={(e) => setMemoryMb(Number(e.target.value))}
                    className={`${FIELD} font-mono`}
                  />
                </div>
                <div>
                  <label htmlFor="sb-timeout" className={LABEL}>
                    Timeout (s)
                  </label>
                  <input
                    id="sb-timeout"
                    type="number"
                    required
                    min={1}
                    max={3600}
                    step={1}
                    value={timeoutSeconds}
                    onChange={(e) => setTimeoutSeconds(Number(e.target.value))}
                    className={`${FIELD} font-mono`}
                  />
                </div>
            </div>
          </fieldset>

          {/* Modal Actions */}
          <div className="flex items-center justify-end gap-3 border-t border-zinc-800/80 pt-4">
            <button
              type="button"
              onClick={onClose}
              disabled={submitting}
              className="rounded-sm border border-zinc-700 bg-zinc-800/80 px-3.5 py-1.5 text-xs font-medium text-zinc-300 hover:bg-zinc-800 hover:text-zinc-100 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-zinc-400 disabled:opacity-50"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={submitting}
              className={`rounded-sm px-4 py-1.5 text-xs font-semibold shadow-xs disabled:opacity-50 ${PRIMARY_BTN_CLASS}`}
            >
              {submitting ? (
                <span className="flex items-center gap-1.5">
                  <span className="h-3 w-3 animate-spin rounded-full border-2 border-emerald-300 border-t-transparent motion-reduce:animate-none" />
                  Launching...
                </span>
              ) : (
                "+ Launch Sandbox Run"
              )}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
