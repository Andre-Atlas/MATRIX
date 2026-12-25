"""Signed webhook action of the rules (U1, ciclo 10; T60 of contract G9; ADR-022; docs/rule-webhooks.md).

A rule with the `webhook` action queues one delivery per trace it matches, or per report where a drift starts: a `rule_webhook_deliveries` row and a
`webhooks.rule_deliver` job in the caller's transaction. The worker POSTs the payload to the receiver, signed like
the registry webhooks: `X-Matrix-Signature: sha256=<hmac(secret, timestamp + "." + body)>` with
`X-Matrix-Timestamp`. It tries up to 5 times with the queue's exponential backoff and records each attempt.

- The receiver is local: only the hosts the operator lists (`egress.local_webhooks`). The `slack` and `pagerduty`
  templates only shape the body; they open no way out of the machine.
- Secrets are names of environment variables of the worker: `MATRIX_RULE_SECRET_*` signs, and only
  `MATRIX_RULE_ROUTING_KEY_*` may go into the body (PagerDuty). A rule cannot make the server use, probe or send
  another secret. The value is read when sending: it is never stored, logged or returned.
- The payload says which rule fired, on which trace or drift report and why, with a link. It carries no trace content.
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import quote

from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from matrix_server.egress import (
    EgressError,
    LocalWebhookSettings,
    local_webhook_client,
    validate_local_webhook_url,
)
from matrix_server.mlops.webhooks import RETRYABLE_EGRESS_REASONS, WebhookDeliveryError, sign_payload
from matrix_server.storage import jobs
from matrix_server.storage.db import as_utc, utcnow
from matrix_server.storage.models import Job, Rule, RuleWebhookDelivery

log = logging.getLogger(__name__)

RULE_WEBHOOK_JOB = "webhooks.rule_deliver"
RULE_WEBHOOK_MAX_ATTEMPTS = 5
RULE_WEBHOOK_TIMEOUT_SECONDS = 5.0  # a receiver on this machine; a hanging one holds a worker slot this long
TEMPLATES = ("generic", "slack", "pagerduty")
SECRET_ENV_RE = re.compile(r"MATRIX_RULE_SECRET_[A-Z0-9_]{1,64}")  # always `fullmatch`
ROUTING_KEY_ENV_RE = re.compile(r"MATRIX_RULE_ROUTING_KEY_[A-Z0-9_]{1,64}")
MIN_SECRET_CHARS = 16  # a shorter secret counts as unset, like MATRIX_METRICS_TOKEN
MAX_REASON_CHARS = 1000
# Open deliveries a project may have. A rule that matches everything must not fill the queue while the receiver is
# down: past this, a match is recorded as `skipped` and not sent.
MAX_OPEN_DELIVERIES_PER_PROJECT = 200
_CONFIG_KEYS = frozenset({"url", "secret_ref", "template", "routing_key_ref"})
_FINAL = ("delivered", "failed", "skipped")
# A settled delivery is history, and also what keeps a rule from firing twice for the same trace: it stays long enough
# for a late score on an old trace not to send it again.
DELIVERY_RETENTION = timedelta(days=90)
PURGE_BATCH = 1000
MAX_PURGE_BATCHES = 50


class RuleWebhookError(ValueError):
    """Invalid webhook configuration. The message never repeats a submitted value: it may be a pasted secret."""


class _LinkSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="MATRIX_")

    web_origin: str = "http://localhost:3000"  # public origin of the web, for the link to the trace


# --- configuration ----------------------------------------------------------------------------------


def _env_name(value: Any, field: str, pattern: re.Pattern[str]) -> str:
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise RuleWebhookError(
            f"webhook.{field} must be the name of an environment variable of the worker that starts with "
            f"{pattern.pattern.partition('[')[0]}, never the secret itself"
        )
    return value


def validate_webhook(raw: Any) -> dict[str, Any]:
    """Validate and normalize `{url, secret_ref, template?, routing_key_ref?}`. No DNS, nothing is sent."""
    if not isinstance(raw, dict):
        raise RuleWebhookError("the webhook action requires webhook: {url, secret_ref, template}")
    if set(raw) - _CONFIG_KEYS:
        raise RuleWebhookError(f"webhook accepts only: {', '.join(sorted(_CONFIG_KEYS))}")
    template = raw.get("template", "generic")
    if template not in TEMPLATES:
        raise RuleWebhookError(f"webhook.template must be one of: {', '.join(TEMPLATES)}")
    url = raw.get("url")
    try:
        validate_local_webhook_url(url, LocalWebhookSettings().endpoints())
    except EgressError as exc:
        if exc.reason == "local_endpoint_not_allowed":
            raise RuleWebhookError(
                "webhook.url must point to a local receiver listed by the operator in MATRIX_RULE_WEBHOOK_ENDPOINTS"
            ) from None
        raise RuleWebhookError(f"webhook.url is not valid: {exc}") from None
    config = {"url": url, "secret_ref": _env_name(raw.get("secret_ref"), "secret_ref", SECRET_ENV_RE), "template": template}
    if template == "pagerduty":
        config["routing_key_ref"] = _env_name(raw.get("routing_key_ref"), "routing_key_ref", ROUTING_KEY_ENV_RE)
    elif raw.get("routing_key_ref") is not None:
        raise RuleWebhookError("webhook.routing_key_ref is only for the pagerduty template")
    return config


# --- queueing ---------------------------------------------------------------------------------------


def enqueue_delivery(
    session: Session, rule: Rule, project_id: str, reason: str, *,
    trace_id: str | None = None, drift_report_id: str | None = None,
) -> None:
    """Queue the delivery of `rule` for a trace or a drift report in the caller's transaction, once for each."""
    rule_id = rule.id
    known = select(RuleWebhookDelivery.id).where(
        RuleWebhookDelivery.rule_id == rule_id,
        RuleWebhookDelivery.trace_id == trace_id if trace_id is not None
        else RuleWebhookDelivery.drift_report_id == drift_report_id,
    )
    if session.scalars(known).first() is not None:
        return
    full = jobs.open_job_count(session, project_id, frozenset({RULE_WEBHOOK_JOB})) >= MAX_OPEN_DELIVERIES_PER_PROJECT
    delivery = RuleWebhookDelivery(
        project_id=project_id,
        rule_id=rule_id,
        trace_id=trace_id,
        drift_report_id=drift_report_id,
        reason=reason[:MAX_REASON_CHARS],
        status="skipped" if full else "queued",
        last_error="queue_full" if full else None,
    )
    try:
        # A concurrent match of the same trace undoes only these inserts. The delivery and its job stay in one
        # savepoint: on SQLite, releasing the outermost one commits, and a delivery without a job is never sent.
        with session.begin_nested():
            session.add(delivery)
            session.flush()
            if not full:
                job = jobs.enqueue(
                    session,
                    project_id,
                    RULE_WEBHOOK_JOB,
                    {"delivery_id": delivery.id},
                    max_attempts=RULE_WEBHOOK_MAX_ATTEMPTS,
                )
                delivery.job_id = job.id
    except IntegrityError:
        rule_exists = session.scalars(select(Rule.id).where(Rule.id == rule_id)).first() is not None
        if rule_exists and session.scalars(known).first() is None:
            raise
        return  # another transaction queued it, or deleted the rule meanwhile
    if full:
        log.warning("rule webhook deliveries of project %s: queue full, delivery %s skipped", project_id, delivery.id)


