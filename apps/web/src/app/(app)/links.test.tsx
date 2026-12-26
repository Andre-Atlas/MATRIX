// Every link between areas approved on 2026-12-25 (docs/atlas/2026-12-25-otimizacao/proposta-de-menus.md), rendered
// from the mock server: the origin screen has it, and it goes where the table says. e2e/links.spec.ts clicks them.
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "@/lib/api-error";
import { mockGet } from "@/lib/mock-api";
import type { KnowledgeGap, VectorCluster } from "@/lib/types";

const { apiGetMock } = vi.hoisted(() => ({ apiGetMock: vi.fn() }));
vi.mock("@/lib/api", async () => {
  const { ApiError: Err } = await import("@/lib/api-error");
  return { apiGet: apiGetMock, ApiError: Err, isNotFound: (e: unknown) => e instanceof Err && e.status === 404 };
});
vi.mock("next/navigation", () => ({
  notFound: () => {
    throw new Error("notFound");
  },
  redirect: (to: string) => {
    throw new Error(`redirect ${to}`);
  },
  unstable_rethrow: () => undefined,
  useRouter: () => ({ refresh: vi.fn(), push: vi.fn(), replace: vi.fn() }),
  usePathname: () => "/",
  useSearchParams: () => new URLSearchParams(),
}));
vi.mock("@xyflow/react", () => ({
  Background: () => null,
  Controls: () => null,
  Handle: () => null,
  MarkerType: { ArrowClosed: "arrowclosed" },
  Position: { Left: "left", Right: "right" },
  ReactFlow: ({ nodes, onNodeClick }: { nodes: { id: string }[]; onNodeClick: (e: unknown, n: { id: string }) => void }) => (
    <div>
      {nodes.map((n) => (
        <button key={n.id} type="button" onClick={(e) => onNodeClick(e, n)}>
          node {n.id}
        </button>
      ))}
    </div>
  ),
}));

import ExperimentPage from "./experiments/[experimentId]/page";
import ExperimentsPage from "./experiments/page";
import GatewayPage from "./gateway/page";
import JudgePage from "./judge/page";
import CalibrationPage from "./judge/[calibrationId]/page";
import ModelsPage from "./models/page";
import RunPage from "./runs/[id]/page";
import RunsPage from "./runs/page";
import TracePage from "./traces/[traceId]/page";
import LineagePage from "./lineage/page";
import { AbRoutesPanel } from "@/components/gateway/ab-routes-panel";
import { ClusterGapList } from "@/components/vectors/cluster-gap-list";
import { RoleProvider } from "@/components/auth/role-context";
import BenchmarksPage from "./benchmarks/page";
import TrainingPage from "./training/page";
import DataSetPage from "./data-sets/[name]/page";
import PromptPage from "./prompts/[...name]/page";

const P = <T,>(v: T) => Promise.resolve(v);
const href = (name: string | RegExp) => screen.getByRole("link", { name }).getAttribute("href");

beforeEach(() => {
  apiGetMock.mockReset();
  apiGetMock.mockImplementation((path: string, params?: Record<string, string | number | undefined>) => mockGet(path, params ?? {}));
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ items: [] }), { status: 200, headers: { "content-type": "application/json" } })));
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("run", () => {
  const open = async (id: string) => render(await RunPage({ params: P({ id }), searchParams: P({}) }));

  it("opens its data file, at the version it used", async () => {
    await open("run_llama3_sft");
    const linked = within(screen.getByRole("region", { name: "Linked" }));
    expect(linked.getByRole("link", { name: "support-corpus v2" }).getAttribute("href")).toBe("/data-sets/support-corpus?version=2");
    expect(href(/Everything linked to this run/)).toBe("/lineage?node=run%3Arun_llama3_sft");
  });

  it("opens the sweep and the model version it was registered as", async () => {
    await open("run-lora-01");
    const linked = within(screen.getByRole("region", { name: "Linked" }));
    const to = linked.getAllByRole("link").map((a) => a.getAttribute("href"));
    expect(to).toContain("/sweeps/swp-tpe-01");
    expect(to).toContain("/models?version=mv-lora-v3");
    expect(document.querySelector("[aria-disabled]")).toBeNull();
  });

  it("shows an external dataset id as text, and still opens when the lineage fails", async () => {
    await open("run_qwen_dpo");
    expect(screen.queryByRole("link", { name: /dsv_ultrafeedback_v3/ })).toBeNull();
    expect(screen.getByText(/dsv_ultrafeedback_v3/)).toBeTruthy();
    cleanup();
    apiGetMock.mockImplementation((path: string, params?: Record<string, string>) =>
      path === "/api/v1/lineage" ? Promise.reject(new ApiError(500, "{}")) : mockGet(path, params ?? {}),
    );
    await open("run_llama3_sft");
    expect(screen.getByText("dsfv-support-v2")).toBeTruthy();
  });
});

