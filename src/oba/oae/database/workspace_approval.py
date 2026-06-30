from __future__ import annotations

from pathlib import Path
from oba.workspace import BatchApprovalResult, StewardApprovalDecision, WorkspaceApprovalService


DEFAULT_STEWARD = "Benyamin Mokhtarpour"


class FilmnetWorkspaceApprover:
    """Backward-compatible wrapper around the official workspace approval service."""

    def __init__(self, brain_root: Path, *, steward_name: str = DEFAULT_STEWARD) -> None:
        self._service = WorkspaceApprovalService(brain_root)
        self._steward_name = steward_name

    def approve_batch(self, batch_id: str, *, reviewed_at: str) -> BatchApprovalResult:
        return self._service.approve_batch(
            batch_id,
            StewardApprovalDecision(approved_by=self._steward_name, approved_at=reviewed_at),
        )

    def approve_batches(self, batch_ids: list[str], *, reviewed_at: str) -> list[BatchApprovalResult]:
        return self._service.approve_batches(
            batch_ids,
            StewardApprovalDecision(approved_by=self._steward_name, approved_at=reviewed_at),
        ).batches
