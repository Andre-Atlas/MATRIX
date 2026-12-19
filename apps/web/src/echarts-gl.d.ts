// echarts-gl ships no type declarations. Only the two install entry points the vectors 3D viewer uses
// (vector-projector-3d.tsx) are declared; each is an ECharts extension installer for `echarts.use`.
declare module "echarts-gl/lib/chart/scatter3D/install" {
  export function install(registers: unknown): void;
}

declare module "echarts-gl/lib/component/grid3D/install" {
  export function install(registers: unknown): void;
}
