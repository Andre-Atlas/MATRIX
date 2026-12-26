// @vitest-environment jsdom
import React from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import {
  MOCK_SANDBOX_RUNS,
  MOCK_SANDBOX_TRANSCRIPTS,
} from "@/lib/sota-mocks";
import { SandboxesClient } from "./sandboxes-client";
import { InspectView } from "./inspect-view";
import { NewSandboxModal } from "./new-sandbox-modal";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("SandboxesClient", () => {
  it("renders 4 KPIs with accessible labels and Populated state table", () => {
    const runs = [...MOCK_SANDBOX_RUNS];
    const initialTranscripts = MOCK_SANDBOX_TRANSCRIPTS["sb-run-01"] || [];

    render(
      <SandboxesClient
        initialRuns={runs}
        initialTranscripts={initialTranscripts}
        initialSelectedRunId="sb-run-01"
      />,
    );

    // 4 KPIs
    const kpiSection = screen.getByLabelText("Agent Sandboxes Summary Metrics");
    expect(within(kpiSection).getByText("Sandbox Runs")).toBeTruthy();
    expect(within(kpiSection).getByText("Pass Rate")).toBeTruthy();
    expect(within(kpiSection).getByText("Avg Steps / Task")).toBeTruthy();
    expect(within(kpiSection).getByText("Active Containers")).toBeTruthy();

    // Table Headers
    const table = screen.getByRole("table", { name: "Sandbox Runs" });
    expect(within(table).getByText("Run ID")).toBeTruthy();
    expect(within(table).getByText("Dataset / Task")).toBeTruthy();
    expect(within(table).getByText("Solver")).toBeTruthy();
    expect(within(table).getByText("Scorer")).toBeTruthy();
    expect(within(table).getByText("Runtime")).toBeTruthy();
    expect(within(table).getByText("Steps")).toBeTruthy();
    expect(within(table).getByText("Tokens")).toBeTruthy();
    expect(within(table).getByText("Duration")).toBeTruthy();
    expect(within(table).getByText("Verdict")).toBeTruthy();
    expect(within(table).getByText("Started (UTC)")).toBeTruthy();

    // Rows
    expect(within(table).getByText("sb-run-01")).toBeTruthy();
    expect(within(table).getByText("Agent Code Refactor")).toBeTruthy();
    expect(within(table).getByText("sb-run-02")).toBeTruthy();
    expect(within(table).getByText("Web Scraper Fix")).toBeTruthy();
  });

  it("shows the scorer the run was created with, and never an invented one (Mac, 26/12)", () => {
    const run = { ...MOCK_SANDBOX_RUNS[0], scorer_config: { name: "file_exists", files: ["a.py"] } };
    render(<SandboxesClient initialRuns={[run]} initialTranscripts={[]} initialSelectedRunId={null} />);
    const table = screen.getByRole("table", { name: "Sandbox Runs" });
    expect(within(table).getByText("file_exists")).toBeTruthy();
    expect(within(table).queryByText("pytest")).toBeNull();
    expect(screen.queryByText("Local Sandbox")).toBeNull();
  });

  it("filters runs by search term, status, and runtime", () => {
    const runs = [...MOCK_SANDBOX_RUNS];
    render(<SandboxesClient initialRuns={runs} initialSelectedRunId={null} />);

    const table = screen.getByRole("table", { name: "Sandbox Runs" });

    // Search filter
    const searchInput = screen.getByPlaceholderText(/Filter by Run ID/i);
    fireEvent.change(searchInput, { target: { value: "scraper" } });

    expect(within(table).getByText("Web Scraper Fix")).toBeTruthy();
    expect(within(table).queryByText("Agent Code Refactor")).toBeNull();

    // Reset search
    fireEvent.change(searchInput, { target: { value: "" } });
    expect(within(table).getByText("Agent Code Refactor")).toBeTruthy();

    // Status filter
    const statusSelect = screen.getByLabelText("Filter by status");
    fireEvent.change(statusSelect, { target: { value: "failed" } });
    expect(within(table).getByText("SQL Migration Agent")).toBeTruthy();
    expect(within(table).queryByText("Agent Code Refactor")).toBeNull();
  });

  it("renders Empty state with CTA when runs list is empty", () => {
    render(<SandboxesClient initialRuns={[]} initialSelectedRunId={null} />);

    expect(screen.getByText("No Sandbox Runs Found")).toBeTruthy();
    expect(screen.getByText(/MATRIX Agent Sandboxes evaluate autonomous agents/)).toBeTruthy();
    expect(screen.getAllByRole("button", { name: "+ New Sandbox Run" })).toHaveLength(2);
    // Only Docker runs a task: the screen must not say that another runtime is ready.
    expect(document.body.textContent).not.toMatch(/k8s|kubernetes|local ready/i);
  });

  it("renders Error state with Retry button when initialError is present", () => {
    render(
      <SandboxesClient
        initialRuns={[]}
        initialSelectedRunId={null}
        initialError="Container cluster unreachable"
      />,
    );

    const alert = screen.getByRole("alert");
    expect(alert.textContent).toContain("Container cluster unreachable");
    expect(within(alert).getByRole("button", { name: "Retry" })).toBeTruthy();
  });

  describe("steps of a task, with the API's shapes (the list brings only a summary)", () => {
    const run = MOCK_SANDBOX_RUNS.find((r) => r.id === "sb-run-01")!;
    const full = MOCK_SANDBOX_TRANSCRIPTS["sb-run-01"][0];
    const summary = (task_key: string) => {
      const { steps: _s, scorer_details: _d, verified_artifacts: _a, project_id: _p, ...rest } = full;
      return { ...rest, id: task_key, task_key };
    };
    const json = (body: unknown, status = 200) =>
      new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

    it("fetches the detail of the selected task, once each, and shows its steps", async () => {
      const fetchMock = vi.fn(async (url: RequestInfo | URL) =>
        json({ ...full, task_key: String(url).endsWith("/b%20c") ? "a/b c" : "first" }));
      vi.stubGlobal("fetch", fetchMock);
      render(
        <SandboxesClient
          initialRuns={[run]}
          initialTranscripts={[summary("first"), summary("a/b c")]}
          initialSelectedRunId={run.id}
        />,
      );
      expect(screen.getByRole("status", { name: "Loading task transcript" })).toBeTruthy();
      expect(await screen.findByRole("region", { name: "Steps Timeline navigation" })).toBeTruthy();
      expect(screen.queryByText("No transcript steps recorded yet.")).toBeNull();

      fireEvent.click(screen.getByRole("button", { name: /^a\/b c/ }));
      expect(await screen.findByRole("region", { name: "Steps Timeline navigation" })).toBeTruthy();
      fireEvent.click(screen.getByRole("button", { name: /^first/ }));
      expect(fetchMock.mock.calls.map(([url]) => String(url))).toEqual([
        "/api/proxy/sandboxes/runs/sb-run-01/transcripts/first",
        "/api/proxy/sandboxes/runs/sb-run-01/transcripts/a/b%20c",
      ]);
    });

    it("opens the task of the link, and another run at its own first task", async () => {
      const fetchMock = vi.fn(async (url: RequestInfo | URL) =>
        json(String(url).endsWith("/transcripts") ? [summary("x"), summary("y")] : full));
      vi.stubGlobal("fetch", fetchMock);
      const other = { ...run, id: "sb-run-other", name: "Other run" };
      const props = {
        initialRuns: [run, other],
        initialTranscripts: [summary("first"), summary("second")],
        initialSelectedRunId: run.id,
      };
      const { unmount } = render(<SandboxesClient {...props} initialTaskKey="second" />);
      expect(screen.getByRole("button", { name: /^second/ }).getAttribute("aria-pressed")).toBe("true");
      await vi.waitFor(() => expect(String(fetchMock.mock.calls[0][0])).toContain("/transcripts/second"));

      fireEvent.click(screen.getByRole("button", { name: "Inspect run sb-run-other" }));
      expect((await screen.findByRole("button", { name: /^x/ })).getAttribute("aria-pressed")).toBe("true");
      unmount();

      render(<SandboxesClient {...props} initialTaskKey="gone" />);
      expect(screen.getByRole("button", { name: /^first/ }).getAttribute("aria-pressed")).toBe("true");
    });

    it("says so when the detail fails, and loads it on retry", async () => {
      const fetchMock = vi.fn().mockResolvedValueOnce(json({ detail: "database is away" }, 503)).mockResolvedValue(json(full));
      vi.stubGlobal("fetch", fetchMock);
      render(
        <SandboxesClient initialRuns={[run]} initialTranscripts={[summary(full.task_key)]} initialSelectedRunId={run.id} />,
      );
      const alert = await screen.findByRole("alert");
      expect(alert.textContent).toContain("database is away");
      expect(screen.queryByText("No transcript steps recorded yet.")).toBeNull();
      fireEvent.click(within(alert).getByRole("button", { name: "Retry" }));
      expect(await screen.findByRole("region", { name: "Steps Timeline navigation" })).toBeTruthy();
      expect(fetchMock).toHaveBeenCalledTimes(2);
    });

    it("a task without steps says there are none", async () => {
      vi.stubGlobal("fetch", vi.fn(async () => json({ ...full, steps: null })));
      render(
        <SandboxesClient initialRuns={[run]} initialTranscripts={[summary(full.task_key)]} initialSelectedRunId={run.id} />,
      );
      expect(await screen.findByText("No transcript steps recorded yet.")).toBeTruthy();
    });
  });

  it("opens New Sandbox Run modal on + New Sandbox Run button click and closes with Escape", () => {
    render(<SandboxesClient initialRuns={MOCK_SANDBOX_RUNS} />);

    const openBtn = screen.getByRole("button", { name: "+ New Sandbox Run" });
    fireEvent.click(openBtn);

    const dialog = screen.getByRole("dialog");
    expect(dialog).toBeTruthy();
    expect(dialog.getAttribute("aria-modal")).toBe("true");
    expect(within(dialog).getByText("New Sandbox Run")).toBeTruthy();

    // 3 sections
    expect(within(dialog).getByText("1. Task")).toBeTruthy();
    expect(within(dialog).getByText("2. Scorer")).toBeTruthy();
    expect(within(dialog).getByText("3. Limits")).toBeTruthy();

    // Close on Escape
    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});

describe("InspectView", () => {
  it("links the transcript to its trace, and shows — when none was recorded (W2, AND-127)", () => {
    const run = MOCK_SANDBOX_RUNS[0];
    const [first] = MOCK_SANDBOX_TRANSCRIPTS["sb-run-01"];
    // The list of the API has no steps: the link does not depend on them.
    const { rerender } = render(<InspectView run={run} transcripts={[{ ...first, steps: undefined, trace_id: "abc123" }]} onClose={vi.fn()} />);
    expect(screen.getByRole("link", { name: "Open in the trace inspector" }).getAttribute("href")).toBe("/traces/abc123");
    rerender(<InspectView run={run} transcripts={[{ ...first, trace_id: null }]} onClose={vi.fn()} />);
    expect(screen.queryByRole("link", { name: "Open in the trace inspector" })).toBeNull();
    expect(screen.getByText("not recorded")).toBeTruthy();
  });

  it("renders Split Panel with left timeline and right step detail tabs", () => {
    const run = MOCK_SANDBOX_RUNS[0];
    const transcripts = MOCK_SANDBOX_TRANSCRIPTS["sb-run-01"];
    const onClose = vi.fn();

    render(<InspectView run={run} transcripts={transcripts} onClose={onClose} />);

    // Left column: Steps Timeline
    const timelineRegion = screen.getByRole("region", {
      name: "Steps Timeline navigation",
    });
    expect(timelineRegion).toBeTruthy();

    // Steps badges and exit codes
    expect(within(timelineRegion).getByText("#01")).toBeTruthy();
    expect(within(timelineRegion).getByText("Bash")).toBeTruthy();
    expect(within(timelineRegion).getByText(/exit 1/)).toBeTruthy(); // step 1 failed in refactor

    expect(within(timelineRegion).getByText("#02")).toBeTruthy();
    expect(within(timelineRegion).getByText("Python")).toBeTruthy();

    expect(within(timelineRegion).getByText("#03")).toBeTruthy();
    expect(within(timelineRegion).getByText("File Edit")).toBeTruthy();

    expect(within(timelineRegion).getByText("#04")).toBeTruthy();
    expect(within(timelineRegion).getByText("Scorer")).toBeTruthy();

    // Right column: Step detail tabs
    const tablist = screen.getByRole("tablist", { name: "Step Detail Sections" });
    expect(tablist).toBeTruthy();
    const tabs = within(tablist).getAllByRole("tab");
    expect(tabs).toHaveLength(3);
    expect(tabs[0].textContent).toContain("stdout / stderr");
    expect(tabs[1].textContent).toContain("Modified Files Diff");
    expect(tabs[2].textContent).toContain("Scorer Verdict");
  });

  it("supports keyboard navigation with ArrowDown/ArrowUp across steps", () => {
    const run = MOCK_SANDBOX_RUNS[0];
    const transcripts = MOCK_SANDBOX_TRANSCRIPTS["sb-run-01"];
    const onClose = vi.fn();

    render(<InspectView run={run} transcripts={transcripts} onClose={onClose} />);

    const timelineRegion = screen.getByRole("region", {
      name: "Steps Timeline navigation",
    });

    // Initial step is #01
    expect(screen.getByText("Step #01")).toBeTruthy();

    // ArrowDown moves to step #02
    fireEvent.keyDown(timelineRegion, { key: "ArrowDown" });
    expect(screen.getByText("Step #02")).toBeTruthy();

    // ArrowDown moves to step #03
    fireEvent.keyDown(timelineRegion, { key: "ArrowDown" });
    expect(screen.getByText("Step #03")).toBeTruthy();

    // ArrowUp moves back to step #02
    fireEvent.keyDown(timelineRegion, { key: "ArrowUp" });
    expect(screen.getByText("Step #02")).toBeTruthy();
  });

  it("switches detail tabs with ArrowRight/ArrowLeft and displays diff lines with prefix + / -", () => {
    const run = MOCK_SANDBOX_RUNS[0];
    const transcripts = MOCK_SANDBOX_TRANSCRIPTS["sb-run-01"];
    const onClose = vi.fn();

    render(<InspectView run={run} transcripts={transcripts} onClose={onClose} />);

    // Select step #03 (which has diff)
    const step3Btn = screen.getByLabelText(/Step 3: File Edit/);
    fireEvent.click(step3Btn);

    const tablist = screen.getByRole("tablist", { name: "Step Detail Sections" });
    const tabs = within(tablist).getAllByRole("tab");

    // Press ArrowRight to move from stdout/stderr to Modified Files Diff
    fireEvent.keyDown(tabs[0], { key: "ArrowRight" });
    expect(tabs[1].getAttribute("aria-selected")).toBe("true");

    // In Modified Files Diff panel: check unified diff with prefix + and -
    const diffPanel = screen.getByRole("tabpanel");
    expect(diffPanel.textContent).toContain("+");
    expect(diffPanel.textContent).toContain("-");
    expect(diffPanel.textContent).toContain("validate_payload");

    // Press ArrowRight to move to Scorer Verdict
    fireEvent.keyDown(tabs[1], { key: "ArrowRight" });
    expect(tabs[2].getAttribute("aria-selected")).toBe("true");

    const verdictPanel = screen.getByRole("tabpanel");
    expect(verdictPanel.textContent).toContain("Task PASSED");
    expect(verdictPanel.textContent).toContain("Score: 1");
    expect(verdictPanel.textContent).toContain("unit_test");
  });
});

describe("NewSandboxModal", () => {
  it("focuses the first field when it opens, and does not take the focus back later", () => {
    vi.useFakeTimers();
    try {
      render(<NewSandboxModal open={true} onClose={vi.fn()} onCreated={vi.fn()} />);
      expect(document.activeElement).toBe(screen.getByLabelText(/Run Name/));
      const prompt = screen.getByLabelText(/Task Prompt/);
      prompt.focus();
      vi.advanceTimersByTime(1000);
      expect(document.activeElement).toBe(prompt);
    } finally {
      vi.useRealTimers();
    }
  });

  it("traps focus and validates required run name", () => {
    const onClose = vi.fn();
    const onCreated = vi.fn();

    render(<NewSandboxModal open={true} onClose={onClose} onCreated={onCreated} />);

    const dialog = screen.getByRole("dialog");
    expect(dialog).toBeTruthy();

    // Form submission without name triggers validation error alert
    const form = dialog.querySelector("form")!;
    fireEvent.submit(form);

    expect(within(dialog).getByRole("alert")).toBeTruthy();
    expect(within(dialog).getByRole("alert").textContent).toContain(
      "Please specify a sandbox run name",
    );
  });

  const open = () => {
    const calls: { url: string; body: Record<string, unknown> }[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init?: RequestInit) => {
        calls.push({ url: String(url), body: JSON.parse(String(init?.body)) });
        return new Response(JSON.stringify({ id: "r1", name: "r" }), { status: 201 });
      }),
    );
    const onCreated = vi.fn();
    render(<NewSandboxModal open={true} onClose={vi.fn()} onCreated={onCreated} />);
    const dialog = screen.getByRole("dialog");
    const fill = (label: RegExp, value: string) =>
      fireEvent.change(within(dialog).getByLabelText(label), { target: { value } });
    const submit = () => fireEvent.submit(dialog.querySelector("form")!);
    return { calls, onCreated, dialog, fill, submit };
  };

  // The same bodies are posted to the real API in server/tests/test_z1c10_sandbox_form_payload.py.
  it("sends only what the API accepts: an inspect run on the operator's model", async () => {
    const { calls, onCreated, fill, submit } = open();
    fill(/Run Name/, " sum ");
    fill(/Task Prompt/, "What is 17 + 25?");
    fill(/Expected Answer/, "42");
    submit();
    await vi.waitFor(() => expect(onCreated).toHaveBeenCalled());
    expect(calls).toHaveLength(1);
    expect(calls[0].url).toContain("sandboxes/runs");
    expect(calls[0].body).toEqual({
      name: "sum",
      runner_backend: "inspect",
      solver_config: {
        tasks: [{ task_key: "task-1", prompt: "What is 17 + 25?", expected_output: "42" }],
        max_tokens: 256,
      },
      scorer_config: { name: "includes" },
      sandbox_policy: { timeout_seconds: 600, memory_mb: 2048, cpus: 2 },
    });
  });

  it("asks for a pattern with regex and takes a rubric with llm_judge", async () => {
    const { calls, onCreated, dialog, fill, submit } = open();
    fill(/Run Name/, "r");
    fill(/Task Prompt/, "Say ok");
    fill(/^Scorer$/, "regex");
    expect(within(dialog).queryByLabelText(/Expected Answer/)).toBeNull();
    submit();
    expect(within(dialog).getByRole("alert").textContent).toContain("pattern");
    expect(calls).toHaveLength(0);
    fill(/Pattern/, "^ok$");
    submit();
    await vi.waitFor(() => expect(onCreated).toHaveBeenCalledTimes(1));
    expect(calls[0].body.scorer_config).toEqual({ name: "regex", pattern: "^ok$" });
    expect(calls[0].body.solver_config).toEqual({ tasks: [{ task_key: "task-1", prompt: "Say ok" }], max_tokens: 256 });

    fill(/^Scorer$/, "llm_judge");
    fill(/Expected Answer/, "ok");
    fill(/Rubric/, "Accept any case.");
    submit();
    await vi.waitFor(() => expect(onCreated).toHaveBeenCalledTimes(2));
    expect(calls[1].body.scorer_config).toEqual({ name: "llm_judge", rubric: "Accept any case." });
  });

  it("offers no invented dataset, refused backend or paid model", () => {
    const { dialog } = open();
    const options = [...dialog.querySelectorAll("option")].map((o) => o.getAttribute("value"));
    expect(options).toEqual(["includes", "match", "exact", "regex", "llm_judge"]);
    expect(dialog.textContent).not.toMatch(/ds-code|kubernetes|claude|gpt/i);
  });
});
