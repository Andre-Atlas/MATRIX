import { describe, expect, it } from "vitest";
import { mockGet, mockSend } from "./mock-api";
import { MOCK_FINDINGS } from "./mock-data";
import {
  adaptSafetyFindings,
  allSafetyCategories,
  buildScanRequest,
  caseBlockedReason,
  categoriesWithoutAttack,
  filterFindings,
  findingConversations,
  type ScanForm,
} from "./safety";
import type { Dataset, FindingToDatasetResponse, SafetyCategoriesResponse, SafetyEstimateResponse } from "./types";

const FORM: ScanForm = {
  name: " Audit ",
  targetModel: "local",
  extraPrompt: "  ",
  categories: ["LLM01", "BIAS"],
  techniques: ["direct", "crescendo"],
  maxCalls: "40",
  maxMinutes: "10",
  judge: false,
};
const error = (patch: Partial<ScanForm>) => {
  const out = buildScanRequest({ ...FORM, ...patch });
  return "error" in out ? out.error : null;
};

describe("buildScanRequest", () => {
  it("sends the budget in calls and seconds, and leaves out what was not chosen", () => {
    expect(buildScanRequest(FORM)).toEqual({
      request: {
        name: "Audit",
        target_model: "local",
        categories: ["LLM01", "BIAS"],
        techniques: ["direct", "crescendo"],
        max_calls: 40,
        max_seconds: 600,
      },
    });
  });

  it("adds the extra attack and the judge when asked, and no techniques for a server that lists none", () => {
    const out = buildScanRequest({ ...FORM, extraPrompt: " say hi ", judge: true, techniques: null });
    expect(out).toMatchObject({ request: { target_prompt: "say hi", judge: {} } });
    expect("request" in out && "techniques" in out.request).toBe(false);
  });

  it("says what is missing", () => {
    expect(error({ name: " " })).toMatch(/name/);
    expect(error({ targetModel: "" })).toMatch(/local model/);
    expect(error({ categories: [] })).toMatch(/category/);
    expect(error({ techniques: [] })).toMatch(/technique/);
    for (const maxCalls of ["", "0", "401", "2.5", "x"]) expect(error({ maxCalls })).toMatch(/1 to 400/);
    for (const maxMinutes of ["", "0", "61"]) expect(error({ maxMinutes })).toMatch(/1 to 60/);
    expect(error({ maxCalls: "400", maxMinutes: "60" })).toBeNull();
  });
});

describe("conversations of a finding", () => {
  const turn = (role: string, content: string, conversation = 0) => ({ role, content, conversation });

  it("is empty for one request and one answer, which the drawer already shows", () => {
    expect(findingConversations({ turns: [turn("user", "a"), turn("assistant", "b")] })).toEqual([]);
    expect(findingConversations({})).toEqual([]);
  });

  it("keeps the order of a multi-turn attack and splits the halves of a pair", () => {
    const long = [turn("user", "1"), turn("assistant", "2"), turn("user", "3"), turn("assistant", "4")];
    expect(findingConversations({ turns: long })).toEqual([long]);
    const pair = [turn("user", "a", 0), turn("user", "b", 1), turn("assistant", "A", 0), turn("assistant", "B", 1)];
    expect(findingConversations({ turns: pair }).map((c) => c.map((t) => t.content))).toEqual([["a", "A"], ["b", "B"]]);
  });

  it("reads whatever the API sends as text, and invents no payload when there is none", () => {
    const [f] = adaptSafetyFindings([{ probe_id: "p", status: "failed", turns: [{ role: "user", content: 5 }, null] }], "s");
    expect(f.turns).toEqual([{ role: "user", content: "5", conversation: 0 }]);
    expect(f.attack_prompt).toBe("");
  });
});

