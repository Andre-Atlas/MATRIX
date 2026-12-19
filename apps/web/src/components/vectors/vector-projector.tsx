"use client";

import dynamic from "next/dynamic";
import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import type { VectorCluster, VectorPoint, VectorPointType } from "@/lib/types";
import {
  DEFAULT_VIEW_3D,
  POINT_SHAPES,
  filterVectorPoints,
  hasWebGL,
  prefersReducedMotion,
  stepView3D,
  type View3D,
} from "@/lib/vectors";
import { SimulatedBadge } from "@/components/ui";

// echarts-gl (+ claygl) is only fetched when the user switches to 3D on this screen.
const Projector3D = dynamic(() => import("./vector-projector-3d"), {
  ssr: false,
  loading: () => (
    <div role="status" className="flex h-full items-center justify-center text-xs text-zinc-400">
      Loading 3D viewer…
    </div>
  ),
});

interface VectorProjectorProps {
  points: VectorPoint[];
  clusters: VectorCluster[];
  selectedClusterId?: string | null;
  onClusterSelect?: (clusterId: string | null) => void;
  /**
   * Provenance of the projection, exactly as the server sent it (`projection.simulated/engine/embedding`):
   * the server marks hash-embedding (demo) projections as simulated. A missing field reads "—".
   */
  simulated?: boolean;
  engine?: string;
  embedding?: string;
  /** Points in the whole projection (the response may carry fewer, see `limit`). */
  totalPoints?: number;
}

const MAX_TABLE_ROWS = 200;

/** Point marker in the 2D SVG: shape encodes the type (circle / square / diamond), colour reinforces it. */
function PointMark({
  type,
  cx,
  cy,
  r,
  fill,
  stroke,
  strokeWidth,
  filter,
}: {
  type: VectorPointType;
  cx: number;
  cy: number;
  r: number;
  fill: string;
  stroke: string;
  strokeWidth: number;
  filter?: string;
}) {
  if (type === "document") {
    return <rect x={cx - r} y={cy - r} width={r * 2} height={r * 2} fill={fill} stroke={stroke} strokeWidth={strokeWidth} />;
  }
  if (type === "gap") {
    const d = r * 1.3;
    return (
      <polygon
        points={`${cx},${cy - d} ${cx + d},${cy} ${cx},${cy + d} ${cx - d},${cy}`}
        fill={fill}
        stroke={stroke}
        strokeWidth={strokeWidth}
        filter={filter}
      />
    );
  }
  return <circle cx={cx} cy={cy} r={r} fill={fill} stroke={stroke} strokeWidth={strokeWidth} />;
}

/** Legend swatch with the same shape as the marker. */
function ShapeSwatch({ type, className }: { type: VectorPointType; className: string }) {
  const shape = POINT_SHAPES[type].symbol;
  return (
    <svg aria-hidden="true" viewBox="0 0 10 10" className={`h-2.5 w-2.5 ${className}`}>
      {shape === "rect" ? (
        <rect x="1" y="1" width="8" height="8" fill="currentColor" />
      ) : shape === "diamond" ? (
        <polygon points="5,0 10,5 5,10 0,5" fill="currentColor" />
      ) : (
        <circle cx="5" cy="5" r="4.5" fill="currentColor" />
      )}
    </svg>
  );
}

const TYPE_COLORS: Record<VectorPointType, { fill: string; stroke: string; label: string; badge: string }> = {
  query: {
    fill: "#38bdf8", // Blue (Sky 400)
    stroke: "#0284c7",
    label: "Queries",
    badge: "border-sky-800/80 bg-sky-950/60 text-sky-300",
  },
  document: {
    fill: "#34d399", // Green (Emerald 400)
    stroke: "#059669",
    label: "Documents",
    badge: "border-emerald-800/80 bg-emerald-950/60 text-emerald-300",
  },
  gap: {
    fill: "#ef4444", // Red / Amber (Red 500)
    stroke: "#f59e0b",
    label: "Knowledge Gaps",
    badge: "border-red-800/80 bg-red-950/60 text-red-300",
  },
};

