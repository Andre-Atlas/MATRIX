/** Prompt registry: immutable versions, movable labels, and a stale-while-revalidate cache. */

import { type HttpClient, seg } from "./http.js";
import type { PromptCreate, PromptSummary, PromptVersionOut } from "./types.js";

const VAR = /\{\{\s*([\w.-]+)\s*\}\}/g;

function render(text: string, variables: Record<string, unknown>): string {
  return text.replace(VAR, (match, name: string) =>
    Object.prototype.hasOwnProperty.call(variables, name) ? String(variables[name]) : match,
  );
}

export interface ChatMessage {
  role: string;
  content?: unknown;
  [key: string]: unknown;
}

export class Prompt {
  readonly name: string;
  readonly version: number;
  readonly type: "text" | "chat";
  readonly template: string | ChatMessage[];
  readonly config: Record<string, unknown>;
  readonly labels: string[];
  readonly variables: string[];

  constructor(data: PromptVersionOut) {
    this.name = data.name;
    this.version = data.version;
    this.type = data.type;
    this.template = data.template as string | ChatMessage[];
    this.config = data.config ?? {};
    this.labels = data.labels ?? [];
    this.variables = data.variables ?? [];
  }

  /** Fills `{{variable}}` placeholders; unknown placeholders stay as they are. */
  compile(variables: Record<string, unknown> = {}): string | ChatMessage[] {
    if (typeof this.template === "string") return render(this.template, variables);
    return this.template.map((m) =>
      typeof m.content === "string" ? { ...m, content: render(m.content, variables) } : { ...m },
    );
  }
}

export interface GetPromptOptions {
  /** Label to resolve (default `production`); ignored when `version` is given. */
  label?: string;
  version?: number;
  /** After this age a read returns the cached prompt and refreshes it in the background (default 60 s). */
  cacheTtlMs?: number;
}

interface CacheEntry {
  prompt: Prompt;
  fetchedAt: number;
}

export type Clock = () => number;

export class PromptsClient {
  readonly #http: HttpClient;
  readonly #cache = new Map<string, CacheEntry>();
  readonly #refreshing = new Map<string, Promise<void>>();
  readonly #now: Clock;
  /** Called when a background refresh fails; the stale prompt keeps being served. */
  onRefreshError: (key: string, error: unknown) => void = () => {};

  constructor(http: HttpClient, now: Clock = () => performance.now()) {
    this.#http = http;
    this.#now = now;
  }

  async #fetch(name: string, label: string, version: number | undefined): Promise<Prompt> {
    const query = version !== undefined ? { version } : { label };
    return new Prompt(
      await this.#http.request<PromptVersionOut>("GET", `/api/v1/prompts/${seg(name)}`, { query }),
    );
  }

  /** A prompt by label (default `production`) or version, cached per (name, label, version). */
  async get(name: string, options: GetPromptOptions = {}): Promise<Prompt> {
    const label = options.label ?? "production";
    const { version } = options;
    const ttl = options.cacheTtlMs ?? 60_000;
    const key = JSON.stringify([name, label, version ?? null]);
    const hit = this.#cache.get(key);
    if (!hit) {
      const prompt = await this.#fetch(name, label, version);
      this.#cache.set(key, { prompt, fetchedAt: this.#now() });
      return prompt;
    }
    if (this.#now() - hit.fetchedAt >= ttl && !this.#refreshing.has(key)) {
      const refresh = this.#fetch(name, label, version)
        .then((prompt) => {
          this.#cache.set(key, { prompt, fetchedAt: this.#now() });
        })
        .catch((err: unknown) => this.onRefreshError(key, err))
        .finally(() => this.#refreshing.delete(key));
      this.#refreshing.set(key, refresh);
    }
    return hit.prompt;
  }

  /** Waits for the background refreshes in flight (tests, shutdown). */
  async waitForRefreshes(): Promise<void> {
    await Promise.all([...this.#refreshing.values()]);
  }

  clearCache(): void {
    this.#cache.clear();
  }

  /** Creates a new version (the first one creates the prompt). Moving `production` needs an admin key. */
  async create(body: Omit<PromptCreate, "config" | "labels"> & Partial<Pick<PromptCreate, "config" | "labels">>): Promise<Prompt> {
    return new Prompt(await this.#http.request<PromptVersionOut>("POST", "/api/v1/prompts", { json: body }));
  }

  async list(): Promise<PromptSummary[]> {
    return (await this.#http.request<{ items: PromptSummary[] }>("GET", "/api/v1/prompts")).items;
  }

  async versions(name: string): Promise<Prompt[]> {
    const res = await this.#http.request<{ items: PromptVersionOut[] }>("GET", `/api/v1/prompts/${seg(name)}/versions`);
    return res.items.map((v) => new Prompt(v));
  }

  /** Points `label` at `version`. */
  async setLabel(name: string, label: string, version: number): Promise<Prompt> {
    return new Prompt(
      await this.#http.request<PromptVersionOut>("POST", `/api/v1/prompts/${seg(name)}/labels`, {
        json: { label, version },
      }),
    );
  }
}
