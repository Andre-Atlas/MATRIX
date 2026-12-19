// Fixtures of the operations screen for MATRIX_MOCK=1 (W1, Ciclo 7): the expositions a small local stack
// would serve. The OTLP queue is in `sync` mode (no series), so its fields show "—" as on a real stack.
import type { OpsInput } from "./operations";

const HOUR = 3600;

export function mockApiMetrics(nowSeconds: number): string {
  const start = nowSeconds - 26 * HOUR;
  return `# HELP matrix_process_start_time_seconds Start time of the process since the Unix epoch, in seconds.
# TYPE matrix_process_start_time_seconds gauge
matrix_process_start_time_seconds ${start}
# TYPE matrix_metrics_collector_errors_total counter
# TYPE matrix_http_requests_total counter
matrix_http_requests_total{method="GET",route="/api/v1/runs",status="200"} 1840
matrix_http_requests_total{method="POST",route="/v1/traces",status="200"} 9312
matrix_http_requests_total{method="GET",route="/api/v1/runs/{run_id}",status="404"} 3
matrix_http_requests_total{method="POST",route="/api/v1/gateway/chat",status="502"} 2
# TYPE matrix_http_requests_in_flight gauge
matrix_http_requests_in_flight 1
# TYPE matrix_jobs gauge
matrix_jobs{kind="experiment.run",state="queued"} 2
matrix_jobs{kind="experiment.run",state="running"} 1
matrix_jobs{kind="online_eval.score",state="queued"} 5
matrix_jobs{kind="runs.reaper",state="scheduled"} 1
# TYPE matrix_jobs_oldest_queued_age_seconds gauge
matrix_jobs_oldest_queued_age_seconds{kind="experiment.run"} 42
matrix_jobs_oldest_queued_age_seconds{kind="online_eval.score"} 412
# TYPE matrix_gateway_requests_total counter
matrix_gateway_requests_total{endpoint="chat",provider="ollama",outcome="direct"} 412
matrix_gateway_requests_total{endpoint="chat",provider="cache",outcome="cache_hit"} 97
matrix_gateway_requests_total{endpoint="chat",provider="other",outcome="error"} 2
# TYPE matrix_gateway_attempt_errors_total counter
matrix_gateway_attempt_errors_total{endpoint="chat",provider="openai"} 3
# TYPE matrix_judge_calls_total counter
# TYPE matrix_judge_not_evaluated_total counter
`;
}

export function mockWorkerMetrics(nowSeconds: number): string {
  const start = nowSeconds - 26 * HOUR + 20;
  return `# TYPE matrix_process_start_time_seconds gauge
matrix_process_start_time_seconds ${start}
# TYPE matrix_metrics_collector_errors_total counter
# TYPE matrix_gateway_requests_total counter
# TYPE matrix_judge_calls_total counter
matrix_judge_calls_total{provider="ollama",outcome="ok"} 318
matrix_judge_calls_total{provider="ollama",outcome="parse_error"} 4
matrix_judge_calls_total{provider="ollama",outcome="provider_error"} 1
# TYPE matrix_judge_not_evaluated_total counter
matrix_judge_not_evaluated_total{metric="faithfulness",reason="parse_error"} 3
matrix_judge_not_evaluated_total{metric="g_eval",reason="timeout"} 1
# TYPE matrix_worker_jobs_total counter
matrix_worker_jobs_total{kind="experiment.run",outcome="done"} 58
matrix_worker_jobs_total{kind="online_eval.score",outcome="done"} 611
matrix_worker_jobs_total{kind="online_eval.score",outcome="retry"} 6
matrix_worker_jobs_total{kind="benchmark.run",outcome="failed"} 1
# TYPE matrix_worker_slots gauge
matrix_worker_slots{lane="general"} 4
matrix_worker_slots{lane="system"} 1
# TYPE matrix_worker_slots_busy gauge
matrix_worker_slots_busy{lane="general"} 1
matrix_worker_slots_busy{lane="system"} 0
`;
}

/** The status file `make backup` writes (scripts/backup.py, backup_status_text). */
export function mockBackupStatus(nowSeconds: number): string {
  return `# HELP matrix_backup_last_success_timestamp_seconds When the last make backup that finished ended (epoch).
# TYPE matrix_backup_last_success_timestamp_seconds gauge
matrix_backup_last_success_timestamp_seconds ${(nowSeconds - 5 * HOUR - 12 * 60).toFixed(3)}
# HELP matrix_backup_last_size_bytes Total bytes of the files of the last make backup that finished.
# TYPE matrix_backup_last_size_bytes gauge
matrix_backup_last_size_bytes 48213504
`;
}

export function mockOperationsInput(now: Date): OpsInput {
  const seconds = Math.floor(now.getTime() / 1000);
  return {
    readAt: now.toISOString(),
    ready: { status: "ready", dependencies: { database: "ok", clickhouse: "ok" } },
    api: { state: "ok", text: mockApiMetrics(seconds) },
    worker: { state: "ok", text: mockWorkerMetrics(seconds) },
    backup: { state: "ok", text: mockBackupStatus(seconds) },
  };
}
