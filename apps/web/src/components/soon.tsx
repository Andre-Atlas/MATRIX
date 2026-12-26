import { Suspense, type ReactNode } from "react";

/** How long a screen waits for its data before it shows a skeleton. */
export const SOON_MS = 150;

/**
 * Data that normally takes a few milliseconds goes out with the first HTML; only slow data gets the skeleton.
 *
 * With a plain `<Suspense>` the browser paints the skeleton first and React then keeps it for 300 ms before it
 * swaps in the content, even when the content arrived right after: the overview and the traces took 340 ms to show
 * data that the API answered in 30 (docs/atlas/2026-12-25-otimizacao). The page's title waits `ms` at most.
 *
 * `work` is the promise of an async component called as a function: `work={Body({ id })}`. Put the `key` that a
 * `<Suspense>` would have on `Soon`.
 */
export async function Soon({ work, fallback, ms = SOON_MS }: { work: Promise<Awaited<ReactNode>>; fallback: ReactNode; ms?: number }) {
  let timer: ReturnType<typeof setTimeout> | undefined;
  const late = Symbol("late");
  const first = await Promise.race([
    work,
    new Promise<typeof late>((resolve) => {
      timer = setTimeout(() => resolve(late), ms);
    }),
  ]).finally(() => clearTimeout(timer));
  return first === late ? <Suspense fallback={fallback}>{work}</Suspense> : <>{first}</>;
}
