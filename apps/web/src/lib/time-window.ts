// The time windows of the overview, shared with the traces list it links to.
export const WINDOWS = { "1h": 3600_000, "24h": 86_400_000, "7d": 7 * 86_400_000 } as const;
export type Window = keyof typeof WINDOWS;

export const isWindow = (v: string | undefined): v is Window => v !== undefined && Object.hasOwn(WINDOWS, v);
export const windowStart = (w: Window, now = Date.now()) => new Date(now - WINDOWS[w]).toISOString();
