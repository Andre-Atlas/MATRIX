import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { HttpClient, Prompt, PromptsClient } from "../../src/index.js";
import { fakeFetch, json, prompt } from "../helpers.js";

describe("Prompt.compile", () => {
  it("fills known variables in text and keeps unknown placeholders", () => {
    const p = new Prompt(prompt() as never);
    assert.equal(p.compile({ name: "Ana" }), "Hello Ana, {{missing}}");
  });

  it("fills chat messages and leaves non-string content alone", () => {
    const p = new Prompt(
      prompt({
        type: "chat",
        template: [
          { role: "system", content: "You help {{who}}." },
          { role: "user", content: [{ type: "text", text: "{{who}}" }] },
        ],
      }) as never,
    );
    assert.deepEqual(p.compile({ who: "Ana" }), [
      { role: "system", content: "You help Ana." },
      { role: "user", content: [{ type: "text", text: "{{who}}" }] },
    ]);
  });
});

describe("PromptsClient", () => {
  const setup = (handler?: () => Response) => {
    let now = 0;
    let version = 1;
    const f = fakeFetch(handler ?? (() => json(prompt({ version: version++ }))));
    const prompts = new PromptsClient(new HttpClient({ apiKey: "k", endpoint: "http://m.test", fetch: f }), () => now);
    return { f, prompts, tick: (ms: number) => (now += ms) };
  };

  it("asks by label (production by default) or by version", async () => {
    const { f, prompts } = setup();
    await prompts.get("team/greet");
    await prompts.get("greet", { version: 3 });
    await prompts.get("greet", { label: "staging" });
    assert.deepEqual(
      f.calls.map((c) => `${c.url.pathname}${c.url.search}`),
      ["/api/v1/prompts/team%2Fgreet?label=production", "/api/v1/prompts/greet?version=3", "/api/v1/prompts/greet?label=staging"],
    );
  });

  it("serves the cache, then the stale value while refreshing once in the background", async () => {
    const { f, prompts, tick } = setup();
    assert.equal((await prompts.get("greet")).version, 1);
    tick(1_000);
    assert.equal((await prompts.get("greet")).version, 1);
    assert.equal(f.calls.length, 1);
    tick(60_000);
    const [a, b] = await Promise.all([prompts.get("greet"), prompts.get("greet")]);
    assert.equal(a.version, 1);
    assert.equal(b.version, 1);
    await prompts.waitForRefreshes();
    assert.equal(f.calls.length, 2, "one refresh for two stale reads");
    assert.equal((await prompts.get("greet")).version, 2);
  });

  it("keeps serving the stale prompt when the refresh fails", async () => {
    let fail = false;
    const { prompts, tick } = setup(() => (fail ? json({ detail: "down" }, 503) : json(prompt())));
    const errors: string[] = [];
    prompts.onRefreshError = (key) => errors.push(key);
    await prompts.get("greet");
    fail = true;
    tick(120_000);
    assert.equal((await prompts.get("greet")).version, 1);
    await prompts.waitForRefreshes();
    assert.equal(errors.length, 1);
    assert.equal((await prompts.get("greet")).version, 1);
  });

  it("creates versions and moves labels", async () => {
    const f = fakeFetch((req) => json(prompt({ version: 2, labels: ["staging"], ...(req.body as object) })));
    const prompts = new PromptsClient(new HttpClient({ apiKey: "k", endpoint: "http://m.test", fetch: f }));
    const created = await prompts.create({ name: "greet", type: "text", template: "Hi {{x}}", labels: ["staging"] });
    assert.equal(created.version, 2);
    await prompts.setLabel("greet", "staging", 2);
    assert.deepEqual(f.calls[1]?.body, { label: "staging", version: 2 });
    assert.equal(f.calls[1]?.url.pathname, "/api/v1/prompts/greet/labels");
  });
});
