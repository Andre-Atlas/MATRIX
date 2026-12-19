// Building blocks of the judge calibration screens (J4). Missing values read "—" (and "no data" to screen readers).
import Link from "next/link";
import { agreementWord, fixed, perCase, percent } from "@/lib/calibration";
import type { JudgeProvenance } from "@/lib/eval-matrix";
import type { CalibrationAgreement } from "@/lib/types";
import { Mono } from "@/components/ui";
import { JudgeBadge } from "@/components/evals/ui";

/** A missing value: a dash for sighted users, "no data" for screen readers. */
export function Dash() {
  return (
    <span className="text-zinc-400">
      <span aria-hidden>—</span>
      <span className="sr-only">no data</span>
    </span>
  );
}

/** A formatted value, or the dash. */
export function Value({ text, className = "" }: { text: string | null; className?: string }) {
  return text === null ? <Dash /> : <Mono className={className}>{text}</Mono>;
}

/** Labels written by Claude or anyone else, not yet reviewed by a person: the numbers are not human agreement. */
export function DraftSetBadge() {
  const full = "Draft set: labels not reviewed by a person yet";
  // The reason is real text (sr-only), not an aria-label on a role-less span (Z1 do ciclo 5, as K0 did in SimulatedBadge).
  return (
    <span
      title={full}
      className="inline-flex shrink-0 items-center gap-1 rounded-sm border border-amber-500/70 bg-amber-950/70 px-1.5 py-0.5 text-[11px] font-semibold leading-4 text-amber-200"
    >
      <span aria-hidden className="font-mono">✎</span>
      <span aria-hidden>Draft labels</span>
      <span className="sr-only">{full}</span>
    </span>
  );
}

/**
 * The judge badge of a comparison row as a link to its calibration. No aria-label on the link: it would
 * replace the badge's own text, and a screen reader could no longer tell a real judge from a simulated one.
 */
export function ComparisonJudgeLink({ calibration, judge }: { calibration: { id: string; name: string }; judge: JudgeProvenance }) {
  return (
    <Link href={`/judge/${encodeURIComponent(calibration.id)}`} className="inline-flex items-center">
      <JudgeBadge provenance={judge} />
      <span className="sr-only">{`, open calibration ${calibration.name}`}</span>
    </Link>
  );
}

/** Spearman with its strength in words (never colour alone). */
export function RhoCell({ rho }: { rho: number | null | undefined }) {
  const text = fixed(rho);
  if (text === null) return <Dash />;
  return (
    <span className="inline-flex items-baseline gap-1.5">
      <Mono>{text}</Mono>
      <span className="text-[11px] text-zinc-400">{agreementWord(rho)}</span>
    </span>
  );
}

/** The agreement columns of one metric, as table cells (used by both screens). */
export function AgreementCells({ a, td }: { a: CalibrationAgreement | null | undefined; td: string }) {
  return (
    <>
      <td className={`${td} text-right`}>
        <RhoCell rho={a?.spearman} />
      </td>
      <td className={`${td} text-right`}>
        <Value text={fixed(a?.weighted_kappa)} />
      </td>
      <td className={`${td} text-right`}>
        <Value text={fixed(a?.mae)} />
      </td>
      <td className={`${td} text-right`}>
        <Value text={a ? `${a.pairs}/${a.labeled}` : null} />
      </td>
      <td className={`${td} text-right`}>
        <Value text={percent(a?.not_evaluated_rate)} />
      </td>
      <td className={`${td} text-right`}>
        <Value text={perCase(a?.mean_ms_per_case)} />
      </td>
    </>
  );
}

export const AGREEMENT_HEADERS = [
  { key: "spearman", label: "Spearman", title: "Rank correlation between judge and human (−1 to 1)" },
  { key: "kappa", label: "Weighted κ", title: "Quadratic-weighted kappa over 5 bands of 0.2" },
  { key: "mae", label: "MAE", title: "Mean absolute error on the 0 to 1 scale" },
  { key: "pairs", label: "Scored", title: "Pairs the judge scored, of the labeled pairs" },
  { key: "ne", label: "Not evaluated", title: "Share of labeled pairs the judge could not score" },
  { key: "ms", label: "Time / case", title: "Mean judge time per case" },
] as const;
