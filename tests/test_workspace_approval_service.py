from __future__ import annotations

from pathlib import Path

from oba.oae.database.models import CandidateKO
from oba.oae.database.workspace import WorkspacePublisher
from oba.workspace import StewardApprovalDecision, WorkspaceApprovalService
from oba.workspace.validation import CandidateValidationError
from oba.yaml_utils import load_yaml


def _decision() -> StewardApprovalDecision:
    return StewardApprovalDecision(
        approved_by="Benyamin Mokhtarpour",
        approved_at="2026-06-30T10:00:00Z",
        notes="Approved for Filmnet Brain commit.",
    )


def test_workspace_approval_service_commits_claims_archives_candidates_and_updates_indexes(tmp_path: Path) -> None:
    brain_root = tmp_path / "filmnet-brain"
    publisher = WorkspacePublisher(brain_root / ".workspace")
    publisher.publish(
        "filmnet-routing-v1-core",
        [
            CandidateKO(
                candidate_id="cko-routing-1",
                batch_id="filmnet-routing-v1-core",
                created_at="2026-06-30T00:00:00Z",
                payload={
                    "candidate_id": "cko-routing-1",
                    "status": "pending",
                    "batch_id": "filmnet-routing-v1-core",
                    "created_at": "2026-06-30T00:00:00Z",
                    "proposed_ko": {
                        "ko_id": "entity-filmnet-business-intelligence",
                        "ko_type": "entity",
                        "domain": "operations",
                        "name": "Filmnet Business Intelligence",
                        "entity_type": "team",
                        "description": "BI knowledge owner.",
                        "attributes": {"scope": "metrics"},
                        "owner": "TBD",
                        "steward": "TBD",
                        "trust": {"authority": 0.8, "evidence": 0.8, "freshness": 0.9, "consistency": 0.9, "composite": 0.85},
                    },
                    "extraction": {"source_ref": "/workspace/entity", "extracted_by": "seed", "extracted_at": "2026-06-30T00:00:00Z"},
                    "evidence": ["/workspace/entity"],
                    "steward": {"action": "pending", "notes": None, "reviewed_by": None, "reviewed_at": None, "edit_applied": False},
                },
            ),
            CandidateKO(
                candidate_id="cko-routing-2",
                batch_id="filmnet-routing-v1-core",
                created_at="2026-06-30T00:00:00Z",
                payload={
                    "candidate_id": "cko-routing-2",
                    "status": "pending",
                    "batch_id": "filmnet-routing-v1-core",
                    "created_at": "2026-06-30T00:00:00Z",
                    "proposed_ko": {
                        "ko_id": "claim-filmnet-routing-active-subscribers",
                        "ko_type": "claim",
                        "domain": "operations",
                        "subject_ko_id": "entity-filmnet-business-intelligence",
                        "predicate": "ROUTES_QUESTION_TO",
                        "object": "active-subscribers",
                        "statement": "Active subscribers questions route to active-subscriptions intent.",
                        "confidence": 0.9,
                        "owner": "TBD",
                        "steward": "TBD",
                        "trust": {"authority": 0.9, "evidence": 0.9, "freshness": 0.95, "consistency": 0.9, "composite": 0.91},
                    },
                    "extraction": {"source_ref": "/workspace/claim", "extracted_by": "seed", "extracted_at": "2026-06-30T00:00:00Z"},
                    "evidence": ["/workspace/claim"],
                    "steward": {"action": "pending", "notes": None, "reviewed_by": None, "reviewed_at": None, "edit_applied": False},
                },
            ),
        ],
    )

    result = WorkspaceApprovalService(brain_root).approve_batch("filmnet-routing-v1-core", _decision())

    assert result.batch_id == "filmnet-routing-v1-core"
    assert not (brain_root / ".workspace" / "_pending" / "filmnet-routing-v1-core").exists()
    assert (brain_root / ".workspace" / "_approved" / "filmnet-routing-v1-core" / "cko-routing-1.cko.yaml").exists()
    assert (brain_root / ".workspace" / "_approved" / "filmnet-routing-v1-core" / "approval.manifest.yaml").exists()
    assert (brain_root / ".ko" / "operations" / "claim" / "claim-filmnet-routing-active-subscribers.ko.yaml").exists()
    assert (brain_root / "entities" / "operations" / "Filmnet Business Intelligence.md").exists()
    assert (brain_root / ".index" / "claim-index.yaml").exists()
    assert (brain_root / ".index" / "entity-index.yaml").exists()
    assert (brain_root / ".index" / "search-index.yaml").exists()

    archived = load_yaml(
        (brain_root / ".workspace" / "_approved" / "filmnet-routing-v1-core" / "cko-routing-2.cko.yaml").read_text(
            encoding="utf-8"
        )
    )
    assert archived["status"] == "approved"
    assert archived["steward"]["action"] == "approved"


