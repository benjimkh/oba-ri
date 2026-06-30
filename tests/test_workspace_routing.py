from __future__ import annotations

from pathlib import Path

from oba.oae.database.workspace_routing import WorkspaceRoutingExtractor
from oba.yaml_utils import dump_yaml, load_yaml


def _write_yaml(path: Path, payload: dict) -> None:
    path.write_text(dump_yaml(payload), encoding="utf-8")


def test_workspace_routing_publishes_route_and_resolution_edges(tmp_path: Path) -> None:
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
                "domain": "operations",
                "predicate": "DEFINES_METRIC",
                "object": "Active Subscribers",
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
                "domain": "operations",
                "predicate": "USES_CROSS_DATABASE_JOIN_PATH",
                "object": ["subscriber-facts", "subscription-reporting", "executive-kpi-reconciliation"],
            },
        },
    )

    semantics_batch = workspace_root / "_pending" / "filmnet-db-semantics-v1-core"
    semantics_batch.mkdir(parents=True)
    _write_yaml(
        semantics_batch / "anchor.cko.yaml",
        {
            "candidate_id": "a",
            "status": "pending",
            "batch_id": "filmnet-db-semantics-v1-core",
            "created_at": "2026-06-30T00:00:00Z",
            "proposed_ko": {
                "ko_id": "claim-neptune-subscription-subscriptions-query-anchor",
                "ko_type": "claim",
                "domain": "operations",
                "subject_ko_id": "entity-neptune_subscription-dbo-subscriptions",
                "predicate": "PRIMARY_QUERY_ANCHOR_FOR",
                "object": ["active-subscriptions", "subscription-status"],
            },
        },
    )

    result = WorkspaceRoutingExtractor(workspace_root).publish(batch_id="routing-batch")

    assert result.files
    payloads = [load_yaml(path.read_text(encoding="utf-8")) for path in result.files]
    assert any(item["proposed_ko"].get("predicate") == "ROUTES_BI_QUESTION_INTENT" for item in payloads)
    assert any(item["proposed_ko"].get("relationship_type") == "RESOLVES_TO_METRIC" for item in payloads)
    assert any(item["proposed_ko"].get("relationship_type") == "STARTS_FROM_QUERY_ANCHOR" for item in payloads)
