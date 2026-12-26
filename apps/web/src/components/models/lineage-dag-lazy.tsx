"use client";

// The lineage graph, with its graph library (about 60 KB) loaded only when the graph is on screen.
import dynamic from "next/dynamic";
import type { LineageDagTabProps } from "./lineage-dag-tab";

const Graph = dynamic(() => import("./lineage-dag-tab").then((m) => m.LineageDagTab), {
  ssr: false,
  loading: () => (
    <div role="status" aria-label="Loading the graph" className="h-[440px] animate-pulse rounded-md bg-zinc-800/40" />
  ),
});

export function LineageDag(props: LineageDagTabProps) {
  return <Graph {...props} />;
}
