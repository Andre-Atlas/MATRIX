"use client";

import { useId, useRef, useState } from "react";
import Link from "next/link";
import { EngineProvenanceBadge } from "@/components/ui";
import { GATEWAY_WINDOW_OPTIONS, formatWindowHours, routeModelSuggestions } from "@/lib/gateway";
import type {
  GatewayLogEntry,
  GatewayProviderStatus,
  GatewayRoutingRule,
  GatewayStats,
} from "@/lib/types";
import { AbRoutesPanel } from "./ab-routes-panel";
import { GatewayLogsTable } from "./gateway-logs-table";
import { GatewayMetrics } from "./gateway-metrics";
import { GatewayPlayground } from "./gateway-playground";
import { ProviderCircuitBoard } from "./provider-circuit-board";
import { ProviderMetricsTable } from "./provider-metrics-table";
import { RoutingRulesPanel } from "./routing-rules-panel";
import { VirtualKeysPanel } from "./virtual-keys-panel";

export interface GatewayDashboardProps {
  stats: GatewayStats;
  providers: GatewayProviderStatus[];
  rules: GatewayRoutingRule[];
  logs: GatewayLogEntry[];
  isSimulated?: boolean;
  /** Window (hours) requested via `?window=`; the server's `stats.window_hours` wins when present. */
  windowHours?: number;
}

type GatewayTab = "all" | "providers" | "routes" | "rules" | "logs" | "playground" | "keys";

const TAB_ORDER: GatewayTab[] = ["all", "providers", "routes", "rules", "logs", "playground", "keys"];

