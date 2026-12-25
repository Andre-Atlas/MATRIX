"use client";

import React, { useEffect, useId, useMemo, useState } from "react";
import Link from "next/link";
import { useCan } from "@/components/auth/role-context";
import { EmptyState, InlineErrorAlert, Mono, PageHeader, td, th } from "@/components/ui";
import { formatTimestamp } from "@/lib/format";
import { PRIMARY_BTN_CLASS } from "@/lib/mlops-tokens";
import { explain, proxy, ProxyError } from "@/lib/proxy-client";
import { formatBytes } from "@/lib/runs/format";
import type { DataSetsListResponse, DataSetSummary } from "@/lib/types";

export interface DataSetsListClientProps {
  initialItems: DataSetSummary[];
  initialNextCursor: string | null;
  initialError?: string | null;
}

export function DataSetsListClient({
  initialItems,
  initialNextCursor,
  initialError = null,
}: DataSetsListClientProps) {
  const canCreate = useCan("member");
  const canDelete = useCan("admin");

  const [items, setItems] = useState<DataSetSummary[]>(initialItems);
  const [nextCursor, setNextCursor] = useState<string | null>(initialNextCursor);
  const [error, setError] = useState<string | null>(initialError);
  const [refreshing, setRefreshing] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [search, setSearch] = useState("");

  // Create modal state
  const [createOpen, setCreateOpen] = useState(false);
  const [newName, setNewName] = useState("");
  const [newDescription, setNewDescription] = useState("");
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState<string | null>(null);

  // Delete modal state
  const [deleteTarget, setDeleteTarget] = useState<DataSetSummary | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [forceRequired, setForceRequired] = useState(false);

  const searchInputId = useId();
  const createTitleId = useId();
  const nameInputId = useId();
  const descInputId = useId();
  const deleteTitleId = useId();

  useEffect(() => {
    if (!createOpen && !deleteTarget) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        if (createOpen && !creating) setCreateOpen(false);
        if (deleteTarget && !deleting) {
          setDeleteTarget(null);
          setDeleteError(null);
          setForceRequired(false);
        }
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [createOpen, creating, deleteTarget, deleting]);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return items;
    return items.filter(
      (ds) =>
        ds.name.toLowerCase().includes(q) ||
        (ds.description ?? "").toLowerCase().includes(q) ||
        (ds.created_by ?? "").toLowerCase().includes(q),
    );
  }, [items, search]);

  async function handleRefresh() {
    setRefreshing(true);
    setError(null);
    try {
      const res = await proxy<DataSetsListResponse>("GET", "data-sets?limit=50");
      setItems(res.items ?? []);
      setNextCursor(res.next_cursor ?? null);
    } catch (err) {
      setError(explain(err));
    } finally {
      setRefreshing(false);
    }
  }

  async function handleLoadMore() {
    if (!nextCursor || loadingMore) return;
    setLoadingMore(true);
    setError(null);
    try {
      const res = await proxy<DataSetsListResponse>(
        "GET",
        `data-sets?limit=50&cursor=${encodeURIComponent(nextCursor)}`,
      );
      setItems((prev) => {
        const seen = new Set(prev.map((d) => d.id));
        const extra = (res.items ?? []).filter((d) => !seen.has(d.id));
        return [...prev, ...extra];
      });
      setNextCursor(res.next_cursor ?? null);
    } catch (err) {
      setError(explain(err));
    } finally {
      setLoadingMore(false);
    }
  }

  async function handleCreateSubmit(e: React.FormEvent) {
    e.preventDefault();
    const trimmed = newName.trim();
    if (!trimmed) {
      setCreateError("Data set name is required.");
      return;
    }
    setCreating(true);
    setCreateError(null);
    try {
      const created = await proxy<DataSetSummary>("POST", "data-sets", {
        name: trimmed,
        kind: "files",
        description: newDescription.trim() ? newDescription.trim() : null,
      });
      setItems((prev) =>
        [created, ...prev.filter((d) => d.id !== created.id)].sort((a, b) =>
          a.name.localeCompare(b.name),
        ),
      );
      setNewName("");
      setNewDescription("");
      setCreateOpen(false);
    } catch (err) {
      if (err instanceof ProxyError && err.status === 409) {
        setCreateError(err.message || `Data set '${trimmed}' already exists.`);
      } else {
        setCreateError(explain(err));
      }
    } finally {
      setCreating(false);
    }
  }

  async function handleDelete(force: boolean) {
    if (!deleteTarget) return;
    setDeleting(true);
    setDeleteError(null);
    try {
      const enc = encodeURIComponent(deleteTarget.name);
      const path = force ? `data-sets/${enc}?force=true` : `data-sets/${enc}`;
      await proxy<void>("DELETE", path);
      setItems((prev) => prev.filter((d) => d.name !== deleteTarget.name));
      setDeleteTarget(null);
      setForceRequired(false);
    } catch (err) {
      if (err instanceof ProxyError && err.status === 409 && !force) {
        setForceRequired(true);
        setDeleteError(
          err.message ||
            "This data set has versions referenced by training runs. Force delete to remove it anyway.",
        );
      } else {
        setDeleteError(explain(err));
      }
    } finally {
      setDeleting(false);
    }
  }

  return (
    <div className="space-y-4">
      <PageHeader
        title="Data files"
        subtitle="Versioned file manifests, SHA-256 artifact tracking, tags, and diffs"
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => void handleRefresh()}
              disabled={refreshing}
              className="h-8 rounded-sm border border-zinc-700 bg-zinc-900 px-3 text-xs font-medium text-zinc-200 hover:bg-zinc-800 disabled:opacity-50 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400"
            >
              {refreshing ? "Refreshing…" : "Refresh"}
            </button>
            {canCreate && (
              <button
                type="button"
                onClick={() => {
                  setCreateError(null);
                  setCreateOpen(true);
                }}
                className={`h-8 rounded-sm px-3 text-xs font-semibold transition ${PRIMARY_BTN_CLASS}`}
              >
                New Data Set
              </button>
            )}
          </div>
        }
      />

      {error && (
        <InlineErrorAlert
          title="Failed to load data sets"
          message={error}
          retrying={refreshing}
          onRetry={() => void handleRefresh()}
        />
      )}

      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <label htmlFor={searchInputId} className="text-xs font-medium text-zinc-300">
            Search
          </label>
          <input
            id={searchInputId}
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Filter by name or description…"
            className="h-8 w-72 rounded-sm border border-zinc-700 bg-zinc-950 px-2.5 text-xs text-zinc-100 placeholder:text-zinc-400 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400"
          />
        </div>
        <div className="font-mono text-xs tabular-nums text-zinc-400">
          {filtered.length} {filtered.length === 1 ? "data set" : "data sets"}
        </div>
      </div>

      {items.length === 0 && !error ? (
        <EmptyState title="No data sets yet">
          Create a file-backed data set above or upload a version from the Python SDK using{" "}
          <code className="font-mono text-emerald-300">
            matrix_sdk.data_sets.upload_version(...)
          </code>
          .
        </EmptyState>
      ) : filtered.length === 0 ? (
        <div className="rounded-md border border-dashed border-zinc-800 px-6 py-10 text-center text-xs text-zinc-400">
          No data sets match &ldquo;{search.trim()}&rdquo;.
        </div>
      ) : (
        <div className="overflow-x-auto rounded-md border border-zinc-800">
          <table className="w-full min-w-[780px]">
            <thead className="border-b border-zinc-800 bg-zinc-900/60">
              <tr>
                <th className={th}>Name</th>
                <th className={th}>Kind</th>
                <th className={`${th} text-right`}>Versions</th>
                <th className={`${th} text-right`}>Latest Files</th>
                <th className={`${th} text-right`}>Total Size</th>
                <th className={th}>Created (UTC)</th>
                <th className={`${th} text-right`}>Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-zinc-800/70">
              {filtered.map((ds) => (
                <tr key={ds.id} className="hover:bg-zinc-900/50">
                  <td className={td}>
                    <div className="min-w-0">
                      <Link
                        href={`/data-sets/${encodeURIComponent(ds.name)}`}
                        className="font-mono font-medium text-emerald-300 hover:text-emerald-200 hover:underline focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400"
                      >
                        {ds.name}
                      </Link>
                      {ds.description && (
                        <p
                          className="mt-0.5 max-w-104 truncate text-xs text-zinc-400"
                          title={ds.description}
                        >
                          {ds.description}
                        </p>
                      )}
                    </div>
                  </td>
                  <td className={td}>
                    <span className="inline-flex items-center rounded-sm border border-zinc-700 bg-zinc-900 px-1.5 py-0.5 font-mono text-[11px] text-zinc-300">
                      {ds.kind}
                    </span>
                  </td>
                  <td className={`${td} text-right`}>
                    <Mono className="text-zinc-200">
                      {ds.version_count}
                      {ds.latest_version ? ` (v${ds.latest_version.version})` : ""}
                    </Mono>
                  </td>
                  <td className={`${td} text-right`}>
                    <Mono className="text-zinc-300">
                      {ds.latest_version ? ds.latest_version.file_count : "—"}
                    </Mono>
                  </td>
                  <td className={`${td} text-right`}>
                    <Mono className="text-zinc-300">
                      {ds.latest_version ? formatBytes(ds.latest_version.total_bytes) : "—"}
                    </Mono>
                  </td>
                  <td className={td}>
                    <Mono className="text-xs text-zinc-400">{formatTimestamp(ds.created_at)}</Mono>
                  </td>
                  <td className={`${td} text-right`}>
                    <div className="inline-flex items-center justify-end gap-2">
                      <Link
                        href={`/data-sets/${encodeURIComponent(ds.name)}`}
                        className="inline-flex h-7 items-center rounded-sm border border-zinc-700 bg-zinc-900 px-2.5 text-xs font-medium text-zinc-200 hover:bg-zinc-800 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400"
                      >
                        Inspect
                      </Link>
                      {canDelete && (
                        <button
                          type="button"
                          onClick={() => {
                            setDeleteError(null);
                            setForceRequired(false);
                            setDeleteTarget(ds);
                          }}
                          aria-label={`Delete data set ${ds.name}`}
                          className="inline-flex h-7 items-center rounded-sm border border-red-800/70 bg-red-950/40 px-2.5 text-xs font-medium text-red-200 hover:bg-red-900/60 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-red-400"
                        >
                          Delete
                        </button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {nextCursor && (
        <div className="flex justify-center pt-1">
          <button
            type="button"
            onClick={() => void handleLoadMore()}
            disabled={loadingMore}
            className="h-8 rounded-sm border border-zinc-700 bg-zinc-900 px-4 text-xs font-medium text-zinc-200 hover:bg-zinc-800 disabled:opacity-50 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400"
          >
            {loadingMore ? "Loading…" : "Load more"}
          </button>
        </div>
      )}

      {createOpen && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby={createTitleId}
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4"
        >
          <div className="w-full max-w-md rounded-lg border border-zinc-700 bg-zinc-950 p-5 shadow-xl">
            <div className="flex items-start justify-between gap-3">
              <div>
                <h2 id={createTitleId} className="text-sm font-semibold text-zinc-100">
                  New File Data Set
                </h2>
                <p className="mt-0.5 text-xs text-zinc-400">
                  Register a file-backed manifest container (
                  <code className="font-mono text-zinc-200">kind: files</code>).
                </p>
              </div>
              <button
                type="button"
                onClick={() => !creating && setCreateOpen(false)}
                className="h-7 rounded-sm border border-zinc-700 bg-zinc-900 px-2 text-xs text-zinc-300 hover:bg-zinc-800 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400"
              >
                Close
              </button>
            </div>

            <form onSubmit={(e) => void handleCreateSubmit(e)} className="mt-4 space-y-3">
              {createError && <InlineErrorAlert message={createError} />}

              <div>
                <label htmlFor={nameInputId} className="block text-xs font-medium text-zinc-300">
                  Name
                </label>
                <input
                  id={nameInputId}
                  type="text"
                  autoFocus
                  value={newName}
                  onChange={(e) => setNewName(e.target.value)}
                  placeholder="e.g. rag-eval-docs"
                  className="mt-1 h-9 w-full rounded-sm border border-zinc-700 bg-zinc-900 px-2.5 font-mono text-xs text-zinc-100 placeholder:text-zinc-400 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400"
                />
                <p className="mt-1 text-[11px] text-zinc-400">
                  Unique name matching <code className="font-mono">[A-Za-z0-9._-]+</code>.
                </p>
              </div>

              <div>
                <label htmlFor={descInputId} className="block text-xs font-medium text-zinc-300">
                  Description (optional)
                </label>
                <textarea
                  id={descInputId}
                  rows={3}
                  value={newDescription}
                  onChange={(e) => setNewDescription(e.target.value)}
                  placeholder="Purpose, schema notes, or provenance"
                  className="mt-1 w-full rounded-sm border border-zinc-700 bg-zinc-900 p-2.5 text-xs text-zinc-100 placeholder:text-zinc-400 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400"
                />
              </div>

              <div className="flex items-center justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setCreateOpen(false)}
                  disabled={creating}
                  className="h-8 rounded-sm border border-zinc-700 bg-zinc-900 px-3 text-xs font-medium text-zinc-200 hover:bg-zinc-800 disabled:opacity-50 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={creating}
                  className={`h-8 rounded-sm px-3 text-xs font-semibold disabled:opacity-50 ${PRIMARY_BTN_CLASS}`}
                >
                  {creating ? "Creating…" : "Create data set"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {deleteTarget && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby={deleteTitleId}
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4"
        >
          <div className="w-full max-w-md rounded-lg border border-zinc-700 bg-zinc-950 p-5 shadow-xl">
            <h2 id={deleteTitleId} className="text-sm font-semibold text-zinc-100">
              Delete Data Set &ldquo;{deleteTarget.name}&rdquo;
            </h2>
            <p className="mt-1 text-xs text-zinc-300">
              Deletes the data set record, all version manifests, and tags. Referenced artifact blobs
              remain subject to project garbage collection.
            </p>

            {deleteError && (
              <div className="mt-3">
                <InlineErrorAlert
                  title={forceRequired ? "Referenced by runs" : "Delete failed"}
                  message={deleteError}
                />
              </div>
            )}

            <div className="mt-4 flex flex-wrap items-center justify-end gap-2">
              <button
                type="button"
                onClick={() => {
                  setDeleteTarget(null);
                  setDeleteError(null);
                  setForceRequired(false);
                }}
                disabled={deleting}
                className="h-8 rounded-sm border border-zinc-700 bg-zinc-900 px-3 text-xs font-medium text-zinc-200 hover:bg-zinc-800 disabled:opacity-50 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400"
              >
                Cancel
              </button>
              {forceRequired ? (
                <button
                  type="button"
                  onClick={() => void handleDelete(true)}
                  disabled={deleting}
                  className="h-8 rounded-sm border border-red-600 bg-red-800 px-3 text-xs font-semibold text-red-50 hover:bg-red-700 disabled:opacity-50 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-red-400"
                >
                  {deleting ? "Deleting…" : "Force delete"}
                </button>
              ) : (
                <button
                  type="button"
                  onClick={() => void handleDelete(false)}
                  disabled={deleting}
                  className="h-8 rounded-sm border border-red-700/80 bg-red-900/70 px-3 text-xs font-semibold text-red-100 hover:bg-red-800 disabled:opacity-50 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-red-400"
                >
                  {deleting ? "Deleting…" : "Confirm delete"}
                </button>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
