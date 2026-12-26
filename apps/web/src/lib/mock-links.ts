// Mock mode keeps two stores of runs with ids of their own (`mock-runs`, `mock-mlops`); the server has one table. This
// makes a run named by the model registry open at /runs/:id too, and gives every run its one-hop lineage.
import { ApiError } from "./api-error";
import { dataSetVersionName } from "./mock-data-sets";
import { mockTrainingRun } from "./mock-mlops";
import { runsGet } from "./mock-runs";
import type { Run } from "./runs/types";
import type { LineageEdge, LineageGraph, LineageNode, TrainingRun } from "./types";

type Params = Record<string, string | number | undefined>;

/** The two sweep stores name the same sweeps differently; /sweeps/:id reads the second. */
const SWEEP: Record<string, string> = { "sweep-bayes-01": "swp-tpe-01", "sweep-grid-02": "swp-grid-02" };
const STATUS: Record<string, Run["status"]> = { running: "running", queued: "running", completed: "finished", stopped_early: "finished", failed: "failed" };

function plainRun(id: string): Run | null {
  try {
    return (runsGet(`/api/v1/runs/${id}`, {}) ?? null) as Run | null;
  } catch (e) {
    if (e instanceof ApiError && e.status === 404) return null;
    throw e;
  }
}

function asRun(r: TrainingRun): Run {
  return {
    id: r.id,
    name: r.name,
    status: STATUS[r.status] ?? "killed",
    group: null,
    tags: r.tags,
    params: r.hyperparams,
    git: null,
    env: null,
    summary: r.summary_metrics,
    dataset_version_id: r.dataset_id,
    sweep_id: r.sweep_id && (SWEEP[r.sweep_id] ?? r.sweep_id),
    parent_run_id: r.parent_run_id,
    created_by: null,
    started_at: r.started_at ?? r.created_at,
    ended_at: r.finished_at,
    heartbeat_at: r.last_heartbeat_at,
    error: r.error,
  };
}

function runLineage(run: Run): LineageGraph {
  const root: LineageNode = { id: `run:${run.id}`, node_type: "run", entity_id: run.id, label: run.name, metadata: { status: run.status } };
  const nodes = [root];
  const edges: LineageEdge[] = [];
  const add = (node: LineageNode, relation: string, up: boolean) => {
    nodes.push(node);
    const [source, target] = up ? [node, root] : [root, node];
    edges.push({
      id: `${source.id}->${target.id}:${relation}`,
      source: source.id,
      target: target.id,
      source_type: source.node_type,
      source_id: source.entity_id,
      target_type: target.node_type,
      target_id: target.entity_id,
      relation,
      metadata: {},
    });
  };
  if (run.dataset_version_id) {
    const id = run.dataset_version_id;
    const file = dataSetVersionName(id);
    add(
      file
        ? { id: `data_set_version:${id}`, node_type: "data_set_version", entity_id: id, label: `${file.name} v${file.version}`, metadata: { data_set: file.name, version: file.version } }
        : { id: `dataset:${id}`, node_type: "dataset", entity_id: id, label: `dataset:${id}`, metadata: {} },
      "trained_on",
      true,
    );
  }
  return { root: root.id, direction: "both", depth: 1, truncated: false, nodes, edges };
}

export function linkedGet(path: string, params: Params): unknown {
  if (path === "/api/v1/lineage") {
    const id = /^run:(.+)$/.exec(String(params.node ?? ""))?.[1];
    const run = id ? plainRun(id) : null;
    return run ? runLineage(run) : undefined;
  }
  if (/^\/api\/v1\/runs\/(compare|reports)$/.test(path)) return undefined; // about several runs, not a run's id
  const m = /^\/api\/v1\/runs\/([^/]+)(?:\/(metric-keys|metrics|artifacts|reports))?$/.exec(path);
  if (!m || plainRun(m[1])) return undefined;
  const run = mockTrainingRun(m[1]);
  if (!run) return undefined;
  if (m[2] === "metric-keys") return { keys: [] };
  if (m[2] === "metrics") return { series: {}, downsampled: false };
  if (m[2]) return { items: [] };
  return asRun(run);
}
