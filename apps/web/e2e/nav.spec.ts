import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { NAV, SECTIONS } from "../src/lib/nav";

// The grouped menu (docs/atlas/2026-12-25-otimizacao/proposta-de-menus.md), in mock mode: every item opens a screen that
// says its name, every tab keeps its item lit, and the addresses from before the change still open.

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
  await expect(page).toHaveTitle(/\S/);
  const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
  const bad = violations.filter((v) => v.impact === "moderate" || v.impact === "serious" || v.impact === "critical");
  expect(bad.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`)).toEqual([]);
}

test.beforeEach(async ({ page }) => {
  await login(page);
});

test("every menu item opens a screen that says its name, inside its group", async ({ page }) => {
  test.setTimeout(120_000);
  const menu = page.getByRole("navigation", { name: "Primary" });
  for (const { group, items } of NAV) {
    const scope = group ? menu.getByRole("group", { name: group, exact: true }) : menu;
    for (const item of items) {
      await scope.getByRole("link", { name: item.label, exact: true }).click();
      await page.waitForURL((u) => new URL(u).pathname === item.href);
      const section = Object.values(SECTIONS).find((s) => s.label === item.label);
      if (section) await expect(page.locator("[data-section]")).toHaveText(item.label);
      else await expect(page.getByRole("heading", { level: 1, name: item.label, exact: true })).toBeVisible();
      await expect(menu.locator('a[aria-current="page"]')).toHaveText(item.label);
    }
  }
});

test("the tabs keep the menu item lit and pass axe", async ({ page }) => {
  test.setTimeout(120_000);
  const menu = page.getByRole("navigation", { name: "Primary" });
  for (const section of Object.values(SECTIONS)) {
    await page.goto(section.tabs[0].href);
    for (const tab of section.tabs) {
      const tabs = page.getByRole("navigation", { name: `${section.label} views` });
      await tabs.getByRole("link", { name: tab.label, exact: true }).click();
      await page.waitForURL((u) => `${new URL(u).pathname}${new URL(u).search}` === tab.href);
      await expect(tabs.locator('a[aria-current="page"]')).toHaveText(tab.label);
      await expect(menu.locator('a[aria-current="page"]')).toHaveText(section.label);
      await expect(page.getByRole("heading", { level: 1 })).toHaveCount(1);
      await noAxeViolations(page);
    }
  }
});

test("addresses from before the grouped menu still open", async ({ page }) => {
  for (const [old, now] of [
    ["/annotations/rules/rule_slow_webhook?status=delivered", "/alerts/rules/rule_slow_webhook?status=delivered"],
    ["/training?tab=sweeps", "/sweeps?view=explore"],
    ["/training?tab=runs", "/training?tab=runs"],
    ["/sessions", "/sessions"],
    ["/runs", "/runs"],
    ["/sweeps", "/sweeps"],
    ["/blind-comparisons", "/blind-comparisons"],
    ["/alerts", "/alerts"],
  ]) {
    const response = await page.goto(old);
    expect(response?.status(), old).toBe(200);
    expect(`${new URL(page.url()).pathname}${new URL(page.url()).search}`).toBe(now);
  }
});
