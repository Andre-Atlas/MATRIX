// U2 (Ciclo 6): capturas das telas principais para a revisão visual do Tailwind 4.
//
// Tira uma captura de página inteira de cada tela principal contra MATRIX_MOCK=1,
// sempre com o mesmo viewport e sem animação, para comparar antes e depois de
// uma mudança de estilo. Não é um teste: só falha se uma tela não abrir.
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
  ["/sandboxes", "20-sandboxes", "Sandboxes"],
  ["/safety", "21-safety", "OWASP"],
  ["/gateway", "22-gateway", "AI Gateway"],
  ["/settings/keys", "23-settings-keys", null],
  ["/settings/audit", "24-settings-audit", null],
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

  await page.fill('input[name="email"]', "demo@example.com");
  await page.fill('input[name="password"]', "demo-password-123");
  await page.click('button[type="submit"]');
  await page.waitForURL((u) => new URL(u).pathname === "/projects");
  await settle(page);
  await page.screenshot({ path: path.join(OUT, "01-projects.png"), fullPage: true });
  await page.click('li:has-text("Support Copilot") button:has-text("Open")');
  await page.waitForURL((u) => !new URL(u).pathname.startsWith("/projects"));

  for (const [route, name, marker] of SCREENS) {
    try {
      const res = await page.goto(`${BASE}${route}`);
      if (marker) await page.waitForSelector(`text=${marker}`);
      await settle(page);
      await page.screenshot({ path: path.join(OUT, `${name}.png`), fullPage: true });
      console.log(`SHOT  ${route} (${res ? res.status() : "?"}) -> ${name}.png`);
    } catch (err) {
      failed++;
      console.log(`FAIL  ${route}: ${err.message.split("\n")[0]}`);
    }
  }

  await browser.close();
  console.log(`\n${SCREENS.length + 2 - failed} captura(s), ${failed} falha(s), em ${OUT}`);
  process.exit(failed > 0 ? 1 : 0);
})();
