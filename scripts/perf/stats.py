"""Estatística do antes e depois: mediana e faixa por métrica, e quando uma diferença conta como melhora.

Regra (vale para as duas direções): uma métrica só é "melhorou" ou "piorou" quando
1. as faixas (mínimo a máximo das rodadas) do antes e do depois não se tocam; e
2. a mediana mudou pelo menos `MIN_CHANGE` (5 %).
O resto é "dentro do ruído", mesmo que a mediana pareça melhor. Com menos de `MIN_ROUNDS` rodadas de um lado, a
comparação sai como "rodadas insuficientes".
"""

from __future__ import annotations

import statistics
from typing import Any

MIN_CHANGE = 0.05
MIN_ROUNDS = 3
# Condições que precisam ser iguais nos dois lados para os números serem comparáveis.
SAME_CONDITIONS = ("machine", "cpus", "memory_gb", "python", "node", "store", "scale", "quick", "tool_version")


def percentile(values: list[float], q: float) -> float:
    """Percentil pelo posto mais próximo, o mesmo critério de `load_gateway_otlp.percentile`."""
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = int(-(-q * len(ordered) // 100))
    return ordered[min(max(rank, 1), len(ordered)) - 1]


def summarize(values: list[float]) -> dict[str, float | int]:
    """`noise_pct`: a faixa entre rodadas em relação à mediana."""
    ordered = [float(v) for v in values]
    median = statistics.median(ordered)
    spread = max(ordered) - min(ordered)
    return {
        "median": round(median, 4),
        "min": round(min(ordered), 4),
        "max": round(max(ordered), 4),
        "rounds": len(ordered),
        "noise_pct": round(100 * spread / abs(median), 1) if median else 0.0,
    }


def aggregate(rounds: list[dict[str, dict[str, Any]]]) -> dict[str, dict[str, Any]]:
    """Junta as rodadas: `{metrica: {value, unit, better, flow}}` vira a métrica com mediana e faixa."""
    out: dict[str, dict[str, Any]] = {}
    for metrics in rounds:
        for name, metric in metrics.items():
            entry = out.setdefault(name, {k: metric[k] for k in ("unit", "better", "flow")} | {"values": []})
            entry["values"].append(metric["value"])
    for entry in out.values():
        entry.update(summarize(entry["values"]))
    return out


def verdict(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    """Compara uma métrica já agregada. `gain_pct` positivo é sempre melhora."""
    b, a = before["median"], after["median"]
    change = (a - b) / abs(b) if b else (0.0 if a == b else float("inf"))
    gain = change if before["better"] == "higher" else -change
    apart = after["min"] > before["max"] or after["max"] < before["min"]
    if min(before["rounds"], after["rounds"]) < MIN_ROUNDS:
        label = "rodadas insuficientes"
    elif apart and abs(change) >= MIN_CHANGE:
        label = "melhorou" if gain > 0 else "piorou"
    else:
        label = "dentro do ruído"
    return {"before": b, "after": a, "gain_pct": None if gain in (float("inf"), float("-inf")) else round(100 * gain, 1) + 0.0,
            "verdict": label}


def differing_conditions(before: dict[str, Any], after: dict[str, Any]) -> list[str]:
    return [
        f"{key}: {before.get(key)!r} contra {after.get(key)!r}"
        for key in SAME_CONDITIONS
        if before.get(key) != after.get(key)
    ]


def compare(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    """`before` e `after` são `resultado.json` de duas medições."""
    b, a = before["metrics"], after["metrics"]
    rows = [
        {"metric": name, "flow": b[name]["flow"], "unit": b[name]["unit"], "noise_before_pct": b[name]["noise_pct"],
         "noise_after_pct": a[name]["noise_pct"], **verdict(b[name], a[name])}
        for name in b
        if name in a
    ]
    return {
        "before": before["meta"]["label"],
        "after": after["meta"]["label"],
        "not_comparable": differing_conditions(before["meta"], after["meta"]),
        "valid": bool(before["meta"].get("valid_baseline") and after["meta"].get("valid_baseline")),
        "rows": rows,
        "only_before": sorted(set(b) - set(a)),
        "only_after": sorted(set(a) - set(b)),
    }


def number(value: Any) -> str:
    if value is None:
        return "—"
    value = float(value)
    text = f"{value:,.0f}" if abs(value) >= 1000 else f"{value:.3g}" if abs(value) < 1 else f"{value:.1f}"
    return text.replace(",", " ").replace(".", ",")


def render_comparison(result: dict[str, Any]) -> str:
    lines = [f"# Antes e depois: `{result['before']}` contra `{result['after']}`", ""]
    if result["not_comparable"]:
        lines += ["**NÃO COMPARÁVEL.** As condições mudaram entre as medições:", ""]
        lines += [f"- {item}" for item in result["not_comparable"]] + [""]
    if not result["valid"]:
        lines += ["**Só teste da ferramenta.** Pelo menos uma medição não foi feita no Mac alvo.", ""]
    counts: dict[str, int] = {}
    for row in result["rows"]:
        counts[row["verdict"]] = counts.get(row["verdict"], 0) + 1
    lines += ["Resumo: " + ", ".join(f"{n} {label}" for label, n in sorted(counts.items())) + ".", ""]
    lines += [
        "Ganho positivo é sempre melhora. Só conta quando as faixas das rodadas não se tocam e a mediana muda 5 % ou mais.",
        "",
        "| Fluxo | Métrica | Antes | Depois | Ganho | Ruído antes / depois | Veredito |",
        "|---|---|---:|---:|---:|---:|---|",
    ]
    order = {"piorou": 0, "melhorou": 1, "dentro do ruído": 2, "rodadas insuficientes": 3}
    for row in sorted(result["rows"], key=lambda r: (order[r["verdict"]], r["flow"], r["metric"])):
        gain = "—" if row["gain_pct"] is None else f"{row['gain_pct']:+.1f} %".replace(".", ",")
        lines.append(
            f"| {row['flow']} | `{row['metric']}` ({row['unit']}) | {number(row['before'])} | {number(row['after'])} | {gain} "
            f"| {number(row['noise_before_pct'])} % / {number(row['noise_after_pct'])} % | {row['verdict']} |"
        )
    for title, names in (("Só no antes", result["only_before"]), ("Só no depois", result["only_after"])):
        if names:
            lines += ["", f"{title}: " + ", ".join(f"`{n}`" for n in names) + "."]
    return "\n".join(lines) + "\n"
