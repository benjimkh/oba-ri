from __future__ import annotations

from pathlib import Path

from oba.oae.database.workspace_metrics import WorkspaceMetricExtractor
from oba.yaml_utils import dump_yaml, load_yaml


def _write_yaml(path: Path, payload: dict) -> None:
    path.write_text(dump_yaml(payload), encoding="utf-8")


def test_workspace_metrics_publishes_metric_definitions_and_lineage(tmp_path: Path) -> None:
    brain_root = tmp_path / "brain"
    (brain_root / "05-Intelligence").mkdir(parents=True)
    (brain_root / "05-Intelligence" / "kpi-report-2026-06-23.md").write_text("kpi", encoding="utf-8")
    (brain_root / "05-Intelligence" / "kpi-report-2026-06-26.md").write_text("kpi", encoding="utf-8")

    workspace_root = tmp_path / ".workspace"
    semantic_batch = workspace_root / "_pending" / "filmnet-db-semantics-v1-core"
    semantic_batch.mkdir(parents=True)

    _write_yaml(
        semantic_batch / "anchor.cko.yaml",
        {
            "candidate_id": "x",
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
                "statement": "anchor",
            },
        },
    )

    result = WorkspaceMetricExtractor(workspace_root, brain_root).publish(batch_id="metrics-batch")

    assert result.files
    payloads = [load_yaml(path.read_text(encoding="utf-8")) for path in result.files]
    assert any(
        item["proposed_ko"].get("predicate") == "DEFINES_METRIC"
        and item["proposed_ko"].get("object") == "Active Subscribers"
        for item in payloads
    )
    assert any(
        item["proposed_ko"].get("relationship_type") == "DERIVED_FROM_QUERY_ANCHOR"
        and item["proposed_ko"].get("to_ko_id") == "entity-neptune_subscription-dbo-subscriptions"
        for item in payloads
    )
