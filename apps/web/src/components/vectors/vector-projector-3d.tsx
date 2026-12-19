"use client";

// 3D projection viewer (echarts-gl). Loaded only on the vectors screen, through next/dynamic from
// vector-projector.tsx, so echarts-gl and claygl stay out of every other bundle. Only scatter3D and
// grid3D are registered (deep imports, not the echarts-gl barrel).
import { useEffect, useRef } from "react";
import * as echarts from "echarts/core";
import { TooltipComponent } from "echarts/components";
import { CanvasRenderer } from "echarts/renderers";
import { install as Scatter3DChart } from "echarts-gl/lib/chart/scatter3D/install";
import { install as Grid3DComponent } from "echarts-gl/lib/component/grid3D/install";
import type { VectorPoint } from "@/lib/types";
import { build3DOption, type View3D } from "@/lib/vectors";

echarts.use([Scatter3DChart, Grid3DComponent, TooltipComponent, CanvasRenderer]);

export type VectorProjector3DProps = {
  points: VectorPoint[];
  view: View3D;
  reducedMotion: boolean;
  selectedId?: string | null;
  onSelect?: (id: string) => void;
  /** Called when the WebGL context could not be created; the parent falls back to 2D. */
  onError?: (err: unknown) => void;
  height?: number;
};

/** Camera currently shown by the chart (after mouse drags), falling back to `fallback`. */
function liveCamera(c: echarts.ECharts, fallback: View3D): View3D {
  try {
    const opt = c.getOption() as { grid3D?: Array<{ viewControl?: Partial<View3D> }> } | undefined;
    const vc = opt?.grid3D?.[0]?.viewControl;
    if (vc && typeof vc.alpha === "number" && typeof vc.beta === "number" && typeof vc.distance === "number") {
      return { ...fallback, alpha: vc.alpha, beta: vc.beta, distance: vc.distance };
    }
  } catch {
    /* no option yet */
  }
  return fallback;
}

export default function VectorProjector3D({
  points,
  view,
  reducedMotion,
  selectedId,
  onSelect,
  onError,
  height = 480,
}: VectorProjector3DProps) {
  const ref = useRef<HTMLDivElement>(null);
  const chart = useRef<echarts.ECharts | null>(null);
  const onSelectRef = useRef(onSelect);
  onSelectRef.current = onSelect;
  const onErrorRef = useRef(onError);
  onErrorRef.current = onError;
  // The `view` object last pushed to the chart: while it is unchanged, the camera belongs to the mouse.
  const appliedView = useRef<View3D | null>(null);

  useEffect(() => {
    if (!ref.current) return;
    let c: echarts.ECharts;
    try {
      c = echarts.init(ref.current, undefined, { renderer: "canvas" });
    } catch (err) {
      onError?.(err);
      return;
    }
    chart.current = c;
    c.on("click", (params) => {
      const data = params.data as { id?: string } | undefined;
      if (data?.id) onSelectRef.current?.(data.id);
    });
    const ro = new ResizeObserver(() => c.resize());
    ro.observe(ref.current);
    // A lost GL context never reaches setOption's try/catch: listen for it on the container (capture,
    // because the event does not bubble).
    const host = ref.current;
    const onLost = () => onErrorRef.current?.(new Error("webglcontextlost"));
    host.addEventListener("webglcontextlost", onLost, true);
    host.addEventListener("webglcontextcreationerror", onLost, true);
    return () => {
      host.removeEventListener("webglcontextlost", onLost, true);
      host.removeEventListener("webglcontextcreationerror", onLost, true);
      ro.disconnect();
      c.dispose();
      chart.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    const c = chart.current;
    if (!c) return;
    try {
      // Only the toolbar changes `view`; a click or a filter must not undo a mouse rotation, so in that case
      // the live camera is read back from the chart and fed into the new option.
      const effective = appliedView.current === view ? liveCamera(c, view) : view;
      appliedView.current = view;
      c.setOption(build3DOption(points, { reducedMotion, view: effective, selectedId }), { notMerge: true });
      // echarts-gl swallows a failed GL context and draws its own English message instead of throwing.
      const noGl = () => ref.current?.querySelector(".ecgl-nowebgl");
      if (noGl()) {
        onErrorRef.current?.(new Error("WebGL indisponível"));
      }
    } catch (err) {
      onErrorRef.current?.(err);
    }
  }, [points, reducedMotion, view, selectedId]);

  // The canvas is hidden from assistive tech; the surrounding figure carries the label, the keyboard camera
  // controls and the data table alternative.
  return <div ref={ref} aria-hidden="true" data-testid="vector-projector-3d" style={{ height, width: "100%" }} />;
}
