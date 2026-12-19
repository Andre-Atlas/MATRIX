import { describe, expect, it } from "vitest";
import { diffPageQuery, mergeDiffPage } from "./data-set-diff";
import type { DataSetDiffResponse } from "./types";

const page = (over: Partial<DataSetDiffResponse>): DataSetDiffResponse => ({
  from_version: 1, to_version: 2, added: [], removed: [], modified: [],
  unchanged_count: null, counts: null, next_cursor: null, ...over,
});

describe("diffPageQuery", () => {
  it("asks for counts on the first page only", () => {
    const first = new URLSearchParams(diffPageQuery({ limit: 100, kind: "all" }));
    expect(first.get("with_counts")).toBeNull();
    expect(first.get("kind")).toBeNull();
    const next = new URLSearchParams(diffPageQuery({ limit: 100, kind: "added", cursor: "abc" }));
    expect(next.get("with_counts")).toBe("false");
    expect(next.get("cursor")).toBe("abc");
    expect(next.get("kind")).toBe("added");
  });
});

describe("mergeDiffPage", () => {
  it("keeps the first page's counts when later pages carry null", () => {
    const first = page({ added: [{ path: "a", sha256: "1", size: 1 }], counts: { added: 2, removed: 0, modified: 0 }, unchanged_count: 7, next_cursor: "a" });
    const merged = mergeDiffPage(first, page({ added: [{ path: "b", sha256: "2", size: 2 }] }));
    expect(merged.added.map((f) => f.path)).toEqual(["a", "b"]);
    expect(merged.counts).toEqual({ added: 2, removed: 0, modified: 0 });
    expect(merged.unchanged_count).toBe(7);
    expect(merged.next_cursor).toBeNull();
  });
  it("returns the page itself when nothing was loaded", () => {
    const p = page({ counts: { added: 0, removed: 1, modified: 0 }, unchanged_count: 0 });
    expect(mergeDiffPage(null, p)).toBe(p);
  });
});
