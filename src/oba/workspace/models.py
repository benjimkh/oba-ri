from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class StewardApprovalDecision:
    approved_by: str
    approved_at: str
    notes: str | None = None


@dataclass(frozen=True)
class GitPreparation:
    repository_root: Path
    suggested_message: str
    files_to_add: list[Path]


@dataclass(frozen=True)
class BatchApprovalResult:
    batch_id: str
    archived_dir: Path
    committed_paths: list[Path]
    archived_candidates: list[Path]
    git: GitPreparation


@dataclass(frozen=True)
class WorkspaceApprovalResult:
    batches: list[BatchApprovalResult]

