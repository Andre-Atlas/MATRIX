import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

// AND-127 (W2, ciclo 10), in mock mode: details of the new metrics, judge again, synthetic datasets and the link
// from a sandbox transcript to its trace.

async function login(page: Page) {
  await page.goto("/login");
  await page.fill('input[name="email"]', "demo@example.com");
  await page.fill('input[name="password"]', "demo-password-123");
  await page.click('button[type="submit"]');
  await page.waitForURL((u) => new URL(u).pathname === "/projects");
  await page.click('li:has-text("Support Copilot") button:has-text("Open")');
  await page.waitForURL((u) => !new URL(u).pathname.startsWith("/projects"));
}

async function noAxeViolations(page: Page) {
  const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
  const bad = violations.filter((v) => v.impact === "moderate" || v.impact === "serious" || v.impact === "critical");
  expect(bad.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`)).toEqual([]);
}

test.describe("new metrics, synthetic datasets and sandbox trace (W2)", () => {
  test.beforeEach(async ({ page }) => {
    await login(page);
  });

  test("experiment detail: statements, tool calls and the path of the decision graph", async ({ page }) => {
    await page.goto("/experiments/exp_new_metrics");
    await expect(page.getByRole("region", { name: "Metrics by variant" }).getByText("lower is better")).toBeVisible();
    await page.getByRole("link", { name: "Inspect v2 · qwen2.5:0.5b" }).first().click();
    const panel = page.getByRole("complementary", { name: "Cell detail" });
    await expect(panel.getByText("Wrong, taken from the contexts")).toBeVisible();
    await expect(panel.getByText("Expected, not made")).toBeVisible();
    await expect(panel.getByText("Path through the decision graph")).toBeVisible();
    await expect(panel.getByText("Out of role")).toBeVisible();
    await noAxeViolations(page);
  });

  test("judge again: asks, then opens the new experiment linked to the first", async ({ page }) => {
    await page.goto("/experiments/exp_real_judge");
    await page.getByRole("button", { name: "Judge again" }).click();
    const ask = page.getByRole("group", { name: "Judge again" });
    await expect(ask).toContainText("The variants are not called again.");
    await noAxeViolations(page);
    await ask.getByRole("button", { name: "Start" }).click();
    await expect(page.getByRole("heading", { level: 1, name: "rag-answer prompt v2 (qwen judge) (rejudged)" })).toBeVisible();
    await expect(page.getByText("Judged again from")).toBeVisible();
  });

  test("synthetic dataset: estimate, start, progress and the dataset", async ({ page }) => {
    await page.goto("/datasets");
    await page.getByRole("link", { name: "Generate synthetic" }).click();
    await page.waitForURL(/\/datasets\/synthetic$/);
    const form = page.getByRole("form", { name: "Generate a synthetic dataset" });
    await noAxeViolations(page);
    await form.getByLabel("Text", { exact: true }).fill("Refunds take five days. ".repeat(120));
    await form.getByLabel("Pairs").fill("4");
    await form.getByLabel("Generator").selectOption("fake");
    await expect(form.getByRole("button", { name: "Start generation" })).toHaveCount(0);
    await form.getByRole("button", { name: "Estimate calls" }).click();
    const estimate = form.getByRole("region", { name: "Estimate" });
    await expect(estimate).toContainText("Model calls expected");
    await noAxeViolations(page);
    await estimate.getByRole("button", { name: "Start generation" }).click();
    await page.waitForURL(/\/datasets\/synthetic\/syn_new_/);
    await expect(page.getByRole("region", { name: "Discarded by reason" })).toBeVisible({ timeout: 20_000 });
    await expect(page.getByRole("region", { name: "Progress" })).toContainText("4 / 4");
    await noAxeViolations(page);
    await page.getByRole("link", { name: /^Open dataset/ }).click();
    await page.waitForURL(/\/datasets\/ds_/);
  });

  test("synthetic job that is running shows — for what the server has not counted", async ({ page }) => {
    await page.goto("/datasets/synthetic");
    await page.getByRole("link", { name: "Gateway runbook" }).click();
    await expect(page.getByRole("region", { name: "Progress" })).toContainText("— / 10");
    await noAxeViolations(page);
  });

  test("sandbox transcript opens as a trace", async ({ page }) => {
    await page.goto("/sandboxes");
    await page.getByRole("button", { name: "Inspect run sb-run-01" }).click();
    const link = page.getByRole("link", { name: "Open in the trace inspector" });
    await expect(link).toBeVisible();
    await noAxeViolations(page);
    await link.click();
    await page.waitForURL(/\/traces\/4bf92f35/);
  });
});
