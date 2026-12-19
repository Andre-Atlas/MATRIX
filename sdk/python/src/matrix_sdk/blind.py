"""Blind pairwise comparison (ciclo 10, C1): vote on two outputs without knowing which experiment each came from.

`client.blind_comparisons.create(experiment_a, experiment_b, ...)` builds the pairs on the server (shuffled order,
X/Y sides by coin flip; the mapping stays on the server). `next(id)` hands out the next pair this caller has not
voted on (`None` when nothing is left) and `vote(id, item_id, "x"|"y"|"tie")` records one vote per caller and item.
`get(id)` gives the progress; `results` stays `None` until the comparison is done (every pair has its votes), or
for an admin session with `reveal=True`. Then it holds the wins of A and B, the ties, the win rate of A with its
Wilson 95% interval and the sign test p-value (ties left out of both), and the breakdown by item.

Fields the server may leave out stay `None` here (never a made-up 0 or 0.5); `raw` keeps the response untouched.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from .client import _seg

if TYPE_CHECKING:
    from .client import MatrixClient

__all__ = [
    "CHOICES",
    "BlindComparison",
    "BlindComparisonsClient",
    "BlindPair",
    "BlindProgress",
    "BlindResults",
]

CHOICES = ("x", "y", "tie")


def _float(value: Any) -> float | None:
    return None if value is None else float(value)


@dataclass(frozen=True)
class BlindProgress:
    items: int = 0
    items_complete: int = 0
    votes: int = 0
    my_votes: int = 0

    @classmethod
    def from_api(cls, d: dict[str, Any] | None) -> BlindProgress:
        d = d or {}
        return cls(
            items=int(d.get("items") or 0),
            items_complete=int(d.get("items_complete") or 0),
            votes=int(d.get("votes") or 0),
            my_votes=int(d.get("my_votes") or 0),
        )


@dataclass(frozen=True)
class BlindResults:
    """The revealed result. `win_rate_a`, `ci95` and `p_value` are `None` with no decisive vote."""

    wins_a: int
    wins_b: int
    ties: int
    win_rate_a: float | None
    ci95: tuple[float, float] | None
    p_value: float | None
    by_item: list[dict[str, Any]] = field(default_factory=list)

    @classmethod
    def from_api(cls, d: dict[str, Any]) -> BlindResults:
        ci = d.get("ci95")
        return cls(
            wins_a=int(d.get("wins_a") or 0),
            wins_b=int(d.get("wins_b") or 0),
            ties=int(d.get("ties") or 0),
            win_rate_a=_float(d.get("win_rate_a")),
            ci95=None if not ci else (float(ci["low"]), float(ci["high"])),
            p_value=_float(d.get("p_value")),
            by_item=list(d.get("by_item") or []),
        )


@dataclass(frozen=True)
class BlindComparison:
    id: str
    name: str | None
    status: str | None
    experiment_a: str | None
    variant_a: str | None
    experiment_b: str | None
    variant_b: str | None
    votes_per_item: int | None
    pair_count: int | None
    skipped: int | None
    progress: BlindProgress
    revealed: bool
    results: BlindResults | None
    created_at: str | None = None
    completed_at: str | None = None
    raw: dict[str, Any] = field(default_factory=dict, repr=False)

    @property
    def done(self) -> bool:
        return self.status == "done"

    @classmethod
    def from_api(cls, d: dict[str, Any]) -> BlindComparison:
        results = d.get("results")
        return cls(
            id=d["id"],
            name=d.get("name"),
            status=d.get("status"),
            experiment_a=d.get("experiment_a"),
            variant_a=d.get("variant_a"),
            experiment_b=d.get("experiment_b"),
            variant_b=d.get("variant_b"),
            votes_per_item=d.get("votes_per_item"),
            pair_count=d.get("pair_count"),
            skipped=d.get("skipped"),
            progress=BlindProgress.from_api(d.get("progress")),
            revealed=bool(d.get("revealed", False)),
            results=BlindResults.from_api(results) if results else None,
            created_at=d.get("created_at"),
            completed_at=d.get("completed_at"),
            raw=d,
        )


@dataclass(frozen=True)
class BlindPair:
    """One pair to vote on: the item and the two outputs, as X and Y. Nothing here says which side is which."""

    comparison_id: str
    item_id: str
    position: int
    input: dict[str, Any]
    context: list[str]
    expected_output: str | None
    x: str
    y: str
    progress: BlindProgress

    @classmethod
    def from_api(cls, d: dict[str, Any]) -> BlindPair:
        return cls(
            comparison_id=d["comparison_id"],
            item_id=d["item_id"],
            position=int(d.get("position") or 0),
            input=dict(d.get("input") or {}),
            context=list(d.get("context") or []),
            expected_output=d.get("expected_output"),
            x=d["x"],
            y=d["y"],
            progress=BlindProgress.from_api(d.get("progress")),
        )


class BlindComparisonsClient:
    """Blind pairwise comparisons (`client.blind_comparisons`). Errors surface as `httpx.HTTPStatusError`
    (404 unknown comparison or item, 409 vote repeated or comparison done, 403 reveal without admin)."""

    def __init__(self, client: MatrixClient) -> None:
        self._client = client

    def create(
        self,
        experiment_a: str,
        experiment_b: str,
        *,
        variant_a: str | None = None,
        variant_b: str | None = None,
        sample: int | None = None,
        votes_per_item: int | None = None,
        name: str | None = None,
        seed: int | None = None,
    ) -> BlindComparison:
        """Build the pairs. A variant can be left out when its experiment has only one. `seed` makes the order and
        sides reproducible (for tests): whoever knows it can rebuild the mapping."""
        body: dict[str, Any] = {"experiment_a": experiment_a, "experiment_b": experiment_b}
        for key, value in (("variant_a", variant_a), ("variant_b", variant_b), ("sample", sample),
                           ("votes_per_item", votes_per_item), ("name", name), ("seed", seed)):
            if value is not None:
                body[key] = value
        return BlindComparison.from_api(self._client._request("POST", "/api/v1/blind-comparisons", json=body))

    def list(self, *, limit: int | None = None) -> list[BlindComparison]:
        params = {"limit": limit} if limit is not None else None
        res = self._client._request("GET", "/api/v1/blind-comparisons", params=params)
        return [BlindComparison.from_api(d) for d in res.get("items", [])]

    def get(self, comparison_id: str, *, reveal: bool = False) -> BlindComparison:
        params = {"reveal": "1"} if reveal else None
        res = self._client._request("GET", f"/api/v1/blind-comparisons/{_seg(comparison_id)}", params=params)
        return BlindComparison.from_api(res)

    def next(self, comparison_id: str) -> BlindPair | None:
        res = self._client._request("GET", f"/api/v1/blind-comparisons/{_seg(comparison_id)}/next")
        return None if res is None else BlindPair.from_api(res)

    def vote(self, comparison_id: str, item_id: str, choice: str, *, comment: str | None = None) -> dict[str, Any]:
        if choice not in CHOICES:
            raise ValueError(f"choice must be one of {CHOICES}")
        body: dict[str, Any] = {"item_id": item_id, "choice": choice}
        if comment is not None:
            body["comment"] = comment
        return self._client._request("POST", f"/api/v1/blind-comparisons/{_seg(comparison_id)}/votes", json=body)
