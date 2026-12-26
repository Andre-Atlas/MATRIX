import Link from "next/link";
import { SECTIONS, type SectionId, type SectionTabId } from "@/lib/nav";

/** The screens of one menu item, above the page title. They are links: each tab keeps its own address. */
export function SectionTabs<S extends SectionId>({ section, current }: { section: S; current: SectionTabId<S> }) {
  const { label, tabs } = SECTIONS[section];
  return (
    <div className="mb-4 flex flex-wrap items-center gap-x-4 gap-y-1 border-b border-zinc-800">
      <span data-section className="text-xs font-semibold text-zinc-300">
        {label}
      </span>
      <nav aria-label={`${label} views`} className="flex flex-wrap gap-1">
        {tabs.map((t) => {
          const active = t.id === current;
          return (
            <Link
              key={t.id}
              href={t.href}
              aria-current={active ? "page" : undefined}
              className={`-mb-px border-b-2 px-2.5 py-1.5 text-xs font-medium focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-emerald-400 ${
                active ? "border-emerald-400 text-zinc-50" : "border-transparent text-zinc-400 hover:text-zinc-100"
              }`}
            >
              {t.label}
            </Link>
          );
        })}
      </nav>
    </div>
  );
}
