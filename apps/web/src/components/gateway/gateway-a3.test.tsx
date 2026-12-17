import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { RoleProvider } from "@/components/auth/role-context";
import { VirtualKeysPanel } from "./virtual-keys-panel";
import { GatewayPlayground } from "./gateway-playground";

describe("VirtualKeysPanel", () => {
  const fetchMock = vi.fn();

  beforeEach(() => {
    vi.stubGlobal("fetch", fetchMock);
    fetchMock.mockReset();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("shows admin requirement message for non-admin roles", () => {
    render(
      <RoleProvider role="member">
        <VirtualKeysPanel />
      </RoleProvider>,
    );
    expect(screen.getByText(/require an/i)).toBeTruthy();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("loads keys, creates a key, and displays the one-time secret", async () => {
    fetchMock.mockResolvedValueOnce(
      new Response(JSON.stringify({ items: [], total: 0 }), { status: 200 }),
    );
    fetchMock.mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          key: {
            id: "vk-1",
            name: "local-test",
            prefix: "abcdef12",
            display: "mxv_abcdef12_…",
            status: "active",
            created_at: "2026-12-17T10:00:00Z",
            created_by: "u1",
            last_used_at: null,
            revoked_at: null,
            expires_at: null,
            limits: { rpm: 60, tpm: null, budget_usd: null, budget_tokens: 1000 },
            usage: { spent_usd: 0, spent_tokens: 0, requests: 0 },
            allowed_models: ["local"],
          },
          secret: "mxv_abcdef12_secretvalue",
        }),
        { status: 201 },
      ),
    );

    render(
      <RoleProvider role="admin">
        <VirtualKeysPanel availableModels={["qwen2.5:0.5b"]} />
      </RoleProvider>,
    );

    await waitFor(() => {
      expect(screen.getByText(/No virtual keys yet/i)).toBeTruthy();
    });

    fireEvent.click(screen.getAllByRole("button", { name: /\+ Create Virtual Key/i })[0]);
    fireEvent.change(screen.getByPlaceholderText(/playground-local/i), {
      target: { value: "local-test" },
    });
    fireEvent.click(screen.getByRole("button", { name: /^Create Key$/i }));

    await waitFor(() => {
      expect(screen.getByText("mxv_abcdef12_secretvalue")).toBeTruthy();
    });
    expect(screen.getByText(/displayed only once/i)).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: /Dismiss/i }));
    expect(screen.queryByText("mxv_abcdef12_secretvalue")).toBeNull();
  });
});

describe("GatewayPlayground SSE", () => {
  const fetchMock = vi.fn();

  beforeEach(() => {
    vi.stubGlobal("fetch", fetchMock);
    fetchMock.mockReset();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("streams SSE tokens and displays Real engine badge when x-matrix-simulated is false", async () => {
    const encoder = new TextEncoder();
    const stream = new ReadableStream({
      start(controller) {
        controller.enqueue(
          encoder.encode(
            'data: {"choices":[{"delta":{"content":"Hello "}}]}\n\n',
          ),
        );
        controller.enqueue(
          encoder.encode(
            'data: {"choices":[{"delta":{"content":"world!"}}]}\n\n',
          ),
        );
        controller.enqueue(
          encoder.encode(
            'data: {"choices":[],"usage":{"prompt_tokens":5,"completion_tokens":2,"total_tokens":7},"x_matrix":{"simulated":false,"provider":"ollama","cache":"BYPASS"}}\n\ndata: [DONE]\n\n',
          ),
        );
        controller.close();
      },
    });

    fetchMock.mockResolvedValueOnce(
      new Response(stream, {
        status: 200,
        headers: {
          "content-type": "text/event-stream",
          "x-matrix-simulated": "false",
          "x-matrix-provider": "ollama",
          "x-matrix-cache": "BYPASS",
        },
      }),
    );

    render(
      <GatewayPlayground
        providers={[{ name: "ollama", provider: "ollama", models: ["qwen2.5:0.5b"], failure_count: 0 }]}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: /Send Request/i }));

    await waitFor(() => {
      expect(screen.getByText(/Hello world!/)).toBeTruthy();
    });
    expect(screen.getByText(/Real engine/i)).toBeTruthy();
    expect(screen.getByText(/5 in \+ 2 out = 7 tokens/)).toBeTruthy();
  });
});
