// W1 (Ciclo 7): the operations screen. Renders an `OpsSummary` (lib/operations.ts); every value the servers did
// not report shows a visible "—" with "not reported" for screen readers. No client state: the page re-reads on Refresh.
import Link from "next/link";
import { Kpi, Mono, PageHeader, td, th } from "@/components/ui";
import {
  attention,
  backupTone,
  countTone,
  formatAge,
  formatBytes,
  formatCount,
  queueTone,
  type OpsSummary,
  type SourceState,
  type Tone,
} from "@/lib/operations";

export function Missing() {
  return (
    <>
      <span aria-hidden="true">—</span>
      <span className="sr-only">not reported</span>
    </>
  );
}

function Count({ n }: { n: number | null }) {
  return n === null ? <Missing /> : <>{formatCount(n)}</>;
}

function Age({ s }: { s: number | null }) {
  return s === null ? <Missing /> : <>{formatAge(s)}</>;
}

const TONE: Record<Tone, string> = {
  ok: "border-emerald-800/60 bg-emerald-950/40 text-emerald-300",
  warn: "border-amber-800/60 bg-amber-950/40 text-amber-300",
  error: "border-red-800/70 bg-red-950/50 text-red-300",
  unknown: "border-zinc-700 bg-zinc-900 text-zinc-400",
};

function Pill({ tone, children }: { tone: Tone; children: React.ReactNode }) {
  return (
    <span className={`inline-flex items-center gap-1.5 rounded-sm border px-1.5 text-[11px] leading-5 ${TONE[tone]}`}>
      <span aria-hidden="true" className="h-1.5 w-1.5 rounded-full bg-current" />
      {children}
    </span>
  );
}

const SOURCE: Record<SourceState, { tone: Tone; label: string }> = {
  ok: { tone: "ok", label: "Reporting" },
  off: { tone: "unknown", label: "Metrics off" },
  denied: { tone: "error", label: "Token refused" },
  unreachable: { tone: "error", label: "Not answering" },
};

function Card({
  title,
  status,
  children,
  footer,
}: {
  title: string;
  status: React.ReactNode;
  children: React.ReactNode;
  footer?: React.ReactNode;
}) {
  return (
    <section aria-label={title} className="rounded-md border border-zinc-800 bg-zinc-900/50 p-3">
      <div className="flex items-center justify-between gap-2">
        <h3 className="text-[11px] font-medium uppercase tracking-wider text-zinc-400">{title}</h3>
        {status}
      </div>
      <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-xs">{children}</dl>
      {footer && <p className="mt-2 text-[11px] text-zinc-400">{footer}</p>}
    </section>
  );
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <>
      <dt className="text-zinc-400">{label}</dt>
      <dd className="text-right font-mono tabular-nums text-zinc-200">{children}</dd>
    </>
  );
}

function SectionTitle({ id, children, note }: { id: string; children: React.ReactNode; note?: React.ReactNode }) {
  return (
    <div className="mb-2 flex flex-wrap items-baseline justify-between gap-2">
      <h2 id={id} className="text-sm font-semibold text-zinc-100">
        {children}
      </h2>
      {note && <p className="text-xs text-zinc-400">{note}</p>}
    </div>
  );
}

const KPI_TONE: Record<Tone, "default" | "warn" | "error"> = { ok: "default", unknown: "default", warn: "warn", error: "error" };

function MetricsNotice({ s }: { s: OpsSummary }) {
  const api = s.api.metrics;
  const worker = s.worker.metrics;
  if (api === "ok" && worker === "ok") return null;
  let text: string;
  if (api === "off") {
    text =
      "The platform metrics are off, so only the API's readiness is shown. Set the same MATRIX_METRICS_TOKEN (16 characters or more) on the api, worker and web services to see the queue, the worker slots and the error counts.";
  } else if (api === "denied" || worker === "denied") {
    text = "The API or the worker refused the metrics token: the web's MATRIX_METRICS_TOKEN must be the same value the api and the worker use.";
  } else if (api === "unreachable") {
    text = "The API's metrics did not answer in time; the values below may be missing.";
  } else if (worker === "off") {
    text = "The worker's metrics address is not configured (MATRIX_WORKER_METRICS_URL); its slots and job counts are missing.";
  } else {
    text = "The worker's metrics did not answer in time; its slots and job counts are missing.";
  }
  return (
    <p role="note" className="mb-4 max-w-3xl rounded-md border border-zinc-700 bg-zinc-900/60 px-3 py-2 text-xs text-zinc-300">
      {text}
    </p>
  );
}

