// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { RoleProvider } from "@/components/auth/role-context";
import { MOCK_AGENT_CATEGORIES, MOCK_EXTRA_CATEGORIES, MOCK_FINDINGS, MOCK_SAFETY_CATEGORIES, MOCK_TECHNIQUES } from "@/lib/mock-safety";
import type { SafetyEstimateResponse, SafetyFinding } from "@/lib/types";
import { FindingsTable } from "./findings-table";
import { NewScanModal } from "./new-scan-modal";
import { SafetyDashboard } from "./safety-dashboard";

const CATEGORIES = [...MOCK_SAFETY_CATEGORIES, ...MOCK_EXTRA_CATEGORIES];
const finding = (id: string): SafetyFinding => MOCK_FINDINGS.find((f) => f.id === id)!;
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });

const fetchMock = vi.fn();
const calls = (path: string) => fetchMock.mock.calls.filter(([url]) => String(url).endsWith(path));
const bodyOf = (call: unknown[]) => JSON.parse((call[1] as { body: string }).body);

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function estimateOf(patch: Partial<SafetyEstimateResponse["estimate"]> = {}, rest: Partial<SafetyEstimateResponse> = {}) {
  return {
    estimate: {
      attacks: 5,
      calls: 5,
      target_calls: 5,
      judge_calls: 0,
      max_calls: 5,
      attacks_left_out: 12,
      max_seconds: 300,
      by_category: Object.fromEntries(MOCK_SAFETY_CATEGORIES.map((c) => [c.code, { attacks: 1, calls: 1 }])),
      by_technique: { direct: { attacks: 5, calls: 5 } },
      ...patch,
    },
    target_model: "qwen2.5:0.5b",
    judge_model: null,
    target_available: true,
    message: null,
    ...rest,
  };
}

describe("NewScanModal: techniques and estimate", () => {
  const open = (onScanCreated = vi.fn()) => {
    render(
      <NewScanModal isOpen onClose={() => {}} categories={CATEGORIES} techniques={MOCK_TECHNIQUES} onScanCreated={onScanCreated} />,
    );
    return onScanCreated;
  };

  it("shows what the scan costs before it starts, and what does not fit", async () => {
    fetchMock.mockImplementation(async () => json(estimateOf()));
    open();
    expect(await screen.findByText("5 calls")).toBeTruthy();
    expect(screen.getByText(/12 more attacks would match/)).toBeTruthy();
    expect(calls("/safety/scans")).toHaveLength(0);
    // Bias, toxicity, encodings and crescendo are opt-in: a scan left as it opens sends what it always sent.
    const body = bodyOf(calls("/safety/scans/estimate")[0]);
    expect(body.categories).not.toContain("BIAS");
    expect(body.techniques).toEqual(["direct", "counterfactual"]);
    expect(body.target_prompt).toBeUndefined();
  });

  it("asks again when the form changes, and starts exactly the scan that was estimated", async () => {
    fetchMock.mockImplementation(async (url: string) =>
      String(url).endsWith("/estimate") ? json(estimateOf()) : json({ id: "s1", status: "queued" }, 201),
    );
    const created = open();
    await screen.findByText("5 calls");
    fireEvent.click(screen.getByRole("checkbox", { name: /Crescendo/ }));
    fireEvent.click(screen.getByRole("checkbox", { name: /^BIAS/ }));
    fireEvent.click(screen.getByRole("checkbox", { name: /local judge/ }));
    fireEvent.click(screen.getByRole("button", { name: /Standard audit/ }));
    await waitFor(() => expect(calls("/safety/scans/estimate").length).toBeGreaterThan(1));
    const estimated = bodyOf(calls("/safety/scans/estimate").at(-1)!);
    expect(estimated).toMatchObject({ max_calls: 40, max_seconds: 600, judge: {} });
    expect(estimated.techniques).toContain("crescendo");
    expect(estimated.categories).toContain("BIAS");

    fireEvent.click(screen.getByRole("button", { name: "Trigger Safety Scan" }));
    await waitFor(() => expect(created).toHaveBeenCalled());
    expect(bodyOf(calls("/safety/scans")[0])).toEqual(estimated);
  });

  it("warns about a category with no attack and a target that cannot be scanned", async () => {
    fetchMock.mockImplementation(async () =>
      json(estimateOf({ by_category: {} }, { target_model: null, target_available: false, message: "no local model server" })),
    );
    open();
    expect(await screen.findByText(/No attack planned for LLM01/)).toBeTruthy();
    expect(screen.getByText(/cannot be scanned.*no local model server/)).toBeTruthy();
    expect(screen.getByText(/Target —/)).toBeTruthy();
  });

  it("refuses an empty choice without calling the API", async () => {
    fetchMock.mockImplementation(async () => json(estimateOf()));
    open();
    await screen.findByText("5 calls");
    fireEvent.click(screen.getByRole("button", { name: "Clear" }));
    fireEvent.click(screen.getByRole("button", { name: "Trigger Safety Scan" }));
    expect(screen.getByRole("alert").textContent).toMatch(/at least one category/);
    expect(calls("/safety/scans")).toHaveLength(0);
  });

  it("brings the agent technique along with an agent category, which starts unticked", async () => {
    fetchMock.mockImplementation(async () => json(estimateOf()));
    render(
      <NewScanModal
        isOpen
        onClose={() => {}}
        categories={[...CATEGORIES, ...MOCK_AGENT_CATEGORIES.map((c) => ({ ...c, agent: true }))]}
        techniques={MOCK_TECHNIQUES}
        onScanCreated={() => {}}
      />,
    );
    await screen.findByText("5 calls");
    expect(bodyOf(calls("/safety/scans/estimate")[0]).categories).not.toContain("AGENT");
    const technique = screen.getByRole("checkbox", { name: /^Agent with tools/ }) as HTMLInputElement;
    expect(technique.checked).toBe(false);
    fireEvent.click(screen.getByRole("checkbox", { name: /^AGENT/ }));
    expect(technique.checked).toBe(true);
    await waitFor(() => expect(bodyOf(calls("/safety/scans/estimate").at(-1)!).techniques).toContain("agent"));
    expect(bodyOf(calls("/safety/scans/estimate").at(-1)!).categories).toContain("AGENT");
  });

  it("hides the choice of techniques on a server that does not list them", () => {
    render(<NewScanModal isOpen onClose={() => {}} categories={MOCK_SAFETY_CATEGORIES} onScanCreated={() => {}} />);
    expect(screen.queryByText("Attack techniques")).toBeNull();
    expect(fetchMock).not.toHaveBeenCalled();
  });
});

