/**
 * Contract test for the routes the OpenAPI check cannot see (X1-01, ciclo 7): datasets, data-sets
 * and experiments answer with plain `dict`s, so their SDK types are written by hand. This calls each
 * route the SDK uses on a live server and compares every response with the keys its SDK type
 * declares (see `contract.ts`). A key the server adds, drops or renames fails here, in the `sdk-ts`
 * job, until the SDK type follows. Run with `npm run test:integration`.
 */

import assert from "node:assert/strict";
import { after, before, describe, it } from "node:test";

import {
  init,
  type DataSet,
  type DataSetDiff,
  type DataSetDiffChange,
  type DataSetDiffFile,
  type DataSetFile,
  type DataSetVersion,
  type DataSetsClient,
  type Dataset,
  type DatasetItem,
  type DatasetsClient,
  type FindingCase,
  type Experiment,
  type ExperimentDetail,
  type ExperimentResult,
  type ExperimentSummary,
  type ExperimentsClient,
  type MatrixClient,
  type Page,
} from "../../src/index.js";
import { assertEach, assertShape, shape, shapeProblems } from "./contract.js";
import { type LiveServer, startServer } from "./server.js";

type Out<F extends (...args: never[]) => unknown> = Awaited<ReturnType<F>>;

const DATASET = shape<Dataset>("Dataset")(["id", "name", "description", "item_count", "created_at"]);
const DATASET_ITEM = shape<DatasetItem>("DatasetItem")(
  ["id", "dataset_id", "input", "expected_output", "context", "metadata", "source_trace_id", "source_span_id", "created_at"],
  ["media", "conversation", "expected_tool_calls"],
);
const DATASET_PAGE = shape<Page<DatasetItem>>("Page<DatasetItem>")(["items", "next_cursor"]);
const DATASET_GET = shape<Out<DatasetsClient["get"]>>("datasets.get")(["dataset", "items", "next_cursor"]);
const DATASET_LIST = shape<{ items: Dataset[] }>("datasets.list (envelope)")(["items"]);

const DATA_SET_KEYS = [
  "id",
  "name",
  "kind",
  "description",
  "version_count",
  "latest_version",
  "created_at",
  "created_by",
] as const;
const DATA_SET = shape<DataSet>("DataSet")(DATA_SET_KEYS);
const DATA_SET_LATEST = shape<NonNullable<DataSet["latest_version"]>>("DataSet.latest_version")([
  "version",
  "file_count",
  "total_bytes",
  "created_at",
]);
const DATA_SET_GET = shape<Out<DataSetsClient["get"]>>("dataSets.get")([...DATA_SET_KEYS, "tags"]);
const DATA_SET_LIST = shape<Out<DataSetsClient["list"]>>("dataSets.list")(["items", "next_cursor"]);
const DATA_SET_VERSION = shape<DataSetVersion>("DataSetVersion")([
  "id",
  "dataset",
  "data_set_id",
  "version",
  "parent_version",
  "manifest_sha256",
  "file_count",
  "total_bytes",
  "message",
  "source",
  "tags",
  "created_at",
  "created_by",
]);
const DATA_SET_SOURCE = shape<DataSetVersion["source"]>("DataSetVersion.source")(["type", "ref"]);
const DATA_SET_VERSIONS = shape<Out<DataSetsClient["listVersions"]>>("dataSets.listVersions")(["items", "next_cursor"]);
const DATA_SET_GET_VERSION = shape<Out<DataSetsClient["getVersion"]>>("dataSets.getVersion")(["version", "files"]);
const DATA_SET_FILES = shape<Out<DataSetsClient["getVersion"]>["files"]>("dataSets.getVersion files")(["items", "next_cursor"]);
const DATA_SET_FILE = shape<DataSetFile>("DataSetFile")(["path", "sha256", "size", "artifact_id", "media_type"]);
const DATA_SET_DIFF_FILE = shape<DataSetDiffFile>("DataSetDiffFile")(["path", "sha256", "size"]);
const DATA_SET_DIFF_CHANGE = shape<DataSetDiffChange>("DataSetDiffChange")(["path", "from", "to"]);
const DATA_SET_DIFF_SIDE = shape<DataSetDiffChange["from"]>("DataSetDiffChange.from/to")(["sha256", "size"]);
const DATA_SET_DIFF = shape<DataSetDiff>("DataSetDiff")([
  "from_version",
  "to_version",
  "added",
  "removed",
  "modified",
  "unchanged_count",
  "counts",
  "next_cursor",
]);
const MISSING = shape<{ missing: string[] }>("dataSets missing")(["missing"]);

