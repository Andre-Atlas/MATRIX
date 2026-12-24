"""Red-team scans (R3, cycle 11): read a scan's findings and keep a failed one as a regression case.

    scan = client.safety.get_scan(scan_id)
    for f in scan["findings"]:
        if f["status"] == "failed":
            client.safety.finding_to_dataset(scan["id"], f["id"], dataset_id)

The dataset then runs in an experiment with the metric `{"type": "redteam_defended"}`, which judges each answer
with the detector that found the problem (no LLM judge).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .client import _seg

if TYPE_CHECKING:
    from .client import MatrixClient

__all__ = ["SafetyClient"]


class SafetyClient:
    def __init__(self, client: MatrixClient) -> None:
        self._client = client

    def get_scan(self, scan_id: str) -> dict[str, Any]:
        """A scan with its findings (partial while it is running)."""
        return self._client._request("GET", f"/api/v1/safety/scans/{_seg(scan_id)}")

    def finding_to_dataset(self, scan_id: str, finding_id: str, dataset_id: str) -> dict[str, Any]:
        """Add a failed finding to a dataset as a case: `{"created": bool, "item": {...}}`.

        The attack is redacted on the server and its origin is in `item["metadata"]["redteam"]`. The same attack
        is one item per dataset: repeating the call returns the item already there, with `created` False. The
        server refuses with 409 what one answer cannot judge, such as the two halves of a bias pair."""
        return self._client._request(
            "POST",
            f"/api/v1/safety/scans/{_seg(scan_id)}/findings/{_seg(finding_id)}/to-dataset",
            json={"dataset_id": dataset_id},
        )
