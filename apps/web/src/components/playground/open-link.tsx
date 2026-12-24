"use client";

import Link from "next/link";
import { canReplay, spanPlaygroundHref } from "@/lib/playground";
import type { Span } from "@/lib/types";
import { useCan } from "@/components/auth/role-context";

/** From a span in the inspector to the playground with the same messages. Members only, as the API. */
export function OpenInPlayground({ span }: { span: Pick<Span, "trace_id" | "span_id" | "kind" | "input" | "input_messages"> }) {
  const canRun = useCan("member");
  if (!canRun || !canReplay(span)) return null;
  return (
    <Link
      href={spanPlaygroundHref(span.trace_id, span.span_id)}
      className="inline-flex h-7 items-center rounded-sm border border-zinc-700 bg-zinc-800/60 px-2.5 text-xs text-zinc-200 hover:bg-zinc-700"
    >
      Open in playground
    </Link>
  );
}
