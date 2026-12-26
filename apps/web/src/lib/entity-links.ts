// Where each kind of record opens. One place, so a screen that mentions a run, a model version or a dataset links to
// it the same way everywhere.
import type { LineageNode } from "./types";

const enc = encodeURIComponent;
const text = (v: unknown) => (typeof v === "string" && v ? v : null);

/** A model version by its own id: the registry screen finds the model it belongs to. */
export const modelVersionHref = (versionId: string) => `/models?version=${enc(versionId)}`;
/** Runs trained on one version of a data file. */
export const runsOnDataHref = (dataVersionId: string) => `/runs?dataset_version=${enc(dataVersionId)}`;
/** Experiments with a variant that runs this registered prompt. */
export const experimentsWithPromptHref = (name: string) => `/experiments?prompt=${enc(name)}`;
/** Calibrations of one judge model: how far its scores can be trusted. */
export const judgeCalibrationHref = (model?: string | null) => (model ? `/judge?model=${enc(model)}` : "/judge");
/** One call in the gateway's request log. */
export const gatewayRequestHref = (requestId: string) => `/gateway?request=${enc(requestId)}`;
/** One task of a sandbox run. */
export const sandboxTaskHref = (runId: string, taskKey?: string | null) =>
  `/sandboxes?run=${enc(runId)}${taskKey ? `&task=${enc(taskKey)}` : ""}`;

/** The screen of a lineage node, or null when it has none or the server does not know the record (an external
 * dataset reference, a deleted run): the graph then shows the id without a link that would end in a 404. */
export function lineageNodeHref(node: Pick<LineageNode, "node_type" | "entity_id" | "metadata">): string | null {
  const { node_type: kind, entity_id: id, metadata } = node;
  if (Object.keys(metadata ?? {}).length === 0) return null;
  switch (kind) {
    case "run":
      return `/runs/${enc(id)}`;
    case "sweep":
      return `/sweeps/${enc(id)}`;
    case "experiment":
      return `/experiments/${enc(id)}`;
    case "model_version":
      return modelVersionHref(id);
    case "dataset":
      return `/datasets/${enc(id)}`;
    case "dataset_commit":
    case "data_version": {
      const dataset = text(metadata.dataset_id);
      return dataset ? `/datasets/${enc(dataset)}` : null;
    }
    case "data_set_version": {
      const name = text(metadata.data_set);
      return name ? `/data-sets/${enc(name)}${metadata.version ? `?version=${enc(String(metadata.version))}` : ""}` : null;
    }
    case "benchmark":
      return "/benchmarks";
    case "safety_scan":
      return "/safety";
    default:
      return null;
  }
}

const KIND_NOUN: Record<string, string> = {
  run: "run",
  sweep: "sweep",
  experiment: "experiment",
  model_version: "model version",
  dataset: "golden dataset",
  dataset_commit: "golden dataset",
  data_version: "golden dataset",
  data_set_version: "data file",
  benchmark: "benchmarks",
  safety_scan: "safety scans",
};
export const nodeNoun = (kind: string) => KIND_NOUN[kind] ?? kind.replaceAll("_", " ");
