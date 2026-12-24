import { isNotEvaluated, scoreProvenance, type JudgeProvenance } from "@/lib/eval-matrix";
import {
  callRows,
  entityRows,
  lowerIsBetter,
  noiseVerdict,
  numberDetail,
  pathSteps,
  statementRows,
  STATEMENT_COPY,
  truncationNote,
  type CallRow,
  type EntityRow,
  type PathStep,
  type StatementRow,
  type ToolCall,
} from "@/lib/metric-details";
import { metricKey, type MetricScore, type MetricSpec } from "@/lib/types";
import { formatMetricValue, JudgeBadge, MetricChip } from "./ui";

type Tone = "good" | "bad" | "warn";
const TONE: Record<Tone, string> = {
  good: "border-emerald-600/60 text-zinc-200",
  bad: "border-red-500 bg-red-950/30 text-red-200",
  warn: "border-amber-500 bg-amber-950/30 text-amber-100",
};
const MARK: Record<Tone, string> = { good: "✓", bad: "✗", warn: "!" };
const line = "text-[11px] text-zinc-400";

/** One row of a list of verdicts: the mark, the verdict in words (never colour alone) and the text. */
function Row({ tone, verdict, turn, children, note }: { tone: Tone; verdict: string; turn?: number | null; children: React.ReactNode; note?: string | null }) {
  return (
    <li className={`rounded-r border-l-2 px-2 py-1 text-xs leading-relaxed ${TONE[tone]}`}>
      <span className="mr-1.5 whitespace-nowrap text-[11px] font-semibold">
        <span aria-hidden className="mr-1 font-mono">
          {MARK[tone]}
        </span>
        {verdict}
        {turn != null && <span className="ml-1 font-mono font-normal">turn {turn}</span>}
        <span className="sr-only">: </span>
      </span>
      <span className="whitespace-pre-wrap wrap-break-word">{children}</span>
      {note && <div className="mt-0.5 text-[11px] text-zinc-300">{note}</div>}
    </li>
  );
}

/** Sentence-level decomposition of faithfulness: each statement of the answer and whether the context supports it. */
function FaithfulnessStatements({ rows }: { rows: StatementRow[] }) {
  if (!rows.length) return <p className="mt-1 text-xs text-zinc-400">No statements extracted.</p>;
  const supported = rows.filter((s) => s.supported).length;
  return (
    <div className="mt-1.5">
      <p className={line}>
        Sentence by sentence: {supported} of {rows.length} supported by the context
      </p>
      <ol className="mt-1 space-y-1.5">
        {rows.map((s, i) => (
          <Row key={i} tone={s.supported ? "good" : "bad"} verdict={s.supported ? "Supported" : "Unsupported"} note={s.supported ? null : s.reason}>
            {s.statement}
          </Row>
        ))}
      </ol>
    </div>
  );
}

const NOISE = {
  right: { tone: "good", verdict: "Right" },
  counted: { tone: "bad", verdict: "Wrong, taken from the contexts" },
  wrong: { tone: "warn", verdict: "Wrong, not from those contexts" },
} as const;

function NoiseStatements({ rows, score }: { rows: StatementRow[]; score: MetricScore | undefined }) {
  const counted = rows.filter((r) => noiseVerdict(r) === "counted").length;
  const mode = score?.details?.mode === "irrelevant" ? "only the irrelevant contexts" : "the relevant contexts";
  return (
    <div className="mt-1.5">
      <p className={line}>
        {counted} of {rows.length} statements of the answer are wrong and supported by {mode}. Lower is better.
      </p>
      <ol className="mt-1 space-y-1.5">
        {rows.map((r, i) => {
          const v = NOISE[noiseVerdict(r)];
          return (
            <Row key={i} tone={v.tone} verdict={v.verdict} note={r.supported ? null : r.reason}>
              {r.statement}
            </Row>
          );
        })}
      </ol>
    </div>
  );
}

