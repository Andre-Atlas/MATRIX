// @vitest-environment jsdom
import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { ApiError } from "@/lib/api-error";
import { opsGet } from "@/lib/mock-ops";
import type { Rule } from "@/lib/types";

const apiGetMock = vi.fn();
const proxyMock = vi.fn();
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<typeof import("@/lib/api")>()),
  apiGet: (...args: unknown[]) => apiGetMock(...args),
}));
vi.mock("@/lib/proxy-client", async (orig) => ({
  ...(await orig<typeof import("@/lib/proxy-client")>()),
  proxy: (...args: unknown[]) => proxyMock(...args),
}));
vi.mock("next/navigation", () => ({
  notFound: () => {
    throw new Error("notFound");
  },
  useRouter: () => ({ push: vi.fn(), refresh: vi.fn() }),
}));
vi.mock("@/components/auth/role-context", () => ({ useCan: () => true }));

import RuleDeliveriesPage from "@/app/(app)/annotations/rules/[ruleId]/page";
import { RulesSection } from "./rules-section";

beforeEach(() => {
  apiGetMock.mockReset();
  apiGetMock.mockImplementation(async (path: string, params?: Record<string, string | number | undefined>) => opsGet(path, params));
  proxyMock.mockReset();
  proxyMock.mockResolvedValue({});
});
afterEach(cleanup);

const rules = () => (opsGet("/api/v1/rules") as { items: Rule[] }).items;

describe("rule form with a webhook", () => {
  it("asks for the receiver only when the action is picked, and posts a local one by default", async () => {
    render(<RulesSection rules={[]} datasets={[]} />);
    expect(screen.queryByLabelText("Receiver")).toBeNull();
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Slow" } });
    fireEvent.change(screen.getByLabelText("When"), { target: { value: "error" } });
    fireEvent.click(screen.getByLabelText("Send to queue"));
    fireEvent.click(screen.getByLabelText("Call a local webhook"));
    expect((screen.getByLabelText("Receiver") as HTMLInputElement).value).toBe("http://host.docker.internal:9099/matrix");
    fireEvent.click(screen.getByRole("button", { name: "Create rule" }));
    await waitFor(() => expect(proxyMock).toHaveBeenCalled());
    expect(proxyMock.mock.calls[0]).toEqual([
      "POST",
      "rules",
      {
        name: "Slow",
        enabled: true,
        condition: { status: "error" },
        actions: ["webhook"],
        webhook: { url: "http://host.docker.internal:9099/matrix", secret_ref: "MATRIX_RULE_SECRET_DEFAULT", template: "generic" },
      },
    ]);
  });

  it("links to the deliveries only for a rule with a webhook", () => {
    render(<RulesSection rules={rules()} datasets={[]} />);
    const links = screen.getAllByRole("link", { name: /^Webhook deliveries of/ });
    expect(links.map((l) => l.getAttribute("href"))).toEqual(["/annotations/rules/rule_slow_webhook"]);
  });
});

describe("deliveries of a rule", () => {
  const open = async (sp: { status?: string } = {}, ruleId = "rule_slow_webhook") =>
    render(await RuleDeliveriesPage({ params: Promise.resolve({ ruleId }), searchParams: Promise.resolve(sp) }));

  it("lists each status with its attempts, and — for what did not happen", async () => {
    await open();
    const rows = within(screen.getByRole("table", { name: "Webhook deliveries" })).getAllByRole("row").slice(1);
    expect(rows).toHaveLength(4);
    const failed = rows.find((r) => r.textContent!.includes("failed"))!;
    expect(failed.textContent).toContain("5 of 5");
    expect(within(failed).getAllByRole("listitem")).toHaveLength(5);
    expect(failed.textContent).toContain("The receiver answered HTTP 500");
    const queued = rows.find((r) => r.textContent!.includes("queued"))!;
    expect(queued.textContent).toContain("0 of 5");
    expect(within(queued).getAllByText("—").length).toBe(2);
    expect(rows.find((r) => r.textContent!.includes("skipped"))!.textContent).toContain("200 deliveries waiting");
  });

  it("a delivery of a drift rule links to the report, with no trace to open", async () => {
    apiGetMock.mockImplementation(async (path: string, params?: Record<string, string | number | undefined>) => {
      if (path.endsWith("/deliveries")) {
        const real = opsGet(path, params) as { items: object[] };
        return { ...real, items: [{ ...real.items[0], trace_id: null, drift_report_id: "0123456789abcdef" }] };
      }
      const real = opsGet(path, params) as { items: Rule[] };
      return path === "/api/v1/rules" ? { items: real.items.map((r) => ({ ...r, condition: { drift: { monitor_id: "fedcba9876543210", min_share: 0.3 } } })) } : real;
    });
    await open();
    expect(screen.getByText("drift in monitor fedcba98 ≥ 30%")).toBeTruthy();
    expect(within(screen.getByRole("table")).getAllByRole("row")[1].textContent).toContain("drift report 01234567");
    expect(within(screen.getByRole("table")).getAllByRole("link").map((l) => l.getAttribute("href"))).toEqual(["/drift/0123456789abcdef"]);
  });

  it("filters by status and ignores one it does not know", async () => {
    await open({ status: "delivered" });
    expect(screen.getAllByRole("row")).toHaveLength(2);
    cleanup();
    await open({ status: "junk" });
    expect(apiGetMock.mock.calls.at(-2)![1]).toMatchObject({ status: undefined });
  });

  it("a rule that never fired is empty; an unknown one is not found", async () => {
    await open({}, "rule_errors");
    expect(screen.getByText(/has not matched a trace/)).toBeTruthy();
    apiGetMock.mockRejectedValue(new ApiError(404, "{}"));
    await expect(open({}, "nope")).rejects.toThrow("notFound");
  });
});
