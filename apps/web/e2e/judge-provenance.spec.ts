import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

// AND-58 (E3): judge provenance on experiments, the RAG triad and online evals, in mock mode.
// The mock holds both cases: "rag-answer prompt v2 sweep" is judged by the heuristic (Simulated),
// "rag-answer prompt v2 (qwen judge)" by a real model (qwen2.5:1.5b).

async function login(page: Page) {
  await page.goto("/login");
  await page.fill('input[name="email"]', "demo@example.com");
  await page.fill('input[name="password"]', "demo-password-123");
  await page.click('button[type="submit"]');
  await page.waitForURL((u) => new URL(u).pathname === "/projects");
  await page.click('li:has-text("Support Copilot") button:has-text("Open")');
  await page.waitForURL((u) => !new URL(u).pathname.startsWith("/projects"));
}

async function noSeriousAxeViolations(page: Page) {
  // After a soft navigation the document title is briefly empty; axe's document-title rule would race it.
  await expect(page).toHaveTitle(/.+/);
  const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa"]).analyze();
  const bad = violations.filter((v) => v.impact === "serious" || v.impact === "critical");
  expect(bad.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`)).toEqual([]);
}

test.describe("judge provenance (E3)", () => {
  test.beforeEach(async ({ page }) => {
    await login(page);
  });

  test("experiments list: model judge with its name, and simulated heuristic judge", async ({ page }) => {
    await page.goto("/experiments");
    await expect(page.getByTitle("Judge: real model qwen2.5:1.5b").first()).toBeVisible();
    await expect(page.getByTitle(/^Simulated · heuristic judge/).first()).toBeVisible();
    await noSeriousAxeViolations(page);
  });

  test("real-judge experiment: badge, not-evaluated cell, not comparable and the RAG triad with sentences", async ({ page }) => {
    await page.goto("/experiments/exp_real_judge");
    const header = page.getByRole("heading", { name: "rag-answer prompt v2 (qwen judge)" }).locator("xpath=ancestor::header");
    await expect(header.getByTitle("Judge: real model qwen2.5:1.5b")).toBeVisible();
    await expect(page.getByText("not evaluated").first()).toBeVisible();
    await expect(page.getByText("not comparable").first()).toBeVisible();
    await noSeriousAxeViolations(page);

    await page.getByRole("link", { name: /^Inspect / }).first().click();
    const panel = page.getByRole("complementary", { name: "Cell detail" });
    const triad = panel.getByRole("region", { name: "RAG triad" });
    await expect(triad.getByTitle("Judge: real model qwen2.5:1.5b").first()).toBeVisible();
    await expect(triad.getByText(/Sentence by sentence/)).toBeVisible();
    await noSeriousAxeViolations(page);
  });

  test("heuristic experiment: simulated badge and no sentence-by-sentence block", async ({ page }) => {
    await page.goto("/experiments");
    await page.getByRole("link", { name: "rag-answer prompt v2 sweep" }).click();
    await expect(page.getByTitle(/^Simulated · heuristic judge/).first()).toBeVisible();
    await expect(page.getByTitle("Judge: real model qwen2.5:1.5b")).toHaveCount(0);
    await page.getByRole("link", { name: /^Inspect / }).first().click();
    await expect(page.getByRole("complementary", { name: "Cell detail" })).toBeVisible();
    await expect(page.getByText(/Sentence by sentence/)).toHaveCount(0);
    await noSeriousAxeViolations(page);
  });

  test("online evals: who scored and the not-evaluated rate", async ({ page }) => {
    await page.goto("/alerts/online-evals");
    const section = page.getByRole("region", { name: "Online evals" });
    await expect(section.getByRole("columnheader", { name: "Not evaluated" })).toBeVisible();
    await expect(section.getByTitle(/^Judge: real model/).first()).toBeVisible();
    await noSeriousAxeViolations(page);
  });
});
