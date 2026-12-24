import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

// L1 (Ciclo 9, AND-115): the version's evaluation and the base × fine-tune leaderboard in mock mode. The
// fixtures (lib/mock-leaderboard.ts) hold real-looking runs of the base model, v2 and v3 of
// support-copilot-lora on the own fixtures; the base model never ran BBH, so its cell reads "—".

async function login(page: Page) {
  await page.goto("/login");
  await page.fill('input[name="email"]', "demo@example.com");
  await page.fill('input[name="password"]', "demo-password-123");
  await page.click('button[type="submit"]');
  await page.waitForURL((u) => new URL(u).pathname !== "/login");
  if (new URL(page.url()).pathname === "/projects") {
    await page.click('li:has-text("Support Copilot") button:has-text("Open")');
    await page.waitForURL((u) => !new URL(u).pathname.startsWith("/projects"));
  }
}

// WCAG 2.2 AA, "moderate" findings included (the bar of W1 and L1).
async function noAxeViolations(page: Page) {
  const { violations } = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa", "best-practice"])
    .analyze();
  const bad = violations.filter((v) => v.impact === "moderate" || v.impact === "serious" || v.impact === "critical");
  expect(bad.map((v) => `${v.impact} ${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`)).toEqual([]);
}

test.describe("model registry: evaluation and leaderboard (L1)", () => {
  test("the version shows how it is served, runs its evaluation and shows the judge", async ({ page }) => {
    await login(page);
    await page.goto("/models?model=model-lora-01");
    await expect(page.getByRole("tab", { name: "Versions & Promotion" })).toHaveAttribute("aria-selected", "true");
    await expect(page.getByText("matrix-support-copilot-lora:v3")).toBeVisible();

    await page.getByRole("button", { name: "Evaluation of v3" }).click();
    const panel = page.getByRole("region", { name: "Evaluation of support-copilot-lora v3" });
    await expect(panel.getByText("3f1c9a7be2d0")).toBeVisible();
    const result = panel.getByRole("table", { name: /Benchmark of v3/ });
    await expect(result.getByRole("row", { name: /IFEval/ })).toContainText("0.667");
    await expect(result.getByText("fixture própria, não comparável").first()).toBeVisible();
    await expect(panel.getByText("qwen2.5:1.5b (local LLM judge)")).toBeVisible();
    await noAxeViolations(page);

    await panel.getByRole("button", { name: "Run evaluation" }).click();
    await expect(panel.getByText(/Evaluation queued against matrix-support-copilot-lora:v3/)).toBeVisible();

    // v1 is not served: the panel says how to serve it and offers no evaluation
    await page.getByRole("button", { name: "Evaluation of v1" }).click();
    const v1 = page.getByRole("region", { name: "Evaluation of support-copilot-lora v1" });
    await expect(v1.getByText(/Not served/)).toBeVisible();
    await expect(v1.getByRole("button", { name: "Run evaluation" })).toBeDisabled();
    await noAxeViolations(page);
  });

  test("the leaderboard compares the base model with the fine-tune per task and metric", async ({ page }) => {
    await login(page);
    await page.goto("/models?model=model-lora-01&tab=leaderboard");
    const table = page.getByRole("table", { name: /Benchmark results of support-copilot-lora/ });
    await expect(table).toBeVisible();
    await expect(table.getByRole("columnheader", { name: /Δ v\d − Base/ })).toBeVisible();
    const bbh = table.getByRole("row", { name: /BBH/ });
    await expect(bbh.getByRole("cell").first()).toHaveText("exact_match(primary)");
    await expect(bbh.getByRole("cell").nth(1)).toHaveText("—");
    await expect(table.getByText("fixture própria, não comparável").first()).toBeVisible();
    await noAxeViolations(page);

    // v3 may have a newer run from the other test; base × v2 is stable
    await page.getByLabel("Baseline").selectOption("base");
    await page.getByLabel("Candidate").selectOption("v2");
    await expect(table.getByRole("columnheader", { name: "Δ v2 − Base" })).toBeVisible();
    await expect(table.getByRole("row", { name: /GSM8K/ })).toContainText("+0.083");
    await page.getByLabel("Show every metric").check();
    await expect(table.getByText("inst_level_strict_acc").first()).toBeVisible();
    await noAxeViolations(page);
  });
});
