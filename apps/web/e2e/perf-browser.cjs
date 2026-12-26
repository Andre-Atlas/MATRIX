// O lado do navegador do benchmark (scripts/perf/bench.py, fluxo `navegador`): abre cada tela no Chromium, com a API
// real, e mede o que a pessoa espera. Não é um teste: quem compara o antes e o depois é o bench.py.
//
// Por tela, a mediana de `repeat` visitas com cache do navegador já quente:
//   fcp, lcp: primeira pintura e maior elemento (ms); cls: quanto a tela pula; script, layout: CPU gasta (ms); dom: nós.
// Com `profileDir`, uma visita a mais por tela grava o perfil de CPU (`.cpuprofile`), que vira flame graph.
//
// Entrada em JSON pela entrada padrão: {base, cookies: [{name, value}], screens: {nome: rota}, repeat, profileDir}.
// Saída: um JSON {nome: {fcp, lcp, cls, script, layout, dom}} na última linha.
const fs = require("node:fs");
const path = require("node:path");
const { chromium } = require("@playwright/test");

const median = (xs) => [...xs].sort((a, b) => a - b)[Math.floor((xs.length - 1) / 2)];

async function visit(page, cdp, url) {
  const before = Object.fromEntries((await cdp.send("Performance.getMetrics")).metrics.map((m) => [m.name, m.value]));
  const response = await page.goto(url, { waitUntil: "load" });
  if (!response || response.status() !== 200) throw new Error(`${url}: HTTP ${response && response.status()}`);
  if (new URL(page.url()).pathname !== new URL(url).pathname) throw new Error(`${url} levou para ${page.url()}`);
  await page.waitForTimeout(400); // o LCP e a hidratação assentam depois do load
  const paint = await page.evaluate(
    () =>
      new Promise((resolve) => {
        const out = { fcp: 0, lcp: 0, cls: 0 };
        const fcp = performance.getEntriesByName("first-contentful-paint")[0];
        if (fcp) out.fcp = fcp.startTime;
        new PerformanceObserver((l) => l.getEntries().forEach((e) => (out.lcp = e.startTime))).observe({ type: "largest-contentful-paint", buffered: true });
        new PerformanceObserver((l) => l.getEntries().forEach((e) => (out.cls += e.hadRecentInput ? 0 : e.value))).observe({ type: "layout-shift", buffered: true });
        setTimeout(() => resolve(out), 50);
      }),
  );
  const after = Object.fromEntries((await cdp.send("Performance.getMetrics")).metrics.map((m) => [m.name, m.value]));
  // Contadores da aba: numa navegação eles podem recomeçar do zero.
  const spent = (name) => (after[name] >= before[name] ? after[name] - before[name] : after[name]) * 1000;
  return { ...paint, script: spent("ScriptDuration"), layout: spent("LayoutDuration") + spent("RecalcStyleDuration"), dom: await page.evaluate(() => document.querySelectorAll("*").length) };
}

async function main() {
  const input = JSON.parse(fs.readFileSync(0, "utf8"));
  const browser = await chromium.launch(process.env.MATRIX_CHROMIUM ? { executablePath: process.env.MATRIX_CHROMIUM } : {});
  try {
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: "reduce" });
    await context.addCookies(input.cookies.map((c) => ({ ...c, url: input.base })));
    const page = await context.newPage();
    const cdp = await context.newCDPSession(page);
    await cdp.send("Performance.enable");
    const out = {};
    for (const [name, route] of Object.entries(input.screens)) {
      const url = input.base + route;
      await visit(page, cdp, url);
      const seen = [];
      for (let i = 0; i < input.repeat; i++) seen.push(await visit(page, cdp, url));
      out[name] = Object.fromEntries(Object.keys(seen[0]).map((key) => [key, median(seen.map((v) => v[key]))]));
      if (input.profileDir) {
        await cdp.send("Profiler.enable");
        await cdp.send("Profiler.setSamplingInterval", { interval: 500 });
        await cdp.send("Profiler.start");
        await visit(page, cdp, url);
        const { profile } = await cdp.send("Profiler.stop");
        await cdp.send("Profiler.disable");
        fs.mkdirSync(input.profileDir, { recursive: true });
        fs.writeFileSync(path.join(input.profileDir, `${name}.cpuprofile`), JSON.stringify(profile));
      }
    }
    console.log(JSON.stringify(out));
  } finally {
    await browser.close();
  }
}

main().catch((error) => {
  console.error(error);
  process.exit(1);
});
