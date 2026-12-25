// Custo do SDK TypeScript por span, em microssegundos, sem rede (mesma ideia de sdk_bench.py).
//   cd sdk/typescript && npm ci && npm run build && node ../../scripts/perf/sdk_bench.mjs
import { pathToFileURL } from "node:url";
import path from "node:path";

const sdk = path.resolve(import.meta.dirname, "../../sdk/typescript");
const { init, traceLlm } = await import(pathToFileURL(path.join(sdk, "dist/index.js")));
// Porta fechada em 127.0.0.1: nada sai da máquina; o envio falha em segundo plano e não entra na conta.
init({ apiKey: "mx_perf_perf", endpoint: "http://127.0.0.1:9" });

const input = [{ role: "user", content: "resuma o texto ".repeat(40) }];
async function once() {
  await traceLlm("chat", "qwen2.5:7b", async (span) => {
    span.setMessages(input, [{ role: "assistant", content: "resposta ".repeat(40) }]).setTokens(120, 40);
  }, "ollama");
}
const batch = 200;
for (let i = 0; i < batch; i++) await once();
let best = Infinity;
const deadline = performance.now() + 600;
while (performance.now() < deadline) {
  const started = performance.now();
  for (let i = 0; i < batch; i++) await once();
  best = Math.min(best, (performance.now() - started) / batch);
}
console.log(JSON.stringify({ span_llm_us: best * 1000 }));
process.exit(0);
