import { unstable_rethrow } from "next/navigation";
import { apiGet } from "@/lib/api";
import type { DriftMonitor } from "@/lib/drift-monitors";
import type { Dataset, ListResponse, Rule } from "@/lib/types";
import { RulesSection } from "@/components/annotations/rules-section";
import { SectionTabs } from "@/components/section-tabs";

export const dynamic = "force-dynamic";

export default async function RulesPage() {
  const [rules, datasets, monitors] = await Promise.all([
    apiGet<{ items: Rule[] }>("/api/v1/rules"),
    apiGet<ListResponse<Dataset>>("/api/v1/datasets"),
    // Without the list the page still works and shows the ids.
    apiGet<{ items: DriftMonitor[] }>("/api/v1/drift/monitors").catch((e): { items: DriftMonitor[] } => {
      unstable_rethrow(e);
      return { items: [] };
    }),
  ]);
  return (
    <div>
      <SectionTabs section="alerts" current="rules" />
      <RulesSection rules={rules.items} datasets={datasets.items} monitors={monitors.items.map(({ id, name }) => ({ id, name }))} />
    </div>
  );
}
