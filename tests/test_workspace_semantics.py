from __future__ import annotations

from pathlib import Path

from oba.oae.database.workspace_semantics import WorkspaceSemanticExtractor
from oba.yaml_utils import dump_yaml, load_yaml


def _write_yaml(path: Path, payload: dict) -> None:
    path.write_text(dump_yaml(payload), encoding="utf-8")


def test_workspace_semantics_publishes_entity_mappings_and_query_anchors(tmp_path: Path) -> None:
    workspace_root = tmp_path / ".workspace"
    source_batch = workspace_root / "_pending" / "db-batch"
    source_batch.mkdir(parents=True)

    _write_yaml(
        source_batch / "table-subscriptions.cko.yaml",
        {
            "candidate_id": "a",
            "status": "pending",
            "batch_id": "db-batch",
            "created_at": "2026-06-30T00:00:00Z",
            "proposed_ko": {
                "ko_id": "entity-neptune_subscription-dbo-subscriptions",
                "ko_type": "entity",
                "domain": "technology",
                "name": "Neptune_Subscription.dbo.Subscriptions",
                "entity_type": "database-table",
                "description": "table",
            },
        },
    )
    _write_yaml(
        source_batch / "table-plans.cko.yaml",
        {
            "candidate_id": "b",
            "status": "pending",
            "batch_id": "db-batch",
            "created_at": "2026-06-30T00:00:00Z",
            "proposed_ko": {
                "ko_id": "entity-neptune_subscription-dbo-subscriptionplans",
                "ko_type": "entity",
                "domain": "technology",
                "name": "Neptune_Subscription.dbo.SubscriptionPlans",
                "entity_type": "database-table",
                "description": "table",
            },
        },
    )
    _write_yaml(
        source_batch / "rel.cko.yaml",
        {
            "candidate_id": "c",
            "status": "pending",
            "batch_id": "db-batch",
            "created_at": "2026-06-30T00:00:00Z",
            "proposed_ko": {
                "ko_id": "rel-1",
                "ko_type": "relationship",
                "domain": "technology",
                "from_ko_id": "entity-neptune_subscription-dbo-subscriptions",
                "relationship_type": "FOREIGN_KEY_TO",
                "to_ko_id": "entity-neptune_subscription-dbo-subscriptionplans",
                "description": "dbo.Subscriptions.SubscriptionPlanId references dbo.SubscriptionPlans.Id",
            },
        },
    )

    result = WorkspaceSemanticExtractor(workspace_root).publish(
        batch_id="semantic-batch",
        source_batches=["db-batch"],
    )

    assert result.files
    payloads = [load_yaml(path.read_text(encoding="utf-8")) for path in result.files]

    assert any(item["proposed_ko"]["ko_type"] == "entity" and item["proposed_ko"]["name"] == "Subscription" for item in payloads)
    assert any(item["proposed_ko"].get("relationship_type") == "MODELS_BUSINESS_ENTITY" for item in payloads)
    anchor = next(item for item in payloads if item["proposed_ko"].get("predicate") == "PRIMARY_QUERY_ANCHOR_FOR")
    assert "related_tables" in anchor["query_context"]
    assert "Neptune_Subscription.dbo.SubscriptionPlans" in anchor["query_context"]["related_tables"]
