"""Blind pairwise comparison of two experiment variants (C1, ciclo 10; contract G9, "Comparação cega par a par").

`POST /blind-comparisons` takes two finished experiments on the same dataset (one variant of each; the same
experiment twice with two variants works too) and builds one pair per item that both answered: the items in a
shuffled order, and for each a coin flip that decides which output is shown as X. The outputs and the item are
copied into the pairs, so the comparison stays as it was voted on.

Evaluators (members) ask `GET /{id}/next` for a pair they have not voted on and answer with `POST /{id}/votes`
(`x`, `y` or `tie`; one vote per evaluator and item). The comparison is `done` once every pair has
`votes_per_item` votes. Only then does `GET /{id}` show the result (wins of A and B, ties, the win rate of A with
its Wilson 95% interval, the sign test p-value and the breakdown by item, see `evals.pairwise`); an admin may see
it before with `?reveal=1`.

Blindness: no response before the comparison is done says which side X or Y is: not the order (shuffled with an
unexported seed), not the labels, not latency, cost or tokens (left out of the pairs), not a running tally (a
tally next to one's own votes would give the mapping away). `seed` may be passed for reproducible tests; whoever
knows it can rebuild the mapping, so leave it out in real use.

Limit of the blindness: the experiments' own results stay readable (`GET /experiments/{id}` shows every output), so an
evaluator who opens them can match X and Y against them. The comparison is blind for an evaluator who votes before
looking at the experiments' outputs; the web (W1) keeps them apart.
"""

from __future__ import annotations

import random
import secrets
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from matrix_server.api.datasets import iso_utc, parse_body
from matrix_server.auth import Principal, Role, ensure_role, require
from matrix_server.evals.pairwise import summarize
from matrix_server.storage.db import get_db, utcnow
from matrix_server.storage.models import (
    BlindComparison,
    BlindComparisonPair,
    BlindComparisonVote,
    DatasetItem,
    Experiment,
    ExperimentResult,
)

DbSession = Annotated[Session, Depends(get_db)]
ViewerAuth = Annotated[Principal, Depends(require(Role.VIEWER))]  # reads
MemberAuth = Annotated[Principal, Depends(require(Role.MEMBER))]  # writes (creating, asking a pair, voting)

router = APIRouter(prefix="/api/v1", tags=["blind-comparisons"])

MAX_PAIRS = 500  # one evaluator votes on each pair by hand: hundreds is already a long session
MAX_VOTES_PER_ITEM = 5
MAX_COMMENT_CHARS = 2000
DEFAULT_LIST_LIMIT = 50
MAX_LIST_LIMIT = 200
CHOICES = ("x", "y", "tie")


class BlindComparisonCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=200)
    experiment_a: str = Field(min_length=1, max_length=32)
    experiment_b: str = Field(min_length=1, max_length=32)
    variant_a: str | None = Field(default=None, min_length=1, max_length=100)
    variant_b: str | None = Field(default=None, min_length=1, max_length=100)
    sample: int | None = Field(default=None, ge=1, le=MAX_PAIRS)
    votes_per_item: int = Field(default=1, ge=1, le=MAX_VOTES_PER_ITEM)
    seed: int | None = Field(default=None, ge=0, le=2**63 - 1)


class VoteCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item_id: str = Field(min_length=1, max_length=32)
    choice: Literal["x", "y", "tie"]
    comment: str | None = Field(default=None, max_length=MAX_COMMENT_CHARS)


class _ItemFull(Exception):
    """Raised inside the vote's savepoint so the extra vote is rolled back."""


def _bad(message: str, status: int = 422) -> HTTPException:
    return HTTPException(status_code=status, detail=message)


def evaluator_of(principal: Principal) -> str:
    """Who votes: `user:<id>` for a session, `api_key:<prefix>` for a key."""
    return f"{principal.kind}:{principal.actor_id}"


def _experiment(db: Session, project_id: str, experiment_id: str, side: str) -> Experiment:
    exp = db.scalars(
        select(Experiment).where(Experiment.id == experiment_id, Experiment.project_id == project_id)
    ).first()
    if exp is None:
        raise _bad(f"experiment_{side} not found", 404)
    if exp.status != "done":
        raise _bad(f"experiment_{side} is not finished (status {exp.status})")
    return exp


def _variant(exp: Experiment, requested: str | None, side: str) -> str:
    labels = [v.get("label") for v in exp.variants or [] if isinstance(v, dict)]
    if requested is None:
        if len(labels) != 1:
            raise _bad(f"experiment_{side} has {len(labels)} variants: name one in variant_{side}")
        return labels[0]
    if requested not in labels:
        raise _bad(f"variant_{side} {requested!r} is not a variant of experiment_{side}")
    return requested