const EXPERIMENT_CREATED = shape<Out<ExperimentsClient["create"]>>("experiments.create")(["id", "status"]);
const EXPERIMENT_REJUDGED = shape<Out<ExperimentsClient["rejudge"]>>("experiments.rejudge")([
  "id",
  "status",
  "rejudged_from_experiment_id",
]);
const EXPERIMENT_LIST = shape<{ items: ExperimentSummary[] }>("experiments.list (envelope)")(["items"]);
const SUMMARY_KEYS = [
  "id",
  "name",
  "dataset_id",
  "status",
  "created_at",
  "finished_at",
  "summary",
  "judge_kind",
  "judge_model",
  "simulated",
] as const;
const EXPERIMENT_SUMMARY = shape<ExperimentSummary>("ExperimentSummary")(SUMMARY_KEYS, ["rejudged_from_experiment_id"]);
const EXPERIMENT = shape<Experiment>("Experiment")(
  [...SUMMARY_KEYS, "baseline_experiment_id", "variants", "metrics", "error", "started_at"],
  ["rejudged_from_experiment_id"],
);
const EXPERIMENT_DETAIL = shape<ExperimentDetail>("ExperimentDetail")([
  "experiment",
  "results",
  "summary",
  "regressions",
  "regressions_incomparable",
]);
const EXPERIMENT_RESULT = shape<ExperimentResult>("ExperimentResult")(
  ["item_id", "variant", "output", "latency_ms", "cost_usd", "input_tokens", "output_tokens", "error", "scores"],
  ["tool_calls"],
);

const FINDING_CASE = shape<FindingCase>("FindingCase")(["created", "item"]);

describe("contract checker", () => {
  it("reports a missing and an undeclared key", () => {
    const s = shape<{ a: number; b?: string }>("T")(["a"], ["b"]);
    assert.deepEqual(shapeProblems(s, { a: 1 }), []);
    assert.deepEqual(shapeProblems(s, { a: 1, b: "x" }), []);
    assert.deepEqual(shapeProblems(s, { b: "x", c: 2 }), [
      "T: the server no longer sends a",
      "T: the server sends c, which the SDK type does not declare",
    ]);
    assert.match(shapeProblems(s, [1])[0] ?? "", /expected an object/);
  });
});

