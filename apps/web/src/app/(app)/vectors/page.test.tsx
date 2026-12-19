// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { ApiError } from "@/lib/api-error";

const apiGetMock = vi.fn();
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<typeof import("@/lib/api")>()),
  apiGet: (...args: unknown[]) => apiGetMock(...args),
}));
vi.mock("next/navigation", async (orig) => ({
  ...(await orig<typeof import("next/navigation")>()),
  useRouter: () => ({ refresh: vi.fn() }),
}));

import VectorsPage from "./page";

const busy = new ApiError(429, JSON.stringify({ detail: { code: "local_model_busy", message: "local model busy", retry_after: 5 } }), 5);

describe("VectorsPage", () => {
  beforeEach(() => {
    apiGetMock.mockReset();
  });
  afterEach(cleanup);

  it("shows a retry message on 429 instead of the error page", async () => {
    apiGetMock.mockImplementation((path: string) => 
      path.endsWith("/projection") ? Promise.reject(busy) : Promise.resolve({ metrics: {} }),
    );
    render(await VectorsPage());
    expect(screen.getByText("Vector projection is busy")).toBeTruthy();
    expect(screen.getByText(/Try again in about 5 s/)).toBeTruthy();
    expect(screen.getByRole("button", { name: "Try again" })).toBeTruthy();
  });

  it("propagates other errors to the error boundary", async () => {
    apiGetMock.mockRejectedValue(new ApiError(500, "boom"));
    await expect(VectorsPage()).rejects.toThrow("API 500: boom");
  });

  it("asks for the whole projection and renders the simulated label, 2D default and table", async () => {
    apiGetMock.mockImplementation((path: string) => 
      path.endsWith("/projection")
        ? Promise.resolve({
            points: [{ id: "p1", kind: "query", label: "refund policy", x: 0.1, y: 0.2, z: 0.3, cluster_id: 0 }],
            clusters: [{ cluster_id: 0, label: "billing" }],
            engine: "pca-lite",
            embedding: "hash-3gram (demo)",
            simulated: true,
            metadata: { total_points: 1 },
          })
        : Promise.resolve({ metrics: {}, simulated: true }),
    );
    render(await VectorsPage());
    expect(apiGetMock).toHaveBeenCalledWith("/api/v1/vectors/projection", { limit: 1000 });
    expect(screen.getAllByText("Simulated").length).toBeGreaterThan(0);
    expect(screen.getByRole("button", { name: "2D" }).getAttribute("aria-pressed")).toBe("true");
    // jsdom has no WebGL: 3D is unavailable and says why.
    expect(screen.getByRole("button", { name: "3D" }).getAttribute("aria-disabled")).toBe("true");
    expect(screen.getByText(/3D unavailable/)).toBeTruthy();
    expect(screen.getByText("Data table (1 points)")).toBeTruthy();
    screen.getByRole("button", { name: "Inspect query refund policy" }).click();
  });
});