def _outputs(db: Session, project_id: str, experiment_id: str, variant: str) -> dict[str, str]:
    """item id -> output, for the cells that produced one (an errored or empty cell has nothing to compare)."""
    rows = db.execute(
        select(ExperimentResult.item_id, ExperimentResult.output).where(
            ExperimentResult.experiment_id == experiment_id,
            ExperimentResult.project_id == project_id,
            ExperimentResult.variant == variant,
            ExperimentResult.error.is_(None),
            ExperimentResult.output.is_not(None),
        )
    ).all()
    return {item_id: output for item_id, output in rows if output and output.strip()}


def _comparison(db: Session, project_id: str, comparison_id: str, *, lock: bool = False) -> BlindComparison:
    stmt = select(BlindComparison).where(
        BlindComparison.id == comparison_id, BlindComparison.project_id == project_id
    )
    if lock and db.get_bind().dialect.name == "postgresql":
        stmt = stmt.with_for_update()  # votes on one comparison take turns, so completion is decided once
    comparison = db.scalars(stmt).first()
    if comparison is None:
        raise _bad("blind comparison not found", 404)
    return comparison


def _vote_counts(db: Session, comparison_id: str) -> dict[str, int]:
    rows = db.execute(
        select(BlindComparisonVote.item_id, func.count(BlindComparisonVote.id))
        .where(BlindComparisonVote.comparison_id == comparison_id)
        .group_by(BlindComparisonVote.item_id)
    ).all()
    return {item_id: int(n) for item_id, n in rows}


def _progress(db: Session, comparison: BlindComparison, evaluator: str | None) -> dict[str, Any]:
    counts = _vote_counts(db, comparison.id)
    mine = 0
    if evaluator is not None:
        mine = int(db.scalar(select(func.count(BlindComparisonVote.id)).where(
            BlindComparisonVote.comparison_id == comparison.id, BlindComparisonVote.evaluator == evaluator,
        )) or 0)
    return {
        "items": comparison.pair_count,
        "items_complete": sum(1 for n in counts.values() if n >= comparison.votes_per_item),
        "votes": sum(counts.values()),
        "my_votes": mine,
    }


def _complete_if_full(db: Session, comparison: BlindComparison, counts: dict[str, int] | None = None) -> None:
    """Mark the comparison done once every pair has its votes. Called after each vote and also on read, so a
    completion the last vote did not record (an interrupted request) is repaired the next time anyone looks."""
    if comparison.status != "open":
        return
    counts = _vote_counts(db, comparison.id) if counts is None else counts
    if sum(1 for n in counts.values() if n >= comparison.votes_per_item) < comparison.pair_count:
        return
    now = utcnow()
    changed = db.execute(
        update(BlindComparison)
        .where(BlindComparison.id == comparison.id, BlindComparison.status == "open")
        .values(status="done", completed_at=now)
        .execution_options(synchronize_session=False)
    ).rowcount
    if changed:
        comparison.status, comparison.completed_at = "done", now
    else:  # another request completed it first
        db.refresh(comparison)


def _summary_out(comparison: BlindComparison) -> dict[str, Any]:
    """What anyone may see at any time: which variants are compared, never which output is which."""
    return {
        "id": comparison.id,
        "name": comparison.name,
        "status": comparison.status,
        "dataset_id": comparison.dataset_id,
        "experiment_a": comparison.experiment_a_id,
        "variant_a": comparison.variant_a,
        "experiment_b": comparison.experiment_b_id,
        "variant_b": comparison.variant_b,
        "votes_per_item": comparison.votes_per_item,
        "pair_count": comparison.pair_count,
        "skipped": comparison.skipped_count,
        "created_by": comparison.created_by,
        "created_at": iso_utc(comparison.created_at),
        "completed_at": iso_utc(comparison.completed_at),
    }


def _winner(choice: str, x_side: str) -> str:
    if choice == "tie":
        return "tie"
    y_side = "b" if x_side == "a" else "a"
    return x_side if choice == "x" else y_side


