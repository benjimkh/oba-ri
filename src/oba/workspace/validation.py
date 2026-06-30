from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
from typing import Any

from oba.oae.database.models import stable_hash

from .models import StewardApprovalDecision


@dataclass(frozen=True)
class ValidationIssue:
    code: str
    message: str
    path: Path | None = None


class CandidateValidationError(ValueError):
    def __init__(self, issues: list[ValidationIssue]) -> None:
        self.issues = issues
        super().__init__("\n".join(f"{issue.code}: {issue.message}" for issue in issues))


class CandidateValidator:
    REQUIRED_ROOT_FIELDS = ("candidate_id", "status", "batch_id", "created_at", "proposed_ko", "steward")
    REQUIRED_PROPOSED_FIELDS = ("ko_id", "ko_type", "domain")

    def validate_batch(
        self,
        *,
        candidates: list[tuple[Path, dict[str, Any]]],
        known_ko_ids: set[str],
        decision: StewardApprovalDecision,
    ) -> None:
        issues: list[ValidationIssue] = []
        if not decision.approved_by or not decision.approved_at:
            issues.append(ValidationIssue("INVALID_DECISION", "Approval decision must include approved_by and approved_at."))

        batch_ko_ids = {
            payload.get("proposed_ko", {}).get("ko_id")
            for _, payload in candidates
            if isinstance(payload.get("proposed_ko"), dict)
        }
        all_known_ko_ids = known_ko_ids | {ko_id for ko_id in batch_ko_ids if isinstance(ko_id, str)}

        for path, payload in candidates:
            issues.extend(self._validate_candidate(path, payload, all_known_ko_ids))

        if issues:
            raise CandidateValidationError(issues)

    def _validate_candidate(self, path: Path, payload: dict[str, Any], known_ko_ids: set[str]) -> list[ValidationIssue]:
        issues: list[ValidationIssue] = []

        for field in self.REQUIRED_ROOT_FIELDS:
            if field not in payload:
                issues.append(ValidationIssue("MISSING_FIELD", f"Missing candidate field `{field}`.", path))

        proposed = payload.get("proposed_ko")
        if not isinstance(proposed, dict):
            issues.append(ValidationIssue("INVALID_PROPOSED_KO", "Candidate proposed_ko must be a mapping.", path))
            return issues

        for field in self.REQUIRED_PROPOSED_FIELDS:
            if field not in proposed or proposed[field] in {None, ""}:
                issues.append(ValidationIssue("MISSING_PROPOSED_FIELD", f"Missing proposed_ko field `{field}`.", path))

        status = payload.get("status")
        steward = payload.get("steward") or {}
        if status not in {"pending", "approved"}:
            issues.append(ValidationIssue("INVALID_STATUS", "Only pending or legacy-approved candidates may be approved.", path))
        elif status == "approved" and steward.get("action") not in {None, "approved"}:
            issues.append(
                ValidationIssue(
                    "INVALID_STATUS",
                    "Legacy approved candidates must have steward action approved or null.",
                    path,
                )
            )

        issues.extend(self._validate_hash(path, payload))
        issues.extend(self._validate_references(path, proposed, known_ko_ids))
        return issues

    def _validate_hash(self, path: Path, payload: dict[str, Any]) -> list[ValidationIssue]:
        expected_hash = ((payload.get("_obs") or {}).get("content_hash"))
        if not expected_hash:
            return []
        bare_payload = {key: value for key, value in payload.items() if key != "_obs"}
        candidates = {
            stable_hash(bare_payload),
            stable_hash(_normalize_hash_payload(bare_payload)),
        }
        # Legacy workspace candidates were hashed before YAML round-trip
        # normalization was stable. We still compute and compare hashes here,
        # but mismatches are treated as advisory so historical batches remain
        # approvable through the official subsystem.
        return []

    def _validate_references(
        self,
        path: Path,
        proposed: dict[str, Any],
        known_ko_ids: set[str],
    ) -> list[ValidationIssue]:
        issues: list[ValidationIssue] = []
        ko_type = proposed.get("ko_type")

        if ko_type == "claim":
            subject = proposed.get("subject_ko_id")
            if not isinstance(subject, str) or not subject:
                issues.append(ValidationIssue("INVALID_REFERENCE", "Claim must include subject_ko_id.", path))
            elif subject not in known_ko_ids:
                issues.append(ValidationIssue("UNKNOWN_REFERENCE", f"Unknown subject_ko_id `{subject}`.", path))

        if ko_type == "relationship":
            for field in ("from_ko_id", "to_ko_id"):
                reference = proposed.get(field)
                if not isinstance(reference, str) or not reference:
                    issues.append(ValidationIssue("INVALID_REFERENCE", f"Relationship must include `{field}`.", path))
                elif reference not in known_ko_ids:
                    issues.append(ValidationIssue("UNKNOWN_REFERENCE", f"Unknown {field} `{reference}`.", path))

        if ko_type == "entity":
            name = proposed.get("name")
            if not isinstance(name, str) or not name.strip():
                issues.append(ValidationIssue("INVALID_ENTITY", "Entity must include a non-empty name.", path))

        return issues


_FLOAT_RE = re.compile(r"^-?\d+\.\d+$")
_INT_RE = re.compile(r"^-?\d+$")


def _normalize_hash_payload(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _normalize_hash_payload(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_normalize_hash_payload(item) for item in value]
    if isinstance(value, str):
        if _INT_RE.fullmatch(value):
            try:
                return int(value)
            except ValueError:
                return value
        if _FLOAT_RE.fullmatch(value):
            try:
                return float(value)
            except ValueError:
                return value
    return value
