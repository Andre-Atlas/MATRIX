// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { mockGet } from "@/lib/mock-api";
import type { CanonicalSweep, CanonicalSweepDetail, ListResponse } from "@/lib/types";

const { push, proxyMock } = vi.hoisted(() => ({ push: vi.fn(), proxyMock: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push, refresh: vi.fn() }) }));
vi.mock("@/lib/proxy-client", async (orig) => ({ ...(await orig<typeof import("@/lib/proxy-client")>()), proxy: proxyMock }));

import { SweepsExplorer } from "./sweeps-explorer";

afterEach(cleanup);
beforeEach(() => {
  proxyMock.mockReset();
});

describe("SweepsExplorer", () => {
  it("loads the first sweep and draws its parallel coordinates", async () => {
    const { items } = await mockGet<ListResponse<CanonicalSweep>>("/api/v1/sweeps");
    proxyMock.mockImplementation((_m: string, path: string) => mockGet<CanonicalSweepDetail>(`/api/v1/${path}`));
    render(<SweepsExplorer sweeps={items} initialError={null} />);
    await waitFor(() => expect(screen.getByText("Parallel Coordinates")).toBeTruthy());
    expect(proxyMock.mock.calls).toEqual([["GET", `sweeps/${items[0].id}`]]);
  });

  it("shows a failure once and loads again on Retry", async () => {
    const { items } = await mockGet<ListResponse<CanonicalSweep>>("/api/v1/sweeps");
    proxyMock.mockRejectedValueOnce(new Error("API down"));
    render(<SweepsExplorer sweeps={items} initialError={null} />);
    await waitFor(() => expect(screen.getByText(/API down/)).toBeTruthy());
    expect(proxyMock).toHaveBeenCalledTimes(1);
    proxyMock.mockImplementation((_m: string, path: string) => mockGet<CanonicalSweepDetail>(`/api/v1/${path}`));
    fireEvent.click(screen.getByRole("button", { name: /Retry/ }));
    await waitFor(() => expect(screen.getByText("Parallel Coordinates")).toBeTruthy());
    expect(screen.queryByText(/API down/)).toBeNull();
  });
});
