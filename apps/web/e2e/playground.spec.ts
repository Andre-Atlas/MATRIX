import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

// AND-126 (W1, ciclo 10): the side-by-side playground, in mock mode. The mock serves support-copilot-lora@champion
// (v3), lists four Ollama models (llama3.2:1b is always down) and one simulated provider.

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

test.describe("playground (W1)", () => {
  test.beforeEach(async ({ page }) => {
    await login(page);
  });

  test("from a prompt version: run on three models, one of them down, and save an answer as a case", async ({ page }) => {
    await page.goto("/prompts/rag-answer?v=2");
    await page.getByRole("link", { name: "Run v2 in playground" }).click();
    await expect(page.getByRole("heading", { name: "Playground", level: 1 })).toBeVisible();
    await expect(page.getByRole("checkbox", { name: /matrix\/support-copilot-lora@champion/ })).toBeChecked();
    await expect(page.getByRole("checkbox", { name: /gpt-4o-mini|claude/ })).toHaveCount(0);
    await page.getByRole("checkbox", { name: "llama3.2:1b" }).check();
    await noAxeViolations(page);

    await page.getByRole("button", { name: "Run", exact: true }).click();
    const champion = page.getByRole("region", { name: "Answer of matrix/support-copilot-lora@champion" });
    await expect(champion.getByText("First token")).toBeVisible();
    await expect(page.getByRole("region", { name: "Answer of llama3.2:1b" }).getByText("failed", { exact: true })).toBeVisible();
    await expect(page.getByRole("region", { name: /^Answer of/ })).toHaveCount(3);
    // Side by side: the columns share their top edge.
    const tops = await page.getByRole("region", { name: /^Answer of/ }).evaluateAll((els) => els.map((e) => Math.round(e.getBoundingClientRect().top)));
    expect(new Set(tops).size).toBe(1);

    await champion.getByRole("button", { name: /^Save as case/ }).click();
    const form = page.getByRole("form", { name: "Save as case" });
    await expect(form.getByRole("textbox", { name: /^Expected answer/ })).not.toHaveValue("");
    await noAxeViolations(page);
    await form.getByRole("combobox", { name: "Dataset" }).selectOption({ label: "New dataset…" });
    await form.getByRole("textbox", { name: "New dataset name" }).fill("playground-e2e");
    await form.getByRole("button", { name: "Save case" }).click();
    await page.getByRole("link", { name: "View dataset" }).click();
    await page.waitForURL(/\/datasets\//);
    await expect(page.getByText("playground-e2e").first()).toBeVisible();
  });

  test("from a span of the inspector: its messages come filled in and stay linked", async ({ page }) => {
    await page.goto("/traces");
    await page.locator('#main a[href^="/traces/"]').first().click();
    await page.waitForURL(/\/traces\/[^/]+/);
    const open = page.getByRole("link", { name: "Open in playground" });
    if (!(await open.isVisible().catch(() => false))) {
      await page.locator('#main a[href*="span="]').filter({ hasText: /LLM/ }).first().click();
    }
    await open.click();
    await page.waitForURL(/\/playground\?trace=/);
    await expect(page.getByText("Replaying the span")).toBeVisible();
    await expect(page.getByLabel("Message 1", { exact: true })).not.toHaveValue("");
    await page.getByRole("button", { name: "Run", exact: true }).click();
    await expect(page.getByRole("region", { name: /^Answer of/ }).first()).toBeVisible();
    await noAxeViolations(page);
  });
});
