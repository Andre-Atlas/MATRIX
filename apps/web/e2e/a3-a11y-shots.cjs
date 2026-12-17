// A3 Accessibility (WCAG 2.2 AA via axe-core) & Screenshot verification against MATRIX_MOCK=1.
//
// Usage:
//   cd apps/web && npm run build
//   MATRIX_MOCK=1 MATRIX_WEB_ORIGIN=http://localhost:3105 MATRIX_INSECURE_COOKIES=1 \
//     npm run start -- -p 3105 &
//   node e2e/a3-a11y-shots.cjs [baseUrl] [screenshotDir]
const fs = require("node:fs");
const path = require("node:path");
const { chromium } = require("@playwright/test");
const AxeBuilder = require("@axe-core/playwright").default;

const BASE = process.argv[2] || "http://localhost:3105";
const OUT =
  process.argv[3] ||
  path.join(__dirname, "../../../docs/atlas/2026-11-27-ciclo-local/screenshots");

fs.mkdirSync(OUT, { recursive: true });

let failed = 0;
function check(ok, msg) {
  console.log(`${ok ? "PASS" : "FAIL"}  ${msg}`);
  if (!ok) failed++;
}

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

async function auditA11y(page, label) {
  await page.waitForFunction(() => document.title.trim().length > 0);
  const results = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"])
    .analyze();
  const severe = results.violations.filter(
    (v) => v.impact === "critical" || v.impact === "serious",
  );
  if (results.violations.length > 0) {
    console.log(
      `  [axe ${label}] violations (${results.violations.length} total, ${severe.length} critical/serious):`,
    );
    for (const v of results.violations) {
      const sample = v.nodes.slice(0, 2).map((n) => n.target.join(" ")).join(" | ");
      console.log(`    - [${v.impact}] ${v.id}: ${v.help} (${sample})`);
    }
  }
  check(severe.length === 0, `axe WCAG 2.2 AA (0 critical/serious) on ${label}`);
  return results.violations;
}

async function shotDarkAndLight(page, baseName) {
  await page.emulateMedia({ colorScheme: "dark" });
  await page.screenshot({ path: path.join(OUT, `${baseName}-dark.png`), fullPage: false });
  await page.emulateMedia({ colorScheme: "light" });
  await page.screenshot({ path: path.join(OUT, `${baseName}-light.png`), fullPage: false });
  await page.emulateMedia({ colorScheme: "dark" });
}

(async () => {
  const browser = await launchBrowser();
  const ctx = await browser.newContext({
    viewport: { width: 1440, height: 900 },
    colorScheme: "dark",
  });
  const page = await ctx.newPage();
  page.setDefaultTimeout(20000);

  // Login in mock mode
  await page.goto(`${BASE}/login`);
  await page.fill('input[name="email"]', "demo@example.com");
  await page.fill('input[name="password"]', "demo-password-123");
  await page.click('button[type="submit"]');
  await page.waitForURL((u) => new URL(u).pathname === "/projects");
  await page.click('li:has-text("Support Copilot") button:has-text("Open")');
  await page.waitForURL((u) => !new URL(u).pathname.startsWith("/projects"));
  await page.waitForSelector("main");

  // 1. /data-sets
  await page.goto(`${BASE}/data-sets`);
  await page.waitForSelector("text=support-corpus");
  await auditA11y(page, "/data-sets");
  await shotDarkAndLight(page, "a3-01-data-sets");

  // 2. /data-sets/support-corpus (Files tab)
  await page.goto(`${BASE}/data-sets/support-corpus`);
  await page.waitForSelector("text=train/shard-000.jsonl");
  await auditA11y(page, "/data-sets/support-corpus (Files)");
  await shotDarkAndLight(page, "a3-02-data-set-detail");

  // 3. /data-sets/support-corpus (Version Diff tab)
  await page.click('button[role="tab"]:has-text("Version Diff")');
  await page.waitForSelector("table >> text=train/shard-001.jsonl");
  await auditA11y(page, "/data-sets/support-corpus (Version Diff)");
  await shotDarkAndLight(page, "a3-03-data-set-diff");

  // 4-8. Updated A3 Parte 1 provenance / error surfaces
  for (const [route, shotBase, marker] of [
    ["/vectors", "a3-04-vectors", "Simulated"],
    ["/benchmarks", "a3-05-benchmarks", "Llama-3.1-8B-Instruct"],
    ["/sandboxes", "a3-06-sandboxes", "Sandboxes"],
    ["/safety", "a3-07-safety", "OWASP"],
    ["/gateway", "a3-08-gateway", "AI Gateway"],
  ]) {
    await page.goto(`${BASE}${route}`);
    await page.waitForSelector(`text=${marker}`);
    await page.waitForTimeout(300);
    await auditA11y(page, route);
    await shotDarkAndLight(page, shotBase);
  }

  await browser.close();
  console.log(`\nSummary: ${failed} failed check(s).`);
  process.exit(failed > 0 ? 1 : 0);
})();
