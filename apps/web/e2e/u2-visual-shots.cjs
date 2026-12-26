// U2 (Ciclo 6): capturas das telas principais para a revisão visual do Tailwind 4.
//
// Tira uma captura de página inteira de cada tela principal contra MATRIX_MOCK=1,
// sempre com o mesmo viewport e sem animação, para comparar antes e depois de
// uma mudança de estilo. Não é um teste: só falha se uma tela não abrir.
// W1 (Ciclo 7): também as telas de detalhe (o primeiro item de cada lista), a tela
// de operação, um foco de teclado visível e um modal aberto. Uma tela que responde
// 404 (por exemplo, nova neste PR e ausente na base) é pulada, não conta como falha.
//
// Uso:
//   cd apps/web && npm run build
//   MATRIX_MOCK=1 MATRIX_WEB_ORIGIN=http://127.0.0.1:3105 MATRIX_INSECURE_COOKIES=1 \
//     npx next start -p 3105 &
//   node e2e/u2-visual-shots.cjs [baseUrl] [screenshotDir]
const fs = require("node:fs");
const path = require("node:path");
const { chromium } = require("@playwright/test");

const BASE = process.argv[2] || "http://127.0.0.1:3105";
const OUT = process.argv[3] || path.join(__dirname, "../.u2-visual-shots");

fs.mkdirSync(OUT, { recursive: true });

// [rota, nome do arquivo, texto que indica que a tela terminou de carregar]
const SCREENS = [
  ["/", "02-home", null],
  ["/runs", "03-runs", null],
  ["/experiments", "04-experiments", null],
  ["/data-sets", "05-data-sets", "support-corpus"],
  ["/data-sets/support-corpus", "06-data-set-detail", null],
  ["/datasets", "07-datasets", null],
  ["/vectors", "08-vectors", "Simulated"],
  ["/alerts", "09-alerts", null],
  ["/benchmarks", "10-benchmarks", "Llama-3.1-8B-Instruct"],
  ["/judge", "11-judge", null],
  ["/traces", "12-traces", null],
  ["/sessions", "13-sessions", null],
  ["/prompts", "14-prompts", null],
  ["/models", "15-models", null],
  ["/training", "16-training", null],
  ["/sweeps", "17-sweeps", null],
  ["/lineage", "18-lineage", null],
  ["/annotations", "19-annotations", null],
  ["/alerts/rules", "48-rules", null],
  ["/alerts/online-evals", "49-online-evals", null],
  ["/drift/embeddings", "50-embedding-drift", null],
  ["/sweeps?view=explore", "51-sweeps-explore", null],
  ["/sandboxes", "20-sandboxes", "Sandboxes"],
  ["/safety", "21-safety", "OWASP"],
  ["/gateway", "22-gateway", "AI Gateway"],
  ["/settings/keys", "23-settings-keys", null],
  ["/settings/audit", "24-settings-audit", null],
  ["/operations", "25-operations", "Job queue"],
  ["/blind-comparisons", "26-blind-comparisons", null],
  ["/blind-comparisons/bc_done", "27-blind-result", null],
  ["/blind-comparisons/bc_open/vote", "28-blind-vote", "X is better"],
  ["/playground?prompt=support-answer&version=2", "29-playground", "Playground"],
  ["/drift", "42-drift", "Drift over time"],
  ["/drift/dr_week", "43-drift-report", "Data quality"],
  ["/drift/dr_small", "44-drift-insufficient", "Insufficient data"],
  ["/drift/new", "45-drift-new", "New drift report"],
  ["/drift/monitors/dm_support", "46-drift-monitor", "State changes"],
  ["/drift/monitors/new", "47-drift-monitor-new", "New drift monitor"],
];

// [lista, prefixo do link do primeiro item, nome do arquivo]: a tela de detalhe do primeiro item.
const DETAILS = [
  ["/traces", "/traces/", "30-trace-detail"],
  ["/sessions", "/sessions/", "31-session-detail"],
  ["/runs", "/runs/", "32-run-detail"],
  ["/experiments", "/experiments/", "33-experiment-detail"],
  ["/prompts", "/prompts/", "34-prompt-detail"],
  ["/datasets", "/datasets/", "35-dataset-detail"],
  ["/annotations", "/annotations/", "36-annotation-detail"],
  ["/judge", "/judge/", "37-judge-detail"],
  ["/sweeps", "/sweeps/", "38-sweep-detail"],
];

async function launchBrowser() {
  try {
    return await chromium.launch({ headless: true });
  } catch (err) {
    if (fs.existsSync("/usr/bin/google-chrome")) {
      return await chromium.launch({ executablePath: "/usr/bin/google-chrome", headless: true });
    }
    throw err;
  }
}

// Box and computed style of every element in DOM order, so a diff can name the element that changed.
const STYLE_PROPS = [
  "color", "background-color", "border-top-color", "border-bottom-color", "border-left-color",
  "border-top-width", "border-bottom-width", "border-left-width", "border-radius", "box-shadow",
  "font-family", "font-size", "font-weight", "line-height", "letter-spacing", "text-transform",
  "margin-top", "margin-bottom", "padding-top", "padding-bottom", "padding-left", "gap",
  "outline-style", "opacity", "cursor", "display", "vertical-align", "appearance",
  "font-feature-settings", "text-align", "background-image", "border-right-color",
  "border-right-width", "padding-right", "color-scheme", "accent-color", "text-indent",
  "font-variation-settings", "-webkit-text-fill-color", "text-decoration-line", "white-space",
];