function Attention({ s }: { s: OpsSummary }) {
  const items = attention(s);
  const known = s.api.metrics === "ok";
  return (
    <section aria-labelledby="ops-attention" className="mb-5">
      <h2 id="ops-attention" className="sr-only">
        Needs attention
      </h2>
      {items.length === 0 ? (
        <p className="text-xs text-zinc-400">
          <Pill tone={known ? "ok" : "unknown"}>{known ? "Nothing needs attention" : "Not enough data to tell"}</Pill>
        </p>
      ) : (
        <ul className="flex flex-col gap-1.5">
          {items.map((item) => (
            <li key={item.text} className="flex items-start gap-2 text-xs text-zinc-200">
              <Pill tone={item.tone}>{item.tone === "error" ? "Problem" : "Check"}</Pill>
              <span className="leading-5">{item.text}</span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function readyPill(s: OpsSummary) {
  if (s.api.ready === "ready") return <Pill tone="ok">Ready</Pill>;
  if (s.api.ready === "unavailable") return <Pill tone="error">Not ready</Pill>;
  return <Pill tone="error">Not answering</Pill>;
}

function SlotBar({ busy, total }: { busy: number | null; total: number | null }) {
  if (busy === null || total === null || total <= 0) return <Missing />;
  const pct = Math.min(100, Math.round((busy / total) * 100));
  return (
    <span className="inline-flex items-center gap-2">
      <span aria-hidden="true" className="inline-block h-1.5 w-20 overflow-hidden rounded-full bg-zinc-800">
        <span className="block h-full bg-emerald-500" style={{ width: `${pct}%` }} />
      </span>
      <span>
        {formatCount(busy)} of {formatCount(total)} busy
      </span>
    </span>
  );
}

type ErrorRow = { area: string; what: string; n: number | null; detail?: React.ReactNode };

export function OperationsView({ s }: { s: OpsSummary }) {
  const readAt = s.readAt.slice(11, 19);
  const bt = backupTone(s);
  const errors: ErrorRow[] = [
    { area: "API", what: "HTTP answers 5xx", n: s.api.http5xx, detail: s.api.httpRequests === null ? undefined : <>of {formatCount(s.api.httpRequests)} requests</> },
    { area: "Gateway", what: "Requests that failed", n: s.gateway.errors, detail: s.gateway.requests === null ? undefined : <>of {formatCount(s.gateway.requests)} requests</> },
    { area: "Gateway", what: "Provider attempts that failed (fallback)", n: s.gateway.attemptErrors },
    { area: "Judge", what: "Provider errors", n: s.judge.providerErrors, detail: s.judge.calls === null ? undefined : <>of {formatCount(s.judge.calls)} calls</> },
    { area: "Judge", what: "Answers that could not be read", n: s.judge.parseErrors },
    {
      area: "Judge",
      what: "Results not evaluated",
      n: s.judge.notEvaluated,
      detail: s.judge.notEvaluatedByReason.length ? s.judge.notEvaluatedByReason.map((r) => `${r.reason} ${formatCount(r.count)}`).join(" · ") : undefined,
    },
    { area: "Worker", what: "Job attempts failed for good", n: s.worker.jobsFailed, detail: s.worker.jobsRetried === null ? undefined : <>{formatCount(s.worker.jobsRetried)} retried</> },
    { area: "Trace ingest", what: "Spans refused with the queue full", n: s.otlp.rejected },
    { area: "Trace ingest", what: "Accepted spans never written", n: s.otlp.dropped },
    { area: "Metrics", what: "Scrapes with a failed reading", n: s.collectorErrors },
  ];

  return (
    <div>
      <PageHeader
        title="Operations"
        subtitle={
          <>
            This server as a whole, across every project. Read at <Mono>{readAt}</Mono> UTC.
          </>
        }
        actions={
          <Link href="/operations" className="rounded-sm border border-zinc-700 px-3 py-1 text-zinc-200 hover:bg-zinc-800">
            Refresh
          </Link>
        }
      />
      <MetricsNotice s={s} />
      <Attention s={s} />

      <section aria-labelledby="ops-health" className="mb-6">
        <SectionTitle id="ops-health">Health</SectionTitle>
        <div className="grid gap-3 md:grid-cols-3">
          <Card title="API" status={readyPill(s)}>
            {s.api.dependencies.map((d) => (
              <Row key={d.name} label={d.name}>
                <span className={d.state === "ok" ? "text-emerald-300" : "text-red-300"}>{d.state}</span>
              </Row>
            ))}
            <Row label="Metrics">{SOURCE[s.api.metrics].label}</Row>
            <Row label="Up for">
              <Age s={s.api.uptimeSeconds} />
            </Row>
            <Row label="Requests in flight">
              <Count n={s.api.inFlight} />
            </Row>
          </Card>
          <Card title="Worker" status={<Pill tone={SOURCE[s.worker.metrics].tone}>{SOURCE[s.worker.metrics].label}</Pill>}>
            <Row label="Up for">
              <Age s={s.worker.uptimeSeconds} />
            </Row>
            <Row label="Slots busy">
              {s.worker.slotsBusy === null || s.worker.slotsTotal === null ? (
                <Missing />
              ) : (
                <>
                  {formatCount(s.worker.slotsBusy)} / {formatCount(s.worker.slotsTotal)}
                </>
              )}
            </Row>
            <Row label="Jobs done">
              <Count n={s.worker.jobsDone} />
            </Row>
          </Card>
          <Card
            title="Last backup"
            footer={
              s.backup.source === "off" ? (
                <>
                  The backup status folder is not mounted here (<Mono className="text-zinc-300">MATRIX_BACKUP_STATUS_DIR</Mono>).
                </>
              ) : s.backup.source === "unreachable" ? (
                "The backup status file could not be read."
              ) : (
                <>
                  Taken with <Mono className="text-zinc-300">make backup</Mono>; see docs/local.md.
                </>
              )
            }
            status={
              <Pill tone={bt}>
                {bt === "unknown" ? "Unknown" : s.backup.lastAt ? (bt === "ok" ? "Recent" : "Old") : "None recorded"}
              </Pill>
            }
          >
            <Row label="Finished (UTC)">
              {s.backup.lastAt ? s.backup.lastAt.slice(0, 16).replace("T", " ") : <Missing />}
            </Row>
            <Row label="Age">
              <Age s={s.backup.ageSeconds} />
            </Row>
            <Row label="Size">{s.backup.sizeBytes === null ? <Missing /> : formatBytes(s.backup.sizeBytes)}</Row>
          </Card>
        </div>
      </section>

      <section aria-labelledby="ops-queue" className="mb-6">
        <SectionTitle id="ops-queue" note="Waiting time counts from when a job could first run.">
          Job queue
        </SectionTitle>
        <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
          <Kpi label="Queued" value={<Count n={s.queue.queued} />} sub="ready to run" />
          <Kpi label="Running" value={<Count n={s.queue.running} />} sub="in a worker slot" />
          <Kpi label="Scheduled" value={<Count n={s.queue.scheduled} />} sub="retry or periodic" />
          <Kpi
            label="Oldest wait"
            value={<Age s={s.queue.oldestAgeSeconds} />}
            sub={s.queue.oldestKind ?? undefined}
            tone={KPI_TONE[queueTone(s.queue.oldestAgeSeconds)]}
          />
        </div>
        <div className="mt-3 grid gap-3 lg:grid-cols-2">
          <div className="overflow-x-auto rounded-md border border-zinc-800">
            <table className="w-full">
              <caption className="sr-only">Worker slots by lane</caption>
              <thead className="border-b border-zinc-800 bg-zinc-900/60">
                <tr>
                  <th scope="col" className={th}>
                    Lane
                  </th>
                  <th scope="col" className={th}>
                    Slots
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-zinc-800/70">
                {s.worker.slots.length === 0 ? (
                  <tr>
                    <td className={`${td} text-zinc-400`} colSpan={2}>
                      <Missing /> No worker slots reported.
                    </td>
                  </tr>
                ) : (
                  s.worker.slots.map((l) => (
                    <tr key={l.lane}>
                      <th scope="row" className={`${td} text-left font-mono text-xs font-normal text-zinc-300`}>
                        {l.lane}
                      </th>
                      <td className={`${td} font-mono text-xs tabular-nums text-zinc-200`}>
                        <SlotBar busy={l.busy} total={l.total} />
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
          <div className="overflow-x-auto rounded-md border border-zinc-800">
            <table className="w-full">
              <caption className="sr-only">Open jobs by kind</caption>
              <thead className="border-b border-zinc-800 bg-zinc-900/60">
                <tr>
                  <th scope="col" className={th}>
                    Kind
                  </th>
                  <th scope="col" className={`${th} text-right`}>
                    Queued
                  </th>
                  <th scope="col" className={`${th} text-right`}>
                    Running
                  </th>
                  <th scope="col" className={`${th} text-right`}>
                    Scheduled
                  </th>
                  <th scope="col" className={`${th} text-right`}>
                    Oldest wait
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-zinc-800/70">
                {s.queue.byKind.length === 0 ? (
                  <tr>
                    <td className={`${td} text-zinc-400`} colSpan={5}>
                      {s.queue.queued === null ? (
                        <>
                          <Missing /> The queue was not reported.
                        </>
                      ) : (
                        "No open jobs."
                      )}
                    </td>
                  </tr>
                ) : (
                  s.queue.byKind.map((k) => (
                    <tr key={k.kind}>
                      <th scope="row" className={`${td} text-left font-mono text-xs font-normal text-zinc-300`}>
                        {k.kind}
                      </th>
                      <td className={`${td} text-right font-mono text-xs tabular-nums`}>{formatCount(k.queued)}</td>
                      <td className={`${td} text-right font-mono text-xs tabular-nums`}>{formatCount(k.running)}</td>
                      <td className={`${td} text-right font-mono text-xs tabular-nums`}>{formatCount(k.scheduled)}</td>
                      <td className={`${td} text-right font-mono text-xs tabular-nums`}>
                        <Age s={k.oldestAgeSeconds} />
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>
      </section>

      <section aria-labelledby="ops-errors">
        <SectionTitle id="ops-errors" note="Counted since each process started; a restart sets them back to zero.">
          Errors
        </SectionTitle>
        <div className="overflow-x-auto rounded-md border border-zinc-800">
          <table className="w-full min-w-[640px]">
            <caption className="sr-only">Error counts since the processes started</caption>
            <thead className="border-b border-zinc-800 bg-zinc-900/60">
              <tr>
                <th scope="col" className={th}>
                  Area
                </th>
                <th scope="col" className={th}>
                  What
                </th>
                <th scope="col" className={`${th} text-right`}>
                  Count
                </th>
                <th scope="col" className={th}>
                  Context
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-zinc-800/70">
              {errors.map((e) => {
                const tone = countTone(e.n);
                return (
                  <tr key={`${e.area}-${e.what}`}>
                    <td className={`${td} text-xs text-zinc-400`}>{e.area}</td>
                    <th scope="row" className={`${td} text-left text-xs font-normal text-zinc-200`}>
                      {e.what}
                    </th>
                    <td
                      className={`${td} text-right font-mono text-xs tabular-nums ${
                        tone === "warn" ? "text-amber-300" : "text-zinc-200"
                      }`}
                    >
                      <Count n={e.n} />
                    </td>
                    <td className={`${td} font-mono text-xs text-zinc-400`}>{e.detail ?? ""}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