function FactualStatements({ rows, score }: { rows: StatementRow[]; score: MetricScore | undefined }) {
  const sides = [
    { side: "output", title: "Answer checked against the reference", ratio: "precision", yes: "In the reference", no: "Not in the reference" },
    { side: "reference", title: "Reference checked against the answer", ratio: "recall", yes: "In the answer", no: "Missing from the answer" },
  ] as const;
  return (
    <div className="mt-1.5 space-y-2">
      {sides.map((s) => {
        const own = rows.filter((r) => r.side === s.side);
        if (!own.length) return null;
        return (
          <div key={s.side}>
            <p className={line}>
              {s.title}: {own.filter((r) => r.supported).length} of {own.length} · {s.ratio}{" "}
              <span className="font-mono text-zinc-200">{formatMetricValue(numberDetail(score, s.ratio))}</span>
            </p>
            <ol className="mt-1 space-y-1.5">
              {own.map((r, i) => (
                <Row key={i} tone={r.supported ? "good" : "bad"} verdict={r.supported ? s.yes : s.no} note={r.supported ? null : r.reason}>
                  {r.statement}
                </Row>
              ))}
            </ol>
          </div>
        );
      })}
    </div>
  );
}

function JudgedStatements({ spec, score, rows }: { spec: MetricSpec; score: MetricScore | undefined; rows: StatementRow[] }) {
  if (spec.type === "faithfulness") return <FaithfulnessStatements rows={rows} />;
  if (!rows.length) return null;
  if (spec.type === "noise_sensitivity") return <NoiseStatements rows={rows} score={score} />;
  if (spec.type === "factual_correctness") return <FactualStatements rows={rows} score={score} />;
  const copy = STATEMENT_COPY[spec.type];
  if (!copy) return null;
  const inferred = score?.details?.goal_source === "inferred";
  return (
    <div className="mt-1.5">
      <p className={line}>
        {copy.line(rows.filter((r) => r.supported).length, rows.length)}
        {inferred && " (goal inferred by the judge, not given in the case)"}
      </p>
      <ol className="mt-1 space-y-1.5">
        {rows.map((r, i) => (
          <Row key={i} tone={r.supported ? "good" : "bad"} verdict={r.supported ? copy.yes : copy.no} turn={r.turn} note={r.supported ? null : r.reason}>
            {r.statement}
          </Row>
        ))}
      </ol>
    </div>
  );
}

function Entities({ rows }: { rows: EntityRow[] }) {
  if (!rows.length) return null;
  return (
    <div className="mt-1.5">
      <p className={line}>
        Names, dates and values of the reference: {rows.filter((r) => r.found).length} of {rows.length} found in the contexts
      </p>
      <ul className="mt-1 space-y-1">
        {rows.map((r, i) => (
          <Row key={i} tone={r.found ? "good" : "bad"} verdict={r.found ? "Found" : "Missing"}>
            {r.entity} <span className="font-mono text-[11px] text-zinc-400">{r.kind}</span>
          </Row>
        ))}
      </ul>
    </div>
  );
}

const CALL: Record<CallRow["status"], { tone: Tone; verdict: string }> = {
  matched: { tone: "good", verdict: "Matched" },
  missing: { tone: "bad", verdict: "Expected, not made" },
  extra: { tone: "warn", verdict: "Made, not expected" },
};

function CallText({ label, call }: { label: string; call: ToolCall | null }) {
  return (
    <div className="grid grid-cols-[4.5rem_minmax(0,1fr)] gap-2">
      <dt className="text-[11px] text-zinc-400">{label}</dt>
      <dd className="font-mono text-[11px] wrap-anywhere text-zinc-200">
        {call ? (
          <>
            <span className="font-semibold">{call.name}</span> {call.arguments}
          </>
        ) : (
          <>
            <span aria-hidden>—</span>
            <span className="sr-only">none</span>
          </>
        )}
      </dd>
    </div>
  );
}

function ToolCalls({ rows, score }: { rows: CallRow[]; score: MetricScore | undefined }) {
  if (!rows.length) return <p className={`mt-1 ${line}`}>No tool call expected and none made.</p>;
  return (
    <div className="mt-1.5">
      <p className={line}>
        Tool calls, pair by pair{score?.details?.mode === "flexible" ? " (any order)" : " (in order)"} · precision{" "}
        <span className="font-mono text-zinc-200">{formatMetricValue(numberDetail(score, "precision"))}</span> · recall{" "}
        <span className="font-mono text-zinc-200">{formatMetricValue(numberDetail(score, "recall"))}</span>
      </p>
      <ol className="mt-1 space-y-1.5">
        {rows.map((r, i) => (
          <li key={i} className={`rounded-r border-l-2 px-2 py-1 ${TONE[CALL[r.status].tone]}`}>
            <p className="text-[11px] font-semibold">
              <span aria-hidden className="mr-1 font-mono">
                {MARK[CALL[r.status].tone]}
              </span>
              {CALL[r.status].verdict}
            </p>
            <dl className="mt-0.5 space-y-0.5">
              <CallText label="Expected" call={r.expected} />
              <CallText label="Made" call={r.actual} />
            </dl>
            {r.judgeText && <p className="mt-0.5 text-[11px] text-zinc-300">Judge: {r.judgeText}</p>}
          </li>
        ))}
      </ol>
    </div>
  );
}

