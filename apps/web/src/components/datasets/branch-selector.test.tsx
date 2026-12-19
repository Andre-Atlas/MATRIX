// @vitest-environment jsdom
import React from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import type { DatasetBranch } from "@/lib/types";
import { BranchSelector } from "./branch-selector";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ refresh: vi.fn(), replace: vi.fn(), push: vi.fn() }),
  usePathname: () => "/",
}));

afterEach(cleanup);

describe("BranchSelector", () => {
  it("shows a focus indicator for keyboard users (Z1 do ciclo 6, W-L1)", () => {
    const branches = [{ id: "b1", name: "main", is_default: true, head_commit_id: "abc" }] as unknown as DatasetBranch[];
    render(
      <BranchSelector
        datasetId="d1"
        branches={branches}
        activeBranch="main"
        onBranchChange={() => {}}
        onBranchCreated={() => {}}
        showTimeline={false}
        onToggleTimeline={() => {}}
      />,
    );
    const select = screen.getByLabelText("Select active branch");
    const hidesOutline = /\bfocus:outline-hidden\b/.test(select.className);
    const ownRing = /\bfocus(-visible)?:ring/.test(select.className);
    const wrapperRing = /\bfocus-within:ring/.test(select.parentElement?.className ?? "");
    expect(!hidesOutline || ownRing || wrapperRing).toBe(true);
  });
});
