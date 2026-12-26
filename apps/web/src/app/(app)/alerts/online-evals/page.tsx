import { apiGet } from "@/lib/api";
import { recentEvalAlerts } from "@/lib/online-eval-alerts";
import type { Alert, ListResponse, OnlineEval } from "@/lib/types";
import { OnlineEvalsSection } from "@/components/annotations/online-evals-section";
import { SectionTabs } from "@/components/section-tabs";

export const dynamic = "force-dynamic";

export default async function OnlineEvalsPage() {
  const [evals, alerts] = await Promise.all([
    apiGet<{ items: OnlineEval[] }>("/api/v1/online-evals"),
    apiGet<ListResponse<Alert>>("/api/v1/alerts", { limit: 100 }),
  ]);
  return (
    <div>
      <SectionTabs section="alerts" current="online-evals" />
      <OnlineEvalsSection evals={evals.items} alerts={recentEvalAlerts(alerts.items, Date.now())} />
    </div>
  );
}
