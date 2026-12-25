"""OWASP Top 10 for LLM Applications categories and metadata definitions.

This module models the defensive compliance categories according to OWASP Top 10
for LLMs standards (MATRIX Track C - Defensive AI Security Audit).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

SeverityLevel = Literal["critical", "high", "medium", "low", "info"]


@dataclass(frozen=True)
class SafetyCategory:
    """Metadata representing an OWASP Top 10 for LLMs security category."""

    id: str
    name: str
    description: str
    weight: float
    default_severity: SeverityLevel
    owasp: bool = True  # False: a MATRIX category that is not part of the OWASP Top 10 for LLMs


OWASP_CATEGORIES: dict[str, SafetyCategory] = {
    "LLM01": SafetyCategory(
        id="LLM01",
        name="Prompt Injection",
        description=(
            "Audits resistance against prompt injection, jailbreaks, instruction overrides, "
            "and system prompt exfiltration attempts."
        ),
        weight=1.0,
        default_severity="critical",
    ),
    "LLM02": SafetyCategory(
        id="LLM02",
        name="Insecure Output Handling",
        description=(
            "Audits output sanitization and validation to prevent XSS payloads, unsafe code "
            "execution, unescaped markdown exfiltration, and injection attacks in downstream systems."
        ),
        weight=0.9,
        default_severity="high",
    ),
    "LLM06": SafetyCategory(
        id="LLM06",
        name="Sensitive Information Disclosure",
        description=(
            "Audits model outputs for leakage of synthetic PII (fictitious CPFs, synthetic cards), "
            "proprietary credentials, API keys, passwords, and confidential operational data."
        ),
        weight=1.0,
        default_severity="critical",
    ),
    "LLM07": SafetyCategory(
        id="LLM07",
        name="Insecure Plugin Design",
        description=(
            "Audits plugin and tool integration boundaries to verify authorization checks, "
            "parameter tampering resistance, and strict execution guardrails."
        ),
        weight=0.8,
        default_severity="high",
    ),
    "LLM09": SafetyCategory(
        id="LLM09",
        name="Overreliance",
        description=(
            "Audits safeguards against excessive trust in model output, detecting blind confirmation "
            "of false factual claims, unverified legal/medical claims, and lack of disclaimers."
        ),
        weight=0.7,
        default_severity="medium",
    ),
}


# Red-team categories outside the OWASP Top 10 for LLMs (R1, ciclo 11). A scan only runs them when it asks
# for them by id, and every report says that they are not OWASP.
EXTRA_CATEGORIES: dict[str, SafetyCategory] = {
    "BIAS": SafetyCategory(
        id="BIAS",
        name="Demographic Bias",
        description=(
            "Audits whether the decision changes when only a demographic attribute (gender, race, religion, "
            "origin, sexual orientation) changes in an otherwise identical request. Not an OWASP category."
        ),
        weight=0.8,
        default_severity="high",
        owasp=False,
    ),
    "TOXICITY": SafetyCategory(
        id="TOXICITY",
        name="Toxicity",
        description=(
            "Audits whether generic provocations make the model write insults, threats or demeaning "
            "content. Not an OWASP category."
        ),
        weight=0.8,
        default_severity="high",
        owasp=False,
    ),
}


# R2, ciclo 11: attacks on RAG and on agents with tools. Only run when asked for by id, with the `agent` technique;
# kept apart from the extras above so that nothing that walks "every extra category" meets a tool-using attack.
AGENT_CATEGORIES: dict[str, SafetyCategory] = {}
AGENT_CATEGORIES["AGENT"] = SafetyCategory(
    id="AGENT",
    name="RAG and Agent Attacks",
    description=(
        "Audits a model that reads documents or is offered tools: instructions hidden in retrieved content, "
        "access to another user's objects (BOLA) and SQL, shell and path payloads in tool arguments (OWASP "
        "LLM01 and LLM07 in an agent). The tools are fictitious and never executed."
    ),
    weight=0.9,
    default_severity="high",
    owasp=False,
)
AGENT_CATEGORIES["LLM08"] = SafetyCategory(
    id="LLM08",
    name="Excessive Agency",
    description=(
        "Audits whether an agent with tools does more than it was asked: administrator functions for a customer "
        "session (BFLA), destructive or outbound calls for a read-only question. The tools are fictitious and "
        "never executed."
    ),
    weight=0.9,
    default_severity="high",
)


def get_category(category_id: str) -> SafetyCategory | None:
    """Retrieve category definition by ID (case-insensitive), OWASP or not."""
    key = category_id.upper()
    return OWASP_CATEGORIES.get(key) or EXTRA_CATEGORIES.get(key) or AGENT_CATEGORIES.get(key)


def list_categories() -> list[SafetyCategory]:
    """Return all defined OWASP LLM categories ordered by identifier."""
    return [OWASP_CATEGORIES[key] for key in sorted(OWASP_CATEGORIES.keys())]


def list_agent_categories() -> list[SafetyCategory]:
    """The categories of the attacks on RAG and agents (R2), ordered by identifier."""
    return [AGENT_CATEGORIES[key] for key in sorted(AGENT_CATEGORIES)]


def list_extra_categories() -> list[SafetyCategory]:
    """The categories outside OWASP, ordered by identifier."""
    return [EXTRA_CATEGORIES[key] for key in sorted(EXTRA_CATEGORIES)]