export function GatewayDashboard({
  stats,
  providers,
  rules,
  logs,
  isSimulated = false,
  windowHours = 24,
}: GatewayDashboardProps) {
  const effectiveWindow = stats.window_hours ?? windowHours;
  const [activeTab, setActiveTab] = useState<GatewayTab>("all");
  const tabRefs = useRef<Partial<Record<GatewayTab, HTMLButtonElement | null>>>({});
  const panelBaseId = useId();

  const availableModels = Array.from(
    new Set(
      providers.flatMap((p) => (Array.isArray(p.models) ? p.models : [])).filter(Boolean),
    ),
  );
  const showSimulatedBanner =
    isSimulated ||
    (stats.simulated_requests ?? 0) > 0 ||
    (stats.providers ?? []).some((p) => p.simulated === true) ||
    logs.some((l) => l.simulated === true || l.provider.toLowerCase() === "mock") ||
    providers.some(
      (p) => p.simulated === true || (p.provider ?? p.name)?.toLowerCase() === "mock",
    );

  const liveProviders = providers
    .filter((p) => p.simulated !== true && (p.provider ?? p.name)?.toLowerCase() !== "mock")
    .map((p) => p.provider ?? p.name)
    .filter((p): p is string => Boolean(p));
  const hasLiveProvider = !showSimulatedBanner && liveProviders.length > 0;
  const liveProvidersLabel = liveProviders.slice(0, 2).join(", ");

  function handleTabKeyDown(e: React.KeyboardEvent, current: GatewayTab) {
    const idx = TAB_ORDER.indexOf(current);
    let next: GatewayTab | null = null;
    if (e.key === "ArrowRight") {
      next = TAB_ORDER[(idx + 1) % TAB_ORDER.length];
    } else if (e.key === "ArrowLeft") {
      next = TAB_ORDER[(idx - 1 + TAB_ORDER.length) % TAB_ORDER.length];
    } else if (e.key === "Home") {
      next = TAB_ORDER[0];
    } else if (e.key === "End") {
      next = TAB_ORDER[TAB_ORDER.length - 1];
    }
    if (next) {
      e.preventDefault();
      setActiveTab(next);
      tabRefs.current[next]?.focus();
    }
  }

  const tabs: Array<{ key: GatewayTab; label: string }> = [
    { key: "all", label: "All Views" },
    { key: "providers", label: `Providers & Circuit Breakers (${providers.length})` },
    { key: "routes", label: "Rotas A/B" },
    { key: "rules", label: `Fallback Rules (${rules.length})` },
    { key: "logs", label: `Recent Logs (${logs.length})` },
    { key: "playground", label: "Playground SSE" },
    { key: "keys", label: "Virtual Keys" },
  ];

  return (
    <div className="space-y-6">
      {(showSimulatedBanner || hasLiveProvider) && (
        <div
          role="status"
          className={`flex flex-wrap items-center gap-2 rounded-lg border px-3.5 py-2.5 text-xs ${
            showSimulatedBanner
              ? "border-amber-700/60 bg-amber-950/30 text-amber-200"
              : "border-emerald-800/60 bg-emerald-950/30 text-emerald-200"
          }`}
        >
          <EngineProvenanceBadge
            simulated={showSimulatedBanner}
            engine={showSimulatedBanner ? "mock gateway" : liveProvidersLabel}
            reason={showSimulatedBanner ? "mock gateway" : undefined}
          />
          <span>
            {showSimulatedBanner
              ? "AI Gateway telemetry, provider circuit breakers, and routing rules are displaying simulated/mock data."
              : "AI Gateway connected to configured live provider(s)."}
          </span>
        </div>
      )}

      <div className="flex flex-wrap items-center justify-between gap-2">
        <nav aria-label="Janela das métricas" className="inline-flex rounded-md border border-zinc-800 bg-zinc-900 p-0.5">
          {GATEWAY_WINDOW_OPTIONS.map((o) => {
            const active = o.hours === effectiveWindow;
            return (
              <Link
                key={o.hours}
                href={`?window=${o.hours}`}
                scroll={false}
                aria-current={active ? "true" : undefined}
                aria-label={`Janela de ${o.label}`}
                className={`rounded px-2.5 py-1 font-mono text-xs focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400 ${
                  active ? "bg-zinc-700 text-zinc-50" : "text-zinc-400 hover:text-zinc-100"
                }`}
              >
                {o.label}
              </Link>
            );
          })}
        </nav>
        <p className="font-mono text-xs text-zinc-400">
          {stats.generated_at ? (
            <>
              Janela de {formatWindowHours(effectiveWindow)} · calculado em{" "}
              <time dateTime={stats.generated_at}>{stats.generated_at.replace("T", " ").slice(0, 19)} UTC</time>
            </>
          ) : (
            <>Janela de {formatWindowHours(effectiveWindow)}</>
          )}
        </p>
      </div>

      {/* KPI Metrics */}
      <GatewayMetrics stats={stats} windowHours={effectiveWindow} />

      {/* Navigation Filter Tabs */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-zinc-800 pb-2">
        <div role="tablist" aria-label="Gateway views" className="flex flex-wrap items-center gap-1">
          {tabs.map((t) => {
            const selected = activeTab === t.key;
            return (
              <button
                key={t.key}
                ref={(el) => {
                  tabRefs.current[t.key] = el;
                }}
                id={`${panelBaseId}-tab-${t.key}`}
                type="button"
                role="tab"
                aria-selected={selected}
                aria-controls={`${panelBaseId}-panel`}
                tabIndex={selected ? 0 : -1}
                onKeyDown={(e) => handleTabKeyDown(e, t.key)}
                onClick={() => setActiveTab(t.key)}
                className={`min-h-9 rounded-lg px-3 py-1.5 text-xs font-medium transition-colors ${
                  selected
                    ? "bg-zinc-800 text-zinc-100 shadow-xs"
                    : "text-zinc-400 hover:text-zinc-200"
                }`}
              >
                {t.label}
              </button>
            );
          })}
        </div>

        {stats.active_providers != null && (
          <p className="hidden font-mono text-xs text-zinc-400 sm:block">
            {stats.healthy_providers ?? "—"} de {stats.active_providers} provedores com circuito fechado
          </p>
        )}
      </div>

      {/* Tab Panels */}
      <div
        id={`${panelBaseId}-panel`}
        role="tabpanel"
        aria-labelledby={`${panelBaseId}-tab-${activeTab}`}
        className="space-y-6"
      >
        {(activeTab === "all" || activeTab === "providers") && (
          <>
            <ProviderMetricsTable
              providers={stats.providers}
              windowHours={effectiveWindow}
              unattributedErrors={stats.unattributed_errors}
            />
            <ProviderCircuitBoard providers={providers} metrics={stats.providers} />
          </>
        )}

        {(activeTab === "all" || activeTab === "routes") && (
          <AbRoutesPanel modelSuggestions={routeModelSuggestions(providers)} windowHours={effectiveWindow} />
        )}

        {(activeTab === "all" || activeTab === "rules") && (
          <RoutingRulesPanel rules={rules} />
        )}

        {(activeTab === "all" || activeTab === "logs") && (
          <GatewayLogsTable logs={logs} />
        )}

        {(activeTab === "all" || activeTab === "playground") && (
          <GatewayPlayground providers={providers} />
        )}

        {(activeTab === "all" || activeTab === "keys") && (
          <VirtualKeysPanel availableModels={availableModels} />
        )}
      </div>
    </div>
  );
}