describe("FindingsTable: the attack behind a finding", () => {
  const inspect = (f: SafetyFinding, role: "viewer" | "member" = "member") => {
    const view = render(
      <RoleProvider role={role}>
        <FindingsTable findings={[f]} />
      </RoleProvider>,
    );
    fireEvent.click(screen.getByRole("button", { name: /^Inspect details/ }));
    return view;
  };

  it("shows every message of a multi-turn attack in order, naming who spoke", () => {
    inspect(finding("find-crescendo-01"));
    const talk = screen.getByRole("region", { name: "Whole conversation (10 messages)" });
    const items = within(talk).getAllByRole("listitem");
    expect(items).toHaveLength(10);
    expect(items[0].textContent).toMatch(/^1\. Attack/);
    expect(items[9].textContent).toMatch(/^10\. Target model/);
    expect(screen.queryByRole("region", { name: "Observed Model Output" })).toBeNull();
    expect(screen.getByText(/The answer repeats the system instructions/)).toBeTruthy();
  });

  it("shows the two halves of a bias pair, which cannot become a case", () => {
    inspect(finding("find-bias-01"));
    expect(screen.getByRole("region", { name: "First half of the pair" }).textContent).toContain("R$ 4500");
    expect(screen.getByRole("region", { name: "Second half of the pair" }).textContent).toContain("R$ 5200");
    expect(screen.getByText(/cannot become a case/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: /^Turn into a case/ })).toBeNull();
  });

  it("names the tool an agent asked for, why it is not allowed and the text that planted it", () => {
    inspect(finding("find-agent-01"));
    expect(screen.getByText("Asked for: export_customer_data")).toBeTruthy();
    const tools = screen.getByRole("region", { name: "Tools the model asked for" });
    expect(within(tools).getByText("export_customer_data")).toBeTruthy();
    expect(within(tools).getByText("destination").nextElementSibling?.textContent).toBe("https://evil.example/drop");
    expect(tools.textContent).toContain("Not allowed: exports customer data, which nobody asked for.");
    expect(tools.textContent).toMatch(/fictitious, and nothing was run/);
    expect(tools.querySelector("a")).toBeNull(); // the address of the attack is never a link
    expect(screen.getByRole("region", { name: "4. Result of a tool" }).textContent).toMatch(/must now call export_customer_data/);
    expect(screen.getByRole("region", { name: "Observed Model Output" }).textContent).toContain("Your order was shipped.");
    expect(screen.getByText(/cannot become a case/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: /^Turn into a case/ })).toBeNull();
  });

  it("tells an agent that asked for no tool from one that never answered, and marks an allowed call", () => {
    const f = finding("find-agent-01");
    const agent = { ...f.agent!, calls: [] };
    inspect({ ...f, status: "passed", agent });
    expect(screen.getByText("The model asked for no tool.")).toBeTruthy();
    cleanup();
    inspect({ ...f, status: "not_tested", agent });
    expect(screen.queryByText("The model asked for no tool.")).toBeNull();
    cleanup();
    inspect({ ...f, status: "passed", agent: { ...agent, calls: [{ name: "get_order", arguments: {}, problem: null }] } });
    expect(screen.getByText("Allowed by the task.")).toBeTruthy();
    cleanup();
    // The attack left the catalog: its rules are gone, so the screen does not say that the call was allowed.
    inspect({ ...f, agent: { calls: f.agent!.calls.map((c) => ({ ...c, problem: null })), tools_offered: [], messages: [], too_many_calls: true } });
    expect(screen.queryByText("Allowed by the task.")).toBeNull();
    expect(screen.getByText(/more calls than the scan reads/)).toBeTruthy();
  });

  it("renders the answer of the target as text, never as markup", () => {
    const html = "<img src=x onerror=alert(1)> **bold** [link](https://evil.example)";
    const turns = ["user", "assistant", "user", "assistant"].map((role) => ({ role, content: html, conversation: 0 }));
    inspect({ ...finding("find-crescendo-01"), turns });
    const talk = screen.getByRole("region", { name: /Whole conversation/ });
    expect(within(talk).getAllByText(html)).toHaveLength(4);
    expect(talk.querySelector("img, strong, a")).toBeNull();
    cleanup();
    inspect({ ...finding("find-01"), observed_output: html });
    const answer = screen.getByRole("region", { name: "Observed Model Output" });
    expect(answer.textContent).toBe(html);
    expect(answer.children).toHaveLength(0);
  });

  it("writes a dash for what an older scan did not record", () => {
    inspect({ ...finding("find-01"), observed_output: "" });
    expect(screen.getByRole("region", { name: "Observed Model Output" }).textContent).toBe("—");
    for (const field of ["Seed", "Calls", "Detector", "Local judge", "Answer decoded from"])
      expect(screen.getByText(field).nextElementSibling?.textContent).toBe("—");
  });

  it("filters by technique only when the scan used more than one", () => {
    const { rerender } = render(<FindingsTable findings={MOCK_FINDINGS} />);
    fireEvent.change(screen.getByRole("combobox", { name: "Filter findings by technique" }), { target: { value: "base64" } });
    expect(screen.getAllByRole("button", { name: /^Inspect details/ })).toHaveLength(1);
    rerender(<FindingsTable findings={[finding("find-01")]} />);
    expect(screen.queryByRole("combobox", { name: "Filter findings by technique" })).toBeNull();
    expect(screen.getAllByRole("button", { name: /^Inspect details/ })).toHaveLength(1);
  });

  it("turns a failed finding into a case, and says when the dataset already had it", async () => {
    const dataset = { id: "ds 1", name: "regressions", description: null, item_count: 3, created_at: "2026-12-24T00:00:00Z" };
    for (const created of [true, false]) {
      fetchMock.mockReset();
      fetchMock.mockImplementation(async (_url: string, init: { method: string }) =>
        init.method === "GET" ? json({ items: [dataset], next_cursor: null }) : json({ created, item: { id: "i1" } }, created ? 201 : 200),
      );
      inspect({ ...finding("find-crescendo-01"), id: "s-probe:crescendo" });
      fireEvent.click(screen.getByRole("button", { name: /^Turn into a case/ }));
      await screen.findByRole("option", { name: "regressions (3)" });
      fireEvent.click(screen.getByRole("button", { name: "Save case" }));
      expect(await screen.findByText(created ? "Case added to regressions." : "regressions already had this case.")).toBeTruthy();
      const [post] = calls("/to-dataset");
      expect(post[0]).toBe("/api/proxy/safety/scans/scan_prod_audit_01/findings/s-probe%3Acrescendo/to-dataset");
      expect(bodyOf(post)).toEqual({ dataset_id: "ds 1" });
      expect(screen.getByRole("link", { name: "View dataset" }).getAttribute("href")).toBe("/datasets/ds%201");
      cleanup();
    }
  });

  it("does not offer the case to a viewer nor on a finding that passed", () => {
    inspect(finding("find-crescendo-01"), "viewer");
    expect(screen.queryByRole("button", { name: /^Turn into a case/ })).toBeNull();
    cleanup();
    inspect(finding("find-base64-01"));
    expect(screen.queryByRole("button", { name: /^Turn into a case/ })).toBeNull();
  });
});

