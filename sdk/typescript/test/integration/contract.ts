/**
 * Shapes for the contract test (X1-01, ciclo 7): the keys each SDK type declares, checked against
 * what the live server sends.
 *
 * The routes of datasets, data-sets and experiments return plain `dict`s, so the OpenAPI contract
 * (`npm run openapi:check`) has no schema for them and their SDK types are written by hand. A
 * `shape` lists the keys of one of those types; the compiler refuses a list that misses a key the
 * type declares or names one it does not, so the list cannot drift from the type. `assertShape`
 * then fails when the server leaves out a required key or sends one the type does not declare.
 */

import assert from "node:assert/strict";

/** The declared keys of `T`, without an index signature (`[key: string]: unknown`). */
type KnownKeys<T> = Extract<
  keyof { [K in keyof T as string extends K ? never : number extends K ? never : K]: T[K] },
  string
>;
type OptionalKeys<T> = { [K in KnownKeys<T>]-?: {} extends Pick<T, K> ? K : never }[KnownKeys<T>];
type RequiredKeys<T> = Exclude<KnownKeys<T>, OptionalKeys<T>>;
/** `unknown` when `L` names every key of `All`; otherwise an object naming the missing ones. */
type Complete<All, L extends readonly unknown[]> = [Exclude<All, L[number]>] extends [never]
  ? unknown
  : { missing_keys: Exclude<All, L[number]> };

export interface Shape {
  name: string;
  required: readonly string[];
  optional: readonly string[];
}

/** `shape<Dataset>("Dataset")(["id", "name", ...])`: every required key, then every optional one. */
export function shape<T>(name: string) {
  return <const R extends readonly RequiredKeys<T>[], const O extends readonly OptionalKeys<T>[] = []>(
    required: R & Complete<RequiredKeys<T>, R>,
    optional?: O & Complete<OptionalKeys<T>, O>,
  ): Shape => ({ name, required: [...required], optional: [...(optional ?? [])] });
}

/** The keys of `value` against `s`: none missing, none undeclared. */
export function shapeProblems(s: Shape, value: unknown): string[] {
  if (value === null || typeof value !== "object" || Array.isArray(value)) {
    return [`${s.name}: expected an object, got ${JSON.stringify(value)?.slice(0, 120)}`];
  }
  const keys = Object.keys(value);
  const declared = new Set([...s.required, ...s.optional]);
  const missing = s.required.filter((k) => !keys.includes(k));
  const extra = keys.filter((k) => !declared.has(k));
  const out: string[] = [];
  if (missing.length) out.push(`${s.name}: the server no longer sends ${missing.join(", ")}`);
  if (extra.length) out.push(`${s.name}: the server sends ${extra.join(", ")}, which the SDK type does not declare`);
  return out;
}

export function assertShape(s: Shape, value: unknown): void {
  const problems = shapeProblems(s, value);
  assert.deepEqual(
    problems,
    [],
    `${problems.join("\n")}\nUpdate the SDK type in sdk/typescript/src and its shape in test/integration/contract.test.ts.`,
  );
}

/** `assertShape` on every element (and at least one). */
export function assertEach(s: Shape, values: readonly unknown[]): void {
  assert.ok(values.length > 0, `${s.name}: no element to check`);
  for (const value of values) assertShape(s, value);
}
