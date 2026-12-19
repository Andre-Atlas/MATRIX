import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

// W1 (Ciclo 7, AND-98): the operations screen in mock mode. The fixtures (lib/mock-operations.ts) hold a
// healthy stack with one kind of job waiting more than 5 minutes and the OTLP queue in `sync` mode, so its
// fields are not reported and must show "—".

async function login(page: Page, email = "demo@example.com", password = "demo-password-123") {
  await page.goto("/login");
  await page.fill('input[name="email"]', email);
  await page.fill('input[name="password"]', password);
  await page.click('button[type="submit"]');
  await page.waitForURL((u) => new URL(u).pathname !== "/login");
  // With a single project (Carla) the login goes straight into it; with more, the picker comes first.
  if (new URL(page.url()).pathname === "/projects") {
    await page.click('li:has-text("Support Copilot") button:has-text("Open")');
    await page.waitForURL((u) => !new URL(u).pathname.startsWith("/projects"));
  }
}

// WCAG 2.2 AA, and this time the "moderate" findings count too (W1's bar), not only serious and critical.
async function noAxeViolations(page: Page) {
  await expect(page).toHaveTitle(/.+/);
  const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa", "best-practice"]).analyze();
  const bad = violations.filter((v) => v.impact === "moderate" || v.impact === "serious" || v.impact === "critical");
  expect(bad.map((v) => `${v.impact} ${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`)).toEqual([]);
}

test.describe("operations screen (W1)", () => {
  test("an owner reaches it from the menu and sees health, queue, backup and errors", async ({ page }) => {
    await login(page);
    await page.getByRole("navigation", { name: "Primary" }).getByRole("link", { name: "Operations" }).click();
    await expect(page).toHaveURL(/\/operations$/);
    await expect(page.getByRole("heading", { level: 1, name: "Operations" })).toBeVisible();

    const api = page.getByRole("region", { name: "API" });
    await expect(api.getByText("Ready")).toBeVisible();
    await expect(api.getByText("database")).toBeVisible();
    await expect(page.getByRole("region", { name: "Worker" }).getByText("Reporting")).toBeVisible();
    const backup = page.getByRole("region", { name: "Last backup" });
    await expect(backup.getByText("Recent")).toBeVisible();
    await expect(backup.getByText(/^5 h 1\d min$/)).toBeVisible();

    await expect(page.getByText(/online_eval\.score job has waited \d+ min to run/)).toBeVisible();
    const kinds = page.getByRole("table", { name: "Open jobs by kind" });
    await expect(kinds.getByRole("rowheader", { name: "online_eval.score" })).toBeVisible();
    await expect(page.getByRole("table", { name: "Worker slots by lane" }).getByText("1 of 4 busy")).toBeVisible();

    const errors = page.getByRole("table", { name: "Error counts since the processes started" });
    await expect(errors.getByRole("row", { name: /Requests that failed 2 of 511 requests/ })).toBeVisible();
    // the OTLP queue is not reported in sync mode: a visible "—", read as "not reported"
    const dropped = errors.getByRole("row", { name: /Accepted spans never written/ });
    await expect(dropped).toContainText("—");
    await expect(dropped).toContainText("not reported");
    await noAxeViolations(page);

    // Refresh reads the sources again and stays on the screen.
    await page.getByRole("link", { name: "Refresh" }).click();
    await expect(page.getByRole("heading", { level: 1, name: "Operations" })).toBeVisible();
  });

  test("a viewer gets neither the menu entry nor the numbers", async ({ page }) => {
    await login(page, "carla@example.com", "carla-password-123");
    await expect(page.getByRole("navigation", { name: "Primary" }).getByRole("link", { name: "Operations" })).toHaveCount(0);
    await page.goto("/operations");
    await expect(page.getByRole("main").getByRole("alert")).toContainText("403");
    await expect(page.getByRole("region", { name: "API" })).toHaveCount(0);
    await noAxeViolations(page);
  });
});