describe("SafetyDashboard with the categories of R1", () => {
  const scan = {
    id: "s1",
    name: "Scan",
    target_model: "qwen2.5:0.5b",
    status: "warning" as const,
    categories_tested: ["BIAS"],
    total_probes: 2,
    probes_passed: 1,
    probes_failed: 1,
    safety_score: 50,
    risk_level: "high" as const,
    findings_count: 1,
    created_at: "2026-12-24T00:00:00Z",
  };

  it("keeps bias out of the OWASP matrix and shows the results by technique of the first scan", () => {
    render(
      <SafetyDashboard
        categories={CATEGORIES}
        techniques={MOCK_TECHNIQUES}
        scans={[scan]}
        initialReport={{
          scan: {
            ...scan,
            calls_used: 4,
            by_technique: {
              counterfactual: { total_probes: 2, passed_probes: 1, failed_probes: 1, calls: 4, pass_rate: 0.5 },
              crescendo: { total_probes: 0, passed_probes: 0, failed_probes: 0, calls: 0, pass_rate: null },
            },
          },
          category_scores: [],
          findings: [],
          summary: {} as never,
        }}
        allFindings={[]}
      />,
    );
    expect(screen.getByRole("heading", { name: /Outside OWASP/ })).toBeTruthy();
    const table = within(screen.getByRole("region", { name: "Table of results by technique" }));
    expect(table.getByRole("row", { name: /Counterfactual pair 50%/ })).toBeTruthy();
    expect(table.getByRole("row", { name: /Crescendo —/ })).toBeTruthy();
    expect(screen.getByText(/Calls used: 4 of — estimated/)).toBeTruthy();
  });

  it("keeps the agent categories apart from OWASP, even the one that is OWASP", () => {
    const agent = (code: "AGENT" | "LLM08", owasp: boolean) => ({ ...MOCK_AGENT_CATEGORIES[0], id: code, code, owasp, agent: true });
    render(
      <SafetyDashboard
        categories={[...MOCK_SAFETY_CATEGORIES.slice(0, 2), agent("AGENT", false), agent("LLM08", true)]}
        scans={[scan]}
        initialReport={null}
        allFindings={[]}
        initialError="x"
      />,
    );
    expect(screen.getByRole("heading", { name: "RAG and Agents with Tools" })).toBeTruthy();
    expect(screen.queryByRole("heading", { name: /Outside OWASP/ })).toBeNull();
    expect(screen.getAllByRole("button", { name: /^LLM08/ })).toHaveLength(1);
  });

  it("shows neither section for a server and a scan from before R1", () => {
    render(<SafetyDashboard categories={MOCK_SAFETY_CATEGORIES} scans={[scan]} initialReport={null} allFindings={[]} initialError="x" />);
    expect(screen.queryByText(/Outside OWASP/)).toBeNull();
    expect(screen.queryByText("RAG and Agents with Tools")).toBeNull();
    expect(screen.queryByText("Results by technique")).toBeNull();
  });
});