async function dumpLayout(page, file) {
  const nodes = await page.evaluate((props) => {
    const out = [];
    const walk = (el, parent, depth) => {
      if (out.length >= 6000) return;
      const r = el.getBoundingClientRect();
      const me = out.length;
      out.push({
        tag: el.tagName.toLowerCase(),
        cls: typeof el.className === "string" ? el.className : "",
        text: (el.matches("input, select, textarea") ? `value=${el.value}` : el.childElementCount === 0 ? el.textContent || "" : "")
          .trim()
          .slice(0, 40),
        parent,
        depth,
        box: [r.x, r.y + window.scrollY, r.width, r.height].map((v) => Math.round(v * 10) / 10),
        style: (() => {
          const cs = getComputedStyle(el);
          const values = props.map((p) => cs.getPropertyValue(p));
          // Placeholder color lives on a pseudo-element.
          const ph = el.matches("input, textarea") ? getComputedStyle(el, "::placeholder").color : "";
          return [...values, ph];
        })(),
      });
      for (const child of el.children) walk(child, me, depth + 1);
    };
    walk(document.body, -1, 0);
    return out;
  }, STYLE_PROPS);
  fs.writeFileSync(file, JSON.stringify({ props: [...STYLE_PROPS, "::placeholder color"], nodes }));
}

async function settle(page) {
  await page.waitForSelector("main, form");
  try {
    await page.waitForLoadState("networkidle", { timeout: 5000 });
  } catch {
    // Algumas telas fazem polling; a espera fixa abaixo basta.
  }
  await page.waitForTimeout(500);
}

(async () => {
  const browser = await launchBrowser();
  const ctx = await browser.newContext({
    viewport: { width: 1440, height: 900 },
    colorScheme: "dark",
    reducedMotion: "reduce",
  });
  const page = await ctx.newPage();
  page.setDefaultTimeout(20000);
  let failed = 0;

  await page.goto(`${BASE}/login`);
  await settle(page);
  await page.screenshot({ path: path.join(OUT, "00-login.png"), fullPage: true });
  await dumpLayout(page, path.join(OUT, "00-login.layout.json"));

  await page.fill('input[name="email"]', "demo@example.com");
  await page.fill('input[name="password"]', "demo-password-123");
  await page.click('button[type="submit"]');
  await page.waitForURL((u) => new URL(u).pathname === "/projects");
  await settle(page);
  await page.screenshot({ path: path.join(OUT, "01-projects.png"), fullPage: true });
  await dumpLayout(page, path.join(OUT, "01-projects.layout.json"));
  await page.click('li:has-text("Support Copilot") button:has-text("Open")');
  await page.waitForURL((u) => !new URL(u).pathname.startsWith("/projects"));

  let shots = 2;
  for (const [route, name, marker] of SCREENS) {
    try {
      const res = await page.goto(`${BASE}${route}`);
      if (res && res.status() === 404) {
        console.log(`SKIP  ${route}: 404 (a tela não existe nesta versão)`);
        continue;
      }
      if (marker) await page.waitForSelector(`text=${marker}`);
      await settle(page);
      await page.screenshot({ path: path.join(OUT, `${name}.png`), fullPage: true });
      await dumpLayout(page, path.join(OUT, `${name}.layout.json`));
      shots++;
      console.log(`SHOT  ${route} (${res ? res.status() : "?"}) -> ${name}.png`);
    } catch (err) {
      failed++;
      console.log(`FAIL  ${route}: ${err.message.split("\n")[0]}`);
    }
  }

  async function shoot(name, label) {
    await page.screenshot({ path: path.join(OUT, `${name}.png`), fullPage: true });
    await dumpLayout(page, path.join(OUT, `${name}.layout.json`));
    shots++;
    console.log(`SHOT  ${label} -> ${name}.png`);
  }

  for (const [list, prefix, name] of DETAILS) {
    try {
      await page.goto(`${BASE}${list}`);
      await settle(page);
      // O primeiro link de item (não "new" nem "compare"), na ordem do documento.
      const href = await page.evaluate((p) => {
        const a = [...document.querySelectorAll(`main a[href^="${p}"]`)].find((el) => {
          const rest = el.getAttribute("href").slice(p.length);
          return rest && !/^(new|compare)(\/|\?|$)/.test(rest);
        });
        return a ? a.getAttribute("href") : null;
      }, prefix);
      if (!href) {
        console.log(`SKIP  ${list}: nenhum item com link ${prefix}`);
        continue;
      }
      await page.goto(`${BASE}${href}`);
      await settle(page);
      await shoot(name, href);
    } catch (err) {
      failed++;
      console.log(`FAIL  detalhe de ${list}: ${err.message.split("\n")[0]}`);
    }
  }

  // Foco de teclado visível: o primeiro Tab da página mostra o link "Skip to content".
  try {
    await page.goto(`${BASE}/runs`);
    await settle(page);
    await page.keyboard.press("Tab");
    await page.waitForTimeout(200);
    await shoot("40-focus-skip-link", "/runs + Tab");
  } catch (err) {
    failed++;
    console.log(`FAIL  foco: ${err.message.split("\n")[0]}`);
  }

  // Modal aberto: "+ New Sandbox Run".
  try {
    await page.goto(`${BASE}/sandboxes`);
    await page.waitForSelector("text=Sandboxes");
    await settle(page);
    await page.getByRole("button", { name: /New Sandbox Run/ }).first().click();
    await page.waitForSelector('[role="dialog"]');
    await page.waitForTimeout(300);
    await shoot("41-modal-new-sandbox", "/sandboxes + modal");
  } catch (err) {
    failed++;
    console.log(`FAIL  modal: ${err.message.split("\n")[0]}`);
  }

  await browser.close();
  console.log(`\n${shots} captura(s), ${failed} falha(s), em ${OUT}`);
  process.exit(failed > 0 ? 1 : 0);
})();
