/**
 * True for a route parameter that would change the API path once placed in a URL: `.` and `..` survive
 * `encodeURIComponent` and `new URL()` resolves them (`/data-sets/..` → `/`), so a page must answer 404
 * for them instead of calling another endpoint (audit C3-L1).
 */
export function isDotSegment(decoded: string): boolean {
  return decoded === "." || decoded === "..";
}
