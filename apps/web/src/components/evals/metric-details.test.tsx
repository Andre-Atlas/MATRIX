// @vitest-environment jsdom
import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { ProxyError } from "@/lib/proxy-client";
import { NEW_METRICS, newMetricScores } from "@/lib/mock-new-metrics";
import type { MetricScore, MetricType } from "@/lib/types";

const proxyMock = vi.fn();
const push = vi.fn();
let canWrite = true;
vi.mock("@/lib/proxy-client", async (orig) => ({
  ...(await orig<typeof import("@/lib/proxy-client")>()),
  proxy: (...args: unknown[]) => proxyMock(...args),
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push, refresh: vi.fn() }) }));
vi.mock("@/components/auth/role-context", () => ({ useCan: () => canWrite }));

import { MetricDetail } from "./metric-details";
import { RejudgeButton } from "./rejudge-button";

beforeEach(() => {
  canWrite = true;
  proxyMock.mockReset();
  push.mockReset();
});
afterEach(cleanup);

const small = newMetricScores(0, true, false);
const spec = (type: MetricType) => NEW_METRICS.find((m) => m.type === type)!;
const show = (type: MetricType, score: MetricScore | undefined = small[type]) =>
  render(
    <ul>
      <MetricDetail spec={spec(type)} score={score} />
    </ul>,
  );
const body = () => document.body.textContent!;

describe("details of the new metrics", () => {
  it("context recall: each reference statement with its verdict and why it failed", () => {
    show("context_recall");
    expect(body()).toContain("1 of 2 found in the retrieved contexts");
    const missing = screen.getByText("Stop after five attempts.").closest("li")!;
    expect(missing.textContent).toContain("Not in the contexts");
    expect(missing.textContent).toContain("No context gives a limit of attempts.");
  });

  it("noise sensitivity: tells a mistake the contexts caused from another one", () => {
    show("noise_sensitivity");
    expect(body()).toContain("lower is better");
    expect(screen.getByText("Retries are safe for every request.").closest("li")!.textContent).toContain("Wrong, taken from the contexts");
    expect(screen.getByText("The limit resets at midnight.").closest("li")!.textContent).toContain("Wrong, not from those contexts");
  });

  it("factual correctness: both directions, with precision and recall", () => {
    show("factual_correctness");
    expect(body()).toContain("Answer checked against the reference: 1 of 2 · precision 0.50");
    expect(body()).toContain("Reference checked against the answer: 1 of 2 · recall 0.50");
  });

  it("entities: found and missing, without a judge", () => {
    show("context_entities_recall");
    expect(screen.getByText(/19\/12\/2026/).closest("li")!.textContent).toContain("Missing");
  });

  it("tool calls: the expected and the made call side by side, — on the side that has none", () => {
    show("tool_call_accuracy");
    const missing = screen.getByText(/Expected, not made/).closest("li")!;
    expect(within(missing).getByText("open_ticket")).toBeTruthy();
    expect(within(missing).getByText("—")).toBeTruthy();
    expect(screen.getByText(/Made, not expected/).closest("li")!.textContent).toContain("issue_refund");
  });

  it("dag: the path taken and the result", () => {
    show("dag");
    const steps = screen.getByText("has_citation").closest("ol")!;
    expect(within(steps).getAllByRole("listitem").map((li) => li.textContent!.replace(/\s+/g, " "))).toEqual([
      expect.stringContaining("true"),
      expect.stringMatching(/grounded judge.*false.*only partly followed/),
      expect.stringContaining("Result 0.50"),
    ]);
  });

  it("dag that stopped: the node is undecided and nothing reads as 0", () => {
    show("dag", { value: null, passed: null, reason: "not evaluated: node 'run' (code): no sandbox", not_evaluated: true, details: { not_evaluated: true, path: [{ node: "run", type: "code", result: null }] } });
    expect(body()).toContain("undecided");
    expect(body()).toContain("This cell could not be scored.");
    expect(body()).toContain("Result —");
    expect(body()).not.toContain("0.00");
  });

  it("conversation metrics: the turn each row is about, and a goal the judge inferred", () => {
    show("role_adherence");
    expect(screen.getByText("I will refund you today.").closest("li")!.textContent).toMatch(/Out of role.*turn 4/);
    cleanup();
    show("agent_goal_accuracy");
    expect(body()).toContain("goal inferred by the judge");
  });

  it("does not list verdicts that did not come from a real judge", () => {
    show("context_recall", { ...small.context_recall, judge_kind: "heuristic", judge_model: null, simulated: true });
    expect(screen.queryByText("Stop after five attempts.")).toBeNull();
    expect(body()).toContain("did not come from a real judge");
  });

  it("a cell with no score at all shows —", () => {
    render(
      <ul>
        <MetricDetail spec={spec("dag")} score={undefined} />
      </ul>,
    );
    expect(body()).toContain("—");
  });
});

describe("judge again", () => {
  it("asks once, starts a new experiment and opens it", async () => {
    proxyMock.mockResolvedValue({ id: "e2", status: "queued" });
    render(<RejudgeButton experimentId="e1" cells={12} />);
    fireEvent.click(screen.getByRole("button", { name: "Judge again" }));
    expect(proxyMock).not.toHaveBeenCalled();
    expect(body()).toContain("12 stored outputs");
    fireEvent.click(screen.getByRole("button", { name: "Start" }));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/experiments/e2"));
    expect(proxyMock).toHaveBeenCalledWith("POST", "experiments/e1/rejudge", {});
  });

  it("shows the error of the API and can be cancelled", async () => {
    proxyMock.mockRejectedValue(new ProxyError(422, "only a finished experiment can be rejudged"));
    render(<RejudgeButton experimentId="e1" cells={1} />);
    fireEvent.click(screen.getByRole("button", { name: "Judge again" }));
    fireEvent.click(screen.getByRole("button", { name: "Start" }));
    expect((await screen.findByRole("alert")).textContent).toContain("Only a finished experiment");
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("is hidden from a viewer", () => {
    canWrite = false;
    render(<RejudgeButton experimentId="e1" cells={1} />);
    expect(screen.queryByRole("button")).toBeNull();
  });
});
