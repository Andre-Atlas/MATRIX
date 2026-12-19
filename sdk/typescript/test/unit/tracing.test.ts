import assert from "node:assert/strict";
import { createServer } from "node:http";
import { after, before, describe, it } from "node:test";

import { InMemorySpanExporter } from "@opentelemetry/sdk-trace";

import {
  SPAN_KIND,
  currentTraceId,
  init,
  setupTracing,
  traceAgent,
  traceChain,
  traceLlm,
  traceRetriever,
  traceTool,
  withSession,
  type Tracing,
} from "../../src/index.js";

describe("tracing helpers", () => {
  const exporter = new InMemorySpanExporter();
  let tracing: Tracing;

  before(() => {
    tracing = setupTracing({ apiKey: "k", endpoint: "http://m.test", exporter, batch: false });
  });
  after(async () => {
    await tracing.shutdown();
  });

  const spans = () => exporter.getFinishedSpans();
  const byName = (name: string) => {
    const span = spans().find((s) => s.name === name);
    assert.ok(span, `span ${name}`);
    return span;
  };

  it("opens OpenInference spans with their kind and attributes", async () => {
    exporter.reset();
    const answer = await traceAgent("agent", async () =>
      traceChain("chain", async () => {
        await traceRetriever("search", (s) => s.setDocuments([{ content: "doc", id: 1, score: 0.5 }]));
        traceTool("calc", (s) => s.setInput({ a: 1 }).setOutput(2));
        return traceLlm(
          "answer",
          "qwen2.5:7b",
          async (s) => {
            s.setMessages([{ role: "user", content: "hi" }], [{ role: "assistant", content: "hello" }]);
            s.setTokens(3, 2, 1).markFirstToken();
            return "hello";
          },
          "ollama",
        );
      }),
    );
    assert.equal(answer, "hello");
    const llm = byName("answer");
    assert.equal(llm.attributes[SPAN_KIND], "LLM");
    assert.equal(llm.attributes["llm.model_name"], "qwen2.5:7b");
    assert.equal(llm.attributes["llm.provider"], "ollama");
    assert.equal(llm.attributes["llm.input_messages.0.message.content"], "hi");
    assert.equal(llm.attributes["llm.output_messages.0.message.role"], "assistant");
    assert.equal(llm.attributes["llm.token_count.total"], 5);
    assert.equal(llm.attributes["llm.token_count.completion_details.reasoning"], 1);
    assert.deepEqual(llm.events.map((e) => e.name), ["first_token"]);
    const tool = byName("calc");
    assert.equal(tool.attributes["tool.name"], "calc");
    assert.equal(tool.attributes["input.value"], '{"a":1}');
    assert.equal(tool.attributes["input.mime_type"], "application/json");
    assert.equal(tool.attributes["output.value"], "2");
    assert.equal(byName("search").attributes["retrieval.documents.0.document.id"], "1");
    // one trace, nested under the agent
    const agent = byName("agent");
    assert.equal(new Set(spans().map((s) => s.spanContext().traceId)).size, 1);
    assert.equal(byName("chain").parentSpanContext?.spanId, agent.spanContext().spanId);
    assert.equal(llm.parentSpanContext?.spanId, byName("chain").spanContext().spanId);
  });

  it("records an error once, with ERROR status, and rethrows (sync and async)", async () => {
    exporter.reset();
    assert.throws(() => traceTool("sync", () => {
      throw new TypeError("bad");
    }), TypeError);
    await assert.rejects(traceChain("async", async () => {
      throw new Error("boom");
    }), /boom/);
    for (const [name, message] of [["sync", "TypeError: bad"], ["async", "Error: boom"]] as const) {
      const span = byName(name);
      assert.equal(span.status.code, 2);
      assert.equal(span.status.message, message);
      assert.equal(span.events.filter((e) => e.name === "exception").length, 1);
    }
  });

  it("copies session.id and user.id onto spans across awaits, and only inside withSession", async () => {
    exporter.reset();
    await withSession("s-1", "u-1", async () => {
      await new Promise((r) => setTimeout(r, 5));
      await traceChain("in-session", async () => traceTool("child", () => 1));
    });
    withSession("s-2", () => traceTool("no-user", () => 1));
    traceTool("outside", () => 1);
    assert.equal(byName("in-session").attributes["session.id"], "s-1");
    assert.equal(byName("child").attributes["user.id"], "u-1");
    assert.equal(byName("no-user").attributes["session.id"], "s-2");
    assert.equal(byName("no-user").attributes["user.id"], undefined);
    assert.equal(byName("outside").attributes["session.id"], undefined);
  });

  it("keeps a second, non-default tracing apart from the module-level helpers", async () => {
    exporter.reset();
    const other = new InMemorySpanExporter();
    const second = setupTracing({ apiKey: "k2", endpoint: "http://m.test", exporter: other, batch: false, setGlobal: false });
    assert.equal(second.isDefault, false);
    second.traceTool("bound", () => 1);
    assert.deepEqual(other.getFinishedSpans().map((s) => s.name), ["bound"]);
    await second.shutdown(); // also empties `other`
    traceTool("module", () => 1);
    assert.deepEqual(spans().map((s) => s.name), ["module"]);
  });

  it("gives the current trace id inside a span only", () => {
    assert.equal(currentTraceId(), undefined);
    const id = traceChain("ids", (s) => {
      assert.equal(currentTraceId(), s.traceId);
      return s.traceId;
    });
    assert.match(id, /^[0-9a-f]{32}$/);
  });
});

describe("OTLP export", () => {
  it("posts JSON spans to {endpoint}/v1/traces with the bearer key", async () => {
    const received: { url?: string; auth?: string; type?: string; body?: string } = {};
    const server = createServer((req, res) => {
      const chunks: Buffer[] = [];
      req.on("data", (c: Buffer) => chunks.push(c));
      req.on("end", () => {
        Object.assign(received, {
          url: req.url,
          auth: req.headers.authorization,
          type: req.headers["content-type"],
          body: Buffer.concat(chunks).toString("utf8"),
        });
        res.writeHead(200, { "content-type": "application/json" }).end("{}");
      });
    });
    await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
    const { port } = server.address() as { port: number };
    const client = init({ apiKey: "mx_secret", endpoint: `http://127.0.0.1:${port}/`, serviceName: "svc", setGlobal: false });
    try {
      client.tracing?.traceLlm("exported", "m", (s) => s.setInput("question"));
      await client.flush();
    } finally {
      await client.shutdown();
      server.close();
    }
    assert.equal(received.url, "/v1/traces");
    assert.equal(received.auth, "Bearer mx_secret");
    assert.match(received.type ?? "", /^application\/json/);
    const payload = JSON.parse(received.body ?? "{}");
    const resource = payload.resourceSpans[0];
    assert.ok(resource.resource.attributes.some((a: { key: string; value: { stringValue?: string } }) => a.key === "service.name" && a.value.stringValue === "svc"));
    const span = resource.scopeSpans[0].spans[0];
    assert.equal(span.name, "exported");
    assert.match(span.traceId, /^[0-9a-f]{32}$/);
  });
});