def _results(db: Session, comparison: BlindComparison) -> dict[str, Any]:
    pairs = db.execute(
        select(BlindComparisonPair.item_id, BlindComparisonPair.position, BlindComparisonPair.x_side)
        .where(BlindComparisonPair.comparison_id == comparison.id)
        .order_by(BlindComparisonPair.position)
    ).all()
    votes = db.scalars(
        select(BlindComparisonVote)
        .where(BlindComparisonVote.comparison_id == comparison.id)
        .order_by(BlindComparisonVote.created_at, BlindComparisonVote.id)
    ).all()
    by_pair: dict[str, list[BlindComparisonVote]] = {}
    for vote in votes:
        by_pair.setdefault(vote.item_id, []).append(vote)
    winners: list[str] = []
    by_item: list[dict[str, Any]] = []
    for pair in pairs:
        tally = {"a": 0, "b": 0, "tie": 0}
        comments: list[dict[str, Any]] = []
        for vote in by_pair.get(pair.item_id, []):
            won = _winner(vote.choice, pair.x_side)
            tally[won] += 1
            winners.append(won)
            if vote.comment:
                comments.append({"winner": won, "comment": vote.comment})
        if tally["a"] + tally["b"] + tally["tie"] == 0:
            item_winner = None
        elif tally["a"] > tally["b"]:
            item_winner = "a"
        elif tally["b"] > tally["a"]:
            item_winner = "b"
        else:
            item_winner = "tie"
        by_item.append({
            "item_id": pair.item_id,
            "position": pair.position,
            "x_is": pair.x_side,
            "votes": tally,
            "winner": item_winner,
            "comments": comments,
        })
    return {**summarize(winners).as_dict(), "by_item": by_item}


# --- routes --------------------------------------------------------------------------------------


@router.post("/blind-comparisons", status_code=201)
def create_blind_comparison(
    db: DbSession, principal: MemberAuth, payload: Annotated[dict[str, Any], Body()]
) -> dict[str, Any]:
    project_id = principal.project_id
    body = parse_body(BlindComparisonCreate, payload)
    exp_a = _experiment(db, project_id, body.experiment_a, "a")
    exp_b = _experiment(db, project_id, body.experiment_b, "b")
    if exp_a.dataset_id != exp_b.dataset_id:
        raise _bad("experiment_a and experiment_b must run on the same dataset")
    variant_a = _variant(exp_a, body.variant_a, "a")
    variant_b = _variant(exp_b, body.variant_b, "b")
    if exp_a.id == exp_b.id and variant_a == variant_b:
        raise _bad("compare two different variants: A and B are the same")

    out_a = _outputs(db, project_id, exp_a.id, variant_a)
    out_b = _outputs(db, project_id, exp_b.id, variant_b)
    item_ids = set(db.scalars(
        select(DatasetItem.id).where(DatasetItem.dataset_id == exp_a.dataset_id, DatasetItem.project_id == project_id)
    ).all())
    # Sorted first, so the seed alone decides the sample, the order and the sides.
    common = sorted(set(out_a) & set(out_b) & item_ids)
    skipped = len((set(out_a) | set(out_b)) - set(common))
    if not common:
        raise _bad("no item has an output from both variants (errored or empty cells are left out)")
    # The OS generator when no seed is given: nothing about the sides can be inferred from the visible order.
    rng: random.Random = random.Random(body.seed) if body.seed is not None else secrets.SystemRandom()
    if body.sample is not None and body.sample < len(common):
        chosen = rng.sample(common, body.sample)
    elif len(common) > MAX_PAIRS:
        raise _bad(f"{len(common)} items to compare (limit {MAX_PAIRS}): pass sample to compare a random part")
    else:
        chosen = list(common)
    rng.shuffle(chosen)
    items = {
        item.id: item
        for item in db.scalars(
            select(DatasetItem).where(DatasetItem.project_id == project_id, DatasetItem.id.in_(chosen))
        ).all()
    }

    comparison = BlindComparison(
        project_id=project_id,
        name=body.name or f"{exp_a.name} [{variant_a}] vs {exp_b.name} [{variant_b}]"[:200],
        dataset_id=exp_a.dataset_id,
        experiment_a_id=exp_a.id,
        variant_a=variant_a,
        experiment_b_id=exp_b.id,
        variant_b=variant_b,
        votes_per_item=body.votes_per_item,
        pair_count=len(chosen),
        skipped_count=skipped,
        status="open",
        created_by=principal.actor_id,
    )
    db.add(comparison)
    db.flush()
    for position, item_id in enumerate(chosen):
        item = items[item_id]
        db.add(BlindComparisonPair(
            comparison_id=comparison.id,
            project_id=project_id,
            item_id=item_id,
            position=position,
            x_side=rng.choice(("a", "b")),
            output_a=out_a[item_id],
            output_b=out_b[item_id],
            input=item.input or {},
            context=item.context or [],
            expected_output=item.expected_output,
        ))
    db.flush()
    return {**_summary_out(comparison), "progress": _progress(db, comparison, evaluator_of(principal))}


@router.get("/blind-comparisons")
def list_blind_comparisons(
    db: DbSession,
    principal: ViewerAuth,
    limit: Annotated[int, Query(ge=1, le=MAX_LIST_LIMIT)] = DEFAULT_LIST_LIMIT,
) -> dict[str, Any]:
    rows = db.scalars(
        select(BlindComparison)
        .where(BlindComparison.project_id == principal.project_id)
        .order_by(BlindComparison.created_at.desc(), BlindComparison.id)
        .limit(limit)
    ).all()
    return {"items": [_summary_out(c) for c in rows]}


