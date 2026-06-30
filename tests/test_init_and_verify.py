from __future__ import annotations

from pathlib import Path

from oba.brain import initialize_brain
from oba.verify import verify_fast
from oba.yaml_utils import dump_yaml


def test_initialize_brain_creates_fast_valid_structure(tmp_path: Path) -> None:
    root = tmp_path / "acme-brain"
    initialize_brain(root, "acme-brain", ["company", "people"])

    report = verify_fast(root)

    assert report.passed


def test_verify_fast_flags_bad_workspace_candidate_extension(tmp_path: Path) -> None:
    root = tmp_path / "acme-brain"
    initialize_brain(root, "acme-brain", ["company"])
    bad_candidate = root / "_workspace" / "_pending" / "batch-20260625-001" / "cko-20260625-001.yaml"
    bad_candidate.parent.mkdir(parents=True)
    bad_candidate.write_text("candidate_id: cko-20260625-001\n", encoding="utf-8")

    report = verify_fast(root)

    assert not report.passed
    assert any(v.code == "BAD_CKO_EXTENSION" for v in report.violations)


def test_verify_fast_supports_dot_layout_brain(tmp_path: Path) -> None:
    root = tmp_path / "filmnet-brain"
    (root / ".governance").mkdir(parents=True)
    (root / ".index").mkdir()
    (root / ".workspace" / "_pending").mkdir(parents=True)
    (root / ".workspace" / "_approved").mkdir()
    (root / ".workspace" / "_rejected").mkdir()
    (root / ".workspace" / "_deferred").mkdir()
    (root / ".ko" / "company" / "claim").mkdir(parents=True)
    (root / ".ko" / "external" / "claim").mkdir(parents=True)
    (root / "entities" / "company").mkdir(parents=True)

    (root / "brain.manifest.yaml").write_text(
        dump_yaml(
            {
                "brain_id": "filmnet-brain#test",
                "domains": ["company", "external"],
                "entity_storage": "entities/{company}/",
            }
        ),
        encoding="utf-8",
    )
    (root / ".governance" / "authority-registry.yaml").write_text(dump_yaml({"roles": []}), encoding="utf-8")
    (root / ".governance" / "agent-registry.yaml").write_text(dump_yaml({"agents": []}), encoding="utf-8")
    (root / ".governance" / "domain-registry.yaml").write_text(
        dump_yaml(
            {
                "domains": {
                    "company": {"description": "Company"},
                    "external": {"description": "External"},
                }
            }
        ),
        encoding="utf-8",
    )
    (root / ".governance" / "health-log.md").write_text("# Health\n", encoding="utf-8")
    (root / ".governance" / "steward.yaml").write_text(
        dump_yaml(
            {
                "domain_stewards": {
                    "company": {"steward": "Test"},
                    "external": {"steward": "Test"},
                }
            }
        ),
        encoding="utf-8",
    )
    for filename in [
        "claim-index.yaml",
        "entity-index.yaml",
        "evidence-index.yaml",
        "inference-index.yaml",
        "relationship-index.yaml",
        "search-index.yaml",
    ]:
        (root / ".index" / filename).write_text(dump_yaml({}), encoding="utf-8")

    report = verify_fast(root)

    assert report.passed


def test_verify_fast_flags_missing_dot_layout_domain_steward(tmp_path: Path) -> None:
    root = tmp_path / "filmnet-brain"
    (root / ".governance").mkdir(parents=True)
    (root / ".index").mkdir()
    (root / ".workspace" / "_pending").mkdir(parents=True)
    (root / ".workspace" / "_approved").mkdir()
    (root / ".workspace" / "_rejected").mkdir()
    (root / ".workspace" / "_deferred").mkdir()
    (root / ".ko" / "company" / "claim").mkdir(parents=True)
    (root / "entities" / "company").mkdir(parents=True)

    (root / "brain.manifest.yaml").write_text(dump_yaml({"brain_id": "filmnet-brain#test", "domains": ["company"]}), encoding="utf-8")
    (root / ".governance" / "authority-registry.yaml").write_text(dump_yaml({"roles": []}), encoding="utf-8")
    (root / ".governance" / "agent-registry.yaml").write_text(dump_yaml({"agents": []}), encoding="utf-8")
    (root / ".governance" / "domain-registry.yaml").write_text(
        dump_yaml({"domains": {"company": {"description": "Company"}}}),
        encoding="utf-8",
    )
    (root / ".governance" / "health-log.md").write_text("# Health\n", encoding="utf-8")
    (root / ".governance" / "steward.yaml").write_text(dump_yaml({"domain_stewards": {}}), encoding="utf-8")
    for filename in [
        "claim-index.yaml",
        "entity-index.yaml",
        "evidence-index.yaml",
        "inference-index.yaml",
        "relationship-index.yaml",
        "search-index.yaml",
    ]:
        (root / ".index" / filename).write_text(dump_yaml({}), encoding="utf-8")

    report = verify_fast(root)

    assert not report.passed
    assert any(v.code == "MISSING_DOMAIN_STEWARD" for v in report.violations)
