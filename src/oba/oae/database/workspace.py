from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from oba.yaml_utils import dump_yaml

from .models import CandidateKO, stable_hash


@dataclass(frozen=True)
class WorkspacePublishResult:
    batch_dir: Path
    files: list[Path]


class WorkspacePublisher:
    def __init__(self, workspace_root: Path) -> None:
        self._workspace_root = workspace_root

    def publish(self, batch_id: str, candidates: list[CandidateKO]) -> WorkspacePublishResult:
        pending_dir = self._workspace_root / "_pending" / batch_id
        pending_dir.mkdir(parents=True, exist_ok=True)
        files: list[Path] = []
        for candidate in candidates:
            payload = dict(candidate.payload)
            payload["_obs"] = {"content_hash": stable_hash(candidate.payload)}
            path = pending_dir / f"{candidate.candidate_id}.cko.yaml"
            path.write_text(dump_yaml(payload), encoding="utf-8")
            files.append(path)
        return WorkspacePublishResult(batch_dir=pending_dir, files=files)

