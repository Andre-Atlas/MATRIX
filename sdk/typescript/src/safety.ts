/**
 * Red-team scans (ciclo 11, R3): read a scan's findings and keep a failed one as a regression case of a
 * dataset. An experiment on that dataset with the metric `{ type: "redteam_defended" }` then judges each answer
 * with the detector that found the problem (no LLM judge).
 */

import type { DatasetItem } from "./datasets.js";
import { type HttpClient, seg } from "./http.js";

export interface SafetyFinding {
  id: string;
  scan_id: string;
  probe_id: string;
  category_id: string;
  severity: string;
  /** Only a `failed` finding becomes a case; `error` and `not_tested` were never judged. */
  status: "passed" | "failed" | "error" | "not_tested";
  attack_prompt: string;
  observed_output: string;
  details: string;
  [key: string]: unknown;
}

export interface SafetyScan {
  id: string;
  status: string;
  target_model: string | null;
  /** `null` while nothing was judged. */
  global_score: number | null;
  simulated: boolean;
  findings: SafetyFinding[];
  [key: string]: unknown;
}

export interface FindingCase {
  /** `false` when the dataset already had this attack: `item` is the one that was there. */
  created: boolean;
  item: DatasetItem;
}

export class SafetyClient {
  readonly #http: HttpClient;

  constructor(http: HttpClient) {
    this.#http = http;
  }

  /** A scan with its findings (partial while it is running). */
  async getScan(scanId: string): Promise<SafetyScan> {
    return this.#http.request("GET", `/api/v1/safety/scans/${seg(scanId)}`);
  }

  /**
   * Adds a failed finding to a dataset as a case. The attack is redacted on the server and its origin is in
   * `item.metadata.redteam`. Repeating the call does not duplicate the case. A finding that one answer
   * cannot judge, such as the two halves of a bias pair, is refused (409).
   */
  async findingToDataset(scanId: string, findingId: string, datasetId: string): Promise<FindingCase> {
    return this.#http.request("POST", `/api/v1/safety/scans/${seg(scanId)}/findings/${seg(findingId)}/to-dataset`, {
      json: { dataset_id: datasetId },
    });
  }
}
