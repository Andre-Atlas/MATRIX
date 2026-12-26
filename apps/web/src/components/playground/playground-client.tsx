"use client";

import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import {
  buildRunRequest,
  DEFAULT_TEMPERATURE,
  defaultSelection,
  MAX_MODELS,
  MAX_TOKENS_CAP,
  type ModelOption,
  type PlaygroundMessage,
  type PlaygroundRun,
  type PlaygroundSource,
} from "@/lib/playground";
import { extractVariables, missingVariables, renderTemplate, sampleValue } from "@/lib/prompt-template";
import { explain, proxy } from "@/lib/proxy-client";
import { PROMPT_ROLES } from "@/lib/types";
import { useCan } from "@/components/auth/role-context";
import { area, field, label, primaryBtn, secondaryBtn } from "@/components/evals/ui";
import { COLUMNS, ResultColumn, WaitingColumn } from "./results";
import { SaveCase } from "./save-case";

const GROUPS: { id: ModelOption["group"]; title: string }[] = [
  { id: "registry", title: "Model registry" },
  { id: "local", title: "Local (Ollama)" },
  { id: "simulated", title: "Simulated" },
];

const card = "min-w-0 rounded-md border border-zinc-800 p-3";
const legend = "text-[11px] font-medium uppercase tracking-wider text-zinc-400";

function ModelPicker({ options, selected, onToggle, onAdd }: { options: ModelOption[]; selected: string[]; onToggle: (key: string) => void; onAdd: (model: string) => void }) {
  const [other, setOther] = useState("");
  const full = selected.length >= MAX_MODELS;
  const add = () => {
    if (!other.trim() || full) return;
    onAdd(other.trim());
    setOther("");
  };
  return (
    <fieldset className={`${card} space-y-3`}>
      <legend className={`${legend} px-1`}>
        Models · {selected.length} of {MAX_MODELS}
      </legend>
      {GROUPS.map(({ id, title }) => {
        const items = options.filter((o) => o.group === id);
        if (items.length === 0) return null;
        return (
          <div key={id} role="group" aria-label={title} className="space-y-1">
            <p aria-hidden className="text-xs text-zinc-400">
              {title}
            </p>
            {items.map((o) => {
              const on = selected.includes(o.key);
              return (
                <label key={o.key} className="flex min-h-6 items-start gap-2 text-zinc-100">
                  <input type="checkbox" checked={on} disabled={!on && full} onChange={() => onToggle(o.key)} className="mt-1 accent-emerald-500" />
                  <span className="min-w-0">
                    <span className="block font-mono text-xs leading-5 wrap-anywhere">{o.label}</span>
                    {o.hint && <span className="block text-[11px] wrap-anywhere text-zinc-400">{o.hint}</span>}
                  </span>
                </label>
              );
            })}
          </div>
        );
      })}
      {!options.some((o) => o.group === "registry") && (
        <p className="text-xs text-zinc-400">
          A registry version shows up here, as <code className="font-mono">@champion</code>, once it is{" "}
          <Link href="/models" className="text-emerald-300 underline hover:text-emerald-200">
            served locally
          </Link>
          .
        </p>
      )}
      <div className="flex items-end gap-2">
        <label className={`${label} min-w-0 flex-1`}>
          Other local model
          <input
            value={other}
            onChange={(e) => setOther(e.target.value)}
            onKeyDown={(e) => {
              if (e.key !== "Enter") return;
              e.preventDefault(); // Enter adds the model, it does not run
              add();
            }}
            className={`${field} w-full font-mono normal-case tracking-normal`}
          />
        </label>
        <button type="button" onClick={add} disabled={full || !other.trim()} className={secondaryBtn}>
          Add
        </button>
      </div>
    </fieldset>
  );
}

