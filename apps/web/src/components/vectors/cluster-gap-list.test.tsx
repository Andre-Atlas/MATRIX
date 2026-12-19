// @vitest-environment jsdom
import { afterEach, describe, expect, it } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { ClusterGapList } from "./cluster-gap-list";
import type { VectorCluster } from "@/lib/types";

afterEach(cleanup);

describe("ClusterGapList", () => {
  it("shows 'sem dados' instead of a made-up percentage when the cluster has no confidence", () => {
    const cluster = {
      id: "0", name: "Billing", confidence_rate: null, point_count: 1, document_count: 1, query_count: 0,
      gap_count: 0, centroid: [0, 0, 0], health_status: "healthy", keywords: [], top_keywords: [],
    } as unknown as VectorCluster;
    const { container } = render(<ClusterGapList clusters={[cluster]} gaps={[]} />);
    expect(screen.getByText("sem dados")).toBeTruthy();
    expect(container.textContent).not.toMatch(/88%|NaN/);
  });
});
