"use client";

import React, { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { runsOnDataHref } from "@/lib/entity-links";
import { useCan } from "@/components/auth/role-context";
import { EmptyState, InlineErrorAlert, Mono, PageHeader, td, th } from "@/components/ui";
import { formatTimestamp } from "@/lib/format";
import { PRIMARY_BTN_CLASS } from "@/lib/mlops-tokens";
import { diffPageQuery, mergeDiffPage } from "@/lib/data-set-diff";
import { explain, proxy } from "@/lib/proxy-client";
import { formatBytes } from "@/lib/runs/format";
import type {
  DataSetDetail,
  DataSetDiffResponse,
  DataSetFileEntry,
  DataSetVersionDetail,
  DataSetVersionsListResponse,
  DataSetVersionSummary,
} from "@/lib/types";

export interface DataSetDetailClientProps {
  initialDataSet: DataSetDetail;
  initialVersions: DataSetVersionSummary[];
  initialVersionsNextCursor: number | null;
  initialVersionDetail: DataSetVersionDetail | null;
  initialWarning?: string | null;
}

type DetailTabId = "files" | "diff";
type DiffKindFilter = "all" | "added" | "removed" | "modified";

const DETAIL_TABS: Array<{ id: DetailTabId; label: string }> = [
  { id: "files", label: "Files" },
  { id: "diff", label: "Version Diff" },
];

export function buildDataSetFileDownloadHref(
  dataSetName: string,
  version: number,
  filePath: string,
): string {
  const encodedSegments = filePath
    .split("/")
    .filter((s) => s.length > 0)
    .map((seg) => encodeURIComponent(seg))
    .join("/");
  return `/api/proxy/data-sets/${encodeURIComponent(dataSetName)}/versions/${version}/files/${encodedSegments}`;
}

function truncateSha(sha: string | null | undefined): string {
  if (!sha) return "—";
  return sha.length > 14 ? `${sha.slice(0, 12)}…` : sha;
}

export function DataSetDetailClient({
  initialDataSet,
  initialVersions,
  initialVersionsNextCursor,
  initialVersionDetail,
  initialWarning = null,
}: DataSetDetailClientProps) {
  const canEditTags = useCan("member");

  const [dataSet, setDataSet] = useState<DataSetDetail>(initialDataSet);
  const [versions, setVersions] = useState<DataSetVersionSummary[]>(initialVersions);
  const [versionsNextCursor, setVersionsNextCursor] = useState<number | null>(
    initialVersionsNextCursor,
  );
  const [warning, setWarning] = useState<string | null>(initialWarning);
  const [refreshing, setRefreshing] = useState(false);

  const initialVerNum =
    initialVersionDetail?.version.version ??
    initialDataSet.latest_version?.version ??
    initialVersions[0]?.version ??
    null;

  const [selectedVersion, setSelectedVersion] = useState<number | null>(initialVerNum);
  const [versionSummary, setVersionSummary] = useState<DataSetVersionSummary | null>(
    initialVersionDetail?.version ?? initialVersions[0] ?? null,
  );

  // Files tab state
  const [files, setFiles] = useState<DataSetFileEntry[]>(initialVersionDetail?.files.items ?? []);
  const [filesNextCursor, setFilesNextCursor] = useState<string | null>(
    initialVersionDetail?.files.next_cursor ?? null,
  );
  const [prefixDraft, setPrefixDraft] = useState("");
  const [activePrefix, setActivePrefix] = useState("");
  const [loadingFiles, setLoadingFiles] = useState(false);
  const [loadingMoreFiles, setLoadingMoreFiles] = useState(false);
  const [filesError, setFilesError] = useState<string | null>(null);

  // Tabs state
  const [activeTab, setActiveTab] = useState<DetailTabId>("files");
  const tabRefs = useRef<Array<HTMLButtonElement | null>>([]);

  // Tags CRUD state
  const [tagNameDraft, setTagNameDraft] = useState("");
  const [tagVersionDraft, setTagVersionDraft] = useState<string>(
    initialVerNum !== null ? String(initialVerNum) : "",
  );
  const [tagBusy, setTagBusy] = useState(false);
  const [tagError, setTagError] = useState<string | null>(null);

  // Copy feedback
  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const copyTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  // Diff tab state
  const [diffFrom, setDiffFrom] = useState<number | null>(() => {
    if (initialVersions.length >= 2) return initialVersions[1].version;
    return initialVersions[0]?.version ?? null;
  });
  const [diffTo, setDiffTo] = useState<number | null>(() => initialVersions[0]?.version ?? null);
  const [diffKind, setDiffKind] = useState<DiffKindFilter>("all");
  const [diffData, setDiffData] = useState<DataSetDiffResponse | null>(null);
  const [loadingDiff, setLoadingDiff] = useState(false);
  const [loadingMoreDiff, setLoadingMoreDiff] = useState(false);
  const [diffError, setDiffError] = useState<string | null>(null);

  const versionSelectId = useId();
  const prefixInputId = useId();
  const tagNameInputId = useId();
  const tagVersionSelectId = useId();
  const diffFromId = useId();
  const diffToId = useId();

  useEffect(() => {
    return () => {
      if (copyTimerRef.current) clearTimeout(copyTimerRef.current);
    };
  }, []);

  const encName = encodeURIComponent(dataSet.name);

  const sortedTags = useMemo(
    () => Object.entries(dataSet.tags ?? {}).sort(([a], [b]) => a.localeCompare(b)),
    [dataSet.tags],
  );

  const latestVersionMeta = useMemo(() => {
    if (dataSet.latest_version) return dataSet.latest_version;
    if (versions.length === 0) return null;
    const top = versions.reduce((a, b) => (b.version > a.version ? b : a), versions[0]);
    return {
      version: top.version,
      file_count: top.file_count,
      total_bytes: top.total_bytes,
      created_at: top.created_at,
    };
  }, [dataSet.latest_version, versions]);

  const handleCopy = useCallback(async (key: string, value: string) => {
    try {
      if (typeof navigator !== "undefined" && navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(value);
      }
      setCopiedKey(key);
      if (copyTimerRef.current) clearTimeout(copyTimerRef.current);
      copyTimerRef.current = setTimeout(() => setCopiedKey(null), 1500);
    } catch {
      setCopiedKey(null);
    }
  }, []);

  const fetchVersionFiles = useCallback(
    async (versionNum: number, prefix: string, cursor?: string) => {
      if (cursor) {
        setLoadingMoreFiles(true);
      } else {
        setLoadingFiles(true);
      }
      setFilesError(null);
      try {
        const qs = new URLSearchParams({ limit: "50" });
        if (prefix.trim()) qs.set("prefix", prefix.trim());
        if (cursor) qs.set("cursor", cursor);
        const detail = await proxy<DataSetVersionDetail>(
          "GET",
          `data-sets/${encName}/versions/${versionNum}?${qs.toString()}`,
        );
        setSelectedVersion(versionNum);
        setVersionSummary(detail.version);
        setFilesNextCursor(detail.files?.next_cursor ?? null);
        if (cursor) {
          setFiles((prev) => {
            const seen = new Set(prev.map((f) => f.path));
            return [...prev, ...(detail.files?.items ?? []).filter((f) => !seen.has(f.path))];
          });
        } else {
          setFiles(detail.files?.items ?? []);
        }
      } catch (err) {
        setFilesError(explain(err));
      } finally {
        setLoadingFiles(false);
        setLoadingMoreFiles(false);
      }
    },
    [encName],
  );

  const loadDiff = useCallback(
    async (fromVer: number, toVer: number, kind: DiffKindFilter, cursor?: string) => {
      if (cursor) {
        setLoadingMoreDiff(true);
      } else {
        setLoadingDiff(true);
      }
      setDiffError(null);
      try {
        const res = await proxy<DataSetDiffResponse>(
          "GET",
          `data-sets/${encName}/versions/${fromVer}/diff/${toVer}?${diffPageQuery({ limit: 100, kind, cursor })}`,
        );
        if (cursor) {
          setDiffData((prev) => mergeDiffPage(prev, res));
        } else {
          setDiffData(res);
        }
      } catch (err) {
        setDiffError(explain(err));
      } finally {
        setLoadingDiff(false);
        setLoadingMoreDiff(false);
      }
    },
    [encName],
  );

  async function handleRefreshAll() {
    setRefreshing(true);
    setWarning(null);
    try {
      const [dsRes, verRes] = await Promise.all([
        proxy<DataSetDetail>("GET", `data-sets/${encName}`),
        proxy<DataSetVersionsListResponse>("GET", `data-sets/${encName}/versions?limit=50`),
      ]);
      setDataSet(dsRes);
      setVersions(verRes.items ?? []);
      setVersionsNextCursor(verRes.next_cursor ?? null);
      const targetVer = selectedVersion ?? dsRes.latest_version?.version ?? verRes.items?.[0]?.version ?? null;
      if (targetVer !== null) {
        await fetchVersionFiles(targetVer, activePrefix);
      }
    } catch (err) {
      setWarning(explain(err));
    } finally {
      setRefreshing(false);
    }
  }

  async function handleLoadOlderVersions() {
    if (versionsNextCursor === null) return;
    try {
      const res = await proxy<DataSetVersionsListResponse>(
        "GET",
        `data-sets/${encName}/versions?limit=50&cursor=${encodeURIComponent(String(versionsNextCursor))}`,
      );
      setVersions((prev) => {
        const seen = new Set(prev.map((v) => v.version));
        return [...prev, ...(res.items ?? []).filter((v) => !seen.has(v.version))];
      });
      setVersionsNextCursor(res.next_cursor ?? null);
    } catch (err) {
      setWarning(explain(err));
    }
  }

  function handleSelectVersion(versionNum: number) {
    setSelectedVersion(versionNum);
    setTagVersionDraft(String(versionNum));
    void fetchVersionFiles(versionNum, activePrefix);
  }

  function handleSwitchTab(tabId: DetailTabId) {
    setActiveTab(tabId);
    if (tabId === "diff" && diffFrom !== null && diffTo !== null && !diffData && !loadingDiff) {
      void loadDiff(diffFrom, diffTo, diffKind);
    }
  }

  function handleTabKeyDown(e: React.KeyboardEvent<HTMLButtonElement>, idx: number) {
    let nextIdx: number | null = null;
    if (e.key === "ArrowRight") nextIdx = (idx + 1) % DETAIL_TABS.length;
    else if (e.key === "ArrowLeft") nextIdx = (idx - 1 + DETAIL_TABS.length) % DETAIL_TABS.length;
    else if (e.key === "Home") nextIdx = 0;
    else if (e.key === "End") nextIdx = DETAIL_TABS.length - 1;

    if (nextIdx !== null) {
      e.preventDefault();
      handleSwitchTab(DETAIL_TABS[nextIdx].id);
      tabRefs.current[nextIdx]?.focus();
    }
  }

  async function handleAssignTag(e: React.FormEvent) {
    e.preventDefault();
    const tag = tagNameDraft.trim();
    if (!tag) {
      setTagError("Tag name is required.");
      return;
    }
    if (tag.toLowerCase() === "latest") {
      setTagError("Tag name 'latest' is reserved and cannot be assigned.");
      return;
    }
    const verNum = Number(tagVersionDraft);
    if (!Number.isInteger(verNum) || verNum < 1) {
      setTagError("Select a valid target version.");
      return;
    }
    setTagBusy(true);
    setTagError(null);
    try {
      await proxy<unknown>("PUT", `data-sets/${encName}/tags/${encodeURIComponent(tag)}`, {
        version: verNum,
      });
      setDataSet((prev) => ({
        ...prev,
        tags: { ...(prev.tags ?? {}), [tag]: verNum },
      }));
      setVersions((prev) =>
        prev.map((v) => {
          const without = v.tags.filter((t) => t !== tag);
          return v.version === verNum ? { ...v, tags: [...without, tag].sort() } : { ...v, tags: without };
        }),
      );
      setVersionSummary((prev) => {
        if (!prev) return prev;
        const without = prev.tags.filter((t) => t !== tag);
        return prev.version === verNum
          ? { ...prev, tags: [...without, tag].sort() }
          : { ...prev, tags: without };
      });
      setTagNameDraft("");
    } catch (err) {
      setTagError(explain(err));
    } finally {
      setTagBusy(false);
    }
  }

  async function handleRemoveTag(tag: string) {
    if (tag.trim().toLowerCase() === "latest") {
      setTagError("Tag name 'latest' cannot be deleted.");
      return;
    }
    setTagBusy(true);
    setTagError(null);
    try {
      await proxy<void>("DELETE", `data-sets/${encName}/tags/${encodeURIComponent(tag)}`);
      setDataSet((prev) => {
        const nextTags = { ...(prev.tags ?? {}) };
        delete nextTags[tag];
        return { ...prev, tags: nextTags };
      });
      setVersions((prev) => prev.map((v) => ({ ...v, tags: v.tags.filter((t) => t !== tag) })));
      setVersionSummary((prev) =>
        prev ? { ...prev, tags: prev.tags.filter((t) => t !== tag) } : prev,
      );
    } catch (err) {
      setTagError(explain(err));
    } finally {
      setTagBusy(false);
    }
  }

  function handlePrefixSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (selectedVersion === null) return;
    const trimmed = prefixDraft.trim();
    setActivePrefix(trimmed);
    void fetchVersionFiles(selectedVersion, trimmed);
  }

  function handleDiffSelectionChange(nextFrom: number, nextTo: number, nextKind: DiffKindFilter) {
    setDiffFrom(nextFrom);
    setDiffTo(nextTo);
    setDiffKind(nextKind);
    void loadDiff(nextFrom, nextTo, nextKind);
  }

  const diffRows = useMemo(() => {
    if (!diffData) return [];
    return [
      ...diffData.added.map((f) => ({
        kind: "added" as const,
        path: f.path,
        fromSize: null as number | null,
        toSize: f.size,
        fromSha: null as string | null,
        toSha: f.sha256,
      })),
      ...diffData.removed.map((f) => ({
        kind: "removed" as const,
        path: f.path,
        fromSize: f.size,
        toSize: null as number | null,
        fromSha: f.sha256,
        toSha: null as string | null,
      })),
      ...diffData.modified.map((f) => ({
        kind: "modified" as const,
        path: f.path,
        fromSize: f.from.size,
        toSize: f.to.size,
        fromSha: f.from.sha256,
        toSha: f.to.sha256,
      })),
    ];
  }, [diffData]);

  return (
    <div className="space-y-5">
      <nav aria-label="Breadcrumb" className="flex items-center gap-2 text-xs text-zinc-400">
        <Link
          href="/data-sets"
          className="text-emerald-300 hover:underline focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400"
        >
          Data files
        </Link>
        <span aria-hidden="true">/</span>
        <span className="font-mono text-zinc-200">{dataSet.name}</span>
      </nav>

      <PageHeader
        title={dataSet.name}
        subtitle={
          dataSet.description ?? "File-backed immutable manifest versions with SHA-256 verification"
        }
        actions={
          <button
            type="button"
            onClick={() => void handleRefreshAll()}
            disabled={refreshing}
            className="h-8 rounded-sm border border-zinc-700 bg-zinc-900 px-3 text-xs font-medium text-zinc-200 hover:bg-zinc-800 disabled:opacity-50 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400"
          >
            {refreshing ? "Refreshing…" : "Refresh"}
          </button>
        }
      />

      {warning && (
        <InlineErrorAlert
          title="Partial load warning"
          message={warning}
          retrying={refreshing}
          onRetry={() => void handleRefreshAll()}
        />
      )}

      {/* KPI Cards */}
      <section aria-label="Data Set Summary" className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <div className="rounded-md border border-zinc-800 bg-zinc-900/60 px-3.5 py-3">
          <div className="text-[11px] uppercase tracking-wider text-zinc-400">Versions</div>
          <div className="mt-1 font-mono text-xl tabular-nums text-zinc-50">
            {dataSet.version_count}
          </div>
          <div className="mt-0.5 font-mono text-[11px] text-zinc-400">
            {latestVersionMeta ? `latest: v${latestVersionMeta.version}` : "no versions yet"}
          </div>
        </div>

        <div className="rounded-md border border-zinc-800 bg-zinc-900/60 px-3.5 py-3">
          <div className="text-[11px] uppercase tracking-wider text-zinc-400">Latest Files</div>
          <div className="mt-1 font-mono text-xl tabular-nums text-zinc-50">
            {latestVersionMeta ? latestVersionMeta.file_count : 0}
          </div>
          <div className="mt-0.5 text-[11px] text-zinc-400">tracked objects</div>
        </div>

        <div className="rounded-md border border-zinc-800 bg-zinc-900/60 px-3.5 py-3">
          <div className="text-[11px] uppercase tracking-wider text-zinc-400">Total Size</div>
          <div className="mt-1 font-mono text-xl tabular-nums text-zinc-50">
            {latestVersionMeta ? formatBytes(latestVersionMeta.total_bytes) : "0 B"}
          </div>
          <div className="mt-0.5 text-[11px] text-zinc-400">latest manifest</div>
        </div>

        <div className="rounded-md border border-zinc-800 bg-zinc-900/60 px-3.5 py-3">
          <div className="text-[11px] uppercase tracking-wider text-zinc-400">Tags</div>
          <div className="mt-1 font-mono text-xl tabular-nums text-zinc-50">
            {sortedTags.length}
          </div>
          <div className="mt-0.5 text-[11px] text-zinc-400">named version aliases</div>
        </div>
      </section>

      {/* Tags Panel */}
      <section
        aria-label="Version tags"
        className="space-y-3 rounded-md border border-zinc-800 bg-zinc-900/40 p-4"
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-xs font-semibold uppercase tracking-wider text-zinc-300">
              Version Tags
            </h2>
            <p className="mt-0.5 text-xs text-zinc-400">
              Mutable aliases pointing to immutable manifest versions (
              <code className="font-mono text-zinc-200">latest</code> is reserved).
            </p>
          </div>
        </div>

        {tagError && <InlineErrorAlert title="Tag error" message={tagError} />}

        <div className="flex flex-wrap items-center gap-2">
          {sortedTags.length === 0 ? (
            <span className="text-xs text-zinc-400">No custom tags assigned.</span>
          ) : (
            sortedTags.map(([tag, ver]) => (
              <div
                key={tag}
                className="inline-flex items-center gap-1 rounded-sm border border-emerald-800/60 bg-emerald-950/40 pl-2 pr-1 py-0.5 text-xs text-emerald-200"
              >
                <button
                  type="button"
                  onClick={() => handleSelectVersion(ver)}
                  className="font-mono hover:underline focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400"
                  title={`Jump to v${ver}`}
                >
                  {tag} → v{ver}
                </button>
                {canEditTags && (
                  <button
                    type="button"
                    disabled={tagBusy}
                    onClick={() => void handleRemoveTag(tag)}
                    aria-label={`Remove tag ${tag}`}
                    className="inline-flex h-6 w-6 items-center justify-center rounded-sm text-zinc-300 hover:bg-red-900/50 hover:text-red-200 disabled:opacity-50 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-red-400"
                  >
                    ×
                  </button>
                )}
              </div>
            ))
          )}
        </div>

        {canEditTags && versions.length > 0 && (
          <form
            onSubmit={(e) => void handleAssignTag(e)}
            className="flex flex-wrap items-end gap-2 pt-1"
          >
            <div>
              <label htmlFor={tagNameInputId} className="block text-[11px] text-zinc-400">
                Tag name
              </label>
              <input
                id={tagNameInputId}
                type="text"
                value={tagNameDraft}
                onChange={(e) => setTagNameDraft(e.target.value)}
                placeholder="e.g. prod"
                className="mt-1 h-8 w-44 rounded-sm border border-zinc-700 bg-zinc-950 px-2.5 font-mono text-xs text-zinc-100 placeholder:text-zinc-400 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400"
              />
            </div>

            <div>
              <label htmlFor={tagVersionSelectId} className="block text-[11px] text-zinc-400">
                Target version
              </label>
              <select
                id={tagVersionSelectId}
                value={tagVersionDraft}
                onChange={(e) => setTagVersionDraft(e.target.value)}
                className="mt-1 h-8 rounded-sm border border-zinc-700 bg-zinc-950 px-2.5 font-mono text-xs text-zinc-100 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400"
              >
                {versions.map((v) => (
                  <option key={v.version} value={String(v.version)}>
                    v{v.version}
                  </option>
                ))}
              </select>
            </div>

            <button
              type="submit"
              disabled={tagBusy}
              className={`h-8 rounded-sm px-3 text-xs font-semibold disabled:opacity-50 ${PRIMARY_BTN_CLASS}`}
            >
              {tagBusy ? "Saving…" : "Assign tag"}
            </button>
          </form>
        )}
      </section>

      {versions.length === 0 ? (
        <EmptyState title="No versions published yet">
          Upload files to create <code className="font-mono text-emerald-300">v1</code> using the
          Python SDK:{" "}
          <code className="font-mono text-zinc-200">
            matrix_sdk.data_sets.upload_version(&quot;{dataSet.name}&quot;, &quot;./files&quot;, message=&quot;Initial version&quot;)
          </code>
        </EmptyState>
      ) : (
        <>
          {/* Version Selector & Metadata */}
          <section
            aria-label="Selected Version Metadata"
            className="space-y-3 rounded-md border border-zinc-800 bg-zinc-900/40 p-4"
          >
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex flex-wrap items-center gap-2">
                <label htmlFor={versionSelectId} className="text-xs font-medium text-zinc-300">
                  Version
                </label>
                <select
                  id={versionSelectId}
                  value={selectedVersion ?? ""}
                  onChange={(e) => handleSelectVersion(Number(e.target.value))}
                  className="h-8 rounded-sm border border-zinc-700 bg-zinc-950 px-2.5 font-mono text-xs text-zinc-100 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400"
                >
                  {versions.map((v) => (
                    <option key={v.version} value={String(v.version)}>
                      v{v.version}
                      {v.tags.length > 0 ? ` [${v.tags.join(", ")}]` : ""}
                      {v.message ? ` — ${v.message}` : ""}
                    </option>
                  ))}
                </select>
                {versionsNextCursor !== null && (
                  <button
                    type="button"
                    onClick={() => void handleLoadOlderVersions()}
                    className="h-8 rounded-sm border border-zinc-700 bg-zinc-900 px-2.5 text-xs text-zinc-300 hover:bg-zinc-800 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400"
                  >
                    Load older versions
                  </button>
                )}
              </div>

              {versionSummary && (
                <div className="flex flex-wrap items-center gap-2 text-xs text-zinc-400">
                  <span>
                    Manifest:{" "}
                    <Mono className="text-zinc-200">{truncateSha(versionSummary.manifest_sha256)}</Mono>
                  </span>
                  <button
                    type="button"
                    onClick={() => void handleCopy("manifest", versionSummary.manifest_sha256)}
                    aria-label={
                      copiedKey === "manifest"
                        ? "Copied manifest SHA-256"
                        : "Copy SHA-256 for manifest"
                    }
                    className="inline-flex h-7 items-center rounded-sm border border-zinc-700 bg-zinc-900 px-2 text-xs text-zinc-200 hover:bg-zinc-800 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400"
                  >
                    {copiedKey === "manifest" ? "Copied" : "Copy SHA-256"}
                  </button>
                  <Link href={runsOnDataHref(versionSummary.id)} className="text-emerald-300 hover:underline">
                    Runs that used v{versionSummary.version} →
                  </Link>
                </div>
              )}
            </div>

            {versionSummary && (
              <dl className="grid grid-cols-2 gap-3 border-t border-zinc-800/80 pt-3 text-xs md:grid-cols-4">
                <div>
                  <dt className="text-zinc-400">Parent</dt>
                  <dd className="mt-0.5 font-mono text-zinc-200">
                    {versionSummary.parent_version !== null
                      ? `v${versionSummary.parent_version}`
                      : "Root (null)"}
                  </dd>
                </div>
                <div>
                  <dt className="text-zinc-400">Source</dt>
                  <dd className="mt-0.5 truncate font-mono text-zinc-200">
                    {versionSummary.source?.type
                      ? `${versionSummary.source.type}${versionSummary.source.ref ? ` · ${versionSummary.source.ref}` : ""}`
                      : "—"}
                  </dd>
                </div>
                <div>
                  <dt className="text-zinc-400">Created (UTC)</dt>
                  <dd className="mt-0.5 font-mono text-zinc-200">
                    {formatTimestamp(versionSummary.created_at)}
                  </dd>
                </div>
                <div>
                  <dt className="text-zinc-400">Message</dt>
                  <dd className="mt-0.5 truncate text-zinc-200" title={versionSummary.message ?? undefined}>
                    {versionSummary.message ?? "—"}
                  </dd>
                </div>
              </dl>
            )}
          </section>

          {/* WAI-ARIA Tablist */}
          <div
            role="tablist"
            aria-label="Data Set inspector sections"
            className="flex flex-wrap gap-1 border-b border-zinc-800 pb-2"
          >
            {DETAIL_TABS.map((tab, idx) => {
              const selected = activeTab === tab.id;
              return (
                <button
                  key={tab.id}
                  ref={(el) => {
                    tabRefs.current[idx] = el;
                  }}
                  id={`dataset-tab-${tab.id}`}
                  role="tab"
                  type="button"
                  aria-selected={selected}
                  aria-controls={`dataset-panel-${tab.id}`}
                  tabIndex={selected ? 0 : -1}
                  onClick={() => handleSwitchTab(tab.id)}
                  onKeyDown={(e) => handleTabKeyDown(e, idx)}
                  className={`h-8 rounded border px-3 text-xs font-medium transition focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400 ${
                    selected
                      ? "border-emerald-700/70 bg-emerald-950/50 text-emerald-200"
                      : "border-transparent bg-transparent text-zinc-300 hover:bg-zinc-900 hover:text-zinc-100"
                  }`}
                >
                  {tab.label}
                </button>
              );
            })}
          </div>

          {/* Tab Panel */}
          <div
            id={`dataset-panel-${activeTab}`}
            role="tabpanel"
            aria-labelledby={`dataset-tab-${activeTab}`}
          >
            {activeTab === "files" ? (
              <div className="space-y-3">
                <form
                  onSubmit={handlePrefixSubmit}
                  className="flex flex-wrap items-center justify-between gap-3"
                >
                  <div className="flex flex-wrap items-center gap-2">
                    <label htmlFor={prefixInputId} className="text-xs font-medium text-zinc-300">
                      Path prefix
                    </label>
                    <input
                      id={prefixInputId}
                      type="text"
                      value={prefixDraft}
                      onChange={(e) => setPrefixDraft(e.target.value)}
                      placeholder="e.g. train/"
                      className="h-8 w-60 rounded-sm border border-zinc-700 bg-zinc-950 px-2.5 font-mono text-xs text-zinc-100 placeholder:text-zinc-400 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400"
                    />
                    <button
                      type="submit"
                      disabled={loadingFiles}
                      className="h-8 rounded-sm border border-zinc-700 bg-zinc-900 px-3 text-xs font-medium text-zinc-200 hover:bg-zinc-800 disabled:opacity-50 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400"
                    >
                      Filter
                    </button>
                    {(activePrefix || prefixDraft) && (
                      <button
                        type="button"
                        onClick={() => {
                          setPrefixDraft("");
                          setActivePrefix("");
                          if (selectedVersion !== null) {
                            void fetchVersionFiles(selectedVersion, "");
                          }
                        }}
                        className="h-8 rounded-sm border border-zinc-700 bg-zinc-900 px-2.5 text-xs text-zinc-300 hover:bg-zinc-800 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400"
                      >
                        Clear
                      </button>
                    )}
                  </div>
                  <div className="font-mono text-xs tabular-nums text-zinc-400">
                    {files.length} {files.length === 1 ? "file" : "files"} shown
                  </div>
                </form>

                {filesError && selectedVersion !== null && (
                  <InlineErrorAlert
                    title={`Files unavailable (v${selectedVersion})`}
                    message={filesError}
                    retrying={loadingFiles}
                    onRetry={() => void fetchVersionFiles(selectedVersion, activePrefix)}
                  />
                )}

                {loadingFiles ? (
                  <div role="status" className="space-y-2 py-4">
                    <div className="h-8 w-full animate-pulse rounded-sm bg-zinc-800/60 motion-reduce:animate-none" />
                    <div className="h-24 w-full animate-pulse rounded-sm bg-zinc-800/60 motion-reduce:animate-none" />
                    <span className="sr-only">Loading version files…</span>
                  </div>
                ) : files.length === 0 && !filesError ? (
                  activePrefix ? (
                    <div className="rounded-md border border-dashed border-zinc-800 px-6 py-10 text-center text-xs text-zinc-400">
                      No files match prefix &ldquo;{activePrefix}&rdquo;.
                    </div>
                  ) : (
                    <EmptyState title="This version contains no files">
                      Upload files with{" "}
                      <code className="font-mono text-emerald-300">
                        matrix_sdk.data_sets.upload_version(&quot;{dataSet.name}&quot;, &quot;./files&quot;)
                      </code>{" "}
                      to populate a new manifest.
                    </EmptyState>
                  )
                ) : (
                  <div className="overflow-x-auto rounded-md border border-zinc-800">
                    <table className="w-full min-w-[760px]">
                      <thead className="border-b border-zinc-800 bg-zinc-900/60">
                        <tr>
                          <th className={th}>Path</th>
                          <th className={`${th} text-right`}>Size</th>
                          <th className={th}>Media Type</th>
                          <th className={th}>SHA-256</th>
                          <th className={`${th} text-right`}>Actions</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-zinc-800/70">
                        {files.map((file) => {
                          const downloadHref =
                            selectedVersion !== null
                              ? buildDataSetFileDownloadHref(dataSet.name, selectedVersion, file.path)
                              : "#";
                          return (
                            <tr key={file.path} className="hover:bg-zinc-900/50">
                              <td className={td}>
                                <Mono className="text-zinc-100">{file.path}</Mono>
                              </td>
                              <td className={`${td} text-right`}>
                                <Mono className="text-zinc-300">{formatBytes(file.size)}</Mono>
                              </td>
                              <td className={td}>
                                <Mono className="text-xs text-zinc-400">
                                  {file.media_type ?? "application/octet-stream"}
                                </Mono>
                              </td>
                              <td className={td}>
                                <div className="inline-flex items-center gap-2">
                                  <span title={file.sha256}>
                                    <Mono className="text-xs text-zinc-300">
                                      {truncateSha(file.sha256)}
                                    </Mono>
                                  </span>
                                  <button
                                    type="button"
                                    onClick={() => void handleCopy(file.path, file.sha256)}
                                    aria-label={
                                      copiedKey === file.path
                                        ? `Copied SHA-256 for ${file.path}`
                                        : `Copy SHA-256 for ${file.path}`
                                    }
                                    className="inline-flex h-7 items-center rounded-sm border border-zinc-700 bg-zinc-900 px-2 text-xs text-zinc-200 hover:bg-zinc-800 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400"
                                  >
                                    {copiedKey === file.path ? "Copied" : "Copy"}
                                  </button>
                                </div>
                              </td>
                              <td className={`${td} text-right`}>
                                <a
                                  href={downloadHref}
                                  download
                                  aria-label={`Download ${file.path}`}
                                  className="inline-flex h-7 items-center rounded-sm border border-zinc-700 bg-zinc-900 px-2.5 text-xs font-medium text-emerald-300 hover:bg-zinc-800 hover:text-emerald-200 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400"
                                >
                                  Download
                                </a>
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                )}

                {filesNextCursor && selectedVersion !== null && (
                  <div className="flex justify-center pt-1">
                    <button
                      type="button"
                      disabled={loadingMoreFiles}
                      onClick={() =>
                        void fetchVersionFiles(selectedVersion, activePrefix, filesNextCursor)
                      }
                      className="h-8 rounded-sm border border-zinc-700 bg-zinc-900 px-4 text-xs font-medium text-zinc-200 hover:bg-zinc-800 disabled:opacity-50 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400"
                    >
                      {loadingMoreFiles ? "Loading…" : "Load more files"}
                    </button>
                  </div>
                )}
              </div>
            ) : (
              <div className="space-y-4">
                <div className="flex flex-wrap items-end justify-between gap-3 rounded-md border border-zinc-800 bg-zinc-900/40 p-3">
                  <div className="flex flex-wrap items-end gap-3">
                    <div>
                      <label htmlFor={diffFromId} className="block text-[11px] text-zinc-400">
                        From version
                      </label>
                      <select
                        id={diffFromId}
                        value={diffFrom ?? ""}
                        onChange={(e) => {
                          const nextFrom = Number(e.target.value);
                          if (diffTo !== null) {
                            handleDiffSelectionChange(nextFrom, diffTo, diffKind);
                          }
                        }}
                        className="mt-1 h-8 rounded-sm border border-zinc-700 bg-zinc-950 px-2.5 font-mono text-xs text-zinc-100 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400"
                      >
                        {versions.map((v) => (
                          <option key={v.version} value={String(v.version)}>
                            v{v.version}
                          </option>
                        ))}
                      </select>
                    </div>

                    <div>
                      <label htmlFor={diffToId} className="block text-[11px] text-zinc-400">
                        To version
                      </label>
                      <select
                        id={diffToId}
                        value={diffTo ?? ""}
                        onChange={(e) => {
                          const nextTo = Number(e.target.value);
                          if (diffFrom !== null) {
                            handleDiffSelectionChange(diffFrom, nextTo, diffKind);
                          }
                        }}
                        className="mt-1 h-8 rounded-sm border border-zinc-700 bg-zinc-950 px-2.5 font-mono text-xs text-zinc-100 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400"
                      >
                        {versions.map((v) => (
                          <option key={v.version} value={String(v.version)}>
                            v{v.version}
                          </option>
                        ))}
                      </select>
                    </div>

                    <button
                      type="button"
                      disabled={diffFrom === null || diffTo === null || loadingDiff}
                      onClick={() => {
                        if (diffFrom !== null && diffTo !== null) {
                          handleDiffSelectionChange(diffTo, diffFrom, diffKind);
                        }
                      }}
                      className="h-8 rounded-sm border border-zinc-700 bg-zinc-900 px-3 text-xs font-medium text-zinc-200 hover:bg-zinc-800 disabled:opacity-50 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400"
                    >
                      Swap
                    </button>
                  </div>

                  <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Diff kind filter">
                    {(["all", "added", "removed", "modified"] as const).map((k) => {
                      const active = diffKind === k;
                      const label =
                        k === "all"
                          ? "All changes"
                          : k === "added"
                            ? "+ Added"
                            : k === "removed"
                              ? "- Removed"
                              : "~ Modified";
                      return (
                        <button
                          key={k}
                          type="button"
                          aria-pressed={active}
                          onClick={() => {
                            if (diffFrom !== null && diffTo !== null) {
                              handleDiffSelectionChange(diffFrom, diffTo, k);
                            } else {
                              setDiffKind(k);
                            }
                          }}
                          className={`h-8 rounded border px-2.5 text-xs font-medium transition focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400 ${
                            active
                              ? "border-emerald-700/70 bg-emerald-950/50 text-emerald-200"
                              : "border-zinc-700 bg-zinc-900 text-zinc-300 hover:bg-zinc-800"
                          }`}
                        >
                          {label}
                        </button>
                      );
                    })}
                  </div>
                </div>

                {diffError && diffFrom !== null && diffTo !== null && (
                  <InlineErrorAlert
                    title="Diff unavailable"
                    message={diffError}
                    retrying={loadingDiff}
                    onRetry={() => void loadDiff(diffFrom, diffTo, diffKind)}
                  />
                )}

                {loadingDiff ? (
                  <div role="status" className="space-y-2 py-4">
                    <div className="h-8 w-full animate-pulse rounded-sm bg-zinc-800/60 motion-reduce:animate-none" />
                    <div className="h-24 w-full animate-pulse rounded-sm bg-zinc-800/60 motion-reduce:animate-none" />
                    <span className="sr-only">Computing version diff…</span>
                  </div>
                ) : diffData ? (
                  <>
                    <div className="flex flex-wrap items-center gap-2 text-xs font-mono">
                      <span className="inline-flex items-center gap-1 rounded-sm border border-emerald-700/70 bg-emerald-950/50 px-2 py-1 text-emerald-200">
                        + {diffData.counts?.added ?? "—"} Added
                      </span>
                      <span className="inline-flex items-center gap-1 rounded-sm border border-red-700/70 bg-red-950/50 px-2 py-1 text-red-200">
                        - {diffData.counts?.removed ?? "—"} Removed
                      </span>
                      <span className="inline-flex items-center gap-1 rounded-sm border border-amber-700/70 bg-amber-950/50 px-2 py-1 text-amber-200">
                        ~ {diffData.counts?.modified ?? "—"} Modified
                      </span>
                      <span className="inline-flex items-center gap-1 rounded-sm border border-zinc-700 bg-zinc-900 px-2 py-1 text-zinc-300">
                        = {diffData.unchanged_count ?? "—"} Unchanged
                      </span>
                    </div>

                    {diffRows.length === 0 ? (
                      <div className="rounded-md border border-dashed border-zinc-800 px-6 py-10 text-center text-xs text-zinc-400">
                        No {diffKind === "all" ? "differences" : `${diffKind} files`} between v
                        {diffData.from_version} and v{diffData.to_version}.
                      </div>
                    ) : (
                      <div className="overflow-x-auto rounded-md border border-zinc-800">
                        <table className="w-full min-w-[740px]">
                          <thead className="border-b border-zinc-800 bg-zinc-900/60">
                            <tr>
                              <th className={th}>Change</th>
                              <th className={th}>Path</th>
                              <th className={`${th} text-right`}>Size</th>
                              <th className={th}>SHA-256</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-zinc-800/70">
                            {diffRows.map((row) => {
                              const badge =
                                row.kind === "added"
                                  ? {
                                      label: "+ Added",
                                      cls: "border-emerald-700/70 bg-emerald-950/60 text-emerald-200",
                                    }
                                  : row.kind === "removed"
                                    ? {
                                        label: "- Removed",
                                        cls: "border-red-700/70 bg-red-950/60 text-red-200",
                                      }
                                    : {
                                        label: "~ Modified",
                                        cls: "border-amber-700/70 bg-amber-950/60 text-amber-200",
                                      };
                              return (
                                <tr key={`${row.kind}:${row.path}`} className="hover:bg-zinc-900/50">
                                  <td className={td}>
                                    <span
                                      className={`inline-flex items-center rounded-sm border px-2 py-0.5 font-mono text-[11px] font-semibold ${badge.cls}`}
                                    >
                                      {badge.label}
                                    </span>
                                  </td>
                                  <td className={td}>
                                    <Mono className="text-zinc-100">{row.path}</Mono>
                                  </td>
                                  <td className={`${td} text-right`}>
                                    <Mono className="text-zinc-300">
                                      {row.kind === "modified"
                                        ? `${formatBytes(row.fromSize)} → ${formatBytes(row.toSize)}`
                                        : formatBytes(row.toSize ?? row.fromSize)}
                                    </Mono>
                                  </td>
                                  <td className={td}>
                                    <Mono className="text-xs text-zinc-400">
                                      {row.kind === "modified"
                                        ? `${truncateSha(row.fromSha)} → ${truncateSha(row.toSha)}`
                                        : truncateSha(row.toSha ?? row.fromSha)}
                                    </Mono>
                                  </td>
                                </tr>
                              );
                            })}
                          </tbody>
                        </table>
                      </div>
                    )}

                    {diffData.next_cursor && diffFrom !== null && diffTo !== null && (
                      <div className="flex justify-center pt-1">
                        <button
                          type="button"
                          disabled={loadingMoreDiff}
                          onClick={() =>
                            void loadDiff(diffFrom, diffTo, diffKind, diffData.next_cursor ?? undefined)
                          }
                          className="h-8 rounded-sm border border-zinc-700 bg-zinc-900 px-4 text-xs font-medium text-zinc-200 hover:bg-zinc-800 disabled:opacity-50 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400"
                        >
                          {loadingMoreDiff ? "Loading…" : "Load more changes"}
                        </button>
                      </div>
                    )}
                  </>
                ) : null}
              </div>
            )}
          </div>
        </>
      )}
    </div>
  );
}