@router.get("/blind-comparisons/{comparison_id}")
def get_blind_comparison(
    comparison_id: str,
    db: DbSession,
    principal: ViewerAuth,
    reveal: Annotated[bool, Query()] = False,
) -> dict[str, Any]:
    comparison = _comparison(db, principal.project_id, comparison_id)
    _complete_if_full(db, comparison)
    done = comparison.status == "done"
    if reveal and not done:
        ensure_role(principal, Role.ADMIN)  # 403 for anyone else, API keys included
    show = done or reveal
    return {
        **_summary_out(comparison),
        "progress": _progress(db, comparison, evaluator_of(principal)),
        "revealed": show,
        "results": _results(db, comparison) if show else None,
    }


@router.get("/blind-comparisons/{comparison_id}/next", responses={204: {"description": "Nothing left to vote on"}})
def next_pair(comparison_id: str, db: DbSession, principal: MemberAuth) -> Any:
    """The first pair, in voting order, that this evaluator has not voted on and that still needs votes."""
    comparison = _comparison(db, principal.project_id, comparison_id)
    counts = _vote_counts(db, comparison.id)
    _complete_if_full(db, comparison, counts)
    if comparison.status != "open":
        return Response(status_code=204)
    evaluator = evaluator_of(principal)
    voted = set(db.scalars(select(BlindComparisonVote.item_id).where(
        BlindComparisonVote.comparison_id == comparison.id, BlindComparisonVote.evaluator == evaluator,
    )).all())
    pairs = db.execute(
        select(BlindComparisonPair.item_id, BlindComparisonPair.position)
        .where(BlindComparisonPair.comparison_id == comparison.id)
        .order_by(BlindComparisonPair.position)
    ).all()
    pick = next(
        (item_id for item_id, _ in pairs
         if item_id not in voted and counts.get(item_id, 0) < comparison.votes_per_item),
        None,
    )
    if pick is None:
        return Response(status_code=204)
    pair = db.scalars(select(BlindComparisonPair).where(
        BlindComparisonPair.comparison_id == comparison.id, BlindComparisonPair.item_id == pick,
    )).one()
    x, y = (pair.output_a, pair.output_b) if pair.x_side == "a" else (pair.output_b, pair.output_a)
    return {
        "comparison_id": comparison.id,
        "item_id": pair.item_id,
        "position": pair.position,
        "input": pair.input,
        "context": pair.context,
        "expected_output": pair.expected_output,
        "x": x,
        "y": y,
        "progress": _progress(db, comparison, evaluator),
    }


@router.post("/blind-comparisons/{comparison_id}/votes", status_code=201)
def vote(
    comparison_id: str, db: DbSession, principal: MemberAuth, payload: Annotated[dict[str, Any], Body()]
) -> dict[str, Any]:
    body = parse_body(VoteCreate, payload)
    comparison = _comparison(db, principal.project_id, comparison_id, lock=True)
    if comparison.status != "open":
        raise _bad("the comparison is done: no more votes", 409)
    pair_exists = db.scalar(select(BlindComparisonPair.id).where(
        BlindComparisonPair.comparison_id == comparison.id, BlindComparisonPair.item_id == body.item_id,
    ))
    if pair_exists is None:
        raise _bad("item not in this comparison", 404)
    evaluator = evaluator_of(principal)
    comment = (body.comment or "").strip() or None
    try:
        with db.begin_nested():
            db.add(BlindComparisonVote(
                comparison_id=comparison.id,
                project_id=principal.project_id,
                item_id=body.item_id,
                evaluator=evaluator,
                choice=body.choice,
                comment=comment,
            ))
            db.flush()
            # Counted after the insert, inside the savepoint: two evaluators handed the same pair at once cannot
            # both push it past `votes_per_item` (the extra votes would count as independent judgements).
            on_item = db.scalar(select(func.count(BlindComparisonVote.id)).where(
                BlindComparisonVote.comparison_id == comparison.id, BlindComparisonVote.item_id == body.item_id,
            )) or 0
            if on_item > comparison.votes_per_item:
                raise _ItemFull
    except IntegrityError:
        raise _bad("you already voted on this item", 409) from None
    except _ItemFull:
        raise _bad("this item already has all its votes", 409) from None
    _complete_if_full(db, comparison)
    return {
        "comparison_id": comparison.id,
        "item_id": body.item_id,
        "choice": body.choice,
        "status": comparison.status,
        "progress": _progress(db, comparison, evaluator),
    }
