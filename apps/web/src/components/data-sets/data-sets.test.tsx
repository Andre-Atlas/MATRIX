// @vitest-environment jsdom
import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import {
  dataSetFileDownload,
  dataSetsGet,
  resetMockDataSets,
} from "@/lib/mock-data-sets";
import { mockFetch } from "@/lib/mock-api";
import type {
  DataSetDetail,
  DataSetsListResponse,
  DataSetVersionDetail,
  DataSetVersionsListResponse,
} from "@/lib/types";

type Role = "viewer" | "member" | "admin";
let currentRole: Role = "admin";
const ROLE_RANK: Record<Role, number> = { viewer: 0, member: 1, admin: 2 };

vi.mock("@/components/auth/role-context", () => ({
  useRole: () => currentRole,
  useCan: (min: Role) => ROLE_RANK[currentRole] >= ROLE_RANK[min],
}));

import { DataSetsListClient } from "./data-sets-list-client";
import { buildDataSetFileDownloadHref, DataSetDetailClient } from "./data-set-detail-client";

function installMockFetch(spyLog?: Array<{ method: string; url: string }>) {
  return vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const rawUrl =
      typeof input === "string" ? input : input instanceof Request ? input.url : String(input);
    const parsed = new URL(rawUrl, "http://localhost");
    const method = (init?.method ?? "GET").toUpperCase();
    spyLog?.push({ method, url: `${parsed.pathname}${parsed.search}` });

    const apiPath = `/api/v1/${parsed.pathname.replace(/^\/api\/proxy\/?/, "")}`;
    const params: Record<string, string> = {};
    parsed.searchParams.forEach((v, k) => {
      params[k] = v;
    });
    const rawBody = typeof init?.body === "string" ? init.body : null;
    const res = await mockFetch(method, apiPath, params, rawBody);
    const bodyText = await res.text();
    return {
      ok: res.ok,
      status: res.status,
      headers: res.headers,
      text: async () => bodyText,
    } as Response;
  });
}

