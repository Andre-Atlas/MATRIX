import Link from "next/link";
import { notFound, unstable_rethrow } from "next/navigation";
import { apiGet, isNotFound } from "@/lib/api";
import { isDotSegment } from "@/lib/path-segment";
import { MAX_MODELS, gatewayOptions, registryOption, sourceFromPrompt, sourceFromSpan, type ModelOption, type PlaygroundSource } from "@/lib/playground";
import { promptPath } from "@/lib/prompt-template";
import type { GatewayProvidersResponse, PromptVersion, PromptVersionList, RegisteredModel, TraceDetail } from "@/lib/types";
import { PageHeader } from "@/components/ui";
import { promptHref } from "@/components/prompts/ui";
import { PlaygroundClient } from "@/components/playground/playground-client";

export const dynamic = "force-dynamic";

/** Each alias costs one request to resolve; a registry with more than this shows the champions first. */
const MAX_ALIASES = 24;

type SP = { trace?: string; span?: string; prompt?: string; version?: string; model?: string | string[] };

/** The aliases that a local model serves right now. One that is not served (409) or not found is left out. */
async function registryOptions(): Promise<ModelOption[]> {
  const { items } = await apiGet<{ items: RegisteredModel[] }>("/api/v1/mlops/models");
  const refs = items
    .flatMap((m) => Object.keys(m.aliases ?? {}).map((alias) => ({ name: m.name, alias })))
    .sort((a, b) => Number(b.alias === "champion") - Number(a.alias === "champion"))
    .slice(0, MAX_ALIASES);
  const found = await Promise.all(
    refs.map(({ name, alias }) =>
      apiGet<{ model_name: string; version: number; model: string }>("/api/v1/serving/resolve", { ref: `${name}@${alias}` })
        .then((t) => registryOption({ ...t, alias }))
        .catch((e) => {
          unstable_rethrow(e);
          return null;
        }),
    ),
  );
  return found.filter((o): o is ModelOption => o !== null);
}

async function loadSource(sp: SP): Promise<PlaygroundSource> {
  try {
    if (sp.trace && sp.span) {
      if (isDotSegment(sp.trace)) notFound();
      const { spans } = await apiGet<TraceDetail>(`/api/v1/traces/${encodeURIComponent(sp.trace)}`);
      return sourceFromSpan(spans.find((s) => s.span_id === sp.span) ?? notFound());
    }
    if (sp.prompt) {
      if (sp.prompt.split("/").some(isDotSegment)) notFound();
      const { items } = await apiGet<PromptVersionList>(`/api/v1/prompts/${promptPath(sp.prompt)}/versions`);
      const latest = [...items].sort((a, b) => b.version - a.version)[0];
      const picked: PromptVersion | undefined = sp.version ? items.find((v) => String(v.version) === sp.version) : latest;
      return sourceFromPrompt(picked ?? notFound());
    }
  } catch (e) {
    if (isNotFound(e)) notFound();
    throw e;
  }
  return { kind: "blank" };
}

export default async function PlaygroundPage({ searchParams }: { searchParams: Promise<SP> }) {
  const raw = await searchParams;
  const one = (v: unknown) => (typeof v === "string" && v ? v : undefined);
  const sp: SP = { trace: one(raw.trace), span: one(raw.span), prompt: one(raw.prompt), version: one(raw.version) };
  const models = [...new Set([raw.model ?? []].flat().map((m) => m.trim()).filter(Boolean))].slice(0, MAX_MODELS);
  let warning: string | null = null;
  const [source, gateway, registry] = await Promise.all([
    loadSource(sp),
    apiGet<GatewayProvidersResponse>("/api/v1/gateway/providers")
      .then((r) => gatewayOptions(r.providers ?? []))
      .catch((e) => {
        unstable_rethrow(e);
        warning = "Could not list the local models. You can still type a name.";
        return [];
      }),
    registryOptions().catch((e) => {
      unstable_rethrow(e);
      warning = "Could not read the model registry, so its versions are not listed.";
      return [];
    }),
  ]);

  return (
    <div>
      <PageHeader
        title="Playground"
        subtitle={
          source.kind === "span" ? (
            <>
              Replaying the span{" "}
              <Link href={`/traces/${encodeURIComponent(source.traceId)}?${new URLSearchParams({ span: source.spanId })}`} className="font-mono text-emerald-300 underline hover:text-emerald-200">
                {source.name}
              </Link>
              {source.model && <span> · it ran on {source.model}</span>}
            </>
          ) : source.kind === "prompt" ? (
            <>
              Prompt{" "}
              <Link href={promptHref(source.name, { v: source.version })} className="font-mono text-emerald-300 underline hover:text-emerald-200">
                {source.name} v{source.version}
              </Link>
            </>
          ) : (
            "The same request on up to four local models, side by side"
          )
        }
      />
      {warning && (
        <p role="note" className="mb-3 text-xs text-amber-200">
          {warning}
        </p>
      )}
      <PlaygroundClient key={JSON.stringify([sp, models])} source={source} models={models} options={[...registry, ...gateway]} />
    </div>
  );
}
