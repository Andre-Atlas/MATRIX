// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, render } from "@testing-library/react";

const h = vi.hoisted(() => ({
  setOption: vi.fn(),
  live: { alpha: 25, beta: 40, distance: 200 },
  nowebgl: false,
}));

vi.mock("echarts/core", () => ({
  use: () => {},
  init: (el: HTMLElement) => ({
    on: () => {},
    resize: () => {},
    dispose: () => {},
    getOption: () => ({ grid3D: [{ viewControl: { ...h.live } }] }),
    setOption: (opt: unknown, o: unknown) => {
      h.setOption(opt, o);
      if (h.nowebgl) {
        const d = document.createElement("div");
        d.className = "ecgl-nowebgl";
        el.appendChild(d);
      }
    },
  }),
}));
vi.mock("echarts/components", () => ({ TooltipComponent: {} }));
vi.mock("echarts/renderers", () => ({ CanvasRenderer: {} }));
vi.mock("echarts-gl/lib/chart/scatter3D/install", () => ({ install: {} }));
vi.mock("echarts-gl/lib/component/grid3D/install", () => ({ install: {} }));

import VectorProjector3D from "./vector-projector-3d";

const view = { alpha: 25, beta: 40, distance: 200 };
const vc = (call: number) => (h.setOption.mock.calls[call][0] as { grid3D: { viewControl: typeof view } }).grid3D.viewControl;

beforeEach(() => {
  h.setOption.mockClear();
  h.nowebgl = false;
  h.live = { ...view };
  vi.stubGlobal("ResizeObserver", class { observe() {} disconnect() {} });
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("VectorProjector3D", () => {
  it("keeps the mouse-rotated camera when only the selection changes", () => {
    const { rerender } = render(<VectorProjector3D points={[]} view={view} reducedMotion={false} selectedId={null} />);
    h.live = { alpha: 60, beta: 123, distance: 150 };
    rerender(<VectorProjector3D points={[]} view={view} reducedMotion={false} selectedId="p1" />);
    expect(vc(1)).toMatchObject({ alpha: 60, beta: 123, distance: 150 });
  });

  it("applies a new view from the toolbar over the live camera", () => {
    const { rerender } = render(<VectorProjector3D points={[]} view={view} reducedMotion={false} />);
    h.live = { alpha: 60, beta: 123, distance: 150 };
    rerender(<VectorProjector3D points={[]} view={{ ...view, beta: 55 }} reducedMotion={false} />);
    expect(vc(1)).toMatchObject({ alpha: 25, beta: 55, distance: 200 });
  });

  it("calls onError when echarts-gl swallows a WebGL failure and when the context is lost", () => {
    h.nowebgl = true;
    const onError = vi.fn();
    const { getByTestId } = render(<VectorProjector3D points={[]} view={view} reducedMotion={false} onError={onError} />);
    expect(onError).toHaveBeenCalledTimes(1);
    getByTestId("vector-projector-3d").dispatchEvent(new Event("webglcontextlost"));
    expect(onError).toHaveBeenCalledTimes(2);
  });
});
