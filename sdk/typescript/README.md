# MATRIX SDK for TypeScript

Tracing (OpenTelemetry + OpenInference over OTLP/HTTP), prompts, evaluation datasets, file
data-sets and experiments, for Node.js 22.15 or newer. ESM, native `fetch`, request and response
types generated from the server's OpenAPI contract.

The package is private (`"private": true`): it is not published to any registry. Use it from
this repository (`npm install ../path/to/sdk/typescript` after `npm run build`).

## Quick start

```ts
import { init, traceChain, traceLlm, withSession } from "@matrix/sdk";

const mx = init({ apiKey: process.env.MATRIX_API_KEY, endpoint: "http://localhost:8000", serviceName: "my-app" });

const prompt = await mx.prompts.get("support/answer"); // label "production", cached 60 s
const answer = await withSession("session-42", "user-7", () =>
  traceChain("support", async (chain) => {
    chain.setInput({ question: "Where is my order?" });
    return traceLlm("answer", "qwen2.5:7b", async (llm) => {
      llm.setMessages([{ role: "user", content: String(prompt.compile({ question: "Where is my order?" })) }]);
      const text = "It ships today."; // call your model here
      llm.setOutput(text).setTokens(42, 5);
      return text;
    }, "ollama");
  }),
);

await mx.shutdown(); // flushes the spans still queued
```

`init()` reads `MATRIX_API_KEY` and `MATRIX_ENDPOINT` when they are not passed.

## Modules

| Module | What it does |
|---|---|
| `traceLlm`, `traceTool`, `traceRetriever`, `traceAgent`, `traceChain`, `withSpan` | Open a span of that OpenInference kind; it ends when the callback returns or its promise settles, and an error is recorded once and rethrown. `withSession(id, userId?, fn)` puts `session.id`/`user.id` on every span inside. |
| `mx.traces` | `list`, `get`, `waitFor` (ingestion can be asynchronous), `scores`; `mx.score(...)` posts a score. |
| `mx.prompts` | `get` (stale-while-revalidate cache), `create`, `list`, `versions`, `setLabel`, and `Prompt.compile`. Moving `production` needs an admin key. |
| `mx.datasets` | Evaluation datasets: `create`, `list`, `get`, `addItem(s)`, `listItems`, `iterItems`, `deleteItem`. |
| `mx.dataSets` | File data-sets: `uploadVersion` (hashes, uploads only what the server lacks), `download` (sha256 checked against `x-content-sha256`, refused without it unless `allowUnverified`; redirects followed without the key), `getVersion`, `listFiles`, `diff`, tags. |
| `filesFromDirectory` | Every file under a directory for `uploadVersion`. A symbolic link to a file is uploaded with the target's bytes under the link's path; a link to a directory or a broken link raises `MatrixError`. |
| `mx.experiments` | `create` (queued for the worker), `list`, `get`, `waitFor`. |
| `mx.blindComparisons` | Blind pairwise comparison of two experiment variants: `create`, `next` (a pair as X/Y, `null` when nothing is left), `vote` (`x`, `y` or `tie`), `get` (result only once done, or `reveal` for an admin session), `list`. |
| `mx.safety` | Red-team scans: `getScan` (with its findings) and `findingToDataset`, which keeps a failed finding as a dataset case for the `redteam_defended` metric (repeating it does not duplicate). |

### Tracing with your own OpenTelemetry provider

By default `init()` registers its provider globally when none is set, so other OpenTelemetry
instrumentations export to MATRIX too. If the application already owns a provider, add the MATRIX
processors to it instead:

```ts
import { matrixSpanProcessors } from "@matrix/sdk";
new TracerProvider({ spanProcessors: [...yourProcessors, ...matrixSpanProcessors({ apiKey, endpoint })] });
```

With `init({ setGlobal: false })` the client's spans go only through its own helpers
(`mx.tracing.traceLlm(...)`), which lets several clients live in one process.

## Development

```sh
npm ci
npm test                  # unit tests (no server)
npm run test:integration  # real API + worker from ../../server (needs `uv sync --frozen` there), plus the contract test
npm run openapi:check     # contract and generated types still match the server (CI)
npm run openapi:check -- --write   # after changing a route the SDK uses
npm run build
```

`openapi.json` holds only the routes the SDK uses (`scripts/export_openapi.py`), so routes added
elsewhere in the server do not change it. `src/generated/openapi.ts` is generated from it with
`openapi-typescript`; do not edit it by hand.

The datasets, data-sets and experiments routes answer with plain dicts, so the OpenAPI contract
has no schema for them and their types in `src/` are written by hand. `test/integration/contract.test.ts`
checks every response of those routes against the keys the SDK type declares: when the server adds,
drops or renames a key, that test fails in CI. Update the type and its `shape` in the test together
(the compiler refuses a `shape` that misses a key of its type).

Any 2xx body that is not JSON raises `MatrixError` (with the start of the body), never a bare
`SyntaxError`.
