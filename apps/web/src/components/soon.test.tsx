import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { Suspense, isValidElement, type ReactElement } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Soon } from "./soon";

afterEach(() => vi.useRealTimers());

const props = (el: ReactElement) => el.props as { children: unknown; fallback?: unknown };

describe("Soon", () => {
  it("puts data that is ready soon in the first HTML, with no skeleton", async () => {
    const el = await Soon({ work: Promise.resolve("rows"), fallback: "skeleton" });
    expect(isValidElement(el) && el.type).not.toBe(Suspense);
    expect(props(el).children).toBe("rows");
  });

  it("shows the skeleton when the data takes longer than the wait, and then the data", async () => {
    vi.useFakeTimers();
    let done!: (v: string) => void;
    const work = new Promise<string>((r) => (done = r));
    const pending = Soon({ work, fallback: "skeleton", ms: 150 });
    await vi.advanceTimersByTimeAsync(150);
    const el = await pending;
    expect(el.type).toBe(Suspense);
    expect(props(el).fallback).toBe("skeleton");
    done("rows");
    await expect(props(el).children as Promise<string>).resolves.toBe("rows");
  });

  it("lets a quick failure reach the page's own error screen and leaves no timer behind", async () => {
    vi.useFakeTimers();
    await expect(Soon({ work: Promise.reject(new Error("API down")), fallback: "skeleton" })).rejects.toThrow("API down");
    expect(vi.getTimerCount()).toBe(0);
  });
});

it("no screen goes back to a bare Suspense, which holds quick data for 300 ms", () => {
  const root = join(process.cwd(), "src/app/(app)");
  const pages = readdirSync(root, { recursive: true, encoding: "utf8" }).filter((f) => f.endsWith("page.tsx"));
  const bare = pages.filter((f) => /^\s*<Suspense/m.test(readFileSync(join(root, f), "utf8")));
  expect(pages.length).toBeGreaterThan(30);
  expect(bare).toEqual([]);
});