describe("data file", () => {
  it("opens at the version asked for and lists the runs that used it", async () => {
    render(await DataSetPage({ params: P({ name: "support-corpus" }), searchParams: P({ version: "2" }) }));
    expect(href(/Runs that used v2/)).toBe("/runs?dataset_version=dsfv-support-v2");
    cleanup();
    render(await RunsPage({ searchParams: P({ dataset_version: "dsfv-support-v2" }) }));
    expect(screen.getByRole("link", { name: "llama-3-8b-sft-openhermes" })).toBeTruthy();
    expect(screen.queryByRole("link", { name: /resnet/i })).toBeNull();
    expect(href("Show all runs")).toBe("/runs");
  });
});

describe("model registry", () => {
  it("opens a version by its own id, on its model, and the version opens its run", async () => {
    render(await ModelsPage({ searchParams: P({ version: "mv-llm-v2" }) }));
    expect(document.querySelector('tr[aria-current="true"]')?.textContent).toContain("v2");
    expect(href("run-qlora-03")).toBe("/runs/run-qlora-03");
  });

  it("says so when the version is not in the registry", async () => {
    render(await ModelsPage({ searchParams: P({ version: "mv-nope" }) }));
    expect(screen.getByText(/not in this project's registry/)).toBeTruthy();
  });
});

describe("judge", () => {
  it("an experiment scored by a model leads to that judge's calibrations", async () => {
    render(await ExperimentPage({ params: P({ experimentId: "exp_real_judge" }), searchParams: P({}) } as never));
    expect(href("How far to trust it")).toBe("/judge?model=qwen2.5%3A1.5b");
  });

  it("the list keeps only the judge asked for, and each calibration leads to its golden dataset", async () => {
    render(await JudgePage({ searchParams: P({ model: "no-such-judge" }) }));
    expect(screen.getByText("This judge has not been calibrated yet")).toBeTruthy();
    cleanup();
    const { items } = (await mockGet("/api/v1/judge/calibrations", {})) as { items: { id: string; set: { dataset_id: string } }[] };
    render(await CalibrationPage({ params: P({ calibrationId: items[0].id }), searchParams: P({}) }));
    expect(href("Open the labeled cases")).toBe(`/datasets/${items[0].set.dataset_id}`);
  });
});

describe("prompt", () => {
  it("leads to the experiments that run it", async () => {
    render(await PromptPage({ params: P({ name: ["support-answer"] }), searchParams: P({}) }));
    expect(href("Experiments with this prompt")).toBe("/experiments?prompt=support-answer");
    cleanup();
    render(await ExperimentsPage({ searchParams: P({ prompt: "rag-answer" }) }));
    expect(screen.getAllByRole("row").length).toBeGreaterThan(1);
    cleanup();
    render(await ExperimentsPage({ searchParams: P({ prompt: "never-used" }) }));
    expect(screen.getByText("No experiment runs this prompt yet")).toBeTruthy();
  });
});

describe("gateway", () => {
  it("a traced call opens its own line of the log", async () => {
    render(await TracePage({ params: P({ traceId: "0af7651916cd43dd8448eb211c80319c" }), searchParams: P({}) }));
    expect(href("req-gw-a9b1c2d3")).toBe("/gateway?request=req-gw-a9b1c2d3");
    cleanup();
    render(await GatewayPage({ searchParams: P({ request: "req-gw-a9b1c2d3" }) }));
    expect(screen.getByRole("tab", { selected: true }).textContent).toMatch(/Recent Logs \(1\)/);
    expect(href("Show all calls")).toBe("/gateway");
    expect(href("Try a model in the Playground")).toBe("/playground");
    expect(screen.queryByRole("tab", { name: /Playground/ })).toBeNull();
  });

  it("says so when the log no longer keeps the call", async () => {
    render(await GatewayPage({ searchParams: P({ request: "gw-gone" }) }));
    expect(screen.getByText(/no longer keeps the call/)).toBeTruthy();
  });
});

describe("training and benchmarks", () => {
  it("a run in the live curves opens its page", async () => {
    render(await TrainingPage({ searchParams: P({}) }));
    expect(screen.getByRole("link", { name: "llama-3-8b-sft-openhermes" }).getAttribute("href")).toBe("/runs/run_llama3_sft");
  });

  it("a benchmark result opens the model version it measured", async () => {
    render(await BenchmarksPage());
    const link = screen.getAllByRole("link").find((a) => a.getAttribute("href") === "/models?version=mv-llm-v2");
    expect(link?.textContent).toMatch(/Mistral/);
  });
});

describe("lineage", () => {
  it("each record of the graph opens its own screen", async () => {
    render(await LineagePage({ searchParams: P({ node: "model_version:mv-lora-v3" }) }));
    fireEvent.click(await screen.findByRole("button", { name: "node run:run-lora-01" })); // the graph loads by itself
    expect(screen.getByRole("link", { name: /^Open run/ }).getAttribute("href")).toBe("/runs/run-lora-01");
    fireEvent.click(screen.getByRole("button", { name: "Accessible Tree List" }));
    const to = screen.getAllByRole("link").map((a) => a.getAttribute("href"));
    expect(to).toEqual(expect.arrayContaining(["/runs/run-lora-01", "/models?version=mv-lora-v3"]));
  });
});

describe("gateway routes and vector gaps", () => {
  it("a route opens the Playground with its models side by side", async () => {
    vi.stubGlobal("fetch", async (url: string) => {
      const path = new URL(url, "http://x").pathname.replace("/api/proxy", "/api/v1");
      return new Response(JSON.stringify(await mockGet(path, {})), { status: 200, headers: { "content-type": "application/json" } });
    });
    render(<AbRoutesPanel modelSuggestions={[]} windowHours={24} />);
    const link = await screen.findAllByRole("link", { name: /^Try in Playground/ });
    expect(link[0].getAttribute("href")).toBe("/playground?model=ollama%2Fqwen2.5%3A0.5b&model=matrix%2Fsupport-copilot-lora%40champion");
  });

  it("an unanswered question becomes a golden case in the dataset picked", async () => {
    const calls: { url: string; body: unknown }[] = [];
    vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
      if (init?.method === "POST") calls.push({ url: String(url), body: JSON.parse(String(init.body)) });
      const body = init?.method === "POST" ? { id: "i1" } : { items: [{ id: "d1", name: "faq", item_count: 2 }], next_cursor: null };
      return new Response(JSON.stringify(body), { status: 200, headers: { "content-type": "application/json" } });
    });
    const gap = { id: "g1", cluster_id: "c1", cluster_name: "Refunds", missing_topic: "Refund window", query_text: "How long do refunds take?", severity: null, frequency: null, suggested_action: null, last_detected: null };
    render(
      <RoleProvider role="member">
        <ClusterGapList clusters={[] as VectorCluster[]} gaps={[gap as unknown as KnowledgeGap]} />
      </RoleProvider>,
    );
    fireEvent.click(screen.getByRole("button", { name: /gap/i }));
    fireEvent.click(screen.getByRole("button", { name: /Create golden case/ }));
    const dialog = await screen.findByRole("dialog", { name: "Create a golden case for Refund window" });
    fireEvent.click(await within(dialog).findByRole("button", { name: "Add" }));
    await waitFor(() => expect(calls).toHaveLength(1));
    expect(calls[0].url).toContain("datasets/d1/items");
    expect(calls[0].body).toEqual({ input: { question: "How long do refunds take?" }, expected_output: null, context: [] });
    expect((await screen.findByRole("link", { name: /View dataset/ })).getAttribute("href")).toBe("/datasets/d1");
  });
});
