"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { EngineProvenanceBadge } from "@/components/ui";
import {
  extractGatewayErrorMessage,
  parseGatewaySseBuffer,
  type GatewayStreamUsage,
  type GatewayXMatrixMeta,
} from "@/lib/gateway";
import { PRIMARY_BTN_CLASS } from "@/lib/mlops-tokens";
import type { GatewayProviderStatus } from "@/lib/types";

export function GatewayPlayground({ providers }: { providers: GatewayProviderStatus[] }) {
  const providerOptions = useMemo(() => {
    const names = providers
      .map((p) => p.provider ?? p.name)
      .filter((n): n is string => Boolean(n && n.trim()));
    return Array.from(new Set(names));
  }, [providers]);

  const localModels = useMemo(() => {
    const ollama = providers.find((p) => (p.provider ?? p.name).toLowerCase() === "ollama");
    const list = ollama?.models ?? [];
    return Array.from(new Set(["local", ...list]));
  }, [providers]);

  const [provider, setProvider] = useState<string>("auto");
  const [model, setModel] = useState<string>(localModels[0] ?? "local");
  const [prompt, setPrompt] = useState<string>("Explain how local LLM routing works in two sentences.");
  const [temperature, setTemperature] = useState<string>("0.7");
  const [maxTokens, setMaxTokens] = useState<string>("256");
  const [stream, setStream] = useState<boolean>(true);

  const [streaming, setStreaming] = useState(false);
  const [output, setOutput] = useState<string>("");
  const [error, setError] = useState<string | null>(null);
  const [cancelled, setCancelled] = useState(false);
  const [meta, setMeta] = useState<GatewayXMatrixMeta | null>(null);
  const [usage, setUsage] = useState<GatewayStreamUsage | null>(null);
  const [liveStatus, setLiveStatus] = useState<string>("");

  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    return () => {
      abortRef.current?.abort();
    };
  }, []);

  async function handleSend(e: React.FormEvent) {
    e.preventDefault();
    if (!prompt.trim() || streaming) return;

    const controller = new AbortController();
    abortRef.current = controller;
    setStreaming(true);
    setOutput("");
    setError(null);
    setCancelled(false);
    setMeta(null);
    setUsage(null);
    setLiveStatus("Streaming request started.");

    const parsedTemp = temperature.trim() === "" ? 0.7 : Number(temperature);
    const clampedTemp = Number.isFinite(parsedTemp) ? Math.min(2, Math.max(0, parsedTemp)) : 0.7;
    const parsedMax = Number(maxTokens);
    const clampedMax = Number.isInteger(parsedMax) ? Math.min(8192, Math.max(1, parsedMax)) : 256;

    const body = {
      model: model.trim() || "local",
      messages: [{ role: "user", content: prompt }],
      temperature: clampedTemp,
      max_tokens: clampedMax,
      stream,
      provider: provider === "auto" ? null : provider,
    };

    try {
      const res = await fetch("/api/proxy/gateway/chat/completions", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
        signal: controller.signal,
      });

      const headerSim = res.headers.get("x-matrix-simulated");
      const headerProvider = res.headers.get("x-matrix-provider");
      const headerCache = res.headers.get("x-matrix-cache");
      const headerWarnings = res.headers.get("x-matrix-warnings");
      const headerMeta: GatewayXMatrixMeta = {
        ...(headerSim !== null ? { simulated: headerSim === "true" } : {}),
        ...(headerProvider ? { provider: headerProvider } : {}),
        ...(headerCache ? { cache: headerCache } : {}),
        ...(headerWarnings
          ? { warnings: headerWarnings.split(",").map((w) => w.trim()).filter(Boolean) }
          : {}),
      };

      if (!res.ok) {
        const errPayload = await res.json().catch(() => null);
        throw new Error(extractGatewayErrorMessage(errPayload, res.status));
      }

      if (!stream || !res.body) {
        const json = (await res.json()) as Record<string, any>;
        const text = json.choices?.[0]?.message?.content ?? "";
        setOutput(typeof text === "string" ? text : "");
        if (json.usage && typeof json.usage === "object") {
          setUsage(json.usage as GatewayStreamUsage);
        }
        setMeta({ ...headerMeta, ...(json.x_matrix ?? {}) });
        setLiveStatus("Gateway response completed.");
        return;
      }

      setMeta(headerMeta);
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let sseBuffer = "";
      let streamUsage: GatewayStreamUsage | null = null;
      let streamFailed = false;

      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        sseBuffer += decoder.decode(value, { stream: true });
        const batch = parseGatewaySseBuffer(sseBuffer);
        sseBuffer = batch.remainder;
        if (batch.deltaText) {
          setOutput((prev) => prev + batch.deltaText);
        }
        if (batch.usage) {
          streamUsage = batch.usage;
          setUsage(batch.usage);
        }
        if (batch.xMatrix) {
          setMeta((prev) => ({ ...(prev ?? {}), ...batch.xMatrix }));
        }
        if (batch.error) {
          streamFailed = true;
          setError(`Stream error: ${batch.error}`);
          setLiveStatus(`Stream error: ${batch.error}`);
          break;
        }
        if (batch.done) break;
      }

      if (!streamFailed) {
        const totalTok = streamUsage?.total_tokens;
        setLiveStatus(
          typeof totalTok === "number"
            ? `Stream completed (${totalTok} tokens).`
            : "Stream completed.",
        );
      }
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") {
        setCancelled(true);
        setLiveStatus("Stream cancelled.");
      } else {
        const msg = err instanceof Error ? err.message : "Gateway request failed.";
        setError(msg);
        setLiveStatus(`Gateway error: ${msg}`);
      }
    } finally {
      abortRef.current = null;
      setStreaming(false);
    }
  }

  function handleCancel() {
    abortRef.current?.abort();
  }

  const canShowProvenance = !streaming && !cancelled && meta && meta.simulated !== undefined;

  return (
    <section className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-5 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-zinc-800/80 pb-3">
        <div>
          <h2 className="text-base font-semibold text-zinc-50 text-balance">
            Gateway Chat Playground (SSE)
          </h2>
          <p className="text-xs text-zinc-400">
            Test <code className="font-mono text-zinc-300">POST /api/v1/gateway/chat/completions</code> with live
            streaming, cancellation, and provenance headers.
          </p>
        </div>
        {canShowProvenance && (
          <EngineProvenanceBadge
            simulated={Boolean(meta.simulated)}
            engine={meta.provider ?? undefined}
            embedding={model}
            reason={meta.simulated ? "mock provider" : undefined}
          />
        )}
      </div>

      <form onSubmit={(e) => void handleSend(e)} className="space-y-3">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-4">
          <label className="block space-y-1 text-xs">
            <span className="text-zinc-300 font-medium">Provider</span>
            <select
              value={provider}
              onChange={(e) => setProvider(e.target.value)}
              className="w-full rounded-md border border-zinc-600 bg-zinc-950 px-3 py-2 text-xs text-zinc-100"
            >
              <option value="auto">Auto (by model)</option>
              {providerOptions.map((p) => (
                <option key={p} value={p}>
                  {p}
                </option>
              ))}
            </select>
          </label>
          <label className="block space-y-1 text-xs">
            <span className="text-zinc-300 font-medium">Model</span>
            <input
              type="text"
              list="gateway-local-models"
              value={model}
              onChange={(e) => setModel(e.target.value)}
              className="w-full rounded-md border border-zinc-600 bg-zinc-950 px-3 py-2 font-mono text-xs text-zinc-100"
            />
            <datalist id="gateway-local-models">
              {localModels.map((m) => (
                <option key={m} value={m} />
              ))}
            </datalist>
          </label>
          <label className="block space-y-1 text-xs">
            <span className="text-zinc-300 font-medium">Temperature</span>
            <input
              type="number"
              min={0}
              max={2}
              step="0.1"
              value={temperature}
              onChange={(e) => setTemperature(e.target.value)}
              className="w-full rounded-md border border-zinc-600 bg-zinc-950 px-3 py-2 font-mono text-xs text-zinc-100"
            />
          </label>
          <label className="block space-y-1 text-xs">
            <span className="text-zinc-300 font-medium">Max Tokens</span>
            <input
              type="number"
              min={1}
              max={8192}
              value={maxTokens}
              onChange={(e) => setMaxTokens(e.target.value)}
              className="w-full rounded-md border border-zinc-600 bg-zinc-950 px-3 py-2 font-mono text-xs text-zinc-100"
            />
          </label>
        </div>

        <label className="block space-y-1 text-xs">
          <span className="text-zinc-300 font-medium">User Prompt</span>
          <textarea
            rows={3}
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            placeholder="Enter a prompt to send through the AI Gateway..."
            className="mt-1 w-full rounded-md border border-zinc-600 bg-zinc-950 px-3 py-2 text-xs text-zinc-100 placeholder:text-zinc-400"
          />
        </label>

        <div className="flex flex-wrap items-center justify-between gap-3">
          <label className="inline-flex min-h-10 cursor-pointer items-center gap-2 text-xs text-zinc-300">
            <input
              type="checkbox"
              checked={stream}
              onChange={(e) => setStream(e.target.checked)}
              className="h-4 w-4 rounded-sm border-zinc-600 bg-zinc-950 accent-emerald-500"
            />
            <span>Stream response (SSE)</span>
          </label>

          <div className="flex items-center gap-2">
            {streaming && (
              <button
                type="button"
                onClick={handleCancel}
                className="min-h-10 min-w-10 rounded-md border border-amber-700/70 bg-amber-950/60 px-3.5 py-2 text-xs font-medium text-amber-200 hover:bg-amber-900/60"
              >
                Cancel Stream
              </button>
            )}
            <button
              type="submit"
              disabled={streaming || !prompt.trim()}
              className={`min-h-10 rounded-md px-4 py-2 text-xs font-medium disabled:opacity-50 ${PRIMARY_BTN_CLASS}`}
            >
              {streaming ? "Streaming..." : "Send Request"}
            </button>
          </div>
        </div>
      </form>

      {error && (
        <div role="alert" className="rounded-md border border-red-800/70 bg-red-950/50 px-3.5 py-2.5 text-xs text-red-200">
          {error}
        </div>
      )}

      <div aria-live="polite" className="sr-only">
        {liveStatus}
      </div>

      <div
        aria-busy={streaming}
        className="rounded-md border border-zinc-800 bg-zinc-950/80 p-4 space-y-2"
      >
        <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-zinc-400">
          <div className="flex flex-wrap items-center gap-2">
            {streaming && (
              <span className="inline-flex items-center gap-1.5 text-sky-300">
                <span aria-hidden="true" className="h-2 w-2 rounded-full bg-sky-400 animate-pulse motion-reduce:animate-none" />
                Streaming tokens…
              </span>
            )}
            {error && output && (
              <span className="rounded-sm border border-red-700/70 bg-red-950/60 px-1.5 py-0.5 font-semibold text-red-200">
                Error
              </span>
            )}
            {cancelled && (
              <span className="rounded-sm border border-amber-700/70 bg-amber-950/60 px-1.5 py-0.5 font-semibold text-amber-200">
                Cancelled (499)
              </span>
            )}
            {meta?.cache && (
              <span className="rounded-sm border border-zinc-700 bg-zinc-900 px-1.5 py-0.5 font-mono text-zinc-300">
                cache: {meta.cache}
                {typeof meta.cache_similarity === "number" && ` (${(meta.cache_similarity * 100).toFixed(1)}% similar)`}
              </span>
            )}
            {Array.isArray(meta?.warnings) && meta.warnings.length > 0 && (
              <span className="rounded-sm border border-amber-800/60 bg-amber-950/40 px-1.5 py-0.5 font-mono text-amber-200">
                warnings: {meta.warnings.join(", ")}
              </span>
            )}
          </div>
          {usage && (
            <div className="font-mono tabular-nums text-zinc-300">
              {usage.prompt_tokens ?? 0} in + {usage.completion_tokens ?? 0} out = {usage.total_tokens ?? 0} tokens
              {meta?.usage_estimated ? " (estimated)" : ""}
            </div>
          )}
        </div>
        {output ? (
          <pre className="whitespace-pre-wrap wrap-break-word font-sans text-sm leading-relaxed text-zinc-100">
            {output}
          </pre>
        ) : (
          <p className="text-xs text-zinc-400">
            {streaming ? "Waiting for first token…" : "Send a prompt to inspect the gateway response."}
          </p>
        )}
      </div>
    </section>
  );
}
