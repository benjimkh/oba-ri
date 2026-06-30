from __future__ import annotations

from pathlib import Path

from oba.oae.database.workspace_status_review import WorkspaceStatusSemanticReviewer
from oba.yaml_utils import dump_yaml


def _write_yaml(path: Path, payload: dict) -> None:
    path.write_text(dump_yaml(payload), encoding="utf-8")


def test_workspace_status_review_summarizes_value_meanings(tmp_path: Path) -> None:
    workspace_root = tmp_path / ".workspace"
    batch = workspace_root / "_pending" / "filmnet-status-semantics-v4-core"
    batch.mkdir(parents=True)

    _write_yaml(
        batch / "a.cko.yaml",
        {
            "proposed_ko": {
                "ko_id": "claim-a",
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
    _write_yaml(
        batch / "b.cko.yaml",
        {
            "proposed_ko": {
                "ko_id": "claim-b",
                "predicate": "COLUMN_VALUE_MEANS",
                "object": {"column": "Status", "value": 3, "meaning": "Unsubscribe"},
            },
            "semantic_context": {
                "database": "Neptune_Subscription",
                "schema": "dbo",
                "table": "Subscriptions",
                "column": "Status",
            },
        },
    )
    _write_yaml(
        batch / "c.cko.yaml",
        {
            "proposed_ko": {
                "ko_id": "rel-c",
                "relationship_type": "SEMANTICALLY_ALIGNS_WITH_ENUM",
            }
        },
    )

    review = WorkspaceStatusSemanticReviewer(workspace_root).review()

    assert review.batch_id == "filmnet-status-semantics-v4-core"
    assert review.total_candidates == 2
    assert review.total_alignment_edges == 1
    assert review.entries[0].meanings == ["Active"]
    markdown = review.to_markdown()
    assert "Status Semantic Review" in markdown
    assert "Unsubscribe" in markdown
