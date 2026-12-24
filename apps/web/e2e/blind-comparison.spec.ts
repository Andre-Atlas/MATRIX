import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

// AND-126 (W1, ciclo 10): the blind comparison screens, in mock mode. The mock holds bc_done (finished, B
// preferred) and bc_open (two pairs voted). Each voting test creates its own comparison, so order does not matter.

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

const VARIANT_A = "v1 · gpt-4o-mini";
const VARIANT_B = "v2 · claude-haiku-4.5";

/** Start a comparison of three pairs from the form and land on the voting screen. */
async function start(page: Page) {
  await page.goto("/blind-comparisons");
  const form = page.getByRole("form", { name: "Start a blind comparison" });
  await form.getByRole("combobox", { name: "Side A" }).selectOption({ value: JSON.stringify(["exp_nightly_1108", VARIANT_A]) });
  await form.getByRole("combobox", { name: "Side B" }).selectOption({ value: JSON.stringify(["exp_prompt_v2_sweep", VARIANT_B]) });
  await form.getByLabel(/^Pairs/).fill("3");
  await form.getByRole("button", { name: "Start voting" }).click();
  await page.waitForURL(/\/blind-comparisons\/[^/]+\/vote$/);
  await expect(page.getByRole("heading", { name: "Input · pair 1" })).toBeVisible();
}

test.describe("blind comparison (W1)", () => {
  test.beforeEach(async ({ page }) => {
    await login(page);
  });

  test("list and finished comparison: result with its 95% interval", async ({ page }) => {
    await page.goto("/blind-comparisons");
    await expect(page.getByRole("heading", { name: "Blind comparison", level: 1 })).toBeVisible();
    await noAxeViolations(page);
    await page.getByRole("table", { name: "Blind comparisons" }).getByRole("link", { name: "Prompt v1 or v2, blind" }).click();
    await expect(page.getByRole("img", { name: /95% interval \d+% to \d+%/ })).toBeVisible();
    await expect(page.getByRole("region", { name: "Item by item" }).getByRole("row")).toHaveCount(7);
    await noAxeViolations(page);
  });

  test("the voting screen shows no side, on screen or in the page source", async ({ page }) => {
    await start(page);
    const secrets = ["gpt-4o-mini", "claude-haiku", "exp_nightly_1108", "exp_prompt_v2_sweep", "rag-answer nightly", "prompt v2 sweep"];
    const main = await page.locator("#main").innerHTML();
    const source = await (await page.request.get(page.url())).text();
    const next = await (await page.request.get(page.url().replace("/blind-comparisons/", "/api/proxy/blind-comparisons/").replace(/vote$/, "next"))).text();
    for (const s of secrets) {
      expect(main).not.toContain(s);
      expect(source).not.toContain(s);
      expect(next).not.toContain(s);
    }
    await expect(page.locator('#main a[href*="/experiments"]')).toHaveCount(0);
    await noAxeViolations(page);
  });

  test("vote with the arrow keys to the end and see the result", async ({ page }) => {
    await start(page);
    await expect(page.getByRole("progressbar")).toHaveAttribute("aria-valuetext", "0 of 3 pairs");
    for (const [i, key] of ["ArrowLeft", "ArrowDown", "ArrowRight"].entries()) {
      await expect(page.getByRole("heading", { name: `Input · pair ${i + 1}` })).toBeVisible();
      await page.waitForTimeout(450); // a press right after a new pair is ignored on purpose
      await page.keyboard.press(key);
    }
    await expect(page.getByRole("heading", { name: "Every pair has its votes" })).toBeVisible();
    await noAxeViolations(page);
    await page.getByRole("link", { name: "See the result" }).click();
    await expect(page.getByText(VARIANT_A, { exact: true })).toBeVisible();
    const result = page.getByRole("region", { name: "Result" });
    await expect(result.getByText("95% interval", { exact: true })).toBeVisible();
    await expect(page.getByRole("region", { name: "Item by item" }).getByRole("row")).toHaveCount(4);
  });

  test("the buttons vote too, and typing a comment does not", async ({ page }) => {
    await start(page);
    await page.waitForTimeout(450);
    await page.getByLabel(/^Comment/).fill("clearer");
    await page.keyboard.press("ArrowLeft");
    await expect(page.getByRole("heading", { name: "Input · pair 1" })).toBeVisible();
    await page.getByRole("button", { name: "Tie" }).click();
    await expect(page.getByRole("heading", { name: "Input · pair 2" })).toBeVisible();
    await page.getByRole("link", { name: "Stop for now" }).click();
    await expect(page.getByRole("link", { name: "Keep voting" })).toBeVisible();
    await expect(page.getByRole("table")).toHaveCount(0);
    await noAxeViolations(page);
  });
});
