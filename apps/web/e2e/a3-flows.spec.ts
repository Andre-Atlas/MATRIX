import { expect, test } from "@playwright/test";

test.describe("A3 new screens & simulated provenance flows", () => {
  test("Gateway virtual keys + /data-sets + simulated provenance badges", async ({
    page,
  }) => {
    await page.goto("/login");
    await page.fill('input[name="email"]', "demo@example.com");
    await page.fill('input[name="password"]', "demo-password-123");
    await page.click('button[type="submit"]');
    await page.waitForURL((u) => new URL(u).pathname === "/projects");
    await page.click('li:has-text("Support Copilot") button:has-text("Open")');
    await page.waitForURL((u) => !new URL(u).pathname.startsWith("/projects"));

    // 1. /gateway: Virtual Keys create (one-time secret)
    await page.goto("/gateway");
    await expect(page.getByRole("heading", { name: /AI Gateway/i })).toBeVisible();

    await page.getByRole("tab", { name: "Virtual Keys" }).click();
    await page.getByRole("button", { name: /\+ Create Virtual Key/i }).first().click();
    await page.fill('input[placeholder*="playground-local"]', "e2e-local-key");
    await page.getByRole("button", { name: /^Create Key$/i }).click();
    await expect(page.getByText(/displayed only once/i)).toBeVisible();
    await page.getByRole("button", { name: /Dismiss/i }).click();

    // Trying a model lives in the Playground since AND-154.
    await page.getByRole("link", { name: "Try a model in the Playground" }).click();
    await expect(page.getByRole("heading", { name: "Playground", level: 1 })).toBeVisible();

    // 2. /data-sets: list -> detail -> diff
    await page.goto("/data-sets");
    await expect(page.getByText("support-corpus")).toBeVisible();
    await page.goto("/data-sets/support-corpus");
    await expect(page.getByText("train/shard-000.jsonl")).toBeVisible();
    await page.getByRole("tab", { name: "Version Diff" }).click();
    await expect(page.locator("table").getByText("train/shard-001.jsonl")).toBeVisible();

    // 3. Simulated badge flow on /vectors and /benchmarks
    await page.goto("/vectors");
    await expect(page.getByText("Simulated").first()).toBeVisible();
    await page.goto("/benchmarks");
    await expect(page.getByText("Llama-3.1-8B-Instruct").first()).toBeVisible();
  });
});
