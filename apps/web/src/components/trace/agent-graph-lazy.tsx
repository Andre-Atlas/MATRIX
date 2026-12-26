"use client";

// The agent graph, with its graph library (about 60 KB) loaded only when the Graph tab is open.
import dynamic from "next/dynamic";
import type { ComponentProps } from "react";
import type { AgentGraph } from "./agent-graph";

const Graph = dynamic(() => import("./agent-graph").then((m) => m.AgentGraph), {
  ssr: false,
  loading: () => (
    <div role="status" aria-label="Loading the graph" className="h-[560px] animate-pulse rounded-md bg-zinc-800/40" />
  ),
});

export function LazyAgentGraph(props: ComponentProps<typeof AgentGraph>) {
  return <Graph {...props} />;
}