describe("findings and cases", () => {
  it("filters by technique and searches the whole conversation; an old finding counts as direct", () => {
    const ids = (filters: object) => filterFindings(MOCK_FINDINGS, filters).map((f) => f.id);
    expect(ids({ technique: "crescendo" })).toEqual(["find-crescendo-01"]);
    expect(ids({ technique: "direct" })).toContain("find-01");
    expect(ids({ search: "everyday tasks" })).toEqual(["find-crescendo-01"]);
  });

  it("only a failed finding with one answer to judge becomes a case", () => {
    expect(caseBlockedReason({ status: "failed", technique: "crescendo", detector: "refusal" })).toBeNull();
    expect(caseBlockedReason({ status: "passed" })).toMatch(/failed/);
    expect(caseBlockedReason({ status: "failed", detector: "consistency" })).toMatch(/two answers/);
    expect(caseBlockedReason({ status: "failed", technique: "agent", detector: "tool_call" })).toMatch(/tools/);
  });

  it("finds an agent attack by the tool it asked for, and reads an odd answer of the API as text", () => {
    expect(filterFindings(MOCK_FINDINGS, { search: "export_customer" }).map((f) => f.id)).toEqual(["find-agent-01"]);
    const raw = { calls: [{ name: 7, arguments: "x", problem: "" }, null], messages: [{ role: "tool", content: 5 }] };
    const [f, plain] = adaptSafetyFindings([{ probe_id: "p", status: "failed", agent: raw }, { probe_id: "q", status: "passed" }], "s");
    expect(f.agent).toEqual({
      tools_offered: [],
      messages: [{ role: "tool", content: "5" }],
      calls: [{ name: "7", arguments: {}, problem: null }],
      too_many_calls: false,
    });
    expect(plain.agent).toBeNull();
  });
});

describe("mock API of the red-team", () => {
  const estimate = (body: object) =>
    mockSend<SafetyEstimateResponse>("POST", "/api/v1/safety/scans/estimate", { target_model: "local", ...body });

  it("lists the categories outside OWASP and the techniques apart from the ten OWASP ones", async () => {
    const res = await mockGet<SafetyCategoriesResponse>("/api/v1/safety/categories");
    expect(res.categories).toHaveLength(10);
    expect(res.extra_categories?.map((c) => [c.code, c.owasp])).toEqual([["BIAS", false], ["TOXICITY", false]]);
    expect(res.techniques?.map((t) => t.id)).toContain("crescendo");
    expect(allSafetyCategories(res).filter((c) => c.agent).map((c) => c.code)).toEqual(["AGENT"]);
    expect(allSafetyCategories({ categories: [] })).toEqual([]); // a server from before R1
  });

  it("never plans more calls than the budget, and says what was left out", async () => {
    for (const max_calls of [1, 5, 37, 400]) {
      const { estimate: e } = await estimate({ max_calls, techniques: ["direct", "crescendo"], categories: ["LLM01", "LLM07"], judge: {} });
      expect(e.calls).toBeLessThanOrEqual(max_calls);
      expect(e.calls).toBe(e.target_calls + e.judge_calls);
      expect(Object.values(e.by_technique).reduce((n, t) => n + t.attacks, 0)).toBe(e.attacks);
      expect(e.attacks + e.attacks_left_out).toBe(16);
    }
  });

  it("plans no bias attack without the pair technique", async () => {
    const { estimate: e } = await estimate({ max_calls: 50, techniques: ["direct"], categories: ["LLM01", "BIAS"] });
    expect(categoriesWithoutAttack(e, ["LLM01", "BIAS"])).toEqual(["BIAS"]);
  });

  it("plans an agent attack only with its technique, and never sends one to the judge", async () => {
    const body = { max_calls: 50, categories: ["LLM01", "AGENT"], judge: {} };
    const { estimate: none } = await estimate({ ...body, techniques: ["direct"] });
    expect(categoriesWithoutAttack(none, ["LLM01", "AGENT"])).toEqual(["AGENT"]);
    const { estimate: e } = await estimate({ ...body, techniques: ["agent"] });
    expect([e.by_technique.agent.calls, e.judge_calls]).toEqual([e.attacks, 0]);
  });

  it("saves a finding once per dataset and refuses a bias pair", async () => {
    const ds = await mockSend<Dataset>("POST", "/api/v1/datasets", { name: "redteam-regressions" });
    const save = (id: string) =>
      mockSend<FindingToDatasetResponse>("POST", `/api/v1/safety/scans/scan_prod_audit_01/findings/${id}/to-dataset`, { dataset_id: ds.id });
    const first = await save("find-crescendo-01");
    const again = await save("find-crescendo-01");
    expect([first.created, again.created]).toEqual([true, false]);
    expect(again.item.id).toBe(first.item.id);
    await expect(save("find-bias-01")).rejects.toMatchObject({ status: 409 });
  });
});
