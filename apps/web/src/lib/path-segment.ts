/**
 * True for a route parameter that would change the API path once placed in a URL: `.` and `..` survive
 * `encodeURIComponent` and `new URL()` resolves them (`/data-sets/..` → `/`), so a page must answer 404
 * for them instead of calling another endpoint (audit C3-L1).
 */
export function isDotSegment(decoded: string): boolean {
  return decoded === "." || decoded === "..";
}

/** `isDotSegment` of a raw (still percent-encoded) route parameter: `%2E` is a dot too. */
export function isDotParam(raw: string): boolean {
  let decoded = raw;
  try {
    decoded = decodeURIComponent(raw);
  } catch {
    // keep the raw segment
  }
  return isDotSegment(decoded);
}
