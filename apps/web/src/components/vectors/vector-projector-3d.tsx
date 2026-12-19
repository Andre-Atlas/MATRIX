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
    return () => {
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
      c.setOption(build3DOption(points, { reducedMotion, view, selectedId }), { notMerge: true, lazyUpdate: true });
    } catch (err) {
      onError?.(err);
    }
  }, [points, reducedMotion, view, selectedId, onError]);

  // The canvas is hidden from assistive tech; the surrounding figure carries the label, the keyboard camera
  // controls and the data table alternative.
  return <div ref={ref} aria-hidden="true" data-testid="vector-projector-3d" style={{ height, width: "100%" }} />;
}