function MessagesEditor({ messages, onChange }: { messages: PlaygroundMessage[]; onChange: (next: PlaygroundMessage[]) => void }) {
  const set = (i: number, patch: Partial<PlaygroundMessage>) => onChange(messages.map((m, j) => (j === i ? { ...m, ...patch } : m)));
  return (
    <fieldset className={`${card} space-y-3`}>
      <legend className={`${legend} px-1`}>Messages</legend>
      {messages.map((m, i) => (
        <div key={i} className="space-y-1">
          <div className="flex items-center gap-2">
            <select
              aria-label={`Role of message ${i + 1}`}
              value={m.role}
              onChange={(e) => set(i, { role: e.target.value as PlaygroundMessage["role"] })}
              className={`${field} text-xs`}
            >
              {PROMPT_ROLES.map((r) => (
                <option key={r}>{r}</option>
              ))}
            </select>
            {messages.length > 1 && (
              <button type="button" aria-label={`Remove message ${i + 1}`} onClick={() => onChange(messages.filter((_, j) => j !== i))} className="ml-auto px-1 text-xs text-zinc-300 hover:text-zinc-50 hover:underline">
                Remove
              </button>
            )}
          </div>
          <textarea
            aria-label={`Message ${i + 1}`}
            value={m.content}
            onChange={(e) => set(i, { content: e.target.value })}
            rows={Math.min(12, Math.max(3, m.content.split("\n").length + 1))}
            className={area}
          />
        </div>
      ))}
      <button type="button" onClick={() => onChange([...messages, { role: "user", content: "" }])} className={secondaryBtn}>
        Add message
      </button>
    </fieldset>
  );
}

function PromptFields({ source, values, onChange }: { source: Extract<PlaygroundSource, { kind: "prompt" }>; values: Record<string, string>; onChange: (v: Record<string, string>) => void }) {
  const variables = useMemo(() => extractVariables(source.template), [source.template]);
  const rendered = renderTemplate(source.template, values);
  const messages = typeof rendered === "string" ? [{ role: "user", content: rendered }] : rendered;
  const missing = missingVariables(source.template, values);
  return (
    <>
      <fieldset className={`${card} space-y-3`}>
        <legend className={`${legend} px-1`}>Variables</legend>
        {variables.length === 0 && <p className="text-zinc-400">This prompt has no variables.</p>}
        {variables.map((v) => (
          <label key={v} className="flex flex-col gap-1">
            <code className="font-mono text-xs text-violet-300">{v}</code>
            <textarea value={values[v] ?? ""} rows={(values[v] ?? "").length > 80 ? 4 : 2} onChange={(e) => onChange({ ...values, [v]: e.target.value })} className={area} />
          </label>
        ))}
        {missing.length > 0 && <p className="text-xs text-amber-300">Empty: {missing.join(", ")}.</p>}
      </fieldset>
      <details className={card}>
        <summary className={`${legend} cursor-pointer hover:text-zinc-200`}>What the models receive</summary>
        <ol className="mt-2 space-y-2">
          {messages.map((m, i) => (
            <li key={i}>
              <p className="font-mono text-[11px] text-zinc-400">{m.role}</p>
              <p className="whitespace-pre-wrap wrap-anywhere font-mono text-xs leading-relaxed text-zinc-200">{m.content}</p>
            </li>
          ))}
        </ol>
      </details>
    </>
  );
}