# --- payload ----------------------------------------------------------------------------------------


def _iso(value: datetime) -> str:
    stamp = as_utc(value)
    assert stamp is not None
    return stamp.isoformat(timespec="seconds").replace("+00:00", "Z")


def _mrkdwn(text: str) -> str:
    """One line with Slack's control characters escaped: a rule name cannot mention a channel or fake a line. The
    block is sent as `verbatim`, so Slack does not turn a bare URL in it into a link either."""
    return " ".join(text.split()).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def build_payload(
    template: str,
    *,
    delivery_id: str,
    project_id: str,
    rule_id: str,
    rule_name: str,
    trace_id: str | None,
    reason: str,
    fired_at: datetime,
    web_origin: str,
    routing_key: str | None = None,
    drift_report_id: str | None = None,
) -> dict[str, Any]:
    """The body of one delivery. The same for every attempt, so a receiver can drop repeats."""
    subject, kind = (trace_id, "Trace") if trace_id is not None else (drift_report_id or "", "Drift report")
    link = f"{web_origin.rstrip('/')}/{'traces' if trace_id is not None else 'drift'}/{quote(subject, safe='')}"
    matched = f"matched trace {trace_id}" if trace_id is not None else "fired"
    summary = f"MATRIX: rule '{rule_name}' {matched}: {reason}"
    generic = {
        "event": "rule.fired",
        "delivery_id": delivery_id,
        "project_id": project_id,
        "rule": {"id": rule_id, "name": rule_name},
        "trace_id": trace_id,
        "reason": reason,
        "link": link,
        "fired_at": _iso(fired_at),
    }
    if drift_report_id is not None:
        generic["drift_report_id"] = drift_report_id
    if template == "slack":
        body = f"*{_mrkdwn(rule_name)}*\n{_mrkdwn(reason)}\n<{link}|{kind} {_mrkdwn(subject)}>"
        return {
            "text": _mrkdwn(summary),
            "blocks": [
                {"type": "section", "text": {"type": "mrkdwn", "text": body, "verbatim": True}},
                {
                    "type": "context",
                    "elements": [{"type": "plain_text", "text": f"project {project_id}, delivery {delivery_id}"}],
                },
            ],
        }
    if template == "pagerduty":  # Events API v2
        return {
            "routing_key": routing_key,
            "event_action": "trigger",
            "dedup_key": f"matrix-{rule_id}-{subject}",
            "payload": {
                "summary": summary[:1024],
                "source": "matrix",
                "severity": "warning",
                "timestamp": _iso(fired_at),
                "custom_details": generic,
            },
            "links": [{"href": link, "text": kind}],
        }
    return generic