beforeEach(() => {
  resetMockDataSets();
  currentRole = "admin";
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe("buildDataSetFileDownloadHref", () => {
  it("encodes path segments individually without encoding slashes as %2F", () => {
    const href = buildDataSetFileDownloadHref("support-corpus", 3, "train/shard-000.jsonl");
    expect(href).toBe("/api/proxy/data-sets/support-corpus/versions/3/files/train/shard-000.jsonl");
    expect(href).not.toContain("%2F");
  });
});

describe("DataSetsListClient", () => {
  it("filters data sets by search and validates duplicate 409 on create", async () => {
    installMockFetch();
    const list = dataSetsGet("/api/v1/data-sets", { limit: 50 }) as DataSetsListResponse;
    render(
      <DataSetsListClient
        initialItems={list.items}
        initialNextCursor={list.next_cursor}
      />,
    );

    expect(screen.getByText("support-corpus")).toBeTruthy();
    expect(screen.getByText("vision-ocr-samples")).toBeTruthy();

    fireEvent.change(screen.getByLabelText("Search"), { target: { value: "vision" } });
    expect(screen.queryByText("support-corpus")).toBeNull();
    expect(screen.getByText("vision-ocr-samples")).toBeTruthy();

    fireEvent.change(screen.getByLabelText("Search"), { target: { value: "" } });

    fireEvent.click(screen.getByRole("button", { name: "New Data Set" }));
    const dialog = screen.getByRole("dialog");
    expect(dialog.getAttribute("aria-modal")).toBe("true");

    fireEvent.change(within(dialog).getByLabelText("Name"), {
      target: { value: "support-corpus" },
    });
    fireEvent.click(within(dialog).getByRole("button", { name: "Create data set" }));

    const alert = await within(dialog).findByRole("alert");
    expect(alert.textContent).toContain("already exists");

    fireEvent.change(within(dialog).getByLabelText("Name"), {
      target: { value: "rag-eval-docs" },
    });
    fireEvent.change(within(dialog).getByLabelText("Description (optional)"), {
      target: { value: "Curated retrieval evaluation files" },
    });
    fireEvent.click(within(dialog).getByRole("button", { name: "Create data set" }));

    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(screen.getByText("rag-eval-docs")).toBeTruthy();
  });

  it("handles 409 referenced-by-runs and completes Force delete (?force=true) for admins", async () => {
    const calls: Array<{ method: string; url: string }> = [];
    installMockFetch(calls);
    const list = dataSetsGet("/api/v1/data-sets", { limit: 50 }) as DataSetsListResponse;
    render(
      <DataSetsListClient
        initialItems={list.items}
        initialNextCursor={list.next_cursor}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Delete data set support-corpus" }));
    const dialog = screen.getByRole("dialog");
    fireEvent.click(within(dialog).getByRole("button", { name: "Confirm delete" }));

    const alert = await within(dialog).findByRole("alert");
    expect(alert.textContent).toContain("Referenced by runs");

    const forceBtn = within(dialog).getByRole("button", { name: "Force delete" });
    fireEvent.click(forceBtn);

    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(screen.queryByText("support-corpus")).toBeNull();
    expect(calls).toEqual([
      { method: "DELETE", url: "/api/proxy/data-sets/support-corpus" },
      { method: "DELETE", url: "/api/proxy/data-sets/support-corpus?force=true" },
    ]);
  });

  it("hides admin Delete and member Create actions based on role", () => {
    currentRole = "viewer";
    const list = dataSetsGet("/api/v1/data-sets", { limit: 50 }) as DataSetsListResponse;
    render(
      <DataSetsListClient
        initialItems={list.items}
        initialNextCursor={list.next_cursor}
      />,
    );
    expect(screen.queryByRole("button", { name: "New Data Set" })).toBeNull();
    expect(screen.queryByRole("button", { name: /Delete data set/i })).toBeNull();
  });
});

describe("DataSetDetailClient", () => {
  function loadSupportFixtures() {
    const ds = dataSetsGet("/api/v1/data-sets/support-corpus") as DataSetDetail;
    const versions = dataSetsGet(
      "/api/v1/data-sets/support-corpus/versions",
      { limit: 50 },
    ) as DataSetVersionsListResponse;
    const verDetail = dataSetsGet(
      "/api/v1/data-sets/support-corpus/versions/3",
      { limit: 50 },
    ) as DataSetVersionDetail;
    return { ds, versions, verDetail };
  }

  it("renders files with safe download href, filters by prefix, copies SHA-256, and manages tags", async () => {
    const calls: Array<{ method: string; url: string }> = [];
    installMockFetch(calls);

    const writeTextMock = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText: writeTextMock },
      configurable: true,
    });

    const { ds, versions, verDetail } = loadSupportFixtures();
    render(
      <DataSetDetailClient
        initialDataSet={ds}
        initialVersions={versions.items}
        initialVersionsNextCursor={versions.next_cursor}
        initialVersionDetail={verDetail}
      />,
    );

    const shardLink = screen.getByRole("link", { name: "Download train/shard-000.jsonl" });
    const href = shardLink.getAttribute("href") ?? "";
    expect(href).toBe("/api/proxy/data-sets/support-corpus/versions/3/files/train/shard-000.jsonl");
    expect(href).not.toContain("%2F");

    // Copy SHA-256
    const shardEntry = verDetail.files.items.find((f) => f.path === "train/shard-000.jsonl")!;
    fireEvent.click(screen.getByRole("button", { name: "Copy SHA-256 for train/shard-000.jsonl" }));
    await waitFor(() => expect(writeTextMock).toHaveBeenCalledWith(shardEntry.sha256));

    // Prefix filter
    fireEvent.change(screen.getByLabelText("Path prefix"), { target: { value: "eval/" } });
    fireEvent.click(screen.getByRole("button", { name: "Filter" }));
    await waitFor(() => expect(screen.queryByText("train/shard-000.jsonl")).toBeNull());
    expect(screen.getByText("eval/golden.jsonl")).toBeTruthy();

    // Client-side rejection of reserved "latest" tag
    fireEvent.change(screen.getByLabelText("Tag name"), { target: { value: "latest" } });
    fireEvent.click(screen.getByRole("button", { name: "Assign tag" }));
    const tagAlert = screen.getByRole("alert");
    expect(tagAlert.textContent).toContain("reserved");
    expect(calls.some((c) => c.method === "PUT")).toBe(false);

    // Valid tag assignment + removal
    fireEvent.change(screen.getByLabelText("Tag name"), { target: { value: "canary" } });
    fireEvent.change(screen.getByLabelText("Target version"), { target: { value: "2" } });
    fireEvent.click(screen.getByRole("button", { name: "Assign tag" }));
    const canaryChip = await screen.findByText(/canary → v2/);
    expect(canaryChip).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Remove tag canary" }));
    await waitFor(() => expect(screen.queryByText(/canary → v2/)).toBeNull());
  });

  it("supports keyboard tablist navigation and renders + / - / ~ diff with kind filters", async () => {
    installMockFetch();
    const { ds, versions, verDetail } = loadSupportFixtures();
    render(
      <DataSetDetailClient
        initialDataSet={ds}
        initialVersions={versions.items}
        initialVersionsNextCursor={versions.next_cursor}
        initialVersionDetail={verDetail}
      />,
    );

    const tablist = screen.getByRole("tablist");
    const tabs = within(tablist).getAllByRole("tab");
    expect(tabs).toHaveLength(2);
    expect(tabs[0].getAttribute("aria-selected")).toBe("true");

    fireEvent.keyDown(tabs[0], { key: "ArrowRight" });
    expect(tabs[1].getAttribute("aria-selected")).toBe("true");

    // Default v2 -> v3 loads; switch base to v1 to observe + Added, - Removed, and ~ Modified
    const fromSelect = await screen.findByLabelText("From version");
    fireEvent.change(fromSelect, { target: { value: "1" } });

    const table = await waitFor(() => screen.getByRole("table"));
    expect(within(table).getAllByText("+ Added").length).toBeGreaterThanOrEqual(1);
    expect(within(table).getByText("- Removed")).toBeTruthy();
    expect(within(table).getAllByText("~ Modified").length).toBeGreaterThanOrEqual(2);
    expect(within(table).getByText("legacy/deprecated-prompts.jsonl")).toBeTruthy();

    // Filter to Removed only
    const filterGroup = screen.getByRole("group", { name: "Diff kind filter" });
    fireEvent.click(within(filterGroup).getByRole("button", { name: "- Removed" }));
    await waitFor(() => expect(screen.queryByText("train/shard-001.jsonl")).toBeNull());
    expect(screen.getByText("legacy/deprecated-prompts.jsonl")).toBeTruthy();

    fireEvent.keyDown(tabs[1], { key: "ArrowLeft" });
    expect(tabs[0].getAttribute("aria-selected")).toBe("true");
  });

  it("serves download Response with X-Content-Sha256 from mock dataSetFileDownload", async () => {
    const res = dataSetFileDownload(
      "/api/v1/data-sets/support-corpus/versions/3/files/train/shard-001.jsonl",
    );
    expect(res).toBeDefined();
    expect(res?.status).toBe(200);
    expect(res?.headers.get("x-content-sha256")).toMatch(/^[0-9a-f]{64}$/);
    const text = await res!.text();
    expect(text).toContain("msg-201");
  });
});
