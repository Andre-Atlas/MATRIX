import Link from "next/link";
import { PageHeader } from "@/components/ui";
import { secondaryBtn } from "@/components/evals/ui";
import { GatewayDashboard } from "@/components/gateway/gateway-dashboard";
import { apiGet } from "@/lib/api";
import { parseGatewayWindow } from "@/lib/gateway";
import type {
  GatewayLogsResponse,
  GatewayProvidersResponse,
  GatewayRulesResponse,
  GatewayStatsResponse,
} from "@/lib/types";

export const dynamic = "force-dynamic";

export default async function GatewayPage({
  searchParams,
}: {
  searchParams: Promise<{ window?: string | string[]; request?: string | string[] }>;
}) {
  const isSimulated = process.env.MATRIX_MOCK === "1";
  const sp = await searchParams;
  const windowHours = parseGatewayWindow(sp.window);
  /** One call, asked for by the trace it left. */
  const requestId = (typeof sp.request === "string" && sp.request.trim()) || null;

  const [statsData, providersData, logsData, rulesData] = await Promise.all([
    apiGet<GatewayStatsResponse>("/api/v1/gateway/stats", { window_hours: windowHours }),
    apiGet<GatewayProvidersResponse>("/api/v1/gateway/providers"),
    apiGet<GatewayLogsResponse>("/api/v1/gateway/logs", { request_id: requestId ?? undefined }),
    apiGet<GatewayRulesResponse>("/api/v1/gateway/rules"),
  ]);

  return (
    <div className="space-y-6">
      <PageHeader
        title="AI Gateway"
        subtitle="Multi-provider routing, circuit breakers, response cache and fallbacks, with metrics computed from the logged calls."
        actions={
          <Link href="/playground" className={`${secondaryBtn} inline-flex items-center`}>
            Try a model in the Playground
          </Link>
        }
      />

      <GatewayDashboard
        stats={statsData}
        providers={providersData?.providers ?? []}
        rules={rulesData?.rules ?? []}
        logs={logsData?.logs ?? []}
        isSimulated={isSimulated}
        windowHours={windowHours}
        requestId={requestId}
      />
    </div>
  );
}