# --- delivery ---------------------------------------------------------------------------------------


def _read_secret(name: str | None, pattern: re.Pattern[str]) -> str | None:
    value = os.environ.get(name, "").strip() if name and pattern.fullmatch(name) else ""
    return value if len(value) >= MIN_SECRET_CHARS else None


def _record_attempt(
    factory: sessionmaker[Session], delivery_id: str, *, attempt: int, status: str, code: int | None, error: str | None
) -> None:
    """Record an attempt in its own transaction, so a rollback of the job does not erase it."""
    with factory() as s, s.begin():
        row = s.get(RuleWebhookDelivery, delivery_id, with_for_update=True)
        if row is None:  # deleted with its rule
            return
        # Settled by another worker (this one lost its lease): only a delivery that did arrive changes that.
        if row.status in _FINAL and (row.status == "delivered" or status != "delivered"):
            return
        now = utcnow()
        # A new list: SQLAlchemy does not see changes inside a JSON value.
        row.attempt_log = [
            *(row.attempt_log or []),
            {"attempt": attempt, "at": _iso(now), "status_code": code, "error": error},
        ]
        row.status = status
        row.attempts = attempt
        row.last_status_code = code
        row.last_error = error
        row.last_attempt_at = now
        if status == "delivered":
            row.delivered_at = now


