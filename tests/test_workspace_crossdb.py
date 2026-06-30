from __future__ import annotations

from pathlib import Path

from oba.oae.database.workspace_crossdb import WorkspaceCrossDatabaseExtractor
from oba.yaml_utils import dump_yaml, load_yaml


def _write_yaml(path: Path, payload: dict) -> None:
    path.write_text(dump_yaml(payload), encoding="utf-8")


def test_workspace_crossdb_publishes_equivalence_and_join_path_candidates(tmp_path: Path) -> None:
    workspace_root = tmp_path / ".workspace"
    semantic_batch = workspace_root / "_pending" / "filmnet-db-semantics-v1-core"
    semantic_batch.mkdir(parents=True)

    _write_yaml(
        semantic_batch / "scrat-content.cko.yaml",
        {
            "candidate_id": "a",
            "status": "pending",
            "batch_id": "filmnet-db-semantics-v1-core",
            "created_at": "2026-06-30T00:00:00Z",
            "proposed_ko": {
                "ko_id": "rel-a",
                "ko_type": "relationship",
                "domain": "products",
                "from_ko_id": "entity-filmnet-scrat-dbo-videocontents",
                "relationship_type": "MODELS_BUSINESS_ENTITY",
                "to_ko_id": "entity-filmnet-business-content-title",
                "description": "mapping",
            },
        },
    )
    _write_yaml(
        semantic_batch / "watchstat-content.cko.yaml",
        {
            "candidate_id": "b",
            "status": "pending",
            "batch_id": "filmnet-db-semantics-v1-core",
            "created_at": "2026-06-30T00:00:00Z",
            "proposed_ko": {
                "ko_id": "rel-b",
                "ko_type": "relationship",
                "domain": "products",
                "from_ko_id": "entity-watchstat-dbo-videocontents",
                "relationship_type": "MODELS_BUSINESS_ENTITY",
                "to_ko_id": "entity-filmnet-business-content-title",
                "description": "mapping",
            },
        },
    )

    result = WorkspaceCrossDatabaseExtractor(workspace_root).publish(batch_id="crossdb-batch")

    assert result.files
    payloads = [load_yaml(path.read_text(encoding="utf-8")) for path in result.files]
    assert any(item["proposed_ko"].get("relationship_type") == "CROSS_DATABASE_EQUIVALENT_OF" for item in payloads)
    assert any(item["proposed_ko"].get("predicate") == "USES_CROSS_DATABASE_JOIN_PATH" for item in payloads)
