// The screens of the web on the real stack (compose + Ollama), not on the mock (AND-116, AND-128, ciclo 11).
//
//   cd apps/web && MATRIX_EMAIL=... MATRIX_PASSWORD=... NODE_PATH=$(npm root) node e2e/real-data.cjs \
//       [baseUrl] [screenshotDir] [projectNamePrefix] [model-name]
//
// Logs in with the real user, opens the project whose name starts with the prefix (default `verify-scope-`, the
// newest), visits each screen with the data a real run left there, saves a screenshot, counts what is on it and runs
// axe (WCAG 2.2 AA, "moderate" and worse). Prints PASS/FAIL per check; the exit code is 1 on a failed check. It reads
// the password from the environment and never prints it.
const { chromium } = require("playwright");
const AxeBuilder = require("@axe-core/playwright").default;
const path = require("node:path");

const BASE = process.argv[2] || "http://localhost:3000";
const OUT = process.argv[3] || path.join(__dirname, "../../../docs/atlas/2026-12-24-ciclo11/screenshots");
const PREFIX = process.argv[4] || "verify-scope-";
const MODEL = process.argv[5] || "matrix-qwen3-ft";
let failed = 0;
const check = (ok, what) => {
  console.log(`${ok ? "PASS" : "FAIL"}  ${what}`);
  if (!ok) failed++;
};

async function axe(page, name) {
  const { violations } = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa", "best-practice"])
    .analyze();
  const bad = violations.filter((v) => ["moderate", "serious", "critical"].includes(v.impact));
  check(bad.length === 0, `axe ${name}: ${bad.map((v) => `${v.impact} ${v.id} (${v.nodes.length})`).join("; ") || "sem violações"}`);
  for (const v of bad) {
    for (const n of v.nodes.slice(0, 3)) console.log(`      ${v.id}: ${n.target.join(" ")} | ${(n.html || "").slice(0, 110)} | ${(n.any[0] || n.all[0] || n.none[0] || {}).message || ""}`.slice(0, 300));
  }
}

(async () => {
  const browser = await chromium.launch(process.env.MATRIX_CHROMIUM ? { executablePath: process.env.MATRIX_CHROMIUM } : {});
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const page = await ctx.newPage();
  page.setDefaultTimeout(30000);
  const errors = [];
  page.on("pageerror", (e) => errors.push(`${page.url()} ${e.message}`));
  const shot = (name) => page.screenshot({ path: path.join(OUT, `real-${name}.png`) });
  const text = async () => (await page.locator("main").innerText().catch(() => "")) || "";

  await page.goto(`${BASE}/login`);
  await page.fill('input[name="email"]', process.env.MATRIX_EMAIL);
  await page.fill('input[name="password"]', process.env.MATRIX_PASSWORD);
  await page.click('button[type="submit"]');
  await page.waitForURL((u) => new URL(u).pathname !== "/login");
  await page.goto(`${BASE}/projects`);
  const rows = page.locator("li", { hasText: PREFIX });
  const n = await rows.count();
  check(n > 0, `projeto ${PREFIX}* existe (${n})`);
  await rows.last().getByRole("button", { name: "Open" }).click();
  await page.waitForURL((u) => !new URL(u).pathname.startsWith("/projects"));

  const visit = async (name, url, expects = []) => {
    await page.goto(`${BASE}${url}`, { waitUntil: "networkidle" }).catch(() => {});
    await page.waitForTimeout(1200);
    const body = await text();
    for (const [label, re] of expects) check(re.test(body), `${name}: ${label}`);
    await shot(name);
    await axe(page, name);
  };

  await visit("models", `/models`, [["modelo registrado", new RegExp(MODEL)]]);
  // the model's page: versions, how each is served, the evaluation
  const link = page.getByText(MODEL).first();
  if (await link.count()) await link.click().catch(() => {});
  await page.waitForTimeout(1500);
  const versions = await text();
  check(new RegExp(`${MODEL}:v2`).test(versions), "versões: tag servida do Ollama na coluna Served As");
  check(/champion/i.test(versions), "versões: alias @champion");
  await shot("models-versions");
  await axe(page, "models-versions");
  const evalBtn = page.getByRole("button", { name: /Evaluation of v2/ });
  if (await evalBtn.count()) {
    await evalBtn.click();
    await page.waitForTimeout(2500);
    const panel = await text();
    check(/qwen2\.5:7b/.test(panel), "avaliação: juiz local qwen2.5:7b");
    check(/fixture própria/.test(panel), "avaliação: selo 'fixture própria, não comparável'");
    await shot("models-evaluation");
    await axe(page, "models-evaluation");
  } else {
    check(false, "botão 'Evaluation of v2' não encontrado");
  }

  const tab = page.getByRole("tab", { name: /Leaderboard/ }).or(page.getByRole("button", { name: /^Leaderboard$/ }));
  if (await tab.count()) {
    await tab.first().click();
    await page.waitForTimeout(2500);
    const lb = await text();
    check(/Base/.test(lb) && new RegExp(MODEL).test(lb), "leaderboard: coluna Base e a linhagem do modelo");
    await shot("models-leaderboard");
    await axe(page, "models-leaderboard");
  } else {
    check(false, "aba Leaderboard não encontrada");
  }
  await visit("benchmarks", `/benchmarks`, []);

  await visit("runs", `/runs`, [["run de fine-tune", /verify-scope-ft|mlx/i]]);
  const run = page.getByText(/verify-scope-ft/).first();
  if (await run.count()) {
    await run.click();
    await page.waitForTimeout(2500);
    const tabs = page.getByRole("tab", { name: /System|Sistema/i });
    if (await tabs.count()) { await tabs.first().click(); await page.waitForTimeout(2000); }
    const t = await text();
    check(/gpu|metal/i.test(t), "run: telemetria de GPU/Metal na aba de sistema");
    await shot("run-fine-tune");
    await axe(page, "run-fine-tune");
  }

  // auditoria de 25/12 (AND-144): com traces reais o mapa vem do PCA do modelo local e a tela diz isso, sem selo de simulação
  await visit("vectors", `/vectors`, [["o mapa usa PCA", /PCA/], ["sem dados simulados", /^(?![\s\S]*simulated)/i]]);
  for (const [name, url] of [
    ["experiments", "/experiments"], ["blind-comparisons", "/blind-comparisons"], ["playground", "/playground"],
    ["traces", "/traces"], ["drift", "/drift"], ["gateway", "/gateway"], ["safety", "/safety"],
    ["sandboxes", "/sandboxes"], ["datasets", "/datasets"], ["lineage", "/lineage"], ["operations", "/operations"],
  ]) {
    await visit(name, url, []);
  }
  check(errors.length === 0, `sem erros de página no navegador (${errors.length}${errors[0] ? ": " + errors[0].slice(0, 160) : ""})`);
  await browser.close();
  process.exit(failed ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(2); });
