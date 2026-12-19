// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { VectorProjector } from "./vector-projector";
import type { VectorCluster, VectorPoint } from "@/lib/types";

afterEach(cleanup);

const pts = [
  { id: "a", type: "query", label: "a", x: 0, y: 0, z: 0, cluster_id: "0", cluster_name: "c" },
  { id: "b", type: "query", label: "b", x: 10, y: 10, z: 0, cluster_id: "0", cluster_name: "c" },
] as unknown as VectorPoint[];

describe("VectorProjector 2D", () => {
  it("has pan buttons as a pointer-free alternative to dragging", () => {
    const { container } = render(<VectorProjector points={pts} clusters={[] as VectorCluster[]} />);
    const group = () => container.querySelector("svg g[transform]")!.getAttribute("transform");
    expect(group()).toContain("translate(0, 0)");
    fireEvent.click(screen.getByRole("button", { name: "Pan left" }));
    expect(group()).toContain("translate(60, 0)");
    fireEvent.click(screen.getByRole("button", { name: "Pan down" }));
    expect(group()).toContain("translate(60, -60)");
  });

  it("pans a point into view when it receives focus while zoomed in", () => {
    const { container } = render(<VectorProjector points={pts} clusters={[] as VectorCluster[]} />);
    for (let i = 0; i < 10; i++) fireEvent.click(screen.getByRole("button", { name: "Zoom in" }));
    const before = container.querySelector("svg g[transform]")!.getAttribute("transform");
    fireEvent.focus(screen.getByRole("button", { name: /query: b/ }));
    expect(container.querySelector("svg g[transform]")!.getAttribute("transform")).not.toBe(before);
  });
});
