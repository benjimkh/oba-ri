from __future__ import annotations

from pathlib import Path

from oba.oae.database.execution_planner import QueryExecutionPlanner
from oba.yaml_utils import dump_yaml


def _write_yaml(path: Path, payload: dict) -> None:
    path.write_text(dump_yaml(payload), encoding="utf-8")


def test_execution_planner_builds_staged_plan_from_workspace_batches(tmp_path: Path) -> None:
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
                "ko_id": "claim-filmnet-metric-cinema-revenue-today",
                "ko_type": "claim",
                "predicate": "DEFINES_METRIC",
                "object": "Cinema Revenue Today",
            },
            "metric_context": {
                "source_tables": [
                    "Neptune_Subscription.dbo.UserTickets",
                    "Neptune_Subscription.dbo.Transactions",
                ],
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
                "ko_id": "claim-filmnet-crossdb-ticket-sales-and-cinema-revenue",
                "ko_type": "claim",
                "predicate": "USES_CROSS_DATABASE_JOIN_PATH",
            },
            "join_path_context": {
                "table_ko_ids": [
                    "entity-neptune_subscription-dbo-usertickets",
                    "entity-neptune_subscription-dbo-transactions",
                    "entity-filmnet-scrat-dbo-tickets",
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
                "ko_id": "claim-filmnet-routing-cinema-revenue",
                "ko_type": "claim",
                "predicate": "ROUTES_BI_QUESTION_INTENT",
            },
            "routing_context": {
                "intent": "cinema-revenue",
                "aliases": ["cinema revenue", "ticket revenue"],
                "metric_ko_ids": ["claim-filmnet-metric-cinema-revenue-today"],
                "join_path_ko_ids": ["claim-filmnet-crossdb-ticket-sales-and-cinema-revenue"],
                "anchor_ko_ids": ["entity-neptune_subscription-dbo-usertickets"],
                "canonical_source_note": "Use Neptune_Subscription transactions for cinema revenue.",
                "business_questions": ["How much cinema revenue did we generate?"],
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
                "ko_id": "claim-neptune-subscription-dbo-usertickets-ticketstatus-1-meaning",
                "ko_type": "claim",
                "predicate": "COLUMN_VALUE_MEANS",
                "object": {"column": "TicketStatus", "value": 1, "meaning": "Active"},
            },
            "semantic_context": {
                "database": "Neptune_Subscription",
                "schema": "dbo",
                "table": "UserTickets",
                "column": "TicketStatus",
            },
        },
    )

    plan = QueryExecutionPlanner(workspace_root).plan("How much cinema revenue did active tickets generate today?")

    assert plan.intent == "cinema-revenue"
    assert "Neptune_Subscription.dbo.UserTickets" in plan.fact_tables
    assert plan.semantic_filters
    assert plan.time_scope == "current-day"
    assert plan.stages[0].name == "Resolve Metric Scope"
    assert any("ticket ownership" in note.lower() for note in plan.stages[1].notes)
    assert any("semantic filter" in note.lower() for note in plan.stages[1].notes)
