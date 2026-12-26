/**
 * The main menu: what sits together in the work sits together here (docs/atlas/2026-12-25-otimizacao/proposta-de-menus.md).
 * One item per line: `scripts/perf/ui_map.py` reads this file. `also` lists the other screens of the same item,
 * which its tabs link to (`SECTIONS`).
 */
export type NavItem = { href: string; label: string; also?: string[]; admin?: boolean };
export type NavGroup = { group: string | null; items: NavItem[] };

export const NAV: NavGroup[] = [
  {
    group: null,
    items: [{ href: "/", label: "Overview" }],
  },
  {
    group: "Observe",
    items: [
      { href: "/traces", label: "Traces", also: ["/sessions"] },
      { href: "/alerts", label: "Alerts & rules" },
      { href: "/drift", label: "Drift" },
      { href: "/vectors", label: "Vector space" },
    ],
  },
  {
    group: "Build",
    items: [
      { href: "/prompts", label: "Prompts" },
      { href: "/playground", label: "Playground" },
      { href: "/gateway", label: "AI Gateway" },
    ],
  },
  {
    group: "Evaluate",
    items: [
      { href: "/datasets", label: "Golden datasets" },
      { href: "/experiments", label: "Experiments", also: ["/blind-comparisons"] },
      { href: "/annotations", label: "Annotations" },
      { href: "/judge", label: "Judge calibration" },
      { href: "/safety", label: "Safety" },
      { href: "/sandboxes", label: "Sandboxes" },
    ],
  },
  {
    group: "Models",
    items: [
      { href: "/runs", label: "Training", also: ["/sweeps", "/training"] },
      { href: "/data-sets", label: "Data files" },
      { href: "/models", label: "Model registry" },
      { href: "/benchmarks", label: "Benchmarks" },
      { href: "/lineage", label: "Lineage" },
    ],
  },
  {
    group: "System",
    items: [
      // W1: platform-wide numbers, admins only (the page checks the role too).
      { href: "/operations", label: "Operations", admin: true },
      { href: "/settings", label: "Settings" },
    ],
  },
];

const under = (pathname: string, base: string) => (base === "/" ? pathname === "/" : pathname === base || pathname.startsWith(`${base}/`));

export function isActive(item: Pick<NavItem, "href" | "also">, pathname: string): boolean {
  return [item.href, ...(item.also ?? [])].some((base) => under(pathname, base));
}

/** Items made of several screens: the tabs shown above each of them. */
export const SECTIONS = {
  traces: {
    label: "Traces",
    tabs: [
      { id: "traces", label: "Traces", href: "/traces" },
      { id: "sessions", label: "Sessions", href: "/sessions" },
    ],
  },
  alerts: {
    label: "Alerts & rules",
    tabs: [
      { id: "alerts", label: "Alerts", href: "/alerts" },
      { id: "rules", label: "Rules", href: "/alerts/rules" },
      { id: "online-evals", label: "Online evals", href: "/alerts/online-evals" },
    ],
  },
  drift: {
    label: "Drift",
    tabs: [
      { id: "reports", label: "Reports & monitors", href: "/drift" },
      { id: "embeddings", label: "Embeddings", href: "/drift/embeddings" },
    ],
  },
  experiments: {
    label: "Experiments",
    tabs: [
      { id: "experiments", label: "Experiments", href: "/experiments" },
      { id: "blind", label: "Blind comparison", href: "/blind-comparisons" },
    ],
  },
  training: {
    label: "Training",
    tabs: [
      { id: "runs", label: "Runs", href: "/runs" },
      { id: "sweeps", label: "Sweeps", href: "/sweeps" },
      { id: "curves", label: "Live curves", href: "/training" },
      { id: "classic", label: "Classic ML", href: "/training?tab=classic" },
    ],
  },
} as const;

export type SectionId = keyof typeof SECTIONS;
export type SectionTabId<S extends SectionId> = (typeof SECTIONS)[S]["tabs"][number]["id"];
