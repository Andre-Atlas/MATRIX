import { PageHeader } from "@/components/ui";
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
  searchParams: Promise<{ window?: string | string[] }>;
}) {
  const isSimulated = process.env.MATRIX_MOCK === "1";
  const windowHours = parseGatewayWindow((await searchParams).window);

  const [statsData, providersData, logsData, rulesData] = await Promise.all([
    apiGet<GatewayStatsResponse>("/api/v1/gateway/stats", { window_hours: windowHours }),
    apiGet<GatewayProvidersResponse>("/api/v1/gateway/providers"),
    apiGet<GatewayLogsResponse>("/api/v1/gateway/logs"),
    apiGet<GatewayRulesResponse>("/api/v1/gateway/rules"),
  ]);

  return (
    <div className="space-y-6">
      <PageHeader
        title="AI Gateway & Inference Proxy"
        subtitle="Multi-provider routing, circuit breakers, response cache and fallbacks, with metrics computed from the logged calls."
      />

      <GatewayDashboard
        stats={statsData}
        providers={providersData?.providers ?? []}
        rules={rulesData?.rules ?? []}
        logs={logsData?.logs ?? []}
        isSimulated={isSimulated}
        windowHours={windowHours}
      />
    </div>
  );
}
