"""Z1 of ciclo 11: a pattern written by a user never exhausts the memory of the API or of the worker while it compiles.

The sandbox scorer had the check; the forbidden patterns of a drift report, the `regex` metric and the `pattern` of an
`is_json` schema compiled first. Each case runs in a child with a memory cap, because the old code takes the machine down.
"""

from __future__ import annotations

import subprocess
import sys

import pytest

from matrix_server.drift.config import DriftConfig
from matrix_server.evals.metrics import build_metric
from matrix_server.patterns import compile_pattern

BOMB = "a{1000000000}"

CASES = {
    "drift": "from matrix_server.drift.config import DriftConfig\n"
             "run = lambda p: DriftConfig(reference=SOURCE, current=SOURCE, forbidden_patterns=[p])\n",
    "metric": "from matrix_server.evals.metrics import build_metric\n"
              "run = lambda p: build_metric({'type': 'regex', 'params': {'pattern': p}})\n",
    "schema": "from matrix_server.evals.metrics import build_metric\n"
              "run = lambda p: build_metric({'type': 'is_json', 'params': {'schema': {'type': 'string', 'pattern': p}}})\n",
}


@pytest.mark.parametrize("case", CASES)
def test_a_pattern_that_explodes_is_refused_before_compiling(case):
    code = (
        "import resource, sys\n"
        "try:\n"
        "    resource.setrlimit(resource.RLIMIT_AS, (4 * 1024**3, 4 * 1024**3))\n"
        "except (ValueError, OSError):\n"  # macOS refuses to lower it: there the child timeout is the guard
        "    if sys.platform != 'darwin':\n"
        "        raise\n"
        "SOURCE = {'type': 'golden_dataset', 'ref': 'x'}\n"
        + CASES[case]
        + "try:\n    run(sys.argv[1])\nexcept ValueError as exc:\n    print('refused', 'too large' in str(exc))\n"
    )
    out = subprocess.run([sys.executable, "-I", "-c", code, BOMB], check=False, capture_output=True, text=True, timeout=60)
    assert out.stdout.strip() == "refused True", (out.stdout, out.stderr[-300:])


def test_ordinary_patterns_still_work():
    pattern = r"\b\d{3}\.\d{3}\.\d{3}-\d{2}\b"
    assert compile_pattern(pattern).search("cpf 123.456.789-00")
    source = {"type": "golden_dataset", "ref": "x"}
    assert DriftConfig(reference=source, current=source, forbidden_patterns=[pattern]).forbidden_patterns == [pattern]
    build_metric({"type": "regex", "params": {"pattern": pattern}})
    with pytest.raises(ValueError, match="invalid pattern"):
        build_metric({"type": "regex", "params": {"pattern": "("}})