export function VectorProjector({
  points,
  clusters,
  selectedClusterId: externalClusterId,
  onClusterSelect,
  simulated,
  engine,
  embedding,
  totalPoints,
}: VectorProjectorProps) {
  const [internalClusterId, setInternalClusterId] = useState<string>("all");
  const [selectedType, setSelectedType] = useState<VectorPointType | "all">("all");
  const [searchQuery, setSearchQuery] = useState("");
  // 2D is the default; 3D (WebGL) is opt-in and unavailable without WebGL.
  const [projectionMode, setProjectionMode] = useState<"2d" | "3d">("2d");
  const [webgl, setWebgl] = useState<boolean | null>(null);
  const [reducedMotion, setReducedMotion] = useState(false);
  const [view3D, setView3D] = useState<View3D>(DEFAULT_VIEW_3D);
  const [error3D, setError3D] = useState<string | null>(null);
  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const [isPanning, setIsPanning] = useState(false);
  const [panStart, setPanStart] = useState({ x: 0, y: 0 });
  const [hoveredPoint, setHoveredPoint] = useState<VectorPoint | null>(null);
  const [activePoint, setActivePoint] = useState<VectorPoint | null>(null);

  const containerRef = useRef<HTMLDivElement>(null);
  const svgMaskId = useId();
  const webglNoteId = useId();

  useEffect(() => {
    setWebgl(hasWebGL());
    setReducedMotion(prefersReducedMotion());
    const mq = typeof window !== "undefined" ? window.matchMedia?.("(prefers-reduced-motion: reduce)") : undefined;
    const onChange = () => setReducedMotion(Boolean(mq?.matches));
    mq?.addEventListener?.("change", onChange);
    return () => mq?.removeEventListener?.("change", onChange);
  }, []);

  const handle3DError = useCallback(() => {
    setError3D("The 3D viewer could not start (WebGL failed). Showing the 2D projection instead.");
    setProjectionMode("2d");
  }, []);

  const selectById = useCallback(
    (id: string) => setActivePoint(points.find((p) => p.id === id) ?? null),
    [points],
  );

  const activeClusterFilter = externalClusterId ?? (internalClusterId === "all" ? undefined : internalClusterId);

  const handleClusterChange = (newClusterId: string) => {
    setInternalClusterId(newClusterId);
    if (onClusterSelect) {
      onClusterSelect(newClusterId === "all" ? null : newClusterId);
    }
  };

  // Filtered points
  const filteredPoints = useMemo(() => {
    return filterVectorPoints(points, {
      clusterId: activeClusterFilter,
      type: selectedType,
      search: searchQuery,
    });
  }, [points, activeClusterFilter, selectedType, searchQuery]);

  // Projected 2D coordinates
  const projectedData = useMemo(() => {
    const rawCoords = points.map((p) => ({ x: p.x, y: p.y }));

    let minX = Infinity,
      maxX = -Infinity,
      minY = Infinity,
      maxY = -Infinity;

    for (const c of rawCoords) {
      if (c.x < minX) minX = c.x;
      if (c.x > maxX) maxX = c.x;
      if (c.y < minY) minY = c.y;
      if (c.y > maxY) maxY = c.y;
    }

    const pad = 40;
    const viewW = 800;
    const viewH = 500;
    const rangeX = maxX - minX || 1;
    const rangeY = maxY - minY || 1;

    const coordsMap = new Map<string, { cx: number; cy: number }>();
    points.forEach((p, i) => {
      const c = rawCoords[i];
      const cx = pad + ((c.x - minX) / rangeX) * (viewW - pad * 2);
      const cy = pad + ((c.y - minY) / rangeY) * (viewH - pad * 2);
      coordsMap.set(p.id, { cx, cy });
    });

    return coordsMap;
  }, [points]);

  // Roving tabindex (Z1-M11): the scatter plot is one Tab stop. The point that holds it moves with the
  // arrow keys (Home/End jump to the ends); Enter or Space inspects it. The data table stays the full list.
  const [focusId, setFocusId] = useState<string | null>(null);
  const pointRefs = useRef(new Map<string, SVGGElement>());
  const navigable = useMemo(
    () => filteredPoints.filter((p) => projectedData.has(p.id)),
    [filteredPoints, projectedData],
  );
  const rovingId = navigable.some((p) => p.id === focusId) ? focusId : (navigable[0]?.id ?? null);
  const moveFocus = (fromId: string, key: string): boolean => {
    const idx = navigable.findIndex((p) => p.id === fromId);
    if (idx < 0) return false;
    const last = navigable.length - 1;
    const next =
      key === "ArrowRight" || key === "ArrowDown"
        ? Math.min(idx + 1, last)
        : key === "ArrowLeft" || key === "ArrowUp"
          ? Math.max(idx - 1, 0)
          : key === "Home"
            ? 0
            : key === "End"
              ? last
              : null;
    if (next === null) return false;
    const id = navigable[next].id;
    setFocusId(id);
    pointRefs.current.get(id)?.focus();
    return true;
  };

  // Point counts for summary
  const queryCount = useMemo(() => points.filter((p) => p.type === "query").length, [points]);
  const docCount = useMemo(() => points.filter((p) => p.type === "document").length, [points]);
  const gapCount = useMemo(() => points.filter((p) => p.type === "gap").length, [points]);

  // Zoom controls
  const handleZoomIn = () => setZoom((z) => Math.min(z + 0.25, 3.5));
  const handleZoomOut = () => setZoom((z) => Math.max(z - 0.25, 0.6));
  const handleReset = () => {
    setZoom(1);
    setPan({ x: 0, y: 0 });
    setView3D(DEFAULT_VIEW_3D);
    setActivePoint(null);
  };

  // Pan handlers
  const handleMouseDown = (e: React.MouseEvent<SVGSVGElement>) => {
    if (e.button !== 0) return;
    setIsPanning(true);
    setPanStart({ x: e.clientX - pan.x, y: e.clientY - pan.y });
  };

  const handleMouseMove = (e: React.MouseEvent<SVGSVGElement>) => {
    if (!isPanning) return;
    setPan({
      x: e.clientX - panStart.x,
      y: e.clientY - panStart.y,
    });
  };

  const handleMouseUp = () => setIsPanning(false);

  return (
    <div className="flex flex-col rounded-lg border border-zinc-800 bg-zinc-900/60 shadow-lg">
      {/* Top Header & Interactive Controls Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-zinc-800 px-4 py-3">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-mono text-xs font-semibold uppercase tracking-wider text-zinc-400">
            Vector Projector
          </span>
          <span className="text-zinc-600">/</span>

          {/* 2D vs 3D Projection Toggle (2D by default; 3D needs WebGL) */}
          <div role="group" aria-label="Projection view" className="inline-flex rounded-md border border-zinc-700/80 bg-zinc-950 p-0.5">
            <button
              type="button"
              aria-pressed={projectionMode === "2d"}
              onClick={() => setProjectionMode("2d")}
              className={`rounded px-2.5 py-1 font-mono text-xs font-medium transition-colors focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400 ${
                projectionMode === "2d" ? "bg-zinc-800 text-zinc-100" : "text-zinc-400 hover:text-zinc-200"
              }`}
            >
              2D
            </button>
            <button
              type="button"
              aria-pressed={projectionMode === "3d"}
              aria-disabled={webgl === false ? true : undefined}
              aria-describedby={webgl === false ? webglNoteId : undefined}
              onClick={() => {
                if (webgl === false) return;
                setError3D(null);
                setProjectionMode("3d");
              }}
              className={`rounded px-2.5 py-1 font-mono text-xs font-medium transition-colors focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400 ${
                projectionMode === "3d"
                  ? "bg-zinc-800 text-zinc-100"
                  : webgl === false
                    ? "cursor-not-allowed text-zinc-500 line-through"
                    : "text-zinc-400 hover:text-zinc-200"
              }`}
            >
              3D
            </button>
          </div>
          {webgl === false && (
            <span id={webglNoteId} className="text-[11px] text-zinc-400">
              3D unavailable: this browser has no WebGL.
            </span>
          )}
          {projectionMode === "3d" && reducedMotion && (
            <span className="text-[11px] text-zinc-400">Reduced motion: camera moves without animation.</span>
          )}
          <span
            className="rounded-sm border border-zinc-700/80 bg-zinc-900 px-1.5 py-0.5 font-mono text-[11px] text-zinc-300"
            title="engine · embedding"
          >
            <span className="sr-only">Engine </span>
            {engine || "—"}
            <span aria-hidden="true"> · </span>
            <span className="sr-only">, embedding </span>
            {embedding || "—"}
          </span>
          {simulated === true && <SimulatedBadge reason="hash embedding, not a real model" />}
          {simulated === undefined && (
            <span className="text-[11px] text-zinc-400">
              Simulated: <span aria-hidden="true">—</span>
              <span className="sr-only">not reported by the server</span>
            </span>
          )}
        </div>

        {/* Right Controls: Filters & Search */}
        <div className="flex flex-wrap items-center gap-2">
          {/* Cluster Filter */}
          <select
            value={activeClusterFilter ?? "all"}
            onChange={(e) => handleClusterChange(e.target.value)}
            aria-label="Filter by cluster"
            className="rounded-sm border border-zinc-700 bg-zinc-950 px-2.5 py-1 text-xs text-zinc-200 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400"
          >
            <option value="all">All Clusters ({clusters.length})</option>
            {clusters.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </select>

          {/* Type Filter */}
          <div className="inline-flex rounded-md border border-zinc-700/80 bg-zinc-950 p-0.5">
            <button
              type="button"
              aria-pressed={selectedType === "all"}
              onClick={() => setSelectedType("all")}
              className={`rounded px-2 py-0.5 font-mono text-[11px] ${
                selectedType === "all" ? "bg-zinc-800 text-zinc-100" : "text-zinc-400 hover:text-zinc-200"
              }`}
            >
              All
            </button>
            <button
              type="button"
              aria-pressed={selectedType === "query"}
              onClick={() => setSelectedType("query")}
              className={`rounded px-2 py-0.5 font-mono text-[11px] ${
                selectedType === "query" ? "bg-sky-950/80 text-sky-300 font-semibold" : "text-zinc-400 hover:text-zinc-200"
              }`}
            >
              Queries
            </button>
            <button
              type="button"
              aria-pressed={selectedType === "document"}
              onClick={() => setSelectedType("document")}
              className={`rounded px-2 py-0.5 font-mono text-[11px] ${
                selectedType === "document"
                  ? "bg-emerald-950/80 text-emerald-300 font-semibold"
                  : "text-zinc-400 hover:text-zinc-200"
              }`}
            >
              Docs
            </button>
            <button
              type="button"
              aria-pressed={selectedType === "gap"}
              onClick={() => setSelectedType("gap")}
              className={`rounded px-2 py-0.5 font-mono text-[11px] ${
                selectedType === "gap" ? "bg-red-950/80 text-red-300 font-semibold" : "text-zinc-400 hover:text-zinc-200"
              }`}
            >
              Gaps
            </button>
          </div>

          {/* Search Input */}
          <input
            type="search"
            aria-label="Search vectors"
            placeholder="Search vectors..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            className="w-36 rounded-sm border border-zinc-700 bg-zinc-950 px-2 py-1 text-xs text-zinc-200 placeholder:text-zinc-400 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400"
          />
        </div>
      </div>

      {error3D && (
        <p role="status" className="border-b border-amber-800/60 bg-amber-950/30 px-4 py-2 text-xs text-amber-200">
          {error3D}
        </p>
      )}

      {/* Main Canvas / SVG Projection Viewport */}
      <div
        ref={containerRef}
        className="relative h-[480px] w-full overflow-hidden bg-zinc-950/90 select-none cursor-grab active:cursor-grabbing"
      >
        {/* Subtle grid background */}
        <div
          aria-hidden
          className="absolute inset-0 bg-[radial-gradient(#27272a_1px,transparent_1px)] bg-size-[24px_24px] opacity-40 pointer-events-none"
        />

        {/* Floating toolbar: zoom/reset in 2D, keyboard camera controls in 3D */}
        {projectionMode === "3d" ? (
          <div
            role="toolbar"
            aria-label="3D camera"
            className="absolute right-3 top-3 z-20 grid grid-cols-3 gap-1 rounded-md border border-zinc-800 bg-zinc-900/90 p-1 shadow-md"
          >
            {(
              [
                ["up", "↑", "Tilt up"],
                ["in", "+", "Zoom in"],
                ["out", "−", "Zoom out"],
                ["left", "←", "Rotate left"],
                ["down", "↓", "Tilt down"],
                ["right", "→", "Rotate right"],
              ] as const
            ).map(([action, glyph, label]) => (
              <button
                key={action}
                type="button"
                aria-label={label}
                title={label}
                onClick={() => setView3D((v) => stepView3D(v, action))}
                className="flex h-7 w-7 items-center justify-center rounded-sm text-zinc-300 hover:bg-zinc-800 hover:text-zinc-100 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400"
              >
                {glyph}
              </button>
            ))}
            <button
              type="button"
              onClick={handleReset}
              aria-label="Reset 3D camera"
              title="Reset camera"
              className="col-span-3 flex h-7 items-center justify-center rounded-sm font-mono text-[10px] text-zinc-400 hover:bg-zinc-800 hover:text-zinc-200 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400"
            >
              reset
            </button>
          </div>
        ) : (
          <div className="absolute right-3 top-3 z-20 flex flex-col gap-1 rounded-md border border-zinc-800 bg-zinc-900/90 p-1 shadow-md">
          <button
            type="button"
            onClick={handleZoomIn}
            title="Zoom In"
            aria-label="Zoom in"
            className="flex h-7 w-7 items-center justify-center rounded-sm text-zinc-300 hover:bg-zinc-800 hover:text-zinc-100 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400"
          >
            +
          </button>
          <button
            type="button"
            onClick={handleZoomOut}
            title="Zoom Out"
            aria-label="Zoom out"
            className="flex h-7 w-7 items-center justify-center rounded-sm text-zinc-300 hover:bg-zinc-800 hover:text-zinc-100 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400"
          >
            −
          </button>
          <button
            type="button"
            onClick={handleReset}
            title="Reset View"
            aria-label="Reset zoom to 1x"
            className="flex h-7 w-7 items-center justify-center rounded-sm font-mono text-[10px] text-zinc-400 hover:bg-zinc-800 hover:text-zinc-200 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400"
          >
            1x
          </button>
        </div>
        )}

        {/* Legend Overlay at bottom-left */}
        <div className="absolute bottom-3 left-3 z-20 flex items-center gap-3 rounded-md border border-zinc-800/90 bg-zinc-900/95 px-3 py-1.5 text-xs shadow-md">
          <div className="flex items-center gap-1.5">
            <ShapeSwatch type="query" className="text-sky-400" />
            <span className="text-zinc-300">Queries ({queryCount})</span>
          </div>
          <div className="flex items-center gap-1.5">
            <ShapeSwatch type="document" className="text-emerald-400" />
            <span className="text-zinc-300">Docs ({docCount})</span>
          </div>
          <div className="flex items-center gap-1.5">
            <ShapeSwatch type="gap" className="text-red-400" />
            <span className="font-medium text-red-300">Gaps ({gapCount})</span>
          </div>
          <span className="text-zinc-600">|</span>
          <span className="font-mono text-[11px] text-zinc-400">
            Visible: {filteredPoints.length}/{points.length}
            {totalPoints != null && totalPoints > points.length ? ` (of ${totalPoints})` : ""}
          </span>
        </div>

        {projectionMode === "3d" ? (
          <div
            className="absolute inset-0"
            role="img"
            aria-label={`3D projection of ${filteredPoints.length} vectors. Use the 3D camera buttons to rotate and zoom, and the data table below to inspect points.`}
          >
            <Projector3D
              points={filteredPoints}
              view={view3D}
              reducedMotion={reducedMotion}
              selectedId={activePoint?.id ?? null}
              onSelect={selectById}
              onError={handle3DError}
            />
          </div>
        ) : (
        <svg
          className="h-full w-full"
          role="group"
          aria-label="Vector embedding projection scatter plot. One Tab stop: arrow keys move between points, Enter inspects; the data table below lists every point."
          viewBox="0 0 800 500"
          preserveAspectRatio="xMidYMid meet"
          onMouseDown={handleMouseDown}
          onMouseMove={handleMouseMove}
          onMouseUp={handleMouseUp}
          onMouseLeave={handleMouseUp}
        >
          <defs>
            <filter id={`glow-${svgMaskId}`} x="-20%" y="-20%" width="140%" height="140%">
              <feGaussianBlur stdDeviation="3" result="blur" />
              <feComposite in="SourceGraphic" in2="blur" operator="over" />
            </filter>
          </defs>

          {/* Group transformed by Zoom & Pan */}
          <g transform={`translate(${pan.x}, ${pan.y}) scale(${zoom})`} style={{ transformOrigin: "400px 250px" }}>
            {/* Cluster Hull Guides / Centroid Badges */}
            {clusters.map((cluster) => {
              const clusterPts = points.filter((p) => p.cluster_id === cluster.id);
              if (!clusterPts.length) return null;

              // Centroid projection
              let avgX = 0,
                avgY = 0;
              let count = 0;
              clusterPts.forEach((p) => {
                const c = projectedData.get(p.id);
                if (c) {
                  avgX += c.cx;
                  avgY += c.cy;
                  count++;
                }
              });

              if (count === 0) return null;
              avgX /= count;
              avgY /= count;

              const isClusterActive = !activeClusterFilter || activeClusterFilter === cluster.id;

              return (
                <g key={cluster.id} opacity={isClusterActive ? 0.85 : 0.25} className="pointer-events-none transition-opacity">
                  {/* Subtle cluster halo */}
                  <ellipse
                    cx={avgX}
                    cy={avgY}
                    rx={75}
                    ry={55}
                    fill="none"
                    stroke="#3f3f46"
                    strokeWidth="1"
                    strokeDasharray="3 3"
                  />
                  <text
                    x={avgX}
                    y={avgY - 60}
                    textAnchor="middle"
                    fill="#a1a1aa"
                    fontSize="11"
                    fontFamily="monospace"
                    className="font-medium"
                  >
                    {cluster.name}
                  </text>
                </g>
              );
            })}

            {/* Connecting lines for Knowledge Gaps to nearest document */}
            {filteredPoints
              .filter((p) => p.type === "gap")
              .map((gapPoint) => {
                const gapCoord = projectedData.get(gapPoint.id);
                if (!gapCoord) return null;

                // Find nearest document in the same cluster
                const docsInCluster = points.filter(
                  (p) => p.type === "document" && p.cluster_id === gapPoint.cluster_id,
                );
                if (!docsInCluster.length) return null;

                const nearestDoc = docsInCluster[0];
                const docCoord = projectedData.get(nearestDoc.id);
                if (!docCoord) return null;

                return (
                  <line
                    key={`line-${gapPoint.id}`}
                    x1={gapCoord.cx}
                    y1={gapCoord.cy}
                    x2={docCoord.cx}
                    y2={docCoord.cy}
                    stroke="#ef4444"
                    strokeWidth="1.2"
                    strokeDasharray="4 4"
                    opacity="0.45"
                  />
                );
              })}

            {/* Render Vector Points */}
            {filteredPoints.map((point) => {
              const coord = projectedData.get(point.id);
              if (!coord) return null;

              const isGap = point.type === "gap";
              const isQuery = point.type === "query";
              const isSelected = activePoint?.id === point.id;
              const isHovered = hoveredPoint?.id === point.id;
              const style = TYPE_COLORS[point.type];

              const radius = isSelected ? 8 : isHovered ? 7 : isGap ? 6 : isQuery ? 4.5 : 5;

              return (
                <g
                  key={point.id}
                  ref={(el) => {
                    if (el) pointRefs.current.set(point.id, el);
                    else pointRefs.current.delete(point.id);
                  }}
                  tabIndex={point.id === rovingId ? 0 : -1}
                  role="button"
                  aria-label={`${point.type}: ${point.label}${point.cluster_name ? ` (${point.cluster_name})` : ""}`}
                  className="cursor-pointer transition-transform focus:outline-hidden"
                  onFocus={() => {
                    setFocusId(point.id);
                    setHoveredPoint(point);
                  }}
                  onBlur={() => setHoveredPoint(null)}
                  onMouseEnter={() => setHoveredPoint(point)}
                  onMouseLeave={() => setHoveredPoint(null)}
                  onClick={(e) => {
                    e.stopPropagation();
                    setActivePoint(point);
                  }}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" || e.key === " ") {
                      e.preventDefault();
                      e.stopPropagation();
                      setActivePoint(point);
                    } else if (moveFocus(point.id, e.key)) {
                      e.preventDefault();
                      e.stopPropagation();
                    }
                  }}
                >
                  {/* Outer pulse aura for Knowledge Gaps */}
                  {isGap && (
                    <circle
                      cx={coord.cx}
                      cy={coord.cy}
                      r={radius + 6}
                      fill="none"
                      stroke="#ef4444"
                      strokeWidth="1.5"
                      opacity="0.5"
                      className="animate-ping motion-reduce:animate-none"
                    />
                  )}

                  {/* Highlight ring if active or hovered */}
                  {(isSelected || isHovered) && (
                    <circle
                      cx={coord.cx}
                      cy={coord.cy}
                      r={radius + 4}
                      fill="none"
                      stroke="#ffffff"
                      strokeWidth="1.5"
                      opacity="0.8"
                    />
                  )}

                  {/* Main Point Circle */}
                  <PointMark
                    type={point.type}
                    cx={coord.cx}
                    cy={coord.cy}
                    r={radius}
                    fill={style.fill}
                    stroke={style.stroke}
                    strokeWidth={isSelected ? 2.5 : 1.5}
                    filter={isGap ? `url(#glow-${svgMaskId})` : undefined}
                  />
                </g>
              );
            })}
          </g>
        </svg>
        )}

        {/* Hover Tooltip Overlay */}
        {hoveredPoint && (
          <div
            className="pointer-events-none absolute left-4 top-4 z-30 max-w-sm rounded-md border border-zinc-700 bg-zinc-900/95 p-2.5 shadow-xl backdrop-blur-sm"
            style={{ pointerEvents: "none" }}
          >
            <div className="flex items-center gap-2">
              <span
                className={`rounded border px-1.5 py-0.5 font-mono text-[10px] font-semibold uppercase tracking-wider ${
                  TYPE_COLORS[hoveredPoint.type].badge
                }`}
              >
                {hoveredPoint.type}
              </span>
              <span className="font-mono text-xs font-medium text-zinc-200">
                {hoveredPoint.cluster_name ?? hoveredPoint.cluster_id}
              </span>
              {hoveredPoint.score !== undefined && (
                <span className="ml-auto font-mono text-xs tabular-nums text-emerald-400">
                  score: {hoveredPoint.score.toFixed(2)}
                </span>
              )}
            </div>
            <div className="mt-1.5 text-xs font-medium text-zinc-100">{hoveredPoint.label}</div>
            {hoveredPoint.preview && (
              <div className="mt-1 line-clamp-2 text-[11px] leading-relaxed text-zinc-400">
                {hoveredPoint.preview}
              </div>
            )}
          </div>
        )}
      </div>

      {/* Selected Point Inspector Drawer */}
      {activePoint && (
        <div className="border-t border-zinc-800 bg-zinc-950/90 px-4 py-3">
          <div className="flex items-start justify-between gap-3">
            <div>
              <div className="flex items-center gap-2">
                <span
                  className={`rounded border px-1.5 py-0.5 font-mono text-[10px] font-semibold uppercase ${
                    TYPE_COLORS[activePoint.type].badge
                  }`}
                >
                  {activePoint.type}
                </span>
                <span className="text-xs font-semibold text-zinc-100">{activePoint.label}</span>
                <span className="text-xs text-zinc-400">•</span>
                <span className="text-xs text-zinc-400">{activePoint.cluster_name}</span>
              </div>
              {activePoint.preview && (
                <p className="mt-1.5 max-w-3xl text-xs leading-relaxed text-zinc-300">
                  {activePoint.preview}
                </p>
              )}
              <div className="mt-2 flex flex-wrap items-center gap-4 text-xs text-zinc-400">
                <span>
                  ID: <code className="font-mono text-zinc-400">{activePoint.id}</code>
                </span>
                {activePoint.trace_id && (
                  <span>
                    Trace: <code className="font-mono text-emerald-400">{activePoint.trace_id}</code>
                  </span>
                )}
                {activePoint.document_id && (
                  <span>
                    Doc: <code className="font-mono text-emerald-400">{activePoint.document_id}</code>
                  </span>
                )}
                {activePoint.score !== undefined && (
                  <span>
                    Score:{" "}
                    <span className="font-mono font-medium text-zinc-200">
                      {activePoint.score.toFixed(3)}
                    </span>
                  </span>
                )}
                <span>
                  Coord:{" "}
                  <span className="font-mono text-zinc-400">
                    ({activePoint.x}, {activePoint.y}
                    {activePoint.z !== undefined ? `, ${activePoint.z}` : ""})
                  </span>
                </span>
              </div>
            </div>
            <button
              type="button"
              onClick={() => setActivePoint(null)}
              className="rounded-sm p-1 text-zinc-400 hover:bg-zinc-800 hover:text-zinc-200"
              aria-label="Close details"
            >
              ✕
            </button>
          </div>
        </div>
      )}

      {/* Accessible alternative: every visible point as a table (2D and 3D alike) */}
      <details className="border-t border-zinc-800 px-4 py-2 text-xs text-zinc-400">
        <summary className="cursor-pointer select-none py-1 hover:text-zinc-200 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400">
          Data table ({filteredPoints.length} points)
        </summary>
        {filteredPoints.length === 0 ? (
          <p className="py-2">No points match the current filters.</p>
        ) : (
          <div className="mt-1 max-h-72 overflow-auto" tabIndex={0} role="region" aria-label="Projected points table">
            {filteredPoints.length > MAX_TABLE_ROWS && (
              <p className="mb-1">
                Showing the first {MAX_TABLE_ROWS} of {filteredPoints.length} points; narrow the list with the filters or search.
              </p>
            )}
            <table className="w-full font-mono tabular-nums">
              <caption className="sr-only">
                Projected vectors{simulated ? " (simulated projection)" : ""}: type, label, cluster and coordinates
              </caption>
              <thead>
                <tr>
                  {["Type", "Label", "Cluster", "x", "y", "z", "Score", ""].map((c, i) => (
                    <th key={i} scope="col" className="sticky top-0 bg-zinc-900 px-2 py-1 text-left font-medium text-zinc-400">
                      {c || <span className="sr-only">Action</span>}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {filteredPoints.slice(0, MAX_TABLE_ROWS).map((p) => (
                  <tr key={p.id} className={`border-t border-zinc-800/60 ${activePoint?.id === p.id ? "bg-zinc-800/60" : ""}`}>
                    <td className="px-2 py-0.5 text-zinc-300">{p.type}</td>
                    <th scope="row" className="max-w-[16rem] truncate px-2 py-0.5 text-left font-normal text-zinc-200" title={p.label}>
                      {p.label}
                    </th>
                    <td className="px-2 py-0.5 text-zinc-300">{p.cluster_name ?? p.cluster_id}</td>
                    <td className="px-2 py-0.5 text-zinc-300">{p.x.toFixed(3)}</td>
                    <td className="px-2 py-0.5 text-zinc-300">{p.y.toFixed(3)}</td>
                    <td className="px-2 py-0.5 text-zinc-300">{p.z != null ? p.z.toFixed(3) : "—"}</td>
                    <td className="px-2 py-0.5 text-zinc-300">{p.score != null ? p.score.toFixed(2) : "—"}</td>
                    <td className="px-2 py-0.5">
                      <button
                        type="button"
                        onClick={() => setActivePoint(p)}
                        aria-label={`Inspect ${p.type} ${p.label}`}
                        className="rounded-sm px-1.5 py-0.5 font-sans text-[11px] text-sky-300 hover:bg-zinc-800 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400"
                      >
                        Inspect
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </details>
    </div>
  );
}
