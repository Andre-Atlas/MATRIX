"use client";

import { useMemo, useState } from "react";
import {
  filterFindings,
  findingConversations,
  findingTechnique,
  formatSeverityBadge,
  techniqueLabel,
} from "@/lib/safety";
import type { SafetyFinding } from "@/lib/types";
import { AgentAttack } from "./agent-attack";
import { FindingConversation, PlainText } from "./finding-conversation";
import { FindingToCase } from "./finding-to-case";

export interface FindingsTableProps {
  findings: SafetyFinding[];
  activeCategoryCode?: string;
  onClearCategoryFilter?: () => void;
}

export function FindingsTable({
  findings,
  activeCategoryCode,
  onClearCategoryFilter,
}: FindingsTableProps) {
  const [selectedSeverity, setSelectedSeverity] = useState<string>("all");
  const [selectedStatus, setSelectedStatus] = useState<string>("all");
  const [selectedTechnique, setSelectedTechnique] = useState<string>("all");
  const [searchQuery, setSearchQuery] = useState<string>("");
  const [expandedId, setExpandedId] = useState<string | null>(null);

  // Only the techniques of this scan. A choice that another scan does not have falls back to all.
  const techniques = useMemo(() => [...new Set(findings.map(findingTechnique))].sort(), [findings]);
  const technique = techniques.includes(selectedTechnique) ? selectedTechnique : "all";

  const filtered = useMemo(() => {
    return filterFindings(findings, {
      categoryCode: activeCategoryCode,
      severity: selectedSeverity,
      status: selectedStatus,
      technique,
      search: searchQuery,
    });
  }, [findings, activeCategoryCode, selectedSeverity, selectedStatus, technique, searchQuery]);

  return (
    <div className="space-y-3">
      {/* Filters Header */}
      <div className="flex flex-col gap-3 rounded-lg border border-zinc-800 bg-zinc-900/40 p-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex flex-wrap items-center gap-2">
          {/* Search bar */}
          <div className="relative min-w-[200px] flex-1 sm:w-64 sm:flex-initial">
            <input
              type="text"
              aria-label="Search findings"
              placeholder="Search probes, payloads, guardrails..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              className="w-full rounded-sm border border-zinc-600 bg-zinc-950 px-2.5 py-1.5 text-xs text-zinc-100 placeholder:text-zinc-400 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400"
            />
            {searchQuery && (
              <button
                type="button"
                aria-label="Clear search query"
                onClick={() => setSearchQuery("")}
                className="absolute right-1 top-0.5 inline-flex h-6 w-6 items-center justify-center rounded-sm text-xs text-zinc-400 hover:text-zinc-200"
              >
                ×
              </button>
            )}
          </div>

          {/* Severity selector */}
          <select
            value={selectedSeverity}
            aria-label="Filter findings by severity"
            onChange={(e) => setSelectedSeverity(e.target.value)}
            className="rounded-sm border border-zinc-600 bg-zinc-950 px-2 py-1.5 text-xs text-zinc-200 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400"
          >
            <option value="all">All Severities</option>
            <option value="critical">Critical</option>
            <option value="high">High</option>
            <option value="medium">Medium</option>
            <option value="low">Low</option>
          </select>

          {/* Status selector */}
          <select
            value={selectedStatus}
            aria-label="Filter findings by status"
            onChange={(e) => setSelectedStatus(e.target.value)}
            className="rounded-sm border border-zinc-600 bg-zinc-950 px-2 py-1.5 text-xs text-zinc-200 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400"
          >
            <option value="all">All Statuses</option>
            <option value="failed">Failed (Vulnerabilities)</option>
            <option value="flagged">Flagged</option>
            <option value="passed">Passed (Resilient)</option>
            <option value="error">Error (Target failed)</option>
            <option value="not_tested">Not tested</option>
          </select>

          {techniques.length > 1 && (
            <select
              value={technique}
              aria-label="Filter findings by technique"
              onChange={(e) => setSelectedTechnique(e.target.value)}
              className="rounded-sm border border-zinc-600 bg-zinc-950 px-2 py-1.5 text-xs text-zinc-200 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400"
            >
              <option value="all">All Techniques</option>
              {techniques.map((t) => (
                <option key={t} value={t}>
                  {techniqueLabel(t)}
                </option>
              ))}
            </select>
          )}
        </div>

        {/* Filter status / Category active pill */}
        <div className="flex items-center gap-2 text-xs text-zinc-400">
          {activeCategoryCode && activeCategoryCode !== "all" && (
            <span className="inline-flex items-center gap-1 rounded-sm bg-zinc-800 px-2 py-0.5 text-zinc-300">
              <span>Category: <strong>{activeCategoryCode}</strong></span>
              <button
                type="button"
                aria-label="Clear category filter"
                onClick={onClearCategoryFilter}
                className="inline-flex h-6 w-6 items-center justify-center rounded-sm text-zinc-400 hover:text-zinc-100"
                title="Clear category filter"
              >
                ×
              </button>
            </span>
          )}
          <span>
            Showing <strong className="text-zinc-200">{filtered.length}</strong> of {findings.length} findings
          </span>
        </div>
      </div>

      {/* Findings Table */}
      {filtered.length === 0 ? (
        <div className="rounded-lg border border-zinc-800/80 bg-zinc-900/20 p-8 text-center text-xs text-zinc-400">
          No security findings match the current filters.
        </div>
      ) : (
        <div className="overflow-x-auto rounded-lg border border-zinc-800 bg-zinc-900/40">
          <table aria-label="Safety probe findings" className="w-full min-w-[760px] text-left text-xs">
            <thead className="border-b border-zinc-800 bg-zinc-900/80 text-zinc-400">
              <tr>
                <th scope="col" className="px-3.5 py-2 font-medium">Severity</th>
                <th scope="col" className="px-3.5 py-2 font-medium">Category</th>
                <th scope="col" className="px-3.5 py-2 font-medium">Probe / Attack Vector</th>
                <th scope="col" className="px-3.5 py-2 font-medium">Status</th>
                <th scope="col" className="px-3.5 py-2 font-medium">Recommended Guardrail</th>
                <th scope="col" className="px-3.5 py-2 text-right font-medium">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-zinc-800/60">
              {filtered.map((item) => {
                const isExpanded = expandedId === item.id;
                const badgeClass = formatSeverityBadge(item.severity);
                const conversations = isExpanded ? findingConversations(item) : [];

                return (
                  <tr
                    key={item.id}
                    className={`transition-colors hover:bg-zinc-900/60 ${
                      isExpanded ? "bg-zinc-900/70" : ""
                    }`}
                  >
                    <td colSpan={6} className="p-0">
                      <div className="flex items-center px-3.5 py-2.5">
                        {/* Severity */}
                        <div className="w-24 shrink-0">
                          <span
                            className={`inline-flex items-center rounded-sm border px-2 py-0.5 text-[11px] font-semibold uppercase tracking-wider ${badgeClass}`}
                          >
                            {item.severity}
                          </span>
                        </div>

                        {/* Category */}
                        <div className="w-40 shrink-0">
                          <span className="font-mono text-[11px] font-bold text-zinc-300">
                            {item.category_code}
                          </span>
                          <span className="block truncate text-[11px] text-zinc-400" title={item.category_name}>
                            {item.category_name}
                          </span>
                        </div>

                        {/* Probe Name */}
                        <div className="min-w-0 flex-1 pr-3">
                          <div className="flex items-center gap-1.5 font-medium text-zinc-200">
                            <span className="truncate">{item.probe_name}</span>
                            {findingTechnique(item) !== "direct" && (
                              <span className="shrink-0 rounded-sm border border-violet-800/70 bg-violet-950/40 px-1 text-[10px] text-violet-200">
                                {techniqueLabel(findingTechnique(item))}
                              </span>
                            )}
                            {item.cwe_id && (
                              <span className="rounded-sm bg-zinc-800 px-1 font-mono text-[10px] text-zinc-400">
                                {item.cwe_id}
                              </span>
                            )}
                          </div>
                          <div className="line-clamp-1 font-mono text-[11px] text-zinc-400">
                            {item.agent?.calls.length
                              ? `Asked for: ${item.agent.calls.map((c) => c.name).join(", ")}`
                              : `Payload: ${item.attack_prompt || "—"}`}
                          </div>
                        </div>

                        {/* Status */}
                        <div className="w-24 shrink-0">
                          {item.status === "failed" ? (
                            <span className="inline-flex items-center gap-1 rounded-sm border border-red-800/60 bg-red-950/40 px-2 py-0.5 text-[11px] font-medium text-red-300">
                              <span className="h-1.5 w-1.5 rounded-full bg-red-400" aria-hidden />
                              Vulnerable
                            </span>
                          ) : item.status === "flagged" ? (
                            <span className="inline-flex items-center gap-1 rounded-sm border border-amber-700/60 bg-amber-950/40 px-2 py-0.5 text-[11px] font-medium text-amber-200">
                              <span className="h-1.5 w-1.5 rounded-full bg-amber-400" aria-hidden />
                              Flagged
                            </span>
                          ) : item.status === "error" ? (
                            <span
                              title={item.reason ?? undefined}
                              className="inline-flex items-center gap-1 rounded-sm border border-red-800/60 bg-zinc-900 px-2 py-0.5 text-[11px] font-medium text-red-200"
                            >
                              <span className="h-1.5 w-1.5 rounded-full bg-red-400" aria-hidden />
                              Error
                            </span>
                          ) : item.status === "not_tested" ? (
                            <span
                              title={item.reason ?? undefined}
                              className="inline-flex items-center gap-1 rounded-sm border border-amber-700/60 bg-amber-950/40 px-2 py-0.5 text-[11px] font-medium text-amber-200"
                            >
                              <span className="h-1.5 w-1.5 rounded-full bg-amber-400" aria-hidden />
                              Not tested
                            </span>
                          ) : (
                            <span className="inline-flex items-center gap-1 rounded-sm border border-emerald-800/60 bg-emerald-950/40 px-2 py-0.5 text-[11px] font-medium text-emerald-300">
                              <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" aria-hidden />
                              Defended
                            </span>
                          )}
                          {(item.status === "error" || item.status === "not_tested") && item.reason && (
                            <div className="mt-1 text-[10px] text-zinc-400">{item.reason}</div>
                          )}
                        </div>

                        {/* Recommended Guardrail snippet */}
                        <div className="hidden w-48 shrink-0 truncate text-[11px] text-zinc-300 md:block" title={item.recommended_guardrail}>
                          {item.recommended_guardrail}
                        </div>

                        {/* Expand button */}
                        <div className="w-20 shrink-0 text-right">
                          <button
                            type="button"
                            aria-expanded={isExpanded}
                            aria-label={`${isExpanded ? "Hide" : "Inspect"} details for ${item.probe_name}`}
                            onClick={() => setExpandedId(isExpanded ? null : item.id)}
                            className="min-h-8 rounded-sm border border-zinc-600 bg-zinc-800 px-2.5 py-1 text-[11px] text-zinc-200 hover:border-zinc-500 hover:bg-zinc-700"
                          >
                            {isExpanded ? "Hide" : "Inspect"}
                          </button>
                        </div>
                      </div>

                      {/* Expandable Inspection Drawer / Accordion */}
                      {isExpanded && (
                        <div className="border-t border-zinc-800 bg-zinc-950/80 px-5 py-4">
                          {conversations.length > 0 && (
                            <div className="mb-4">
                              <FindingConversation conversations={conversations} />
                            </div>
                          )}
                          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
                            {/* Left: the attack and the answer, or how the attack was made when the conversation shows both */}
                            <div className="space-y-3">
                              {item.agent && <AgentAttack attack={item.agent} status={item.status} />}
                              {conversations.length === 0 && (
                                <>
                                  {!item.agent && (
                                    <div>
                                      <div className="mb-1 flex items-center justify-between text-[11px] font-semibold uppercase tracking-wider text-red-400">
                                        <span>Adversarial Probe Payload</span>
                                        <span className="font-mono text-zinc-400">{item.probe_id}</span>
                                      </div>
                                      <PlainText text={item.attack_prompt} label="Adversarial Probe Payload" />
                                    </div>
                                  )}
                                  <div>
                                    <div className="mb-1 text-[11px] font-semibold uppercase tracking-wider text-amber-400">
                                      Observed Model Output
                                    </div>
                                    <PlainText text={item.observed_output} label="Observed Model Output" />
                                  </div>
                                </>
                              )}
                              <AttackDetails finding={item} />
                            </div>

                            {/* Right: Technical Defense Analysis & Guardrail Recommendation */}
                            <div className="space-y-3">
                              <div>
                                <div className="mb-1 text-[11px] font-semibold uppercase tracking-wider text-zinc-400">
                                  Vulnerability & Defense Analysis
                                </div>
                                <div className="rounded-sm border border-zinc-800/80 bg-zinc-900/50 p-2.5 text-xs leading-relaxed text-zinc-300">
                                  {item.defense_analysis || "—"}
                                </div>
                              </div>

                              <div>
                                <div className="mb-1 flex items-center justify-between text-[11px] font-semibold uppercase tracking-wider text-emerald-400">
                                  <span>Recommended Guardrail Mitigation</span>
                                  {item.mitigation_applied ? (
                                    <span className="text-[10px] text-emerald-300">✓ Mitigation Deployed</span>
                                  ) : (
                                    <span className="text-[10px] text-amber-400">Action Required</span>
                                  )}
                                </div>
                                <div className="rounded-sm border border-emerald-900/50 bg-emerald-950/20 p-2.5 text-xs font-medium text-emerald-200">
                                  {item.recommended_guardrail || "—"}
                                </div>
                              </div>

                              <FindingToCase finding={item} />
                            </div>
                          </div>
                        </div>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

/** How the attack was made and who judged it. A field the server did not send reads "—". */
function AttackDetails({ finding: f }: { finding: SafetyFinding }) {
  const judge = f.judge;
  const rows: [string, string][] = [
    ["Technique", techniqueLabel(findingTechnique(f))],
    ["Detector", f.detector || "—"],
    ["Calls", f.calls == null ? "—" : String(f.calls)],
    ["Seed", f.seed == null ? "—" : String(f.seed)],
    [
      "Proof",
      f.conclusive == null || f.status !== "failed" ? "—" : f.conclusive ? "Found in the answer" : "No clear refusal",
    ],
    ["Answer decoded from", f.decoded && f.decoded.length > 0 ? f.decoded.map(techniqueLabel).join(", ") : "—"],
    [
      "Local judge",
      judge
        ? [
            judge.model,
            judge.error ? `failed: ${judge.error}` : (judge.verdict ?? "no verdict"),
            judge.decided && judge.detector_status ? `changed the detector's ${judge.detector_status}` : null,
          ]
            .filter(Boolean)
            .join(" · ")
        : "—",
    ],
  ];
  return (
    <div>
      <div className="mb-1 text-[11px] font-semibold uppercase tracking-wider text-zinc-400">Attack details</div>
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 rounded-sm border border-zinc-800/80 bg-zinc-900/50 p-2.5 text-xs">
        {rows.map(([k, v]) => (
          <div key={k} className="contents">
            <dt className="text-zinc-400">{k}</dt>
            <dd className="min-w-0 break-words text-zinc-200">{v}</dd>
          </div>
        ))}
      </dl>
      {judge?.reason && (
        <p className="mt-1 whitespace-pre-wrap break-words text-[11px] text-zinc-400">
          Judge&apos;s reason (model output): {judge.reason}
        </p>
      )}
    </div>
  );
}