export function PlaygroundClient({ source, options, models = [] }: { source: PlaygroundSource; options: ModelOption[]; models?: string[] }) {
  const canRun = useCan("member");
  const [extra, setExtra] = useState<ModelOption[]>(() =>
    // Asked for by a link and not in the lists: offered as a typed name is, and the server says if it cannot run.
    models.filter((m) => !options.some((o) => o.model === m)).map((m) => ({ key: `local:${m}`, model: m, label: m, group: "local" })),
  );
  const all = useMemo(() => [...options, ...extra], [options, extra]);
  const [selected, setSelected] = useState<string[]>(() => defaultSelection(options, source.kind === "span" ? source.model : null, models));
  const [messages, setMessages] = useState<PlaygroundMessage[]>(() => (source.kind === "span" ? source.messages : [{ role: "user", content: "" }]));
  const [variables, setVariables] = useState<Record<string, string>>(() =>
    source.kind === "prompt" ? Object.fromEntries(extractVariables(source.template).map((v) => [v, sampleValue(v)])) : {},
  );
  const [temperature, setTemperature] = useState(String((source.kind === "blank" ? null : source.temperature) ?? DEFAULT_TEMPERATURE));
  const [maxTokens, setMaxTokens] = useState(source.kind === "blank" || source.maxTokens === null ? "" : String(source.maxTokens));
  const [waiting, setWaiting] = useState<string[] | null>(null);
  const [run, setRun] = useState<PlaygroundRun | null>(null);
  const [saving, setSaving] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState("");
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  if (!canRun) {
    return <p className="rounded-md border border-dashed border-zinc-800 px-4 py-5 text-zinc-300">Running models needs the member role in this project.</p>;
  }

  const toggle = (key: string) => setSelected((cur) => (cur.includes(key) ? cur.filter((k) => k !== key) : cur.length < MAX_MODELS ? [...cur, key] : cur));
  const addModel = (model: string) => {
    const known = all.find((o) => o.model === model && !o.provider);
    const key = known?.key ?? `local:${model}`;
    if (!known) setExtra((cur) => [...cur, { key, model, label: model, group: "local" }]);
    setSelected((cur) => (cur.includes(key) ? cur : [...cur, key]));
  };

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (waiting) return;
    // In the order of the list, so the columns do not depend on the order of the clicks.
    const models = all.filter((o) => selected.includes(o.key));
    const built = buildRunRequest(source, { messages, variables, models, temperature, maxTokens });
    if (built.error !== null) {
      setError(built.error);
      return;
    }
    setError(null);
    setRun(null);
    setSaving(null);
    setWaiting(models.map((m) => m.model));
    setStatus(`Running ${models.length} ${models.length === 1 ? "model" : "models"}.`);
    try {
      const out = await proxy<PlaygroundRun>("POST", "playground/runs", built.body);
      if (!alive.current) return;
      setRun(out);
      const ok = out.results.filter((r) => r.status === "ok").length;
      setStatus(`${ok} of ${out.results.length} models answered.`);
    } catch (err) {
      if (!alive.current) return;
      setError(explain(err));
      setStatus("");
    } finally {
      if (alive.current) setWaiting(null);
    }
  }

  return (
    <div className="space-y-5">
      <form onSubmit={submit} aria-label="Playground" className="grid items-start gap-4 xl:grid-cols-[minmax(0,1fr)_20rem]">
        <div className="min-w-0 space-y-4">
          {source.kind === "prompt" ? (
            <PromptFields source={source} values={variables} onChange={setVariables} />
          ) : (
            <MessagesEditor messages={messages} onChange={setMessages} />
          )}
          {source.kind === "span" && source.partial && (
            <p className="text-xs text-amber-200">This span had tool calls or other content that the playground does not replay. Only the text of the messages is sent.</p>
          )}
        </div>
        <div className="min-w-0 space-y-4">
          <ModelPicker options={all} selected={selected} onToggle={toggle} onAdd={addModel} />
          <div className="flex gap-3">
            <label className={`${label} flex-1`}>
              Temperature
              <input type="number" min={0} max={2} step="any" value={temperature} onChange={(e) => setTemperature(e.target.value)} className={`${field} w-full font-mono`} />
            </label>
            <label className={`${label} flex-1`}>
              Max tokens
              <input type="number" min={1} max={MAX_TOKENS_CAP} step={1} value={maxTokens} onChange={(e) => setMaxTokens(e.target.value)} className={`${field} w-full font-mono`} />
            </label>
          </div>
          <button type="submit" aria-disabled={waiting !== null} className={`${primaryBtn} h-9 w-full font-medium aria-disabled:cursor-wait aria-disabled:opacity-60`}>
            {waiting ? "Running…" : "Run"}
          </button>
          <p className="text-xs text-zinc-400">Models run on this machine, one at a time, so the times can be compared.</p>
        </div>
      </form>

      <p role="status" className="sr-only">
        {status}
      </p>
      {error && (
        <p role="alert" className="rounded-md border border-red-800/70 bg-red-950/40 px-3 py-2 text-red-200">
          {error}
        </p>
      )}

      {(waiting || run) && (
        <section aria-labelledby="answers-h" aria-busy={waiting !== null}>
          <h2 id="answers-h" className="mb-2 text-sm font-semibold text-zinc-100">
            Answers
          </h2>
          <div className={COLUMNS}>
            {waiting?.map((m, i) => <WaitingColumn key={i} model={m} />)}
            {run?.results.map((r) => <ResultColumn key={r.index} result={r} onSave={setSaving} />)}
          </div>
        </section>
      )}

      {run && saving !== null && <SaveCase key={`${run.id}-${saving}`} run={run} pick={saving} onClose={() => setSaving(null)} />}
    </div>
  );
}
