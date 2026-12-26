import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

// AND-80 (J4): the judge calibration screens and the not-evaluated alert, in mock mode.
// The mock holds three calibrations of the draft starter set: cal_qwen (qwen2.5:1.5b), cal_heur
// (heuristic, simulated) and cal_failed; and alert alr_4 from the "Faithfulness sample" online eval.

async function login(page: Page) {
  await page.goto("/login");
  await page.fill('input[name="email"]', "demo@example.com");
  await page.fill('input[name="password"]', "demo-password-123");
  await page.click('button[type="submit"]');
  await page.waitForURL((u) => new URL(u).pathname === "/projects");
  await page.click('li:has-text("Support Copilot") button:has-text("Open")');
  await page.waitForURL((u) => !new URL(u).pathname.startsWith("/projects"));
}

// Z1 do ciclo 5: `moderate` violations fail too, not only serious and critical ones.
async function noSeriousAxeViolations(page: Page) {
  const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
  const bad = violations.filter((v) => v.impact === "moderate" || v.impact === "serious" || v.impact === "critical");
  expect(bad.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`)).toEqual([]);
}

test.describe("judge calibration (J4)", () => {
  test.beforeEach(async ({ page }) => {
    await login(page);
  });

  test("list: agreement by judge model, draft set and failed run", async ({ page }) => {
    await page.goto("/judge");
    await expect(page.getByRole("heading", { name: "Judge calibration" })).toBeVisible();
    const byModel = page.getByRole("region", { name: "Agreement by judge model" });
    await expect(byModel.getByRole("columnheader", { name: /Spearman/ })).toBeVisible();
    await expect(byModel.getByTitle("Judge: real model qwen2.5:1.5b").first()).toBeVisible();
    await expect(byModel.getByTitle(/^Simulated · heuristic judge/).first()).toBeVisible();
    // The badge's reason is sr-only text now (no aria-label on a role-less span).
    await expect(page.getByText("Draft set: labels not reviewed by a person yet", { exact: true }).first()).toBeAttached();
    await expect(page.getByText("Draft labels", { exact: true }).first()).toBeVisible();
    const runs = page.getByRole("region", { name: "Calibrations" });
    await expect(runs.getByText("failed").first()).toBeVisible();
    await noSeriousAxeViolations(page);
  });

  test("detail: provenance, agreement per metric and the disagreements filtered by metric", async ({ page }) => {
    await page.goto("/judge/cal_qwen");
    const provenance = page.getByRole("region", { name: "Provenance" });
    await expect(provenance.getByText("Judge prompt hash")).toBeVisible();
    await expect(provenance.getByText("qwen2.5:1.5b")).toBeVisible();
    await expect(page.getByRole("region", { name: "Agreement per metric" }).getByRole("rowheader").first()).toBeVisible();
    const divergence = page.getByRole("region", { name: "Where judge and human disagree" });
    await expect(divergence.getByRole("table")).toBeVisible();
    // The badge itself (exact text), not the judge's reason that also says "not evaluated".
    await expect(divergence.getByText("Not evaluated", { exact: true }).first()).toBeVisible();
    await noSeriousAxeViolations(page);

    await page.getByRole("navigation", { name: "Filter disagreements by metric" }).getByRole("link", { name: "g_eval" }).click();
    await page.waitForURL((u) => new URL(u).searchParams.get("metric") === "g_eval");
    const metricCells = divergence.locator("tbody tr td:nth-child(2)");
    await expect(metricCells.first()).toBeVisible();
    const texts = await metricCells.allInnerTexts();
    expect(new Set(texts).size).toBe(1);
  });

  test("failed calibration shows its error", async ({ page }) => {
    await page.goto("/judge/cal_failed");
    await expect(page.getByRole("alert").filter({ hasText: /judge calls failed/ })).toBeVisible();
    await noSeriousAxeViolations(page);
  });

  test("calibrate the starter set: the run is queued and listed", async ({ page }) => {
    await page.goto("/judge");
    const form = page.getByRole("form", { name: "Start a calibration" });
    await form.getByRole("combobox", { name: /^Calibration set/ }).selectOption({ label: "judge-calibration-starter" });
    await form.getByRole("combobox", { name: /^Judge/ }).selectOption("fake");
    await form.getByRole("button", { name: "Calibrate" }).click();
    await expect(form.getByText("Calibration queued.")).toBeVisible();
    await expect(page.getByRole("region", { name: "Calibrations" }).getByText("queued").first()).toBeVisible();
  });

  test("online evals: the not-evaluated alert links to the alerts page with its source", async ({ page }) => {
    await page.goto("/alerts/online-evals");
    const section = page.getByRole("region", { name: "Online evals" });
    const alert = section.getByRole("link", { name: /Alert: too many not evaluated/ });
    await expect(alert).toBeVisible();
    await noSeriousAxeViolations(page);
    await alert.click();
    await page.waitForURL((u) => new URL(u).pathname === "/alerts");
    const row = page.getByRole("row").filter({ hasText: "the judge could not score" });
    await expect(row).toBeVisible();
    await expect(row.getByText("Faithfulness sample").first()).toBeVisible();
    await noSeriousAxeViolations(page);
  });
});
