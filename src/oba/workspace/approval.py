from __future__ import annotations

from pathlib import Path
from typing import Any

from oba.yaml_utils import dump_yaml, load_yaml

from .indexing import FilmnetIndexWriter
from .models import BatchApprovalResult, GitPreparation, StewardApprovalDecision, WorkspaceApprovalResult
from .validation import CandidateValidator


class WorkspaceApprovalService:
    """Official workspace approval pipeline for the adapted Filmnet Brain."""

    def __init__(self, brain_root: Path) -> None:
        self._brain_root = brain_root
        self._workspace_root = brain_root / ".workspace"
        self._validator = CandidateValidator()
        self._index_writer = FilmnetIndexWriter(brain_root)

    def approve_batches(self, batch_ids: list[str], decision: StewardApprovalDecision) -> WorkspaceApprovalResult:
        results: list[BatchApprovalResult] = []
        for batch_id in batch_ids:
            results.append(self.approve_batch(batch_id, decision))
        return WorkspaceApprovalResult(batches=results)

    def approve_batch(self, batch_id: str, decision: StewardApprovalDecision) -> BatchApprovalResult:
        pending_dir = self._workspace_root / "_pending" / batch_id
        if not pending_dir.exists():
            raise FileNotFoundError(f"Pending batch not found: {batch_id}")

        candidates = [(path, load_yaml(path.read_text(encoding="utf-8"))) for path in sorted(pending_dir.glob("*.cko.yaml"))]
        known_ko_ids = self._known_ko_ids()
        placeholder_entities = self._placeholder_entities(candidates, known_ko_ids)
        known_ko_ids |= set(placeholder_entities)
        self._validator.validate_batch(candidates=candidates, known_ko_ids=known_ko_ids, decision=decision)

        committed_paths: list[Path] = []
        archived_dir = self._workspace_root / "_approved" / batch_id
        archived_dir.mkdir(parents=True, exist_ok=True)
        archived_candidates: list[Path] = []

        for proposed in placeholder_entities.values():
            placeholder_path = self._entity_path(proposed)
            placeholder_path.parent.mkdir(parents=True, exist_ok=True)
            if not placeholder_path.exists():
                placeholder_path.write_text(self._render_placeholder_entity_markdown(proposed, decision), encoding="utf-8")
            committed_paths.append(placeholder_path)

        for path, payload in candidates:
            committed_path = self._commit_candidate(payload, decision)
            committed_paths.append(committed_path)

            archived_payload = self._approved_candidate_payload(payload, committed_path, decision)
            archived_path = archived_dir / path.name
            archived_path.write_text(dump_yaml(archived_payload), encoding="utf-8")
            archived_candidates.append(archived_path)
            path.unlink()

        if not any(pending_dir.iterdir()):
            pending_dir.rmdir()

        indexes = self._index_writer.rebuild()
        git = self._prepare_git(batch_id, committed_paths + archived_candidates + list(indexes.__dict__.values()))
        self._write_manifest(archived_dir, batch_id, decision, committed_paths, archived_candidates, indexes, git)

        return BatchApprovalResult(
            batch_id=batch_id,
            archived_dir=archived_dir,
            committed_paths=committed_paths,
            archived_candidates=archived_candidates,
            git=git,
        )

    def _commit_candidate(self, candidate: dict[str, Any], decision: StewardApprovalDecision) -> Path:
        proposed = dict(candidate["proposed_ko"])
        ko_type = proposed["ko_type"]
        if ko_type == "entity":
            path = self._entity_path(proposed)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(self._render_entity_markdown(proposed, candidate, decision), encoding="utf-8")
            return path

        committed = self._build_committed_ko(proposed, candidate, decision)
        path = self._ko_path(proposed)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(dump_yaml(committed), encoding="utf-8")
        return path

    def _build_committed_ko(
        self,
        proposed: dict[str, Any],
        candidate: dict[str, Any],
        decision: StewardApprovalDecision,
    ) -> dict[str, Any]:
        committed = dict(proposed)
        committed["version"] = int(committed.get("version", 1) or 1)
        committed["status"] = "active"
        committed["owner"] = self._resolved_owner(committed.get("owner"), decision)
        committed["steward"] = self._resolved_owner(committed.get("steward"), decision)
        extraction = candidate.get("extraction") or {}
        committed["_obs"] = {
            "committed_at_utc": decision.approved_at,
            "source_ref": extraction.get("source_ref"),
            "pipeline_batch": candidate.get("batch_id"),
            "content_hash": (candidate.get("_obs") or {}).get("content_hash"),
            "approved_by": decision.approved_by,
        }
        if candidate.get("evidence"):
            committed["evidence"] = candidate["evidence"]
        if extraction:
            committed["extraction"] = extraction
        committed["review"] = {
            "approved_by": decision.approved_by,
            "approved_at": decision.approved_at,
            "notes": decision.notes,
        }
        return committed

    def _render_entity_markdown(
        self,
        proposed: dict[str, Any],
        candidate: dict[str, Any],
        decision: StewardApprovalDecision,
    ) -> str:
        frontmatter = {
            "ko_id": proposed["ko_id"],
            "ko_type": "entity",
            "domain": proposed["domain"],
            "version": 1,
            "status": "active",
            "name": proposed["name"],
            "entity_type": proposed.get("entity_type", "business-entity"),
            "trust_score": (proposed.get("trust") or {}).get("composite", 0.8),
            "owner": self._resolved_owner(proposed.get("owner"), decision),
            "steward": self._resolved_owner(proposed.get("steward"), decision),
            "approved_by": decision.approved_by,
            "approved_at": decision.approved_at,
        }
        attributes = proposed.get("attributes") or {}
        evidence = candidate.get("evidence") or []
        description = proposed.get("description") or ""

        lines = ["---", dump_yaml(frontmatter).rstrip(), "---", "", f"# {proposed['name']}", ""]
        if description:
            lines.extend([description, ""])
        if attributes:
            lines.extend(["## Attributes", ""])
            for key, value in attributes.items():
                lines.append(f"- `{key}`: {self._display_value(value)}")
            lines.append("")
        if evidence:
            lines.extend(["## Evidence", ""])
            for item in evidence:
                lines.append(f"- {item}")
            lines.append("")
        if decision.notes:
            lines.extend(["## Approval Notes", "", decision.notes, ""])
        return "\n".join(lines).rstrip() + "\n"

    def _approved_candidate_payload(
        self,
        candidate: dict[str, Any],
        committed_path: Path,
        decision: StewardApprovalDecision,
    ) -> dict[str, Any]:
        updated = dict(candidate)
        updated["status"] = "approved"
        steward = dict(updated.get("steward") or {})
        steward["action"] = "approved"
        steward["reviewed_by"] = decision.approved_by
        steward["reviewed_at"] = decision.approved_at
        steward["notes"] = decision.notes or f"Committed to {committed_path}"
        updated["steward"] = steward
        updated["_obs"] = dict(updated.get("_obs") or {})
        updated["_obs"]["committed_path"] = str(committed_path)
        updated["_obs"]["approved_batch"] = candidate.get("batch_id")
        return updated

    def _write_manifest(
        self,
        archived_dir: Path,
        batch_id: str,
        decision: StewardApprovalDecision,
        committed_paths: list[Path],
        archived_candidates: list[Path],
        indexes: Any,
        git: GitPreparation,
    ) -> None:
        manifest = {
            "batch_id": batch_id,
            "approved_by": decision.approved_by,
            "approved_at": decision.approved_at,
            "notes": decision.notes,
            "committed_paths": [str(path) for path in committed_paths],
            "archived_candidates": [str(path) for path in archived_candidates],
            "indexes_updated": [str(path) for path in indexes.__dict__.values()],
            "git": {
                "repository_root": str(git.repository_root),
                "suggested_message": git.suggested_message,
                "files_to_add": [str(path) for path in git.files_to_add],
            },
        }
        (archived_dir / "approval.manifest.yaml").write_text(dump_yaml(manifest), encoding="utf-8")

    def _prepare_git(self, batch_id: str, paths: list[Path]) -> GitPreparation:
        unique = sorted({path for path in paths})
        return GitPreparation(
            repository_root=self._brain_root,
            suggested_message=f"Approve workspace batch {batch_id}",
            files_to_add=unique,
        )

    def _placeholder_entities(
        self,
        candidates: list[tuple[Path, dict[str, Any]]],
        known_ko_ids: set[str],
    ) -> dict[str, dict[str, Any]]:
        batch_ko_ids = {
            str(payload.get("proposed_ko", {}).get("ko_id"))
            for _, payload in candidates
            if payload.get("proposed_ko", {}).get("ko_id")
        }
        placeholders: dict[str, dict[str, Any]] = {}
        for _, payload in candidates:
            proposed = payload.get("proposed_ko") or {}
            refs: list[str] = []
            if proposed.get("ko_type") == "claim":
                subject = proposed.get("subject_ko_id")
                if isinstance(subject, str):
                    refs.append(subject)
            elif proposed.get("ko_type") == "relationship":
                for field in ("from_ko_id", "to_ko_id"):
                    reference = proposed.get(field)
                    if isinstance(reference, str):
                        refs.append(reference)

            for ref in refs:
                if not ref.startswith("entity-"):
                    continue
                if ref in known_ko_ids or ref in batch_ko_ids or ref in placeholders:
                    continue
                placeholders[ref] = self._build_placeholder_entity(ref)
        return placeholders

    def _build_placeholder_entity(self, ko_id: str) -> dict[str, Any]:
        name_tokens = ko_id.removeprefix("entity-").split("-")
        display_name = " ".join(token.upper() if token in {"dbo", "draft"} else token.capitalize() for token in name_tokens)
        return {
            "ko_id": ko_id,
            "ko_type": "entity",
            "domain": "technology",
            "name": display_name,
            "entity_type": "database-schema",
            "description": f"Auto-generated placeholder entity for schema-level database reference `{ko_id}`.",
            "attributes": {
                "generated_by": "workspace-approval-service",
                "reference_kind": "schema-placeholder",
            },
        }

    def _render_placeholder_entity_markdown(self, proposed: dict[str, Any], decision: StewardApprovalDecision) -> str:
        frontmatter = {
            "ko_id": proposed["ko_id"],
            "ko_type": "entity",
            "domain": proposed["domain"],
            "version": 1,
            "status": "active",
            "name": proposed["name"],
            "entity_type": proposed["entity_type"],
            "trust_score": 0.6,
            "owner": decision.approved_by,
            "steward": decision.approved_by,
            "approved_by": decision.approved_by,
            "approved_at": decision.approved_at,
        }
        lines = [
            "---",
            dump_yaml(frontmatter).rstrip(),
            "---",
            "",
            f"# {proposed['name']}",
            "",
            proposed["description"],
            "",
            "## Attributes",
            "",
            "- `generated_by`: workspace-approval-service",
            "- `reference_kind`: schema-placeholder",
            "",
            "## Notes",
            "",
            "This entity was synthesized during workspace approval because historical candidates referenced it without a committed entity card.",
            "",
        ]
        return "\n".join(lines)

    def _known_ko_ids(self) -> set[str]:
        known: set[str] = set()

        ko_root = self._brain_root / ".ko"
        if ko_root.exists():
            for path in ko_root.glob("*/*/*.ko.yaml"):
                try:
                    payload = load_yaml(path.read_text(encoding="utf-8"))
                except Exception:
                    continue
                ko_id = payload.get("ko_id") or payload.get("id")
                if isinstance(ko_id, str):
                    known.add(ko_id)

        entities_root = self._brain_root / "entities"
        if entities_root.exists():
            for path in entities_root.rglob("*.md"):
                text = path.read_text(encoding="utf-8")
                if not text.startswith("---\n"):
                    continue
                _, _, remainder = text.partition("---\n")
                frontmatter, _, _ = remainder.partition("\n---")
                payload = load_yaml(frontmatter)
                ko_id = payload.get("ko_id")
                if isinstance(ko_id, str):
                    known.add(ko_id)

        for path in self._workspace_root.glob("_approved/*/*.cko.yaml"):
            try:
                payload = load_yaml(path.read_text(encoding="utf-8"))
            except Exception:
                continue
            proposed = payload.get("proposed_ko") or {}
            ko_id = proposed.get("ko_id")
            if isinstance(ko_id, str):
                known.add(ko_id)

        return known

    def _ko_path(self, proposed: dict[str, Any]) -> Path:
        return self._brain_root / ".ko" / proposed["domain"] / proposed["ko_type"] / f"{proposed['ko_id']}.ko.yaml"

    def _entity_path(self, proposed: dict[str, Any]) -> Path:
        return self._brain_root / "entities" / str(proposed["domain"]).lower() / f"{_slugify(proposed['name'])}.md"

    def _resolved_owner(self, value: Any, decision: StewardApprovalDecision) -> str:
        if not value or str(value).strip().upper() == "TBD":
            return decision.approved_by
        return str(value)

    def _display_value(self, value: Any) -> str:
        if isinstance(value, list):
            return ", ".join(str(item) for item in value)
        return str(value)


def _slugify(value: str) -> str:
    cleaned = []
    for char in value:
        cleaned.append(char if char.isalnum() else " ")
    parts = [part for part in "".join(cleaned).split() if part]
    return " ".join(parts) if parts else "Unnamed Entity"
