// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { RoleProvider } from "@/components/auth/role-context";
import { mockFetch } from "@/lib/mock-api";
import { listMockGatewayKeys } from "@/lib/mock-gateway";
import type { GatewayLogEntry, GatewaySemanticCacheState, GatewayVirtualKey } from "@/lib/types";
import { GatewayLogsTable } from "./gateway-logs-table";
import { VirtualKeysPanel } from "./virtual-keys-panel";

const REASON = "cache_mode 'semantic' is switched off on this server (docs/semantic-cache.md).";
const OFF: GatewaySemanticCacheState = { enabled: false, threshold: 0.95, reason: REASON };
const ON: GatewaySemanticCacheState = { enabled: true, threshold: 0.95, reason: null };
const KEY: GatewayVirtualKey = { ...listMockGatewayKeys().items[0], id: "vk 1", name: "app", cache_mode: "exact" };

const fetchMock = vi.fn();
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
const sent = (method: string) => fetchMock.mock.calls.filter(([, init]) => init?.method === method);

function open(keys: GatewayVirtualKey[], semantic?: GatewaySemanticCacheState, onChange?: (init: RequestInit) => Response) {
  fetchMock.mockImplementation(async (_url: string, init?: RequestInit) =>
    init?.method && init.method !== "GET" ? onChange!(init) : json({ items: keys, total: keys.length, semantic_cache: semantic }),
  );
  render(
    <RoleProvider role="admin">
      <VirtualKeysPanel />
    </RoleProvider>,
  );
}

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("cache mode of a virtual key", () => {
  it("says that the semantic cache is off and why, and does not let it be picked", async () => {
    open([KEY], OFF);
    const mode = await screen.findByRole("combobox", { name: "Cache mode of app" });
    expect((within(mode).getByRole("option", { name: "Semantic (off on this server)" }) as HTMLOptionElement).disabled).toBe(true);
    expect(screen.getByText(/The semantic cache is off on this server/).parentElement?.textContent).toContain(REASON);
    fireEvent.click(screen.getByRole("button", { name: "+ Create Virtual Key" }));
    const field = screen.getByRole("combobox", { name: "Cache Mode" });
    expect(document.getElementById(field.getAttribute("aria-describedby")!)?.textContent).toContain(REASON);
  });

  it("warns about a key that is semantic while the server has it off", async () => {
    open([{ ...KEY, cache_mode: "semantic" }], OFF);
    expect(await screen.findByText(/Works as Exact while the semantic cache is off/)).toBeTruthy();
  });

  it("sends nothing until Save, and then follows what the server answered", async () => {
    open([KEY], ON, () => json({ key: { ...KEY, cache_mode: "semantic" } }));
    const mode = (await screen.findByRole("combobox", { name: "Cache mode of app" })) as HTMLSelectElement;
    expect(screen.getByText(/at least 95% similar/)).toBeTruthy();
    fireEvent.change(mode, { target: { value: "off" } });
    fireEvent.click(screen.getByRole("button", { name: "Undo cache mode of app" }));
    expect(mode.value).toBe("exact");
    fireEvent.change(mode, { target: { value: "semantic" } });
    expect(sent("PATCH")).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: "Save cache mode of app" }));
    expect(await screen.findByText("Cache mode of app saved: Semantic.")).toBeTruthy();
    expect(sent("PATCH")[0][0]).toBe("/api/proxy/gateway/keys/vk%201");
    expect(JSON.parse(String(sent("PATCH")[0][1].body))).toEqual({ cache_mode: "semantic" });
    expect(mode.value).toBe("semantic");
    expect(document.activeElement).toBe(mode);
  });

  it("shows why the server refused, and keeps the choice to try again", async () => {
    // The operator turned it off after this page was opened.
    open([KEY], ON, () => json({ detail: REASON }, 422));
    const mode = (await screen.findByRole("combobox", { name: "Cache mode of app" })) as HTMLSelectElement;
    fireEvent.change(mode, { target: { value: "semantic" } });
    fireEvent.click(screen.getByRole("button", { name: "Save cache mode of app" }));
    expect((await screen.findByRole("alert")).textContent).toBe(REASON);
    expect(mode.value).toBe("semantic");
    expect(screen.getByRole("button", { name: "Save cache mode of app" })).toBeTruthy();
  });

  it("creates a key with the chosen mode", async () => {
    open([KEY], OFF, () => json({ key: { ...KEY, id: "vk-2", name: "new", cache_mode: "off" }, secret: "mxv_x" }, 201));
    await screen.findByRole("combobox", { name: "Cache mode of app" });
    fireEvent.click(screen.getByRole("button", { name: "+ Create Virtual Key" }));
    fireEvent.change(screen.getByRole("textbox", { name: /Key Name/ }), { target: { value: "new" } });
    fireEvent.change(screen.getByRole("combobox", { name: "Cache Mode" }), { target: { value: "off" } });
    fireEvent.click(screen.getByRole("button", { name: "Create Key" }));
    await waitFor(() => expect(sent("POST")).toHaveLength(1));
    expect(JSON.parse(String(sent("POST")[0][1].body))).toEqual({ name: "new", cache_mode: "off" });
  });

  it("shows and sends nothing of it on a server without cache modes; a revoked key is only read", async () => {
    open([{ ...KEY, cache_mode: undefined }]);
    await screen.findByText("app");
    expect(screen.queryByRole("columnheader", { name: "Cache" })).toBeNull();
    expect(screen.queryByText(/semantic cache/)).toBeNull();
    cleanup();
    open([{ ...KEY, status: "revoked" }], OFF);
    await screen.findByText("app");
    expect(screen.queryByRole("combobox", { name: "Cache mode of app" })).toBeNull();
    expect(screen.getByRole("cell", { name: "Exact" })).toBeTruthy();
  });

  it("the mock refuses the semantic mode with the reason of the list, like the server", async () => {
    const reason = listMockGatewayKeys().semantic_cache!.reason;
    for (const [method, path] of [["POST", "/api/v1/gateway/keys"], ["PATCH", "/api/v1/gateway/keys/vk-demo-1"]]) {
      const res = await mockFetch(method, path, {}, JSON.stringify({ name: "k", cache_mode: "semantic" }));
      expect([res.status, (await res.json()).detail]).toEqual([422, reason]);
    }
    const ok = await mockFetch("PATCH", "/api/v1/gateway/keys/vk-demo-1", {}, JSON.stringify({ cache_mode: "off" }));
    expect((await ok.json()).key.cache_mode).toBe("off");
  });
});

describe("log of the gateway", () => {
  it("tells a semantic hit, with how close it was, from an exact one", () => {
    const log = (id: string, patch: Partial<GatewayLogEntry>): GatewayLogEntry => ({
      id, timestamp: "2026-12-25T00:00:00Z", provider: "cache", status: "CACHE_HIT", cache_hit: true, latency_ms: 1, ...patch,
    });
    render(<GatewayLogsTable logs={[log("a", { cache_kind: "semantic", cache_score: 0.962 }), log("b", { cache_kind: "exact", cache_score: null })]} />);
    const rows = screen.getAllByRole("row").slice(1);
    expect(rows[0].textContent).toMatch(/acerto semântico.*sim: 96\.2%/);
    expect(rows[1].textContent).toContain("acerto exato");
    expect(rows[1].textContent).not.toContain("sim:");
  });
});
