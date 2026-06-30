from __future__ import annotations

from pathlib import Path

from oba.oae.database.query_planner import WorkspaceQueryPlanner
from oba.yaml_utils import dump_yaml


def _write_yaml(path: Path, payload: dict) -> None:
    path.write_text(dump_yaml(payload), encoding="utf-8")


def test_query_planner_resolves_business_question_to_deterministic_plan(tmp_path: Path) -> None:
    workspace_root = tmp_path / ".workspace"

    metrics_batch = workspace_root / "_pending" / "filmnet-metrics-v1-core"
    metrics_batch.mkdir(parents=True)
    _write_yaml(
        metrics_batch / "metric.cko.yaml",
        {
            "candidate_id": "m",
            "status": "pending",
            "batch_id": "filmnet-metrics-v1-core",
            "created_at": "2026-06-30T00:00:00Z",
            "proposed_ko": {
                "ko_id": "claim-filmnet-metric-active-subscribers",
                "ko_type": "claim",
                "predicate": "DEFINES_METRIC",
                "object": "Active Subscribers",
            },
            "metric_context": {
                "source_tables": ["Neptune_Subscription.dbo.Subscriptions"],
            },
        },
    )

    crossdb_batch = workspace_root / "_pending" / "filmnet-crossdb-v1-core"
    crossdb_batch.mkdir(parents=True)
    _write_yaml(
        crossdb_batch / "join.cko.yaml",
        {
            "candidate_id": "j",
            "status": "pending",
            "batch_id": "filmnet-crossdb-v1-core",
            "created_at": "2026-06-30T00:00:00Z",
            "proposed_ko": {
                "ko_id": "claim-filmnet-crossdb-subscription-operational-vs-analytics-facts",
                "ko_type": "claim",
                "predicate": "USES_CROSS_DATABASE_JOIN_PATH",
            },
            "join_path_context": {
                "table_ko_ids": [
                    "entity-neptune_subscription-dbo-subscriptions",
                    "entity-watchstat-dbo-filmnetsubscriptions",
                ],
            },
        },
    )

    routing_batch = workspace_root / "_pending" / "filmnet-routing-v1-core"
    routing_batch.mkdir(parents=True)
    _write_yaml(
        routing_batch / "route.cko.yaml",
        {
            "candidate_id": "r",
            "status": "pending",
            "batch_id": "filmnet-routing-v1-core",
            "created_at": "2026-06-30T00:00:00Z",
            "proposed_ko": {
                "ko_id": "claim-filmnet-routing-active-subscribers",
                "ko_type": "claim",
                "predicate": "ROUTES_BI_QUESTION_INTENT",
            },
            "routing_context": {
                "intent": "active-subscribers",
                "aliases": ["active subscribers", "subscriber base"],
                "metric_ko_ids": ["claim-filmnet-metric-active-subscribers"],
                "join_path_ko_ids": ["claim-filmnet-crossdb-subscription-operational-vs-analytics-facts"],
                "anchor_ko_ids": ["entity-neptune_subscription-dbo-subscriptions"],
                "canonical_source_note": "Use Neptune_Subscription for current subscriber counts.",
                "business_questions": ["How many active subscribers do we have?"],
            },
        },
    )

    status_batch = workspace_root / "_pending" / "filmnet-status-semantics-v1-core"
    status_batch.mkdir(parents=True)
    _write_yaml(
        status_batch / "status.cko.yaml",
        {
            "candidate_id": "s",
            "status": "pending",
            "batch_id": "filmnet-status-semantics-v1-core",
            "created_at": "2026-06-30T00:00:00Z",
            "proposed_ko": {
                "ko_id": "claim-neptune-subscription-dbo-subscriptions-status-2-meaning",
                "ko_type": "claim",
                "predicate": "COLUMN_VALUE_MEANS",
                "object": {"column": "Status", "value": 2, "meaning": "Active"},
            },
            "semantic_context": {
                "database": "Neptune_Subscription",
                "schema": "dbo",
                "table": "Subscriptions",
                "column": "Status",
            },
        },
    )

    plan = WorkspaceQueryPlanner(workspace_root).plan("How many active subscribers do we have right now?")

    assert plan.intent == "active-subscribers"
    assert plan.metric_ko_ids == ["claim-filmnet-metric-active-subscribers"]
    assert plan.join_path_ko_ids == ["claim-filmnet-crossdb-subscription-operational-vs-analytics-facts"]
    assert "Neptune_Subscription.dbo.Subscriptions" in plan.source_tables
    assert plan.semantic_filters
    assert plan.semantic_filters[0].meaning == "Active"
    assert plan.steps[0].kind == "intent-resolution"