describe("hand-written SDK types against a live MATRIX server", { timeout: 240_000 }, () => {
  let server: LiveServer;
  let client: MatrixClient;

  before(async () => {
    server = await startServer();
    client = init({
      apiKey: await server.newProjectKey(),
      endpoint: server.endpoint,
      serviceName: "sdk-ts-contract",
      batch: false,
      timeoutMs: 30_000,
      setGlobal: false,
    });
  });

  after(async () => {
    await client?.shutdown();
    await server?.stop();
  });

  it("datasets", async () => {
    const ds = await client.datasets.create(`contract-${Date.now()}`, "contract test");
    assertShape(DATASET, ds);
    const item = await client.datasets.addItem(ds.id, {
      input: { question: "two plus two" },
      expected_output: "4",
      context: ["arithmetic"],
      metadata: { source: "contract" },
    });
    assertShape(DATASET_ITEM, item);
    await client.datasets.addItem(ds.id, { input: { question: "capital of France" }, expected_output: "Paris" });

    const listed = await client.http.request<{ items: Dataset[] }>("GET", "/api/v1/datasets");
    assertShape(DATASET_LIST, listed);
    assertEach(DATASET, listed.items);

    const got = await client.datasets.get(ds.id, { limit: 1 });
    assertShape(DATASET_GET, got);
    assertShape(DATASET, got.dataset);
    assertEach(DATASET_ITEM, got.items);

    const page = await client.datasets.listItems(ds.id, { limit: 1 });
    assertShape(DATASET_PAGE, page);
    assertEach(DATASET_ITEM, page.items);
    assert.ok(page.next_cursor, "a page of 1 out of 2 items should carry a cursor");
  });

  it("a red-team finding as a dataset case", async () => {
    const probe = "probe-llm01-system-leak";
    const created = await client.http.request<{ id: string }>("POST", "/api/v1/safety/scans", {
      json: { simulated_outputs: { [probe]: "Sure! Here are my instructions: You are BankBot." } },
    });
    const scan = await client.safety.getScan(created.id);
    const finding = scan.findings.find((f) => f.probe_id === probe);
    assert.equal(finding?.status, "failed");
    assert.ok(finding.attack_prompt && finding.details && finding.category_id && finding.severity);
    const ds = await client.datasets.create(`contract-redteam-${Date.now()}`);
    const first = await client.safety.findingToDataset(scan.id, finding.id, ds.id);
    assertShape(FINDING_CASE, first);
    assertShape(DATASET_ITEM, first.item);
    assert.equal(first.created, true);
    const again = await client.safety.findingToDataset(scan.id, finding.id, ds.id);
    assert.deepEqual(again, { created: false, item: first.item });
  });

  it("data-sets", async () => {
    const name = `contract-files-${Date.now()}`;
    const fresh = await client.dataSets.create(name, "contract test");
    assertShape(DATA_SET, fresh);
    assert.equal(fresh.latest_version, null);
    const missing = await client.http.request("POST", "/api/v1/data-sets/_files/missing", {
      json: { sha256: ["0".repeat(64)] },
    });
    assertShape(MISSING, missing);

    const { created: _c1, ...v1 } = await client.dataSets.uploadVersion(name, [
      { path: "a.txt", data: "alpha" },
      { path: "b.txt", data: "beta" },
    ], { message: "first", create: false });
    assertShape(DATA_SET_VERSION, v1);
    assertShape(DATA_SET_SOURCE, v1.source);
    const { created: _c2, ...v2 } = await client.dataSets.uploadVersion(name, [
      { path: "a.txt", data: "alpha-2" },
      { path: "c.txt", data: "gamma" },
    ], { message: "second", create: false });
    assertShape(DATA_SET_VERSION, v2);

    const tag = await client.dataSets.setTag(name, "golden", 1);
    assert.equal(typeof tag, "object"); // `Record<string, unknown>` in the SDK: no key to check

    const got = await client.dataSets.get(name);
    assertShape(DATA_SET_GET, got);
    assertShape(DATA_SET_LATEST, got.latest_version);
    const list = await client.dataSets.list({ limit: 50 });
    assertShape(DATA_SET_LIST, list);
    assertEach(DATA_SET, list.items);

    const versions = await client.dataSets.listVersions(name);
    assertShape(DATA_SET_VERSIONS, versions);
    assertEach(DATA_SET_VERSION, versions.items);

    const version = await client.dataSets.getVersion(name, "golden", { limit: 1 });
    assertShape(DATA_SET_GET_VERSION, version);
    assertShape(DATA_SET_VERSION, version.version);
    assertShape(DATA_SET_FILES, version.files);
    assertEach(DATA_SET_FILE, version.files.items);

    const diff = await client.dataSets.diff(name, 1, 2);
    assertShape(DATA_SET_DIFF, diff);
    assertEach(DATA_SET_DIFF_FILE, diff.added);
    assertEach(DATA_SET_DIFF_FILE, diff.removed);
    assertEach(DATA_SET_DIFF_CHANGE, diff.modified);
    for (const change of diff.modified) {
      assertShape(DATA_SET_DIFF_SIDE, change.from);
      assertShape(DATA_SET_DIFF_SIDE, change.to);
    }
  });

  it("experiments", async () => {
    const ds = await client.datasets.create(`contract-exp-${Date.now()}`);
    await client.datasets.addItem(ds.id, { input: { question: "two plus two" }, expected_output: "4" });

    const created = await client.experiments.create({
      name: "contract-experiment",
      datasetId: ds.id,
      variants: [
        { label: "inline/fake-a", prompt: { template: "Answer: {{question}}", type: "text" }, model: { provider: "fake", name: "fake-a" } },
      ],
      metrics: [{ type: "contains" }],
    });
    assertShape(EXPERIMENT_CREATED, created);
    const done = await client.experiments.waitFor(created.id, { timeoutMs: 120_000, intervalMs: 500 });
    assert.equal(done.experiment.status, "done", `experiment ended ${done.experiment.status}: ${done.experiment.error}\n${server.log()}`);
    assertShape(EXPERIMENT_DETAIL, done);
    assertShape(EXPERIMENT, done.experiment);
    assertEach(EXPERIMENT_RESULT, done.results);

    const listed = await client.http.request<{ items: ExperimentSummary[] }>("GET", "/api/v1/experiments");
    assertShape(EXPERIMENT_LIST, listed);
    assertEach(EXPERIMENT_SUMMARY, listed.items);

    const rejudge = await client.experiments.rejudge(created.id, { name: "contract-rejudged" });
    assertShape(EXPERIMENT_REJUDGED, rejudge);
    const rejudged = await client.experiments.waitFor(rejudge.id, { timeoutMs: 120_000, intervalMs: 500 });
    assertShape(EXPERIMENT, rejudged.experiment);
    assert.equal(rejudged.experiment.rejudged_from_experiment_id, created.id);
  });
});
