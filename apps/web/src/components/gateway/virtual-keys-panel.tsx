"use client";

import { useCallback, useEffect, useId, useState } from "react";
import { useCan } from "@/components/auth/role-context";
import { EmptyState, InlineErrorAlert, TableSkeleton } from "@/components/ui";
import { extractGatewayErrorMessage, formatTokenCount, formatUSD } from "@/lib/gateway";
import { PRIMARY_BTN_CLASS } from "@/lib/mlops-tokens";
import type {
  GatewayCacheMode,
  GatewaySemanticCacheState,
  GatewayVirtualKey,
  GatewayVirtualKeyCreateResponse,
  GatewayVirtualKeysResponse,
} from "@/lib/types";
import { CacheModeOptions, KeyCacheMode, SemanticCacheNote } from "./key-cache-mode";

const KEY_STATUS_STYLE: Record<string, string> = {
  active: "border-emerald-700/70 bg-emerald-950/60 text-emerald-200",
  revoked: "border-red-800/70 bg-red-950/60 text-red-200",
  expired: "border-amber-700/70 bg-amber-950/60 text-amber-200",
};

function parseOptionalInt(raw: string): number | null {
  const trimmed = raw.trim();
  if (!trimmed) return null;
  const n = Number(trimmed);
  return Number.isInteger(n) ? n : NaN;
}

function parseOptionalFloat(raw: string): number | null {
  const trimmed = raw.trim();
  if (!trimmed) return null;
  const n = Number(trimmed);
  return Number.isFinite(n) ? n : NaN;
}

