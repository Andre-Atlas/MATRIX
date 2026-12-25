"use client";

import React, { useEffect, useId, useRef, useState } from "react";
import { PRIMARY_BTN_CLASS } from "@/lib/mlops-tokens";
import { proxy } from "@/lib/proxy-client";
import type {
  BenchmarkCatalogTask,
  BenchmarkEnginesResponse,
  BenchmarkEvalMode,
  BenchmarkRun,
  BenchmarkSuite,
  CreateBenchmarkRunRequest,
} from "@/lib/types";

interface LaunchBenchmarkModalProps {
  isOpen: boolean;
  onClose: () => void;
  catalog: BenchmarkCatalogTask[];
  engines?: BenchmarkEnginesResponse | null;
  onCreated: (run: BenchmarkRun) => void;
}

/** The labelled simulator: no model is called. It only runs when it is picked here (Z1 of ciclo 9). */
const DEMO_BACKEND = "local_sim";

const EVAL_MODES: { value: BenchmarkEvalMode; label: string }[] = [
  { value: "generate_until", label: "generate_until (Autoregressive)" },
  { value: "loglikelihood", label: "loglikelihood (Choice logits)" },
  { value: "multimodal", label: "multimodal (Visual token QA)" },
];

export function LaunchBenchmarkModal({
  isOpen,
  onClose,
  catalog,
  engines = null,
  onCreated,
}: LaunchBenchmarkModalProps) {
  const titleId = useId();
  const descId = useId();
  const modalRef = useRef<HTMLDivElement>(null);

  const [suite, setSuite] = useState<BenchmarkSuite>("lm_eval");
  const [model, setModel] = useState<string>("");
  const [selectedTasks, setSelectedTasks] = useState<string[]>([]);
  const [evalMode, setEvalMode] = useState<BenchmarkEvalMode>("generate_until");
  const [numFewshot, setNumFewshot] = useState<number>(0);
  const [runnerBackend, setRunnerBackend] = useState<string>("lm_eval");
  const [sampleLimit, setSampleLimit] = useState<number>(8);
  const [maxTokens, setMaxTokens] = useState<number>(64);
  const [localApi, setLocalApi] = useState<"chat" | "completions">("chat");
  const [seed, setSeed] = useState<number>(42);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const realEngineKey = suite === "vlmevalkit" ? "vlmeval" : "lm_eval";
  const realEngineInfo = engines?.engines?.[realEngineKey];
  const isRealEngineSelected = runnerBackend !== DEMO_BACKEND;

  // Tasks of the active suite; the real engine runs only those with a local fixture.
  const suiteTasks = catalog.filter((t) => t.suite === suite);
  const canRun = (t: BenchmarkCatalogTask) => !isRealEngineSelected || t.real_engine === true;
  const runnableTasks = suiteTasks.filter(canRun);

  // Each suite opens on its real engine, with an approved local model and the tasks that engine lists.
  useEffect(() => {
    const vision = suite === "vlmevalkit";
    const info = engines?.engines?.[vision ? "vlmeval" : "lm_eval"];
    // `humaneval` runs its tests in the Docker sandbox: only when ticked, as in the version evaluation.
    const real = catalog
      .filter((t) => t.suite === suite && t.real_engine === true && t.name !== "humaneval")
      .map((t) => t.name);
    const listed = info ? real.filter((name) => info.tasks.includes(name)) : [];
    setSelectedTasks(listed.length ? listed : real);
    setRunnerBackend(vision ? "vlmeval" : "lm_eval");
    setModel(info?.approved_models?.[0] ?? (vision ? "moondream" : "qwen2.5:0.5b"));
    setSampleLimit((vision ? engines?.limits?.default_vision_limit : engines?.limits?.default_text_limit) ?? (vision ? 4 : 8));
    setMaxTokens(vision ? 24 : 64);
    setNumFewshot(0);
    setEvalMode(vision ? "multimodal" : "generate_until");
  }, [suite, engines, catalog]);

  // Focus trap, focus restoration, and Escape key listener
  useEffect(() => {
    if (!isOpen) return;
    const previousFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null;

    function handleKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") {
        e.preventDefault();
        onClose();
      } else if (e.key === "Tab" && modalRef.current) {
        const focusables = modalRef.current.querySelectorAll<HTMLElement>(
          'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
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
    modalRef.current?.focus();

    return () => {
      window.removeEventListener("keydown", handleKeyDown);
      previousFocus?.focus();
    };
  }, [isOpen, onClose]);

  if (!isOpen) return null;

  function toggleTask(taskName: string) {
    setSelectedTasks((prev) =>
      prev.includes(taskName)
        ? prev.filter((t) => t !== taskName)
        : [...prev, taskName],
    );
  }

  function toggleAllTasks() {
    if (selectedTasks.length === runnableTasks.length) {
      setSelectedTasks([]);
    } else {
      setSelectedTasks(runnableTasks.map((t) => t.name));
    }
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!model.trim()) {
      setError("Target model / checkpoint is required.");
      return;
    }
    if (selectedTasks.length === 0) {
      setError("Please select at least one evaluation task.");
      return;
    }

    setSubmitting(true);
    setError(null);

    const isReal = isRealEngineSelected;
    const payload: CreateBenchmarkRunRequest = {
      name: `${isReal ? "" : "[demo] "}${model.split("/").pop() || model} ${suite === "lm_eval" ? "LM-Eval" : "VLMEvalKit"} Run`,
      suite,
      tasks: selectedTasks,
      runner_backend: runnerBackend,
      runner_config: isReal
        ? {
            limit: sampleLimit,
            max_tokens: maxTokens,
            seed,
            require_real: true,
            ...(suite === "lm_eval" ? { api: localApi } : {}),
          }
        : { seed },
      eval_mode: evalMode,
      num_fewshot: numFewshot,
      target_model: model.trim(),
      sync_exec: !isReal,
    };

    try {
      const createdRun = await proxy<BenchmarkRun>("POST", "benchmarks/runs", payload);
      onCreated(createdRun);
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to launch benchmark run.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby={titleId}
      aria-describedby={descId}
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-xs"
    >
      <div
        ref={modalRef}
        tabIndex={-1}
        className="relative max-h-[90vh] w-full max-w-xl overflow-y-auto rounded-lg border border-zinc-800 bg-zinc-950 p-6 shadow-2xl focus:outline-hidden"
      >
        <div className="flex items-center justify-between border-b border-zinc-800 pb-3">
          <div>
            <h2 id={titleId} className="text-base font-semibold text-zinc-100">
              Launch Benchmark Run
            </h2>
            <p id={descId} className="mt-0.5 text-xs text-zinc-400">
              Runs on the local Ollama. The demo simulator calls no model and labels every number as simulated.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close dialog"
            className="rounded-sm p-1.5 text-zinc-400 transition hover:bg-zinc-800 hover:text-zinc-100 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400"
          >
            <svg
              className="h-4 w-4"
              fill="none"
              stroke="currentColor"
              viewBox="0 0 24 24"
              aria-hidden="true"
            >
              <path
                strokeLinecap="round"
                strokeLinejoin="round"
                strokeWidth={2}
                d="M6 18L18 6M6 6l12 12"
              />
            </svg>
          </button>
        </div>

        {error && (
          <div
            role="alert"
            className="mt-4 rounded-sm border border-red-800/70 bg-red-950/40 p-3 text-xs text-red-300"
          >
            {error}
          </div>
        )}

        <form onSubmit={handleSubmit} className="mt-4 space-y-4">
          {/* Suite Selection */}
          <div>
            <label className="block text-xs font-medium text-zinc-300">
              Benchmark Suite
            </label>
            <div className="mt-1.5 grid grid-cols-2 gap-2">
              <button
                type="button"
                onClick={() => setSuite("lm_eval")}
                className={`rounded border px-3 py-2 text-left text-xs transition ${
                  suite === "lm_eval"
                    ? "border-emerald-600 bg-emerald-950/40 text-emerald-300 ring-1 ring-emerald-500"
                    : "border-zinc-800 bg-zinc-900/60 text-zinc-400 hover:bg-zinc-900 hover:text-zinc-200"
                }`}
              >
                <div className="font-semibold">LM-Eval Harness</div>
                <div className="mt-0.5 text-[11px] text-zinc-400">
                  Text reasoning, code & knowledge
                </div>
              </button>
              <button
                type="button"
                onClick={() => setSuite("vlmevalkit")}
                className={`rounded border px-3 py-2 text-left text-xs transition ${
                  suite === "vlmevalkit"
                    ? "border-emerald-600 bg-emerald-950/40 text-emerald-300 ring-1 ring-emerald-500"
                    : "border-zinc-800 bg-zinc-900/60 text-zinc-400 hover:bg-zinc-900 hover:text-zinc-200"
                }`}
              >
                <div className="font-semibold">VLMEvalKit</div>
                <div className="mt-0.5 text-[11px] text-zinc-400">
                  Multimodal, vision QA & OCR
                </div>
              </button>
            </div>
          </div>

          {/* Model / Checkpoint */}
          <div>
            <label
              htmlFor="bench-model-input"
              className="block text-xs font-medium text-zinc-300"
            >
              Model / Checkpoint
            </label>
            <input
              id="bench-model-input"
              type="text"
              list="preset-models"
              value={model}
              onChange={(e) => setModel(e.target.value)}
              placeholder="e.g. qwen2.5:0.5b"
              className="mt-1 w-full rounded-sm border border-zinc-800 bg-zinc-900/80 px-3 py-1.5 font-mono text-xs text-zinc-200 placeholder-zinc-500 focus:border-emerald-500 focus:outline-hidden focus:ring-1 focus:ring-emerald-500"
              required
            />
            <datalist id="preset-models">
              {(realEngineInfo?.approved_models ?? []).map((m) => (
                <option key={m} value={m} />
              ))}
            </datalist>
          </div>

          {/* Tasks Multi-Select */}
          <div>
            <div className="flex items-center justify-between">
              <label className="text-xs font-medium text-zinc-300">
                Evaluation Tasks ({selectedTasks.length} selected)
              </label>
              <button
                type="button"
                onClick={toggleAllTasks}
                className="text-[11px] text-emerald-400 hover:text-emerald-300 focus-visible:outline-hidden focus-visible:underline"
              >
                {selectedTasks.length === runnableTasks.length
                  ? "Deselect All"
                  : "Select All"}
              </button>
            </div>
            <div className="mt-1.5 grid max-h-36 grid-cols-2 gap-1.5 overflow-y-auto rounded-sm border border-zinc-800 bg-zinc-900/40 p-2">
              {suiteTasks.length > 0 ? (
                suiteTasks.map((task) => {
                  const checked = selectedTasks.includes(task.name);
                  const runnable = canRun(task);
                  return (
                    <label
                      key={task.name}
                      title={runnable ? undefined : "No local fixture: only the demo simulator covers this task"}
                      className={`flex items-center gap-2 rounded px-2 py-1 text-xs transition ${
                        runnable ? "cursor-pointer" : "cursor-not-allowed"
                      } ${
                        checked
                          ? "bg-zinc-800/80 text-zinc-100"
                          : "text-zinc-400 hover:bg-zinc-800/40 hover:text-zinc-300"
                      }`}
                    >
                      <input
                        type="checkbox"
                        checked={checked}
                        disabled={!runnable}
                        onChange={() => toggleTask(task.name)}
                        className="rounded-sm border-zinc-700 bg-zinc-800 text-emerald-500 focus:ring-emerald-500 focus:ring-offset-0"
                      />
                      <span className="font-mono text-[11px] uppercase">
                        {task.name.replace(/_/g, " ")}
                      </span>
                      {!runnable && <span className="text-[11px] text-zinc-400">(demo only)</span>}
                    </label>
                  );
                })
              ) : (
                <div className="col-span-2 py-2 text-center text-xs text-zinc-400">
                  No catalog tasks found for {suite}.
                </div>
              )}
            </div>
          </div>

          {/* Eval Mode & Few-Shot */}
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label
                htmlFor="bench-eval-mode"
                className="block text-xs font-medium text-zinc-300"
              >
                Eval Mode
              </label>
              <select
                id="bench-eval-mode"
                value={evalMode}
                onChange={(e) => setEvalMode(e.target.value as BenchmarkEvalMode)}
                className="mt-1 w-full rounded-sm border border-zinc-800 bg-zinc-900/80 px-2.5 py-1.5 text-xs text-zinc-200 focus:border-emerald-500 focus:outline-hidden focus:ring-1 focus:ring-emerald-500"
              >
                {EVAL_MODES.filter(
                  (m) =>
                    !isRealEngineSelected ||
                    (realEngineInfo?.eval_modes ?? [suite === "vlmevalkit" ? "multimodal" : "generate_until"]).includes(m.value),
                ).map((m) => (
                  <option key={m.value} value={m.value}>
                    {m.label}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label
                htmlFor="bench-fewshot"
                className="block text-xs font-medium text-zinc-300"
              >
                Few-shot Examples (N-shot)
              </label>
              <input
                id="bench-fewshot"
                type="number"
                min={0}
                max={32}
                value={numFewshot}
                onChange={(e) => setNumFewshot(Math.max(0, parseInt(e.target.value, 10) || 0))}
                className="mt-1 w-full rounded-sm border border-zinc-800 bg-zinc-900/80 px-2.5 py-1.5 font-mono text-xs text-zinc-200 focus:border-emerald-500 focus:outline-hidden focus:ring-1 focus:ring-emerald-500"
              />
            </div>
          </div>

          {/* Inference Backend & Parallelism */}
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label
                htmlFor="bench-runner"
                className="block text-xs font-medium text-zinc-300"
              >
                Inference Engine
              </label>
              <select
                id="bench-runner"
                value={runnerBackend}
                onChange={(e) => {
                  const val = e.target.value;
                  setRunnerBackend(val);
                  setEvalMode(suite === "vlmevalkit" ? "multimodal" : "generate_until");
                  if (val !== DEMO_BACKEND) {
                    // The tasks only the simulator covers leave the selection with it.
                    const real = suiteTasks.filter((t) => t.real_engine === true).map((t) => t.name);
                    setSelectedTasks((prev) => prev.filter((name) => real.includes(name)));
                  }
                }}
                className="mt-1 w-full rounded-sm border border-zinc-800 bg-zinc-900/80 px-2.5 py-1.5 text-xs text-zinc-200 focus:border-emerald-500 focus:outline-hidden focus:ring-1 focus:ring-emerald-500"
              >
                <option value={realEngineKey}>
                  {suite === "lm_eval" ? "Real LM-Eval (Local Ollama)" : "Real Vision (Local Ollama)"}
                  {realEngineInfo && !realEngineInfo.available ? " (unavailable now)" : ""}
                </option>
                <option value={DEMO_BACKEND}>Demo: local simulator (simulated numbers)</option>
              </select>
              {isRealEngineSelected && realEngineInfo && !realEngineInfo.available && realEngineInfo.reason && (
                <p className="mt-1 text-[11px] text-amber-300">
                  Real engine unavailable: {realEngineInfo.reason}. The run waits for a worker that has it, or fails with
                  the reason. Nothing is simulated in its place.
                </p>
              )}
            </div>
            {isRealEngineSelected ? (
              <div className="space-y-2">
                <div className="grid grid-cols-2 gap-2">
                  <label className="block text-xs">
                    <span className="text-zinc-300 font-medium">Sample Limit</span>
                    <input
                      type="number"
                      min={1}
                      max={engines?.limits?.max_samples ?? 50}
                      value={sampleLimit}
                      onChange={(e) => setSampleLimit(Math.max(1, parseInt(e.target.value, 10) || 1))}
                      className="mt-1 w-full rounded-sm border border-zinc-800 bg-zinc-900/80 px-2 py-1.5 font-mono text-xs text-zinc-200"
                    />
                  </label>
                  <label className="block text-xs">
                    <span className="text-zinc-300 font-medium">Max Tokens</span>
                    <input
                      type="number"
                      min={1}
                      max={engines?.limits?.max_tokens ?? 256}
                      value={maxTokens}
                      onChange={(e) => setMaxTokens(Math.max(1, parseInt(e.target.value, 10) || 1))}
                      className="mt-1 w-full rounded-sm border border-zinc-800 bg-zinc-900/80 px-2 py-1.5 font-mono text-xs text-zinc-200"
                    />
                  </label>
                </div>
                <div className="grid grid-cols-2 gap-2">
                  {suite === "lm_eval" && (
                    <label className="block text-xs">
                      <span className="text-zinc-300 font-medium">Local API</span>
                      <select
                        value={localApi}
                        onChange={(e) => setLocalApi(e.target.value as "chat" | "completions")}
                        className="mt-1 w-full rounded-sm border border-zinc-800 bg-zinc-900/80 px-2 py-1.5 text-xs text-zinc-200"
                      >
                        <option value="chat">/v1/chat/completions</option>
                        <option value="completions">/v1/completions</option>
                      </select>
                    </label>
                  )}
                  <label className="block text-xs">
                    <span className="text-zinc-300 font-medium">Seed</span>
                    <input
                      type="number"
                      min={0}
                      value={seed}
                      onChange={(e) => setSeed(Math.max(0, parseInt(e.target.value, 10) || 0))}
                      className="mt-1 w-full rounded-sm border border-zinc-800 bg-zinc-900/80 px-2 py-1.5 font-mono text-xs text-zinc-200"
                    />
                  </label>
                </div>
              </div>
            ) : (
              <p className="self-end text-[11px] text-amber-300">
                No model is called: the numbers are made up and carry the simulated label.
              </p>
            )}
          </div>

          {/* Actions */}
          <div className="flex items-center justify-end gap-2 border-t border-zinc-800 pt-4">
            <button
              type="button"
              onClick={onClose}
              disabled={submitting}
              className="rounded-sm border border-zinc-700 bg-zinc-800/80 px-3 py-1.5 text-xs font-medium text-zinc-300 transition hover:bg-zinc-700 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-zinc-400"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={submitting}
              className={`rounded px-3.5 py-1.5 text-xs font-medium transition ${PRIMARY_BTN_CLASS} ${
                submitting ? "opacity-60 cursor-not-allowed" : ""
              }`}
            >
              {submitting ? "Launching Run..." : "Launch Run"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
