import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

// AND-142 (W1, ciclo 11): the drift report screens, in mock mode. The mock holds dr_week (drift, four weeks in line),
// dr_small (too little data), dr_corpus (schema changes) and dr_failed. A new report goes from queued to done in 3 s.
// The monitors: dm_support (drift, ten runs) and dm_golden (off, no verdict).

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
  // After a click on a link the new page is drawn a moment before its title is.
  await expect(page).toHaveTitle(/\S/);
  const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
  const bad = violations.filter((v) => v.impact === "moderate" || v.impact === "serious" || v.impact === "critical");
  expect(bad.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`)).toEqual([]);
}

test.describe("drift reports (W1)", () => {
  test.beforeEach(async ({ page }) => {
    await login(page);
  });

  test("from the menu to a report: verdicts in words, histogram and its values", async ({ page }) => {
    await page.getByRole("navigation", { name: "Primary" }).getByRole("link", { name: "Drift", exact: true }).click();
    await expect(page.getByRole("heading", { name: "Drift", level: 1 })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Drift over time" })).toBeVisible();
    await noAxeViolations(page);

    await page.goto("/drift/dr_week");
    const columns = page.getByRole("table", { name: "Columns" });
    const latency = columns.getByRole("button", { name: /^latency_ms/ });
    await expect(latency).toHaveAttribute("aria-expanded", "true");
    await columns.getByText("Values of the histogram").click();
    await expect(columns.getByRole("region", { name: "Histogram values of latency_ms" })).toBeVisible();
    const model = columns.getByRole("button", { name: /^model/ });
    await model.focus();
    await page.keyboard.press("Enter");
    await expect(model).toHaveAttribute("aria-expanded", "true");
    await expect(page.getByRole("table", { name: "Text of input" })).toBeVisible();
    await noAxeViolations(page);
  });

  test("too little data, schema changes and a failure each have their own state", async ({ page }) => {
    await page.goto("/drift/dr_small");
    await expect(page.getByText("There is too little data to say whether anything changed.")).toBeVisible();
    await expect(page.getByText("No drift", { exact: true })).toHaveCount(0);
    await noAxeViolations(page);
    await page.goto("/drift/dr_corpus");
    await expect(page.getByRole("list", { name: "Columns and types that changed" }).getByRole("listitem")).toHaveCount(3);
    await noAxeViolations(page);
    await page.goto("/drift/dr_failed");
    await expect(page.locator("#main").getByRole("alert")).toContainText("line 212 is not valid JSON");
    await noAxeViolations(page);
  });

  test("create a report from two versions of a data set and wait for it", async ({ page }) => {
    await page.goto("/drift");
    await page.getByRole("link", { name: "New report" }).click();
    await expect(page.getByRole("heading", { name: "New drift report" })).toBeVisible();
    for (const [side, version] of [["Reference", "1"], ["Current", "3"]]) {
      const group = page.getByRole("group", { name: side });
      await group.getByRole("combobox", { name: "Source", exact: true }).selectOption("dataset_version");
      await group.getByRole("combobox", { name: "Data set", exact: true }).selectOption("support-corpus");
      await group.getByRole("combobox", { name: "Version", exact: true }).selectOption(version);
      await group.getByRole("combobox", { name: "File", exact: true }).selectOption("eval/golden.jsonl");
    }
    await page.getByText("Options", { exact: true }).click();
    await page.getByRole("textbox", { name: /^Name/ }).fill("Corpus v1 to v3");
    await noAxeViolations(page);
    await page.getByRole("button", { name: "Create report" }).click();
    await page.waitForURL(/\/drift\/dr_new_\d+$/);
    await expect(page.getByRole("heading", { name: "Corpus v1 to v3", level: 1 })).toBeVisible();
    await expect(page.getByRole("table", { name: "Columns" })).toBeVisible({ timeout: 20_000 });
    await expect(page.getByText("auto-refresh")).toHaveCount(0);
  });

  test("the windows of traces fill themselves in, and a missing one is named", async ({ page }) => {
    await page.goto("/drift/new");
    await page.getByRole("button", { name: "Create report" }).click();
    await expect(page.getByRole("form", { name: "New drift report" }).getByRole("alert")).toHaveText("Reference: say when the window starts.");
    await page.getByRole("button", { name: "Last 7 days against the 7 before" }).click();
    await expect(page.getByRole("group", { name: "Current" }).getByLabel(/^From/)).not.toHaveValue("");
    await noAxeViolations(page);
    await page.getByRole("button", { name: "Create report" }).click();
    await page.waitForURL(/\/drift\/dr_new_\d+$/);
  });
});

test.describe("drift monitors (W1)", () => {
  test.beforeEach(async ({ page }) => {
    await login(page);
  });

  test("from the list to a monitor, its last change and the report behind it", async ({ page }) => {
    await page.goto("/drift");
    const monitors = page.getByRole("table", { name: "Monitors" });
    await expect(monitors.getByText("No verdict yet")).toBeVisible();
    await monitors.getByRole("link", { name: "Support traces, day by day", exact: true }).click();
    await expect(page.getByRole("heading", { name: "Support traces, day by day", level: 1 })).toBeVisible();
    await noAxeViolations(page);
    await page.getByRole("table", { name: "State changes" }).getByRole("link").first().click();
    await page.waitForURL(/\/drift\/dmr_support_0$/);
    await expect(page.getByRole("group", { name: "Meaning of input" })).toBeVisible();
    await noAxeViolations(page);
    await page.getByRole("link", { name: "Run of a monitor" }).click();
    await page.waitForURL(/\/drift\/monitors\/dm_support$/);
  });

  test("an alert leads to the report that raised it", async ({ page }) => {
    await page.goto("/alerts");
    await expect(page.getByText(/Back to normal at/)).toBeVisible();
    await noAxeViolations(page);
    await page.getByRole("link", { name: "Drift report" }).first().click();
    await page.waitForURL(/\/drift\/dmr_support_\d$/);
  });

  test("a rule on a monitor, from the annotations page", async ({ page }) => {
    await page.goto("/annotations");
    const form = page.getByRole("form", { name: "Create rule" });
    // By role: the text of a label around a select has its options in it too.
    await form.getByRole("combobox", { name: "When", exact: true }).selectOption("drift");
    await form.getByLabel("Name", { exact: true }).fill("Any drift");
    await expect(form.getByLabel("Raise alert")).toBeChecked();
    await expect(form.getByLabel("Send to queue")).toHaveCount(0);
    await form.getByRole("combobox", { name: "Drift monitor" }).selectOption("dm_support");
    await noAxeViolations(page);
    await form.getByRole("button", { name: "Create rule" }).click();
    await expect(page.getByText("drift in monitor Support traces, day by day", { exact: true })).toBeVisible();
  });

  test("create a monitor, wait for its first run, turn it off and delete it", async ({ page }) => {
    await page.goto("/drift");
    await page.getByRole("link", { name: "New monitor" }).click();
    await expect(page.getByRole("heading", { name: "New drift monitor" })).toBeVisible();
    await noAxeViolations(page);
    await page.getByRole("textbox", { name: /^Name/ }).fill("Every hour");
    await page.getByRole("combobox", { name: "Runs every", exact: true }).selectOption("60");
    await page.getByRole("button", { name: "Create monitor" }).click();
    await page.waitForURL(/\/drift\/monitors\/dm_new_\d+$/);
    await expect(page.getByRole("table", { name: "State changes" })).toBeVisible({ timeout: 20_000 });
    await page.getByRole("button", { name: "Turn off" }).click();
    await expect(page.getByRole("button", { name: "Turn on" })).toBeVisible();
    await page.getByRole("button", { name: "Delete…" }).click();
    await noAxeViolations(page);
    await page.getByRole("button", { name: "Delete monitor" }).click();
    await page.waitForURL(/\/drift$/);
    await expect(page.getByRole("table", { name: "Monitors" })).toBeVisible();
    await expect(page.getByRole("link", { name: "Every hour", exact: true })).toHaveCount(0);
  });
});