export function VirtualKeysPanel({ availableModels = [] }: { availableModels?: string[] }) {
  const isAdmin = useCan("admin");
  const formId = useId();
  const [keys, setKeys] = useState<GatewayVirtualKey[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [showCreate, setShowCreate] = useState(false);
  const [name, setName] = useState("");
  const [rpmLimit, setRpmLimit] = useState("");
  const [tpmLimit, setTpmLimit] = useState("");
  const [budgetUsd, setBudgetUsd] = useState("");
  const [budgetTokens, setBudgetTokens] = useState("");
  const [allowedModels, setAllowedModels] = useState("");
  const [expiresAt, setExpiresAt] = useState("");
  const [cacheMode, setCacheMode] = useState<GatewayCacheMode>("exact");
  /** `null` on a server without the cache mode of a key: then nothing of it is shown or sent. */
  const [semantic, setSemantic] = useState<GatewaySemanticCacheState | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  const [createdSecret, setCreatedSecret] = useState<{ name: string; secret: string } | null>(null);
  const [copied, setCopied] = useState(false);

  const [confirmRevokeId, setConfirmRevokeId] = useState<string | null>(null);
  const [revokingId, setRevokingId] = useState<string | null>(null);

  const fetchKeys = useCallback(async () => {
    if (!isAdmin) {
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const res = await fetch("/api/proxy/gateway/keys", { cache: "no-store" });
      if (!res.ok) {
        const body = await res.json().catch(() => null);
        if (res.status === 403) {
          throw new Error("Admin user session required to view or manage virtual keys.");
        }
        throw new Error(extractGatewayErrorMessage(body, res.status));
      }
      const data = (await res.json()) as GatewayVirtualKeysResponse;
      setKeys(Array.isArray(data.items) ? data.items : []);
      setSemantic(data.semantic_cache ?? null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load virtual keys.");
    } finally {
      setLoading(false);
    }
  }, [isAdmin]);

  useEffect(() => {
    void fetchKeys();
  }, [fetchKeys]);

  async function handleCreate(e: React.FormEvent) {
    e.preventDefault();
    setFormError(null);

    const trimmedName = name.trim();
    if (!trimmedName || trimmedName.length > 200) {
      setFormError("Key name must be between 1 and 200 characters.");
      return;
    }

    const rpm = parseOptionalInt(rpmLimit);
    if (Number.isNaN(rpm) || (rpm !== null && (rpm < 1 || rpm > 1_000_000))) {
      setFormError("RPM limit must be an integer between 1 and 1,000,000.");
      return;
    }
    const tpm = parseOptionalInt(tpmLimit);
    if (Number.isNaN(tpm) || (tpm !== null && (tpm < 1 || tpm > 1_000_000_000))) {
      setFormError("TPM limit must be an integer between 1 and 1,000,000,000.");
      return;
    }
    const bUsd = parseOptionalFloat(budgetUsd);
    if (Number.isNaN(bUsd) || (bUsd !== null && bUsd < 0)) {
      setFormError("USD budget must be >= 0.");
      return;
    }
    const bTok = parseOptionalInt(budgetTokens);
    if (Number.isNaN(bTok) || (bTok !== null && bTok < 1)) {
      setFormError("Token budget must be an integer >= 1.");
      return;
    }

    const modelsList = allowedModels
      .split(",")
      .map((m) => m.trim())
      .filter(Boolean);
    if (modelsList.length > 50) {
      setFormError("Allowed models supports at most 50 entries.");
      return;
    }

    const payload: Record<string, unknown> = { name: trimmedName };
    if (rpm !== null) payload.rpm_limit = rpm;
    if (tpm !== null) payload.tpm_limit = tpm;
    if (bUsd !== null) payload.budget_usd = bUsd;
    if (bTok !== null) payload.budget_tokens = bTok;
    if (modelsList.length > 0) payload.allowed_models = modelsList;
    if (semantic) payload.cache_mode = cacheMode;
    if (expiresAt.trim()) {
      const parsedDate = new Date(expiresAt.trim());
      if (Number.isNaN(parsedDate.getTime())) {
        setFormError("Expiration must be a valid ISO date/time.");
        return;
      }
      payload.expires_at = parsedDate.toISOString();
    }

    setSubmitting(true);
    try {
      const res = await fetch("/api/proxy/gateway/keys", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (!res.ok) {
        const body = await res.json().catch(() => null);
        throw new Error(extractGatewayErrorMessage(body, res.status));
      }
      const created = (await res.json()) as GatewayVirtualKeyCreateResponse;
      setCreatedSecret({ name: created.key.name, secret: created.secret });
      setCopied(false);
      setKeys((prev) => [created.key, ...prev]);
      setName("");
      setRpmLimit("");
      setTpmLimit("");
      setBudgetUsd("");
      setBudgetTokens("");
      setAllowedModels("");
      setExpiresAt("");
      setCacheMode("exact");
      setShowCreate(false);
    } catch (err) {
      setFormError(err instanceof Error ? err.message : "Failed to create virtual key.");
    } finally {
      setSubmitting(false);
    }
  }

  async function handleRevoke(keyId: string) {
    setRevokingId(keyId);
    setError(null);
    setCreatedSecret(null);
    try {
      const res = await fetch(`/api/proxy/gateway/keys/${encodeURIComponent(keyId)}`, {
        method: "DELETE",
      });
      if (!res.ok && res.status !== 204) {
        const body = await res.json().catch(() => null);
        throw new Error(extractGatewayErrorMessage(body, res.status));
      }
      setConfirmRevokeId(null);
      await fetchKeys();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to revoke virtual key.");
    } finally {
      setRevokingId(null);
    }
  }

  async function handleCopySecret() {
    if (!createdSecret) return;
    try {
      await navigator.clipboard.writeText(createdSecret.secret);
      setCopied(true);
    } catch {
      setCopied(false);
    }
  }

  if (!isAdmin) {
    return (
      <section className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-5">
        <h2 className="text-base font-semibold text-zinc-50 text-balance">Virtual Keys (mxv_)</h2>
        <p className="mt-1 text-xs text-zinc-400">
          Project-scoped virtual inference keys require an <span className="font-mono text-zinc-200">admin</span>{" "}
          user session to view, create, or revoke.
        </p>
      </section>
    );
  }

  return (
    <section className="rounded-lg border border-zinc-800 bg-zinc-900/60 p-5 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-zinc-800/80 pb-4">
        <div>
          <h2 className="text-base font-semibold text-zinc-50 text-balance">Virtual Keys (mxv_)</h2>
          <p className="text-xs text-zinc-400">
            Scoped inference credentials for <code className="font-mono text-zinc-300">/chat/completions</code> and{" "}
            <code className="font-mono text-zinc-300">/embeddings</code> with per-key rate and token budgets.
          </p>
        </div>
        <button
          type="button"
          aria-expanded={showCreate}
          aria-controls={formId}
          onClick={() => {
            setShowCreate((v) => !v);
            setFormError(null);
            setCreatedSecret(null);
          }}
          className={`min-h-10 rounded-md px-3.5 py-2 text-xs font-medium transition-colors ${PRIMARY_BTN_CLASS}`}
        >
          {showCreate ? "Close Form" : "+ Create Virtual Key"}
        </button>
      </div>

      {createdSecret && (
        <div
          role="status"
          className="rounded-lg border border-amber-500/70 bg-amber-950/40 p-4 space-y-2 text-xs text-amber-100"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="font-semibold text-amber-200">
              Virtual key &ldquo;{createdSecret.name}&rdquo; created — copy this secret now
            </span>
            <button
              type="button"
              onClick={() => {
                setCreatedSecret(null);
                setCopied(false);
              }}
              className="min-h-10 rounded-sm border border-amber-700/60 px-2.5 py-1 text-xs text-amber-200 hover:bg-amber-900/40"
            >
              Dismiss
            </button>
          </div>
          <p className="text-amber-200/90">
            This secret is displayed only once. The server stores only its SHA-256 hash and cannot recover it later.
          </p>
          <div className="flex flex-wrap items-center gap-2">
            <code className="flex-1 break-all rounded-sm border border-amber-700/50 bg-zinc-950 px-3 py-2 font-mono text-xs text-zinc-100">
              {createdSecret.secret}
            </code>
            <button
              type="button"
              onClick={() => void handleCopySecret()}
              className="min-h-10 min-w-10 rounded-sm border border-amber-600/70 bg-amber-900/50 px-3 py-2 font-medium text-amber-100 hover:bg-amber-800/60"
            >
              {copied ? "Copied" : "Copy"}
            </button>
          </div>
          <span aria-live="polite" className="sr-only">
            {copied ? "Virtual key secret copied to clipboard." : ""}
          </span>
        </div>
      )}

      {showCreate && (
        <form
          id={formId}
          onSubmit={(e) => void handleCreate(e)}
          className="rounded-md border border-zinc-800 bg-zinc-950/70 p-4 space-y-3"
        >
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
            <label className="block space-y-1 text-xs">
              <span className="text-zinc-300 font-medium">
                Key Name <span aria-hidden="true" className="text-red-400">*</span>
              </span>
              <input
                type="text"
                required
                maxLength={200}
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="e.g. playground-local"
                className="w-full rounded-md border border-zinc-600 bg-zinc-900 px-3 py-2 text-xs text-zinc-100 placeholder:text-zinc-400"
              />
            </label>
            <label className="block space-y-1 text-xs">
              <span className="text-zinc-300 font-medium">RPM Limit</span>
              <input
                type="number"
                min={1}
                max={1000000}
                value={rpmLimit}
                onChange={(e) => setRpmLimit(e.target.value)}
                placeholder="Unlimited"
                className="w-full rounded-md border border-zinc-600 bg-zinc-900 px-3 py-2 text-xs text-zinc-100 placeholder:text-zinc-400"
              />
            </label>
            <label className="block space-y-1 text-xs">
              <span className="text-zinc-300 font-medium">TPM Limit</span>
              <input
                type="number"
                min={1}
                max={1000000000}
                value={tpmLimit}
                onChange={(e) => setTpmLimit(e.target.value)}
                placeholder="Unlimited"
                className="w-full rounded-md border border-zinc-600 bg-zinc-900 px-3 py-2 text-xs text-zinc-100 placeholder:text-zinc-400"
              />
            </label>
            <label className="block space-y-1 text-xs">
              <span className="text-zinc-300 font-medium">Token Budget</span>
              <input
                type="number"
                min={1}
                value={budgetTokens}
                onChange={(e) => setBudgetTokens(e.target.value)}
                placeholder="e.g. 1000000 (best for local)"
                className="w-full rounded-md border border-zinc-600 bg-zinc-900 px-3 py-2 text-xs text-zinc-100 placeholder:text-zinc-400"
              />
            </label>
            <label className="block space-y-1 text-xs">
              <span className="text-zinc-300 font-medium">USD Budget</span>
              <input
                type="number"
                min={0}
                step="0.01"
                value={budgetUsd}
                onChange={(e) => setBudgetUsd(e.target.value)}
                placeholder="Unlimited"
                className="w-full rounded-md border border-zinc-600 bg-zinc-900 px-3 py-2 text-xs text-zinc-100 placeholder:text-zinc-400"
              />
            </label>
            <label className="block space-y-1 text-xs">
              <span className="text-zinc-300 font-medium">Expires At (ISO)</span>
              <input
                type="datetime-local"
                value={expiresAt}
                onChange={(e) => setExpiresAt(e.target.value)}
                className="w-full rounded-md border border-zinc-600 bg-zinc-900 px-3 py-2 text-xs text-zinc-100"
              />
            </label>
            {semantic && (
              <label className="block space-y-1 text-xs">
                <span className="text-zinc-300 font-medium">Cache Mode</span>
                <select
                  value={cacheMode}
                  onChange={(e) => setCacheMode(e.target.value as GatewayCacheMode)}
                  aria-describedby={`${formId}-cache`}
                  className="w-full rounded-md border border-zinc-600 bg-zinc-900 px-3 py-2 text-xs text-zinc-100"
                >
                  <CacheModeOptions semantic={semantic} />
                </select>
              </label>
            )}
          </div>
          {semantic && <SemanticCacheNote semantic={semantic} id={`${formId}-cache`} />}
          <label className="block space-y-1 text-xs">
            <span className="text-zinc-300 font-medium">Allowed Models (comma-separated)</span>
            <input
              type="text"
              value={allowedModels}
              onChange={(e) => setAllowedModels(e.target.value)}
              placeholder={
                availableModels.length > 0 ? `e.g. local, ${availableModels.join(", ")}` : "e.g. local, qwen2.5:0.5b"
              }
              className="w-full rounded-md border border-zinc-600 bg-zinc-900 px-3 py-2 text-xs text-zinc-100 placeholder:text-zinc-400"
            />
          </label>
          {formError && (
            <div role="alert" className="rounded-sm border border-red-800/70 bg-red-950/50 px-3 py-2 text-xs text-red-200">
              {formError}
            </div>
          )}
          <div className="flex items-center justify-end gap-2">
            <button
              type="button"
              onClick={() => setShowCreate(false)}
              className="min-h-10 rounded-md border border-zinc-700 px-3 py-2 text-xs text-zinc-300 hover:bg-zinc-800"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={submitting}
              className={`min-h-10 rounded-md px-4 py-2 text-xs font-medium disabled:opacity-50 ${PRIMARY_BTN_CLASS}`}
            >
              {submitting ? "Creating..." : "Create Key"}
            </button>
          </div>
        </form>
      )}

      {error && <InlineErrorAlert title="Virtual keys error" message={error} onRetry={() => void fetchKeys()} />}

      {loading ? (
        <TableSkeleton rows={3} />
      ) : error ? null : keys.length === 0 ? (
        <EmptyState title="No virtual keys yet">
          <p className="mb-3">
            Create a virtual key (mxv_...) to scope local or remote model access with token and rate limits.
          </p>
          <button
            type="button"
            onClick={() => {
              setShowCreate(true);
              setFormError(null);
            }}
            className={`min-h-10 rounded-md px-3.5 py-2 text-xs font-medium ${PRIMARY_BTN_CLASS}`}
          >
            + Create Virtual Key
          </button>
        </EmptyState>
      ) : (
        <div className="space-y-3">
          {semantic && !showCreate && <SemanticCacheNote semantic={semantic} />}
          <div className="overflow-x-auto">
            <table aria-label="Virtual keys" className="w-full border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-zinc-800 text-[11px] font-semibold uppercase tracking-wider text-zinc-400">
                  <th scope="col" className="py-2.5 px-3">Name &amp; Prefix</th>
                  <th scope="col" className="py-2.5 px-3">Status</th>
                  <th scope="col" className="py-2.5 px-3">Limits</th>
                  <th scope="col" className="py-2.5 px-3">Usage</th>
                  <th scope="col" className="py-2.5 px-3">Allowed Models</th>
                  {semantic && <th scope="col" className="py-2.5 px-3">Cache</th>}
                  <th scope="col" className="py-2.5 px-3 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-zinc-800/60">
                {keys.map((k) => (
                  <tr key={k.id} className="hover:bg-zinc-800/30">
                    <td className="py-2.5 px-3 align-middle">
                      <div className="font-medium text-zinc-100">{k.name}</div>
                      <div className="font-mono text-[11px] text-zinc-400">{k.display}</div>
                    </td>
                    <td className="py-2.5 px-3 align-middle">
                      <span
                        className={`inline-flex items-center rounded border px-2 py-0.5 text-[11px] font-semibold ${
                          KEY_STATUS_STYLE[k.status] ?? "border-zinc-700 bg-zinc-900 text-zinc-300"
                        }`}
                      >
                        {k.status}
                      </span>
                    </td>
                    <td className="py-2.5 px-3 align-middle font-mono tabular-nums text-zinc-300">
                      <div>
                        RPM: {k.limits.rpm ?? "∞"} · TPM: {k.limits.tpm != null ? formatTokenCount(k.limits.tpm) : "∞"}
                      </div>
                      <div className="text-[11px] text-zinc-400">
                        Tokens: {k.limits.budget_tokens != null ? formatTokenCount(k.limits.budget_tokens) : "∞"} · USD:{" "}
                        {k.limits.budget_usd != null ? formatUSD(k.limits.budget_usd) : "∞"}
                      </div>
                    </td>
                    <td className="py-2.5 px-3 align-middle font-mono tabular-nums text-zinc-300">
                      <div>
                        {formatTokenCount(k.usage.spent_tokens)} tok · {formatUSD(k.usage.spent_usd)}
                      </div>
                      <div className="text-[11px] text-zinc-400">{k.usage.requests} reqs</div>
                    </td>
                    <td className="py-2.5 px-3 align-middle font-mono text-[11px] text-zinc-300">
                      {k.allowed_models && k.allowed_models.length > 0 ? k.allowed_models.join(", ") : "Any"}
                    </td>
                    {semantic && (
                      <td className="py-2.5 px-3 align-middle text-zinc-300">
                        <KeyCacheMode
                          virtualKey={k}
                          semantic={semantic}
                          onSaved={(key) => setKeys((prev) => prev.map((x) => (x.id === key.id ? key : x)))}
                        />
                      </td>
                    )}
                    <td className="py-2.5 px-3 align-middle text-right">
                      {k.status === "active" && (
                        confirmRevokeId === k.id ? (
                          <div className="inline-flex items-center gap-2">
                            <button
                              type="button"
                              disabled={revokingId === k.id}
                              aria-label={`Confirm revoke virtual key ${k.name}`}
                              onClick={() => void handleRevoke(k.id)}
                              className="min-h-10 rounded-sm border border-red-700/80 bg-red-950/70 px-2.5 py-1 text-xs font-medium text-red-200 hover:bg-red-900/70 disabled:opacity-50"
                            >
                              {revokingId === k.id ? "Revoking..." : "Confirm Revoke"}
                            </button>
                            <button
                              type="button"
                              aria-label={`Cancel revoke virtual key ${k.name}`}
                              onClick={() => setConfirmRevokeId(null)}
                              className="min-h-10 rounded-sm border border-zinc-700 px-2.5 py-1 text-xs text-zinc-300 hover:bg-zinc-800"
                            >
                              Cancel
                            </button>
                          </div>
                        ) : (
                          <button
                            type="button"
                            aria-label={`Revoke virtual key ${k.name}`}
                            onClick={() => setConfirmRevokeId(k.id)}
                            className="min-h-10 rounded-sm border border-zinc-700 px-3 py-1 text-xs text-red-300 hover:border-red-700/70 hover:bg-red-950/40"
                          >
                            Revoke
                          </button>
                        )
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </section>
  );
}