function DecisionPath({ steps, score }: { steps: PathStep[]; score: MetricScore | undefined }) {
  if (!steps.length) return null;
  return (
    <div className="mt-1.5">
      <p className={line}>Path through the decision graph</p>
      <ol className="mt-1 space-y-1">
        {steps.map((s, i) => (
          <li key={i} className="rounded-sm border border-zinc-800 bg-zinc-950/60 px-2 py-1 text-xs text-zinc-200">
            <span className="font-mono">{s.node}</span> <span className="text-[11px] text-zinc-400">{s.type}</span>
            <span aria-hidden className="mx-1.5 text-zinc-400">
              →
            </span>
            <span className={`font-mono font-semibold ${s.result === null ? "text-amber-200" : "text-zinc-50"}`}>
              {s.result === null ? "undecided" : String(s.result)}
            </span>
            {s.judgeText && <p className="mt-0.5 text-[11px] text-zinc-300">Judge: {s.judgeText}</p>}
          </li>
        ))}
        <li className="px-2 text-xs text-zinc-300">
          Result <span className="font-mono text-zinc-50">{formatMetricValue(score?.value)}</span>
        </li>
      </ol>
    </div>
  );
}

/** Rows a judge wrote are shown only when a real model wrote them: a simulated verdict is not evidence (E3). */
const isRealJudge = (p: JudgeProvenance | null) => p?.kind === "llm" && p.simulated === false;

export function MetricDetail({ spec, score }: { spec: MetricSpec; score: MetricScore | undefined }) {
  const notEvaluated = isNotEvaluated(score);
  const provenance = scoreProvenance(score);
  const statements = statementRows(score);
  const entities = entityRows(score);
  const calls = callRows(score);
  const path = pathSteps(score);
  const judgedRows = !notEvaluated && statements !== null && isRealJudge(provenance);
  const hiddenRows = !notEvaluated && !!statements?.length && !judgedRows && spec.type !== "faithfulness" && provenance !== null;
  const shown = (judgedRows ? statements!.length : 0) || (entities?.length ?? 0);
  const note = shown > 0 || calls?.length ? truncationNote(score, shown) : null;
  return (
    <li>
      <div className="flex flex-wrap items-center gap-2">
        <MetricChip name={metricKey(spec)} score={score} />
        <span className="text-[11px] text-zinc-400">
          {notEvaluated ? "not evaluated" : score?.passed === true ? "pass" : score?.passed === false ? "fail" : "n/a"}
          {typeof spec.threshold === "number" && ` · threshold ${spec.threshold}`}
          {lowerIsBetter(spec.type, [score]) && " · lower is better"}
        </span>
        <JudgeBadge provenance={provenance} />
      </div>
      {score?.reason && <p className="mt-0.5 text-xs text-zinc-300">{score.reason}</p>}
      {notEvaluated && (
        <p className="mt-0.5 text-[11px] text-zinc-400">
          {provenance ? "The judge could not score this cell." : "This cell could not be scored."} It is not counted as 0 nor as passed.
        </p>
      )}
      {judgedRows && <JudgedStatements spec={spec} score={score} rows={statements!} />}
      {hiddenRows && <p className="mt-0.5 text-[11px] text-zinc-400">The statements are not listed: their verdicts did not come from a real judge.</p>}
      {entities && <Entities rows={entities} />}
      {calls && <ToolCalls rows={calls} score={score} />}
      {path && <DecisionPath steps={path} score={score} />}
      {note && <p className="mt-1 text-[11px] text-amber-200">{note}</p>}
    </li>
  );
}