def test_workspace_approval_service_rejects_unknown_references(tmp_path: Path) -> None:
    brain_root = tmp_path / "filmnet-brain"
    publisher = WorkspacePublisher(brain_root / ".workspace")
    publisher.publish(
        "filmnet-routing-v1-core",
        [
            CandidateKO(
                candidate_id="cko-routing-1",
                batch_id="filmnet-routing-v1-core",
                created_at="2026-06-30T00:00:00Z",
                payload={
                    "candidate_id": "cko-routing-1",
                    "status": "pending",
                    "batch_id": "filmnet-routing-v1-core",
                    "created_at": "2026-06-30T00:00:00Z",
                    "proposed_ko": {
                        "ko_id": "claim-filmnet-routing-active-subscribers",
                        "ko_type": "claim",
                        "domain": "operations",
                        "subject_ko_id": "entity-does-not-exist",
                        "predicate": "ROUTES_QUESTION_TO",
                        "object": "active-subscribers",
                        "statement": "Broken reference.",
                    },
                    "steward": {"action": "pending", "notes": None, "reviewed_by": None, "reviewed_at": None, "edit_applied": False},
                },
            )
        ],
    )

    try:
        WorkspaceApprovalService(brain_root).approve_batch("filmnet-routing-v1-core", _decision())
    except CandidateValidationError as exc:
        assert "UNKNOWN_REFERENCE" in str(exc)
    else:
        raise AssertionError("Expected CandidateValidationError")


def test_workspace_approval_service_property_idempotent_indexes(tmp_path: Path) -> None:
    brain_root = tmp_path / "filmnet-brain"
    publisher = WorkspacePublisher(brain_root / ".workspace")

    for index in range(3):
        publisher.publish(
            f"batch-{index}",
            [
                CandidateKO(
                    candidate_id=f"entity-{index}",
                    batch_id=f"batch-{index}",
                    created_at="2026-06-30T00:00:00Z",
                    payload={
                        "candidate_id": f"entity-{index}",
                        "status": "pending",
                        "batch_id": f"batch-{index}",
                        "created_at": "2026-06-30T00:00:00Z",
                        "proposed_ko": {
                            "ko_id": f"entity-filmnet-generated-{index}",
                            "ko_type": "entity",
                            "domain": "analytics",
                            "name": f"Generated Entity {index}",
                            "entity_type": "business-entity",
                            "description": "Generated for property-like approval coverage.",
                            "attributes": {"ordinal": index},
                        },
                        "steward": {"action": "pending", "notes": None, "reviewed_by": None, "reviewed_at": None, "edit_applied": False},
                    },
                )
            ],
        )

    service = WorkspaceApprovalService(brain_root)
    for index in range(3):
        service.approve_batch(f"batch-{index}", _decision())

    index_payload = load_yaml((brain_root / ".index" / "entity-index.yaml").read_text(encoding="utf-8"))
    names = [entry["name"] for entry in index_payload["entries"]]
    assert names == sorted(names)
    assert len(names) == 3
