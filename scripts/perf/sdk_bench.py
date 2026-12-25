"""Custo do SDK Python dentro do app do usuário, em microssegundos por operação, sem rede.

    uv run --project server --with opentelemetry-exporter-otlp-proto-http --with psutil python scripts/perf/sdk_bench.py

Um span `trace_llm` com entrada, saída e tokens; um span vazio; e a conversão de um valor de métrica. O exportador
guarda em memória e descarta: o número é o que o app paga na própria thread. A saída é um JSON por linha de comando.
"""

from __future__ import annotations

import json
import sys
import time
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "sdk" / "python" / "src"))


def per_operation_us(operation: Callable[[], None], seconds: float = 0.6, batch: int = 200) -> float:
    """Menor tempo médio entre os lotes: o que o código custa sem a interferência do resto da máquina."""
    for _ in range(batch):
        operation()
    best = float("inf")
    deadline = time.perf_counter() + seconds
    while time.perf_counter() < deadline:
        started = time.perf_counter()
        for _ in range(batch):
            operation()
        best = min(best, (time.perf_counter() - started) / batch)
    return best * 1e6


def main() -> int:
    from matrix_sdk import tracing
    from matrix_sdk.tracking import to_metric_value
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanExporter, SpanExportResult

    class Discard(SpanExporter):
        def export(self, spans) -> SpanExportResult:
            return SpanExportResult.SUCCESS

    provider = TracerProvider()
    provider.add_span_processor(tracing.SessionSpanProcessor())
    provider.add_span_processor(BatchSpanProcessor(Discard()))
    tracing._set_provider(provider)
    messages = [{"role": "user", "content": "resuma o texto " * 40}]

    def full() -> None:
        with tracing.trace_llm("chat", model="qwen2.5:7b", provider="ollama") as span:
            span.set_messages(input=messages, output=[{"role": "assistant", "content": "resposta " * 40}])
            span.set_tokens(120, 40)

    def empty() -> None:
        with tracing.trace_chain("etapa"):
            pass

    result = {
        "span_llm_us": per_operation_us(full),
        "span_vazio_us": per_operation_us(empty),
        "metrica_us": per_operation_us(lambda: to_metric_value(0.123, "loss")),
    }
    provider.shutdown()
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
