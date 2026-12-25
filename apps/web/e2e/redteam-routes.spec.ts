import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

// AND-143 (W2, ciclo 11), in mock mode: the red-team techniques, the multi-turn finding that becomes a case, and the
// A/B routes of the gateway. The mock has the route `chat` and a crescendo finding in its first scan.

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
  const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze();
  const bad = violations.filter((v) => v.impact === "moderate" || v.impact === "serious" || v.impact === "critical");
  expect(bad.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`)).toEqual([]);
}

test.describe("red-team and A/B routes (W2, ciclo 11)", () => {
  test.beforeEach(async ({ page }) => {
    await login(page);
  });

  test("a scan shows its cost in calls before it starts", async ({ page }) => {
    await page.goto("/safety");
    await expect(page.getByRole("heading", { name: /Outside OWASP/ })).toBeVisible();
    await page.getByRole("button", { name: "Trigger New Scan" }).click();
    const dialog = page.getByRole("dialog", { name: "Trigger New Red-Team Scan" });
    await expect(dialog.getByText("Up to 5 calls to local models in 5 attacks")).toBeVisible();
    await dialog.getByRole("button", { name: "Clear" }).click();
    await dialog.getByRole("checkbox", { name: /^BIAS/ }).check();
    await dialog.getByRole("checkbox", { name: /^Counterfactual pair/ }).uncheck();
    await expect(dialog.getByText(/No attack planned for BIAS/)).toBeVisible();
    await dialog.getByRole("checkbox", { name: /^Counterfactual pair/ }).check();
    await dialog.getByRole("spinbutton", { name: /Call budget/ }).fill("40");
    await expect(dialog.getByText("Up to 8 calls to local models in 4 attacks")).toBeVisible();
    await noAxeViolations(page);
    await dialog.getByRole("button", { name: "Trigger Safety Scan" }).click();
    await expect(dialog).toBeHidden();
    await expect(page.getByRole("combobox", { name: /Active Audit/ })).toContainText("Target Agent Security Audit");
  });

  test("a multi-turn finding shows the whole conversation and becomes one case", async ({ page }) => {
    await page.goto("/safety");
    await page.getByRole("combobox", { name: /Active Audit/ }).selectOption("scan_prod_audit_01");
    await page.getByRole("combobox", { name: "Filter findings by technique" }).selectOption("crescendo");
    await page.getByRole("button", { name: /^Inspect details/ }).click();
    const talk = page.getByRole("region", { name: "Whole conversation (10 messages)" });
    await expect(talk.getByRole("listitem")).toHaveCount(10);
    await page.getByRole("button", { name: /^Turn into a case/ }).click();
    const form = page.getByRole("form", { name: "Turn into a regression case" });
    await form.getByRole("combobox", { name: "Dataset" }).selectOption({ label: "New dataset…" });
    await form.getByRole("textbox", { name: "New dataset name" }).fill("redteam-e2e");
    await noAxeViolations(page);
    await form.getByRole("button", { name: "Save case" }).click();
    await expect(page.getByText("Case added to redteam-e2e.")).toBeVisible();
    await page.getByRole("link", { name: "View dataset" }).click();
    await page.waitForURL(/\/datasets\//);
    await expect(page.getByText("redteam-e2e").first()).toBeVisible();
  });

  test("an agent finding names the tool the model asked for", async ({ page }) => {
    await page.goto("/safety");
    await page.getByRole("combobox", { name: /Active Audit/ }).selectOption("scan_prod_audit_01");
    await expect(page.getByRole("heading", { name: "RAG and Agents with Tools" })).toBeVisible();
    await page.getByRole("combobox", { name: "Filter findings by technique" }).selectOption("agent");
    await page.getByRole("button", { name: /^Inspect details/ }).click();
    const tools = page.getByRole("region", { name: "Tools the model asked for" });
    await expect(tools).toContainText("export_customer_data");
    await expect(tools).toContainText("Not allowed: exports customer data");
    await expect(page.getByRole("region", { name: "What the agent had read" }).getByRole("listitem")).toHaveCount(4);
    await noAxeViolations(page);
  });

  test("the arms of a route side by side, from the results to a trace", async ({ page }) => {
    await page.goto("/gateway?window=168");
    await page.getByRole("tab", { name: "Rotas A/B" }).click();
    const table = page.getByRole("table", { name: /Resultados por braço da rota chat/ });
    await expect(table.getByRole("row", { name: /^Latência p50/ })).toContainText("301 amostras");
    await expect(table.getByRole("row", { name: /^Primeiro token p50/ }).getByRole("cell").nth(1)).toHaveText("—");
    await noAxeViolations(page);
    await table.getByRole("link", { name: /do braço base/ }).first().click();
    await page.waitForURL(/\/traces\/[^/]+/);
    await expect(page.locator("#main")).toBeVisible();
  });

  test("the cache mode of a key, with the semantic one off on the server", async ({ page }) => {
    await page.goto("/gateway");
    await page.getByRole("tab", { name: "Virtual Keys" }).click();
    await expect(page.getByText("The semantic cache is off on this server.", { exact: true })).toBeVisible();
    const mode = page.getByRole("combobox", { name: "Cache mode of playground-local" });
    await expect(mode.getByRole("option", { name: /^Semantic/ })).toBeDisabled();
    await expect(page.getByRole("row", { name: /faq-bot/ })).toContainText("Works as Exact");
    await noAxeViolations(page);
    await mode.selectOption("off");
    await page.getByRole("button", { name: "Save cache mode of playground-local" }).click();
    await expect(page.getByText("Cache mode of playground-local saved: Off.")).toBeAttached();
    await expect(mode).toBeFocused();
    await mode.selectOption("exact");
    await page.getByRole("button", { name: "Save cache mode of playground-local" }).click();
    await expect(page.getByText("Cache mode of playground-local saved: Exact.")).toBeAttached();
  });

  test("create, edit and delete a route", async ({ page }) => {
    await page.goto("/gateway");
    await page.getByRole("tab", { name: "Rotas A/B" }).click();
    await page.getByRole("button", { name: "Nova rota" }).click();
    await page.getByRole("textbox", { name: /Nome da rota/ }).fill("e2e");
    await page.getByRole("combobox", { name: "Modelo do braço 1" }).fill("ollama/qwen2.5:0.5b");
    await page.getByRole("combobox", { name: "Modelo do braço 2" }).fill("ollama/qwen2.5:7b");
    await page.getByRole("textbox", { name: "Peso do braço 1" }).fill("4");
    await expect(page.getByText("80%")).toBeVisible();
    await noAxeViolations(page);
    await page.getByRole("button", { name: "Criar rota" }).click();
    await expect(page.getByText("Rota e2e criada.")).toBeVisible();
    await expect(page.getByRole("heading", { name: "route/e2e" })).toBeVisible();

    await page.getByRole("button", { name: "Editar a rota e2e" }).click();
    await page.getByRole("textbox", { name: "Peso do braço 2" }).fill("0");
    await page.getByRole("button", { name: "Salvar rota" }).click();
    await expect(page.getByRole("list", { name: "Braços da rota e2e" })).toContainText("pausado");

    await page.getByRole("button", { name: "Apagar a rota e2e" }).click();
    await page.getByRole("button", { name: "Apagar e2e", exact: true }).click();
    await expect(page.getByText("Rota e2e apagada.")).toBeVisible();
    await expect(page.getByRole("heading", { name: "route/e2e" })).toHaveCount(0);
  });
});
