import { beforeEach, describe, expect, it, vi } from "vitest";
import { evalGet, resetMockEvals } from "./mock-evals";
import { resetMockSynthetic, syntheticGet, syntheticSend } from "./mock-synthetic";
import { buildSyntheticRequest, discardReason, elapsedSeconds, EMPTY_FORM, secondsText, sourceText, type SyntheticForm, type SyntheticJob } from "./synthetic";

const form = (over: Partial<SyntheticForm>): SyntheticForm => ({ ...EMPTY_FORM, text: "Some text.", ...over });

describe("synthetic request", () => {
  it("builds the request with the defaults of the server", () => {
    expect(buildSyntheticRequest(form({}))).toEqual({
      body: {
        source: { type: "texts", texts: ["Some text."] },
        num_samples: 10,
        evolutions: ["simple", "reasoning", "multi_context", "conditional"],
        chunk_chars: 1500,
        max_chunks: 100,
        generator: { provider: "ollama" },
      },
    });
  });

  it("sends either a name or a target dataset, never both", () => {
    expect(buildSyntheticRequest(form({ outputName: " faq ", targetDataset: "d1" }))).toMatchObject({ body: { output_name: "faq" } });
    const existing = buildSyntheticRequest(form({ output: "existing", outputName: "faq", targetDataset: "d1" }));
    expect(existing).toMatchObject({ body: { target_dataset_id: "d1" } });
    expect("body" in existing && existing.body.output_name).toBeUndefined();
  });

  it.each([
    [{ text: "  " }, /Paste the text/],
    [{ samples: "0" }, /from 1 to 200/],
    [{ samples: "2.5" }, /whole number/],
    [{ evolutions: [] }, /at least one kind/],
    [{ chunkChars: "50" }, /from 200 to 4000/],
    [{ seed: "-1" }, /Seed/],
    [{ output: "existing" as const }, /Pick the dataset/],
    [{ sourceType: "dataset_version" as const }, /source dataset/],
    [{ sourceType: "artifact" as const }, /artifact/],
  ])("refuses %o", (over, message) => {
    const out = buildSyntheticRequest(form(over));
    expect("error" in out && out.error).toMatch(message);
  });

  it("puts time, reasons and sources in words", () => {
    expect(secondsText(50)).toBe("50 s");
    expect(secondsText(125)).toBe("2m 05s");
    expect(secondsText(null)).toBe("—");
    expect(discardReason("unsupported")).toMatch(/does not support/);
    expect(discardReason("new_reason")).toBe("new_reason");
    expect(sourceText({ type: "texts", text_count: 1, chars: 5 })).toBe("1 pasted text, 5 characters");
    expect(elapsedSeconds({ started_at: null, finished_at: null }, 0)).toBeNull();
    expect(elapsedSeconds({ started_at: "2026-12-24T10:00:00Z", finished_at: "2026-12-24T10:01:00Z" }, 0)).toBe(60);
  });
});

describe("mock synthetic jobs", () => {
  beforeEach(() => {
    resetMockEvals();
    resetMockSynthetic();
  });

  it("a dry run queues nothing; a job runs, ends and fills a dataset", () => {
    const BASE = "/api/v1/synthetic/jobs";
    const body = { source: { type: "texts", texts: ["x".repeat(4000)] }, num_samples: 3, generator: { provider: "fake" }, output_name: "faq" };
    const before = (syntheticGet(BASE) as { items: unknown[] }).items.length;
    expect(syntheticSend("POST", BASE, { ...body, dry_run: true })).toMatchObject({ dry_run: true, simulated: true, estimate: { calls_expected: 7 } });
    expect((syntheticGet(BASE) as { items: unknown[] }).items).toHaveLength(before);
    vi.useFakeTimers({ now: Date.now() });
    try {
      const { id } = syntheticSend("POST", BASE, body) as { id: string };
      vi.advanceTimersByTime(2000);
      expect(syntheticGet(`${BASE}/${id}`)).toMatchObject({ status: "running", summary: null });
      vi.advanceTimersByTime(5000);
      const done = syntheticGet(`${BASE}/${id}`) as SyntheticJob;
      expect(done).toMatchObject({ status: "done", summary: { kept: 3 } });
      expect(evalGet(`/api/v1/datasets/${done.output.dataset_id}`)).toMatchObject({ dataset: { name: "faq", item_count: 3 } });
    } finally {
      vi.useRealTimers();
    }
  });
});
