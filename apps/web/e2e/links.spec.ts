import { expect, test, type Page } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";

// AND-154: the links between areas that belong to the same work, clicked in the mock server. Each journey starts on
// the origin screen and must reach the other record in one click, on a page that opens (not a 404 or an error).
async function login(page: Page) {
  await page.goto("/login");
  await page.fill('input[name="email"]', "demo@example.com");
  await page.fill('input[name="password"]', "demo-password-123");
  await page.click('button[type="submit"]');
  await page.waitForURL((u) => new URL(u).pathname === "/projects");
  await page.click('li:has-text("Support Copilot") button:has-text("Open")');
  await page.waitForURL((u) => !new URL(u).pathname.startsWith("/projects"));
}

type Journey = { name: string; from: string; link: string | RegExp; to: string; sees: string | RegExp };

const JOURNEYS: Journey[] = [
  { name: "run to its data file", from: "/runs/run_llama3_sft", link: "support-corpus v2", to: "/data-sets/support-corpus?version=2", sees: "Runs that used v2 →" },
  { name: "data file to the runs that used it", from: "/data-sets/support-corpus?version=2", link: /Runs that used v2/, to: "/runs?dataset_version=dsfv-support-v2", sees: "llama-3-8b-sft-openhermes" },
  { name: "run to its sweep", from: "/runs/run-lora-01", link: "swp-tpe-01", to: "/sweeps/swp-tpe-01", sees: "Sweeps" },
  { name: "run to its model version", from: "/runs/run-lora-01", link: /support-copilot-lora.* v3/, to: "/models?version=mv-lora-v3", sees: "support-copilot-lora" },
  { name: "live curve to its run", from: "/training", link: "llama-3-8b-sft-openhermes", to: "/runs/run_llama3_sft", sees: "Linked" },
  { name: "benchmark to the model version", from: "/benchmarks", link: /Mistral/, to: "/models?version=mv-llm-v2", sees: "run-qlora-03" },
  { name: "prompt to its experiments", from: "/prompts/support-answer", link: "Experiments with this prompt", to: "/experiments?prompt=support-answer", sees: /Experiments that run the prompt/ },
  { name: "experiment to its judge", from: "/experiments/exp_real_judge", link: "How far to trust it", to: "/judge?model=", sees: /Calibrations of the judge/ },
  { name: "review queue to the judge", from: "/annotations", link: /Does the judge agree/, to: "/judge", sees: "Agreement by judge model" },
  { name: "gateway trace to its log line", from: "/traces/0af7651916cd43dd8448eb211c80319c", link: "req-gw-a9b1c2d3", to: "/gateway?request=req-gw-a9b1c2d3", sees: "Show all calls" },
  { name: "gateway to the Playground", from: "/gateway", link: "Try a model in the Playground", to: "/playground", sees: "Playground" },
  { name: "overview to the failed traces", from: "/", link: "Error rate", to: "/traces?status=error&since=24h", sees: "Clear" },
  { name: "overview to the traces of a model", from: "/", link: "gpt-4o", to: "/traces?model=gpt-4o&since=24h", sees: "Clear" },
];

test.beforeEach(async ({ page }) => {
  await login(page);
});

for (const j of JOURNEYS) {
  test(j.name, async ({ page }) => {
    await page.goto(j.from);
    await page.getByRole("main").getByRole("link", { name: j.link, exact: typeof j.link === "string" }).first().click();
    await page.waitForURL((u) => `${new URL(u).pathname}${new URL(u).search}`.startsWith(j.to));
    await expect(page.getByRole("main").getByText(j.sees).first()).toBeVisible();
    await expect(page.getByRole("heading", { level: 1 })).toHaveCount(1);
    // After a click, Next takes the old <title> away before the new one arrives; axe in that gap reports a page
    // without a title. A page that never gets one still fails here.
    await expect(page).toHaveTitle(/\S/);
    const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
    const bad = violations.filter((v) => v.impact === "moderate" || v.impact === "serious" || v.impact === "critical");
    expect(bad.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`)).toEqual([]);
  });
}

test("a lineage node opens its record", async ({ page }) => {
  await page.goto("/lineage?node=model_version:mv-lora-v3");
  await page.getByRole("button", { name: "Accessible Tree List" }).click();
  await page.getByRole("link", { name: /^Open run/ }).first().click();
  await page.waitForURL(/\/runs\/run-/);
  await expect(page.getByRole("region", { name: "Linked" })).toBeVisible();
});
