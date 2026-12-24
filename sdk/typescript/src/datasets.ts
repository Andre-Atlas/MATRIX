/** Evaluation datasets: named lists of items (`input`, `expected_output`, `context`) that experiments run over. */

import { type HttpClient, seg } from "./http.js";

export interface Dataset {
  id: string;
  name: string;
  description: string | null;
  item_count: number;
  created_at: string | null;
  [key: string]: unknown;
}

/** A tool call: its name and its JSON arguments. */
export interface ToolCall {
  name: string;
  arguments: Record<string, unknown>;
}

/** One turn of a recorded conversation; only an assistant turn has `tool_calls`. */
export interface ConversationTurn {
  role: "user" | "assistant" | "system" | "tool";
  content?: string;
  tool_calls?: ToolCall[];
}

export interface DatasetItem {
  id: string;
  dataset_id: string;
  input: Record<string, unknown>;
  expected_output: string | null;
  context: string[];
  metadata: Record<string, unknown>;
  media?: Record<string, unknown>[];
  /** What was said before the answer; only on items that have it. */
  conversation?: ConversationTurn[];
  /** The tool calls the answer should make (`[]`: none); only on items that have it. */
  expected_tool_calls?: ToolCall[];
  source_trace_id: string | null;
  source_span_id: string | null;
  created_at: string | null;
}

export interface NewDatasetItem {
  input: Record<string, unknown>;
  expected_output?: string;
  context?: string[];
  media?: Record<string, unknown>[];
  metadata?: Record<string, unknown>;
  conversation?: ConversationTurn[];
  expected_tool_calls?: ToolCall[];
}

export interface Page<T> {
  items: T[];
  next_cursor: string | null;
}

export class DatasetsClient {
  readonly #http: HttpClient;

  constructor(http: HttpClient) {
    this.#http = http;
  }

  async create(name: string, description?: string): Promise<Dataset> {
    const json: Record<string, unknown> = { name };
    if (description !== undefined) json.description = description;
    return this.#http.request<Dataset>("POST", "/api/v1/datasets", { json });
  }

  async list(): Promise<Dataset[]> {
    return (await this.#http.request<{ items: Dataset[] }>("GET", "/api/v1/datasets")).items;
  }

  /** The dataset with one page of its items (`item_count` is the total). */
  async get(
    datasetId: string,
    options: { limit?: number; cursor?: string } = {},
  ): Promise<{ dataset: Dataset; items: DatasetItem[]; next_cursor: string | null }> {
    return this.#http.request("GET", `/api/v1/datasets/${seg(datasetId)}`, { query: { ...options } });
  }

  async addItem(datasetId: string, item: NewDatasetItem): Promise<DatasetItem> {
    return this.#http.request<DatasetItem>("POST", `/api/v1/datasets/${seg(datasetId)}/items`, { json: item });
  }

  /** Adds items one by one, in order; returns them as stored. */
  async addItems(datasetId: string, items: NewDatasetItem[]): Promise<DatasetItem[]> {
    const out: DatasetItem[] = [];
    for (const item of items) out.push(await this.addItem(datasetId, item));
    return out;
  }

  async listItems(datasetId: string, options: { limit?: number; cursor?: string } = {}): Promise<Page<DatasetItem>> {
    return this.#http.request("GET", `/api/v1/datasets/${seg(datasetId)}/items`, { query: { ...options } });
  }

  /** Every item, following the cursor. */
  async *iterItems(datasetId: string, pageSize = 500): AsyncGenerator<DatasetItem> {
    let cursor: string | undefined;
    do {
      const page = await this.listItems(datasetId, { limit: pageSize, ...(cursor ? { cursor } : {}) });
      yield* page.items;
      cursor = page.next_cursor ?? undefined;
    } while (cursor);
  }

  async deleteItem(datasetId: string, itemId: string): Promise<void> {
    await this.#http.request("DELETE", `/api/v1/datasets/${seg(datasetId)}/items/${seg(itemId)}`);
  }
}
