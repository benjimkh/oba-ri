from __future__ import annotations

from pathlib import Path

from oba.oae.database.workspace_status_semantics import WorkspaceStatusSemanticExtractor
from oba.yaml_utils import dump_yaml, load_yaml


def _write_yaml(path: Path, payload: dict) -> None:
    path.write_text(dump_yaml(payload), encoding="utf-8")


def test_workspace_status_semantics_resolves_database_status_values(tmp_path: Path) -> None:
    workspace_root = tmp_path / ".workspace"

    db_batch = workspace_root / "_pending" / "filmnet-db-bootstrap-20260629-subscription-Neptune_Subscription"
    db_batch.mkdir(parents=True)
    _write_yaml(
        db_batch / "db-enum.cko.yaml",
        {
            "candidate_id": "db1",
            "status": "pending",
            "batch_id": db_batch.name,
            "created_at": "2026-06-30T00:00:00Z",
            "proposed_ko": {
                "ko_id": "claim-neptune-subscription-dbo-subscriptiondata-status-enum",
                "ko_type": "claim",
                "domain": "operations",
                "subject_ko_id": "entity-neptune_subscription-dbo-subscriptiondata",
                "predicate": "USES_ENUM_CONTRACT",
                "object": "Status",
                "statement": "dbo.SubscriptionData.Status behaves as a numeric-state with observed values [2, 3, 5].",
            },
            "evidence": [
                "database://10.101.14.20/Neptune_Subscription/dbo.SubscriptionData#Status",
                "type=tinyint",
            ],
        },
    )

    code_batch = workspace_root / "_pending" / "filmnet-code-v3-neptune-subscriptions"
    code_batch.mkdir(parents=True)
    _write_yaml(
        code_batch / "code-enum.cko.yaml",
        {
            "candidate_id": "code1",
            "status": "pending",
            "batch_id": code_batch.name,
            "created_at": "2026-06-30T00:00:00Z",
            "proposed_ko": {
                "ko_id": "claim-filmnet-neptune-subscriptions-subscriptionstatus-enum",
                "ko_type": "claim",
                "domain": "operations",
                "subject_ko_id": "entity-filmnet-neptune-subscriptions",
                "predicate": "DECLARES_ENUM",
                "object": "SubscriptionStatus",
                "statement": (
                    "neptune-subscriptions declares enum SubscriptionStatus with values "
                    "['None=0', 'Pending=1', 'Active=2', 'Unsubscribe=3', 'Failed=4', 'Suspend=5']."
                ),
            },
            "evidence": ["/backend/neptune/subscriptions/SubscriptionStatus.cs"],
        },
    )

    docs_batch = workspace_root / "_pending" / "filmnet-docs-v1-business-logic"
    docs_batch.mkdir(parents=True)
    _write_yaml(
        docs_batch / "lifecycle.cko.yaml",
        {
            "candidate_id": "doc1",
            "status": "pending",
            "batch_id": docs_batch.name,
            "created_at": "2026-06-30T00:00:00Z",
            "proposed_ko": {
                "ko_id": "claim-filmnet-subscriptiondataentity-lifecycle",
                "ko_type": "claim",
                "domain": "operations",
                "subject_ko_id": "entity-filmnet-neptune-subscriptions-service-business-logic-subscriptiondataentity",
                "predicate": "HAS_LIFECYCLE",
                "object": "None/0 -> Pending/1 -> Active/2 -> Unsubscribe/3 -> Failed/4 -> Suspend/5",
            },
            "evidence": ["/docs/business-logic-subscriptions.md"],
        },
    )

    result = WorkspaceStatusSemanticExtractor(workspace_root).publish(batch_id="status-batch")

    assert result.files
    payloads = [load_yaml(path.read_text(encoding="utf-8")) for path in result.files]

    value_claims = [item for item in payloads if item["proposed_ko"].get("predicate") == "COLUMN_VALUE_MEANS"]
    assert any(item["proposed_ko"]["object"] == {"column": "Status", "value": 2, "meaning": "Active"} for item in value_claims)
    assert any(item["proposed_ko"]["object"] == {"column": "Status", "value": 3, "meaning": "Unsubscribe"} for item in value_claims)
    assert any(item["proposed_ko"]["object"] == {"column": "Status", "value": 5, "meaning": "Suspend"} for item in value_claims)
    assert any(item["proposed_ko"].get("relationship_type") == "SEMANTICALLY_ALIGNS_WITH_ENUM" for item in payloads)
