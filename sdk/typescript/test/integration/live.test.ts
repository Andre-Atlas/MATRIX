/**
 * The SDK against a real server (criterion of X1): a trace sent over OTLP shows up in the API,
 * a prompt is read back, an experiment is created and run by the worker, a file data-set
 * round-trips. Run with `npm run test:integration`; it fails, never skips, without the server.
 */

import assert from "node:assert/strict";
import { after, before, describe, it } from "node:test";

import {
  MatrixApiError,
  currentTraceId,
  init,
  traceChain,
  traceLlm,
  withSession,
  type MatrixClient,
} from "../../src/index.js";
import { type LiveServer, startServer } from "./server.js";

describe("SDK against a live MATRIX server", { timeout: 240_000 }, () => {
  let server: LiveServer;
  let client: MatrixClient;

  before(async () => {
    server = await startServer();
    client = init({
      apiKey: await server.newProjectKey(),
      endpoint: server.endpoint,
      serviceName: "sdk-ts-live",
      batch: false,
      timeoutMs: 30_000,
    });
  });

  after(async () => {
    await client?.shutdown();
    await server?.stop();
  });

  it("refuses a wrong key with 401", async () => {
    const bad = init({ apiKey: "mx_not_a_key", endpoint: server.endpoint, setGlobal: false });
    try {
      await assert.rejects(bad.prompts.list(), (err: unknown) => err instanceof MatrixApiError && err.status === 401);
    } finally {
      await bad.shutdown();
    }
  });

  it("sends a trace over OTLP that the API then shows, and scores it", async () => {
    let traceId = "";
    await withSession("sess-live", "user-live", () =>
      traceChain("live-pipeline", async (chain) => {
        chain.setInput({ question: "2+2?" });
        traceId = currentTraceId() ?? "";
        await traceLlm(
          "live-answer",
          "fake-model",
          async (llm) => {
            llm.setMessages([{ role: "user", content: "2+2?" }], [{ role: "assistant", content: "4" }]);
            llm.setTokens(4, 1);
            llm.setOutput("4");
          },
          "fake",
        );
        chain.setOutput("4");
      }),
    );
    await client.flush();
    assert.match(traceId, /^[0-9a-f]{32}$/);
    const detail = await client.traces.waitFor(traceId, { timeoutMs: 15_000 });
    assert.ok(detail, `trace ${traceId} did not show up:\n${server.log()}`);
    const names = detail.spans.map((s) => s.name).sort();
    assert.deepEqual(names, ["live-answer", "live-pipeline"]);
    const llm = detail.spans.find((s) => s.name === "live-answer");
    assert.equal(llm?.kind, "LLM");
    assert.equal(detail.trace.session_id, "sess-live");
    const page = await client.traces.list({ session_id: "sess-live" });
    assert.ok(page.items.some((t) => t.trace_id === traceId));

    const score = await client.score({ traceId, name: "correct", value: 1, comment: "live" });
    assert.equal(score.source, "sdk");
    assert.deepEqual((await client.traces.scores(traceId)).map((s) => s.name), ["correct"]);
  });

  it("creates prompt versions, moves a label and reads them back", async () => {
    const v1 = await client.prompts.create({ name: "live/greet", type: "text", template: "Hello {{name}}", labels: ["staging"] });
    assert.equal(v1.version, 1);
    const read = await client.prompts.get("live/greet", { label: "staging", cacheTtlMs: 0 });
    assert.equal(read.version, 1);
    assert.equal(read.compile({ name: "Ana" }), "Hello Ana");
    assert.deepEqual(read.variables, ["name"]);
    const v2 = await client.prompts.create({ name: "live/greet", type: "chat", template: [{ role: "user", content: "Hi {{name}}" }] });
    assert.equal(v2.version, 2);
    await client.prompts.setLabel("live/greet", "staging", 2);
    client.prompts.clearCache();
    const moved = await client.prompts.get("live/greet", { label: "staging" });
    assert.deepEqual(moved.compile({ name: "Bo" }), [{ role: "user", content: "Hi Bo" }]);
    assert.equal((await client.prompts.get("live/greet", { version: 1 })).template, "Hello {{name}}");
    assert.deepEqual((await client.prompts.versions("live/greet")).map((p) => p.version).sort(), [1, 2]);
    await assert.rejects(client.prompts.get("live/none"), (err: unknown) => err instanceof MatrixApiError && err.status === 404);
  });

  it("creates a dataset and an experiment that the worker runs", async () => {
    const ds = await client.datasets.create(`live-qa-${Date.now()}`);
    await client.datasets.addItems(ds.id, [
      { input: { question: "two plus two" }, expected_output: "4" },
      { input: { question: "capital of France" }, expected_output: "Paris" },
    ]);
    const items = [];
    for await (const item of client.datasets.iterItems(ds.id, 1)) items.push(item);
    assert.equal(items.length, 2);

    const created = await client.experiments.create({
      name: "live-experiment",
      datasetId: ds.id,
      variants: [
        { label: "inline/fake-a", prompt: { template: "Answer: {{question}}", type: "text" }, model: { provider: "fake", name: "fake-a" } },
      ],
      metrics: [{ type: "contains" }, { type: "latency", params: { max_ms: 10_000 } }],
    });
    assert.equal(created.status, "queued");
    assert.ok((await client.experiments.list()).some((e) => e.id === created.id));
    const done = await client.experiments.waitFor(created.id, { timeoutMs: 120_000, intervalMs: 500 });
    assert.equal(done.experiment.status, "done", `experiment ended ${done.experiment.status}: ${done.experiment.error}\n${server.log()}`);
    assert.equal(done.results.length, 2);
    assert.ok(done.results.every((r) => r.variant === "inline/fake-a" && typeof r.output === "string"));

    // J1 (ciclo 8): the same outputs, scored again with the current judge, as a new experiment.
    const rejudge = await client.experiments.rejudge(created.id, { name: "live-rejudged" });
    assert.equal(rejudge.rejudged_from_experiment_id, created.id);
    const rejudged = await client.experiments.waitFor(rejudge.id, { timeoutMs: 120_000, intervalMs: 500 });
    assert.equal(rejudged.experiment.status, "done", `rejudge ended ${rejudged.experiment.status}: ${rejudged.experiment.error}`);
    assert.equal(rejudged.experiment.rejudged_from_experiment_id, created.id);
    assert.deepEqual(
      rejudged.results.map((r) => r.output).sort(),
      done.results.map((r) => r.output).sort(),
    );
  });

  it("uploads a file data-set version, dedupes, downloads and diffs", async () => {
    const name = `live-corpus-${Date.now()}`;
    const files = [
      { path: "train/a.txt", data: "alpha" },
      { path: "train/copy.txt", data: "alpha" },
      { path: "readme.md", data: "# corpus\n" },
    ];
    const v1 = await client.dataSets.uploadVersion(name, files, { message: "first" });
    assert.equal(v1.created, true);
    assert.equal(v1.version, 1);
    assert.equal(v1.file_count, 3);
    const again = await client.dataSets.uploadVersion(name, files);
    assert.equal(again.created, false);
    assert.equal(again.id, v1.id);
    const v2 = await client.dataSets.uploadVersion(name, [...files.slice(1), { path: "train/a.txt", data: "alpha-2" }], {
      message: "second",
    });
    assert.equal(v2.version, 2);
    const bytes = await client.dataSets.download(name, "latest", "train/a.txt");
    assert.equal(new TextDecoder().decode(bytes), "alpha-2");
    const listed = [];
    for await (const f of client.dataSets.listFiles(name, 1)) listed.push(f.path);
    assert.deepEqual(listed.sort(), ["readme.md", "train/a.txt", "train/copy.txt"]);
    const diff = await client.dataSets.diff(name, 1, 2);
    assert.deepEqual(diff.modified.map((m) => m.path), ["train/a.txt"]);
    await client.dataSets.setTag(name, "golden", 1);
    assert.equal((await client.dataSets.get(name)).tags.golden, 1);
  });
});
