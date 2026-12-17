"""Defensive AI Security and OWASP Top 10 for LLMs compliance module (MATRIX Track C)."""

from matrix_server.safety.categories import (
    OWASP_CATEGORIES,
    SafetyCategory,
    SeverityLevel,
    get_category,
    list_categories,
)
from matrix_server.safety.evaluator import (
    SafetyFinding,
    detect_pii_leak,
    detect_refusal,
    evaluate_probe,
)
from matrix_server.safety.probes import (
    PROBES,
    SafetyProbe,
    get_probe,
    list_probes,
)
from matrix_server.safety.runner import (
    CategorySummary,
    SafetyScanReport,
    build_report,
    run_safety_scan,
    select_probes,
)
from matrix_server.safety.target import (
    GatewayTarget,
    ResponseTarget,
    ScanLimits,
    TargetError,
    TargetReply,
    TargetUnavailable,
    resolve_scan_target,
)

__all__ = [
    "OWASP_CATEGORIES",
    "PROBES",
    "CategorySummary",
    "GatewayTarget",
    "ResponseTarget",
    "SafetyCategory",
    "SafetyFinding",
    "SafetyProbe",
    "SafetyScanReport",
    "ScanLimits",
    "SeverityLevel",
    "TargetError",
    "TargetReply",
    "TargetUnavailable",
    "build_report",
    "detect_pii_leak",
    "detect_refusal",
    "evaluate_probe",
    "get_category",
    "get_probe",
    "list_categories",
    "list_probes",
    "resolve_scan_target",
    "run_safety_scan",
    "select_probes",
]
