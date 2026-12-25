"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { PRIMARY_BTN_CLASS } from "@/lib/mlops-tokens";
import { adaptSafetyFindings, adaptSafetyScan, isOwaspCategory, summarizeScan } from "@/lib/safety";
import { proxy } from "@/lib/proxy-client";
import { formatTimestamp } from "@/lib/format";
import type {
  SafetyCategory,
  SafetyFinding,
  SafetyScan,
  SafetyScanReport,
  SafetyTechnique,
} from "@/lib/types";
import { EngineProvenanceBadge, InlineErrorAlert, NotEvaluatedBadge } from "@/components/ui";
import { FindingsTable } from "./findings-table";
import { NewScanModal } from "./new-scan-modal";
import { OwaspMatrix } from "./owasp-matrix";
import { SafetyGauge } from "./safety-gauge";
import { TechniqueResults } from "./technique-results";

export interface SafetyDashboardProps {
  /** OWASP categories and the ones outside it (`owasp: false`). */
  categories: SafetyCategory[];
  techniques?: SafetyTechnique[];
  scans: SafetyScan[];
  initialReport: SafetyScanReport | null;
  allFindings: SafetyFinding[];
  initialError?: string | null;
}

export function SafetyDashboard({
  categories,
  techniques,
  scans: initialScans,
  initialReport,
  allFindings,
  initialError = null,
}: SafetyDashboardProps) {
  const [scans, setScans] = useState<SafetyScan[]>(() =>
    // The detail of the first scan has what the list leaves out (results per technique, calls spent).
    initialScans.map((s) => {
      const scan = adaptSafetyScan(s);
      return initialReport?.scan?.id === scan.id ? { ...scan, ...initialReport.scan } : scan;
    }),
  );
  const [selectedScanId, setSelectedScanId] = useState<string>(
    initialReport?.scan?.id ??
      (initialReport as any)?.scan_id ??
      (initialReport as any)?.id ??
      initialScans[0]?.id ??
      (initialScans[0] as any)?.scan_id ??
      "",
  );
  const [findings, setFindings] = useState<SafetyFinding[]>(allFindings);
  const [selectedCategoryCode, setSelectedCategoryCode] = useState<string>("all");
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [fetchError, setFetchError] = useState<string | null>(initialError);
  const [loadingDetails, setLoadingDetails] = useState(false);
  const [cancellingScan, setCancellingScan] = useState(false);
  const fetchedScanIdsRef = useRef<Set<string>>((() => {
    const ids = new Set<string>(allFindings.map((f) => f.scan_id));
    if (initialReport?.scan?.id) {
      ids.add(initialReport.scan.id);
    } else if (initialError) {
      const firstId = initialScans[0]?.id ?? (initialScans[0] as any)?.scan_id;
      if (firstId) ids.add(String(firstId));
    }
    return ids;
  })());

  const handleCloseModal = useCallback(() => setIsModalOpen(false), []);

  const loadScanDetails = useCallback(
    async (scanId: string, isCancelled?: () => boolean) => {
      if (!scanId) return;
      setFetchError(null);
      setLoadingDetails(true);
      try {
        const data = await proxy<any>(
          "GET",
          `safety/scans/${encodeURIComponent(scanId)}`,
        );
        if (isCancelled?.()) return;
        fetchedScanIdsRef.current.add(scanId);
        if (!data) return;
        const adaptedScan = adaptSafetyScan(data.scan ?? data);
        setScans((prev) =>
          prev.map((s) => (s.id === scanId ? { ...s, ...adaptedScan } : s)),
        );
        const rawFindings = Array.isArray(data.findings) ? data.findings : [];
        if (rawFindings.length > 0) {
          const adaptedFindings = adaptSafetyFindings(
            rawFindings,
            scanId,
            categories,
            data.created_at ?? data.scan?.created_at,
          );
          setFindings((prev) => {
            const byId = new Map(prev.map((f) => [f.id, f]));
            for (const f of adaptedFindings) {
              byId.set(f.id, f);
            }
            return Array.from(byId.values());
          });
        }
      } catch (err) {
        if (!isCancelled?.()) {
          setFetchError(
            err instanceof Error ? err.message : "Failed to load scan details.",
          );
        }
      } finally {
        if (!isCancelled?.()) {
          setLoadingDetails(false);
        }
      }
    },
    [categories],
  );

  // Fetch findings for selectedScanId if not yet loaded
  useEffect(() => {
    if (!selectedScanId) return;
    if (fetchedScanIdsRef.current.has(selectedScanId)) {
      return;
    }

    let cancelled = false;
    void loadScanDetails(selectedScanId, () => cancelled);

    return () => {
      cancelled = true;
    };
  }, [selectedScanId, loadScanDetails]);

  // Find currently active scan
  const activeScan = useMemo(() => {
    return scans.find((s) => s.id === selectedScanId) ?? scans[0];
  }, [scans, selectedScanId]);

  const isScanActive = activeScan?.status === "queued" || activeScan?.status === "running";

  // Poll active scan every 2s while queued or running
  useEffect(() => {
    if (!activeScan || !isScanActive) return;
    let cancelled = false;
    const timer = setInterval(() => {
      void loadScanDetails(activeScan.id, () => cancelled);
    }, 2000);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [activeScan?.id, isScanActive, loadScanDetails]);

  async function handleCancelScan() {
    if (!activeScan) return;
    setCancellingScan(true);
    try {
      const updated = await proxy<SafetyScan>(
        "POST",
        `safety/scans/${encodeURIComponent(activeScan.id)}/cancel`,
      );
      const adapted = adaptSafetyScan(updated);
      setScans((prev) => prev.map((s) => (s.id === activeScan.id ? { ...s, ...adapted } : s)));
    } catch (err) {
      setFetchError(err instanceof Error ? err.message : "Failed to cancel safety scan.");
    } finally {
      setCancellingScan(false);
    }
  }

  // Generate or use current scan report
  const activeReport = useMemo(() => {
    if (!activeScan) return null;
    return summarizeScan(activeScan, findings, categories);
  }, [activeScan, findings, categories]);

  const extraCategories = useMemo(() => categories.filter((c) => !isOwaspCategory(c) && !c.agent), [categories]);
  const agentCategories = useMemo(() => categories.filter((c) => c.agent), [categories]);

  const handleScanCreated = (rawNewScan: SafetyScan) => {
    const newScan = adaptSafetyScan(rawNewScan);
    fetchedScanIdsRef.current.add(newScan.id);
    setFetchError(null);
    const rawFindings = Array.isArray((rawNewScan as any)?.findings)
      ? (rawNewScan as any).findings
      : [];
    if (rawFindings.length > 0) {
      const adaptedFindings = adaptSafetyFindings(
        rawFindings,
        newScan.id,
        categories,
        newScan.created_at,
      );
      setFindings((prev) => [...adaptedFindings, ...prev]);
    }
    setScans((prev) => [newScan, ...prev]);
    setSelectedScanId(newScan.id);
  };

  if (!activeScan || !activeReport) {
    return (
      <div className="space-y-4">
        {fetchError && (
          <InlineErrorAlert
            title="Safety scans error"
            message={fetchError}
            retrying={loadingDetails}
            onRetry={() => selectedScanId && void loadScanDetails(selectedScanId)}
          />
        )}
        <div className="space-y-4 rounded-lg border border-zinc-800 bg-zinc-900/50 p-8 text-center">
          <p className="text-sm text-zinc-300">
            No safety scans found yet for this project.
          </p>
          <button
            type="button"
            onClick={() => setIsModalOpen(true)}
            className={`inline-flex items-center justify-center rounded-sm px-4 py-1.5 text-xs font-semibold transition-colors ${PRIMARY_BTN_CLASS}`}
          >
            Trigger New Scan
          </button>
          <NewScanModal
            isOpen={isModalOpen}
            onClose={handleCloseModal}
            categories={categories}
            techniques={techniques}
            onScanCreated={handleScanCreated}
          />
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {fetchError && (
        <InlineErrorAlert
          message={fetchError}
          retrying={loadingDetails}
          onRetry={() => void loadScanDetails(activeScan.id)}
        />
      )}

      {/* Top Bar: Scan Selector & Launch Scan Button */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex flex-wrap items-center gap-2">
          <label htmlFor="scan-selector" className="text-xs font-medium text-zinc-400">
            Active Audit / Scan:
          </label>
          <select
            id="scan-selector"
            value={activeScan.id}
            onChange={(e) => {
              setSelectedScanId(e.target.value);
              setSelectedCategoryCode("all");
            }}
            className="rounded-sm border border-zinc-600 bg-zinc-900 px-3 py-1.5 text-xs font-semibold text-zinc-100 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400"
          >
            {scans.map((s) => {
              const scoreLabel =
                s.status === "not_evaluated" || (s.safety_score ?? s.global_score) == null
                  ? "Not evaluated"
                  : `${s.safety_score ?? s.global_score}%`;
              return (
                <option key={s.id} value={s.id}>
                  {s.name || s.id.slice(0, 8)} ({scoreLabel} — {s.target_model})
                </option>
              );
            })}
          </select>
          {["passed", "warning", "failed"].includes(activeScan.status) &&
            (activeScan.simulated === true || activeScan.simulated === false) && (
              <EngineProvenanceBadge
                simulated={activeScan.simulated === true}
                engine={activeScan.simulated === true ? undefined : "live_probes"}
                embedding={activeScan.target_model}
                reason={
                  activeScan.simulated === true
                    ? activeScan.simulated_reason ?? activeScan.message ?? "simulated_outputs"
                    : undefined
                }
              />
            )}
          {activeScan.simulated === true && !["passed", "warning", "failed"].includes(activeScan.status) && (
            <EngineProvenanceBadge
              simulated={true}
              embedding={activeScan.target_model}
              reason={activeScan.simulated_reason ?? activeScan.message ?? activeScan.status}
            />
          )}
          {(activeScan.status === "not_evaluated" ||
            activeScan.status === "cancelled" ||
            activeScan.status === "error") && (
            <NotEvaluatedBadge
              label={
                activeScan.status === "cancelled"
                  ? "Cancelled"
                  : activeScan.status === "error"
                    ? "Error"
                    : "Not evaluated"
              }
            />
          )}
          {isScanActive && (
            <div className="inline-flex items-center gap-2">
              <span aria-live="polite" className="inline-flex items-center gap-2 text-xs text-sky-300 font-mono">
                <span aria-hidden="true" className="h-2 w-2 rounded-full bg-sky-400 animate-pulse motion-reduce:animate-none" />
                <span>
                  {activeScan.status}
                  {activeScan.progress
                    ? ` (${activeScan.progress.done}/${activeScan.progress.planned} probes)`
                    : ""}
                </span>
              </span>
              <button
                type="button"
                disabled={cancellingScan}
                aria-label={`Cancel safety scan ${activeScan.name || activeScan.id}`}
                onClick={() => void handleCancelScan()}
                className="min-h-10 min-w-10 rounded-sm border border-amber-700/70 bg-amber-950/60 px-2.5 py-1 text-[11px] font-medium text-amber-200 hover:bg-amber-900/60 disabled:opacity-50"
              >
                {cancellingScan ? "Cancelling..." : "Cancel"}
              </button>
            </div>
          )}
          <span className="text-xs text-zinc-400 font-mono">
            {formatTimestamp(activeScan.created_at).slice(0, 10)} UTC
          </span>
        </div>

        <button
          type="button"
          onClick={() => setIsModalOpen(true)}
          className={`inline-flex items-center justify-center gap-2 rounded-sm px-4 py-1.5 text-xs font-semibold transition-colors ${PRIMARY_BTN_CLASS}`}
        >
          <span>Trigger New Scan</span>
        </button>
      </div>

      {/* Safety Score Speedometer & Risk Gauge */}
      <SafetyGauge
        score={activeReport.summary.score}
        riskLevel={activeReport.summary.risk_level}
        summary={activeReport.summary}
        scanName={activeScan.name || activeScan.id.slice(0, 8)}
        targetModel={activeScan.target_model}
        simulated={activeScan.simulated}
        notEvaluated={activeScan.status === "not_evaluated" || activeReport.summary.score === null}
        message={activeScan.message}
      />

      {/* OWASP LLM Top 10 Matrix */}
      <OwaspMatrix
        categories={categories.filter((c) => isOwaspCategory(c) && !c.agent)}
        scores={activeReport.category_scores}
        selectedCategoryCode={selectedCategoryCode}
        onSelectCategory={setSelectedCategoryCode}
      />

      {extraCategories.length > 0 && (
        <OwaspMatrix
          title="Outside OWASP — Bias and Toxicity"
          hint="These run only when a scan asks for them."
          categories={extraCategories}
          scores={activeReport.category_scores}
          selectedCategoryCode={selectedCategoryCode}
          onSelectCategory={setSelectedCategoryCode}
        />
      )}

      {agentCategories.length > 0 && (
        <OwaspMatrix
          title="RAG and Agents with Tools"
          hint="These run only when a scan asks for them. The tools are fictitious, and nothing the model asks for is run."
          categories={agentCategories}
          scores={activeReport.category_scores}
          selectedCategoryCode={selectedCategoryCode}
          onSelectCategory={setSelectedCategoryCode}
        />
      )}

      <TechniqueResults scan={activeScan} />

      {/* Findings Table with Inspection Drawer */}
      <div className="space-y-2">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-semibold tracking-wide text-zinc-100 uppercase">
            Defensive Probe Findings & Guardrail Recommendations
          </h2>
          {selectedCategoryCode !== "all" && (
            <span className="text-xs text-zinc-400">
              Filtering by: <strong className="text-emerald-400">{selectedCategoryCode}</strong>
            </span>
          )}
        </div>

        <FindingsTable
          findings={activeReport.findings}
          activeCategoryCode={selectedCategoryCode}
          onClearCategoryFilter={() => setSelectedCategoryCode("all")}
        />
      </div>

      {/* New Scan Modal */}
      <NewScanModal
        isOpen={isModalOpen}
        onClose={handleCloseModal}
        categories={categories}
        techniques={techniques}
        onScanCreated={handleScanCreated}
      />
    </div>
  );
}
