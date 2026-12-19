import type { DataSetDiffResponse } from "./types";

export type DataSetDiffKind = "added" | "removed" | "modified";

/**
 * Query string of one page of `GET /data-sets/{name}/versions/{a}/diff/{b}`. The whole-diff counts are the
 * same on every page, so pages after the first ask for `with_counts=false` and the server skips counting
 * the diff again (R-6).
 */
export function diffPageQuery(opts: { limit?: number; kind?: DataSetDiffKind | "all"; cursor?: string }): string {
  const qs = new URLSearchParams({ limit: String(opts.limit ?? 100) });
  if (opts.kind && opts.kind !== "all") qs.set("kind", opts.kind);
  if (opts.cursor) {
    qs.set("cursor", opts.cursor);
    qs.set("with_counts", "false");
  }
  return qs.toString();
}

/** Appends a later page to the loaded diff, keeping the first page's counts when the page has none. */
export function mergeDiffPage(prev: DataSetDiffResponse | null, page: DataSetDiffResponse): DataSetDiffResponse {
  if (!prev) return page;
  return {
    ...page,
    added: [...prev.added, ...page.added],
    removed: [...prev.removed, ...page.removed],
    modified: [...prev.modified, ...page.modified],
    counts: page.counts ?? prev.counts,
    unchanged_count: page.unchanged_count ?? prev.unchanged_count,
  };
}
