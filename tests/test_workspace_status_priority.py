from __future__ import annotations

from pathlib import Path

from oba.oae.database.workspace_status_priority import WorkspaceStatusPriorityReviewer
from oba.yaml_utils import dump_yaml


def _write_yaml(path: Path, payload: dict) -> None:
    path.write_text(dump_yaml(payload), encoding="utf-8")


def test_workspace_status_priority_ranks_core_bi_statuses_first(tmp_path: Path) -> None:
    workspace_root = tmp_path / ".workspace"
    batch = workspace_root / "_pending" / "filmnet-status-semantics-v4-core"
    batch.mkdir(parents=True)

    _write_yaml(
        batch / "subs.cko.yaml",
        {
            "proposed_ko": {
                "ko_id": "claim-subs-active",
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
        batch / "comments.cko.yaml",
        {
            "proposed_ko": {
                "ko_id": "claim-comments-failed",
                "predicate": "COLUMN_VALUE_MEANS",
                "object": {"column": "Status", "value": 3, "meaning": "Failed"},
            },
            "semantic_context": {
                "database": "Filmnet-Scrat",
                "schema": "dbo",
                "table": "Comments",
                "column": "Status",
            },
        },
    )

    review = WorkspaceStatusPriorityReviewer(workspace_root).review()

    assert review.prioritized_entries
    assert review.prioritized_entries[0].entry.table == "Subscriptions"
    assert review.prioritized_entries[0].priority_score > review.prioritized_entries[-1].priority_score
    markdown = review.to_markdown()
    assert "Priority Queue" in markdown
    assert "core subscriber-state table" in markdown
