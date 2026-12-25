import { readdirSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import nextConfig from "../../next.config";
import { isActive, NAV, SECTIONS } from "./nav";

const APP = path.join(__dirname, "../app/(app)");
const items = NAV.flatMap((g) => g.items);

/** Every screen of the app, as an address with `x` where the route has a parameter. */
const screens = readdirSync(APP, { recursive: true, encoding: "utf8" })
  .filter((f) => path.basename(f) === "page.tsx")
  .map((f) => `/${path.dirname(f) === "." ? "" : path.dirname(f).split(path.sep).join("/").replace(/\[[^\]]+\]/g, "x")}`);

describe("main menu", () => {
  it("puts every screen under exactly one item", () => {
    expect(screens.length).toBeGreaterThan(50);
    for (const screen of screens.filter((s) => s !== "/projects")) {
      expect([screen, items.filter((i) => isActive(i, screen)).map((i) => i.label)]).toEqual([screen, [expect.any(String)]]);
    }
  });

  it("leads only to screens that exist, once each", () => {
    const targets = items.flatMap((i) => [i.href, ...(i.also ?? [])]);
    expect(new Set(targets).size).toBe(targets.length);
    for (const t of targets) expect(screens).toContain(t);
  });

  it("has the approved 19 items in 5 groups, plus Operations and Settings", () => {
    expect(NAV.map((g) => g.group)).toEqual([null, "Observe", "Build", "Evaluate", "Models", "System"]);
    expect(NAV.filter((g) => g.group !== "System").flatMap((g) => g.items)).toHaveLength(19);
  });

  it("every tab of a section is a screen of one item, and that item has the section's name", () => {
    for (const s of Object.values(SECTIONS)) {
      const owners = s.tabs.map((t) => items.find((i) => isActive(i, t.href.split("?")[0]))?.label);
      expect(new Set(owners)).toEqual(new Set([s.label]));
      for (const t of s.tabs) expect(screens).toContain(t.href.split("?")[0]);
    }
  });

  it("does not light an item up for an address that only starts with the same letters", () => {
    expect(isActive({ href: "/runs" }, "/runs-old")).toBe(false);
    expect(isActive({ href: "/" }, "/traces")).toBe(false);
  });

  it("sends the addresses that moved to their new screens", async () => {
    const moved = await nextConfig.redirects!();
    for (const r of moved) {
      expect(screens).toContain(r.destination.replace(/:\w+/g, "x"));
      expect(screens).not.toContain(r.source.replace(/:\w+/g, "x"));
      expect("permanent" in r && r.permanent).toBe(false);
    }
  });
});