def deliver_rule_webhook(session: Session, job: Job) -> None:
    """One attempt of a `webhooks.rule_deliver` job. Raises `WebhookDeliveryError` when it should be retried."""
    delivery_id = (job.payload or {}).get("delivery_id")
    found = session.execute(
        select(RuleWebhookDelivery, Rule)
        .join(Rule, Rule.id == RuleWebhookDelivery.rule_id)
        .where(RuleWebhookDelivery.id == delivery_id, RuleWebhookDelivery.project_id == job.project_id)
    ).first()
    if found is None or found[0].status in _FINAL:  # rule deleted meanwhile, or already settled
        session.close()
        return
    delivery, rule = found
    config = dict(rule.webhook or {})
    attempt = int(job.attempts or 1)
    fields = {
        "delivery_id": delivery.id,
        "project_id": delivery.project_id,
        "rule_id": rule.id,
        "rule_name": rule.name,
        "trace_id": delivery.trace_id,
        "drift_report_id": delivery.drift_report_id,
        "reason": delivery.reason,
        "fired_at": delivery.created_at,
    }
    factory = sessionmaker(bind=session.get_bind(), expire_on_commit=False)
    session.close()  # no database connection is held during the request

    def record(status: str, *, code: int | None = None, error: str | None = None) -> None:
        _record_attempt(factory, fields["delivery_id"], attempt=attempt, status=status, code=code, error=error)

    template = config.get("template", "generic")
    secret = _read_secret(config.get("secret_ref"), SECRET_ENV_RE)
    routing_key = _read_secret(config.get("routing_key_ref"), ROUTING_KEY_ENV_RE) if template == "pagerduty" else None
    if secret is None or (template == "pagerduty" and routing_key is None):
        record("failed", error="secret_unset")  # a retry seconds later would read the same environment
        log.error("rule webhook delivery %s failed: its secret variable is unset or too short", delivery_id)
        return

    payload = build_payload(template, web_origin=_LinkSettings().web_origin, routing_key=routing_key, **fields)
    body = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    timestamp = str(int(time.time()))
    headers = {
        "Content-Type": "application/json",
        "X-Matrix-Signature": sign_payload(secret, timestamp, body),
        "X-Matrix-Timestamp": timestamp,
        "X-Matrix-Event": "rule.fired",
        "X-Matrix-Delivery": fields["delivery_id"],
    }
    client = local_webhook_client(
        project_id=fields["project_id"], session_factory=factory, timeout=RULE_WEBHOOK_TIMEOUT_SECONDS
    )
    retry_status = "failed" if attempt >= int(job.max_attempts or RULE_WEBHOOK_MAX_ATTEMPTS) else "queued"
    try:
        resp = client.post(str(config.get("url") or ""), content=body, headers=headers)
    except EgressError as exc:
        reason = f"egress:{exc.reason}"
        if exc.reason not in RETRYABLE_EGRESS_REASONS:  # refused by the policy: the answer will not change
            record("failed", error=reason)
            log.warning("rule webhook delivery %s refused (%s)", delivery_id, exc.reason)
            return
        record(retry_status, error=reason)
        raise WebhookDeliveryError(f"rule webhook delivery failed ({reason})") from None
    if resp.is_success:
        record("delivered", code=resp.status_code)
        return
    record(retry_status, code=resp.status_code, error=f"http:{resp.status_code}")  # never the response body
    raise WebhookDeliveryError(f"rule webhook receiver returned HTTP {resp.status_code}")


def settle_failed_delivery(session_factory: sessionmaker[Session], job: Job) -> None:
    """The job failed for good (also when its worker died, which recorded no attempt)."""
    delivery_id = (job.payload or {}).get("delivery_id")
    if not isinstance(delivery_id, str):
        return
    with session_factory() as s, s.begin():
        row = s.get(RuleWebhookDelivery, delivery_id, with_for_update=True)
        if row is None or row.status in _FINAL:
            return
        row.status = "failed"
        row.last_error = "worker_stopped" if job.error == jobs.LEASE_EXPIRED_ERROR else row.last_error or "internal"


# --- retention --------------------------------------------------------------------------------------


def purge_deliveries(
    session: Session, now: datetime | None = None, limit: int = PURGE_BATCH, max_batches: int = MAX_PURGE_BATCHES
) -> int:
    """Delete settled deliveries past `DELIVERY_RETENTION`, in batches; returns how many. The caller commits.

    A `queued` one is never deleted: its job settles it. The join with `rules` lets
    `ix_rule_webhook_deliveries_rule_created` serve the search, one range per rule."""
    cutoff = (now or utcnow()) - DELIVERY_RETENTION
    expired = (
        select(RuleWebhookDelivery.id)
        .join(Rule, Rule.id == RuleWebhookDelivery.rule_id)
        .where(RuleWebhookDelivery.created_at < cutoff, RuleWebhookDelivery.status.in_(_FINAL))
        .limit(limit)
    )
    total = 0
    for _ in range(max_batches):
        ids = session.scalars(expired).all()
        if ids:
            session.execute(
                delete(RuleWebhookDelivery)
                .where(RuleWebhookDelivery.id.in_(ids))
                .execution_options(synchronize_session=False)
            )
        total += len(ids)
        if len(ids) < limit:
            break
    return total
