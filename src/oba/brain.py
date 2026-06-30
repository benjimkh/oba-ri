from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from oba.yaml_utils import dump_yaml, load_yaml


DEFAULT_DOMAINS = [
    "company",
    "people",
    "products",
    "technology",
    "strategy",
    "operations",
    "risks",
]

KO_TYPES = ["entity", "claim", "relationship", "evidence", "inference"]


@dataclass(frozen=True)
class Brain:
    root: Path
    manifest: dict

    @classmethod
    def open(cls, root: Path) -> "Brain":
        manifest_path = root / "brain.manifest.yaml"
        manifest = load_yaml(manifest_path.read_text(encoding="utf-8")) or {}
        if not isinstance(manifest, dict):
            raise ValueError("brain.manifest.yaml must contain a mapping")
        return cls(root=root, manifest=manifest)


def render_manifest(brain_name: str, domains: list[str]) -> dict:
    slug = _slugify(brain_name)
    return {
        "brain_id": f"{slug}#{uuid4()}",
        "brain_version": "0.1.0",
        "oba_version": "1.0-patch1",
        "obs_version": "1.0",
        "name": brain_name,
        "domains": domains,
        "conformance_level": "core",
    }


def initialize_brain(root: Path, brain_name: str, domains: list[str]) -> None:
    root.mkdir(parents=True, exist_ok=False)

    _write_yaml(root / "brain.manifest.yaml", render_manifest(brain_name, domains))
    (root / "BRAIN.md").write_text(f"# {brain_name}\n", encoding="utf-8")
    _write_yaml(root / "brain.index.yaml", {"counts": {"total": 0}})
    (root / ".gitignore").write_text("__pycache__/\n*.pyc\n", encoding="utf-8")

    governance = root / "_governance"
    governance.mkdir()
    _write_yaml(governance / "authority-registry.yaml", {"roles": []})
    _write_yaml(governance / "domain-registry.yaml", {"domains": [{"slug": d} for d in domains]})
    _write_yaml(governance / "agent-registry.yaml", {"agents": []})
    (governance / "oba-manifest.md").write_text("# OBA Manifest\n", encoding="utf-8")
    (governance / "health-log.md").write_text("# Health Log\n", encoding="utf-8")
    steward_dir = governance / "stewards"
    steward_dir.mkdir()
    for domain in domains:
        _write_yaml(steward_dir / f"{domain}.steward.yaml", {"domain": domain, "steward": None})

    raw_dir = root / "_raw"
    raw_dir.mkdir()
    _write_yaml(raw_dir / "sources.index.yaml", {"sources": []})

    index_dir = root / "_index"
    index_dir.mkdir()
    for filename in [
        "ko-by-type.yaml",
        "ko-by-domain.yaml",
        "ko-by-status.yaml",
        "relationship-graph.yaml",
        "search-hints.yaml",
    ]:
        _write_yaml(index_dir / filename, {})

    (root / "_imported").mkdir()
    extensions = root / "_extensions"
    extensions.mkdir()
    _write_yaml(extensions / "extensions.manifest.yaml", {"extensions": []})

    workspace = root / "_workspace"
    workspace.mkdir()
    (workspace / "_pending").mkdir()
    (workspace / "_rejected").mkdir()
    (workspace / "_deferred").mkdir()

    for domain in domains:
        domain_dir = root / domain
        domain_dir.mkdir()
        _write_yaml(domain_dir / "domain.manifest.yaml", {"domain": domain})
        _write_yaml(domain_dir / "domain.glossary.yaml", {"terms": []})
        for ko_type in KO_TYPES:
            (domain_dir / ko_type).mkdir()


def _slugify(value: str) -> str:
    slug = "".join(ch.lower() if ch.isalnum() else "-" for ch in value).strip("-")
    while "--" in slug:
        slug = slug.replace("--", "-")
    return slug or "brain"


def _write_yaml(path: Path, payload: dict) -> None:
    path.write_text(dump_yaml(payload), encoding="utf-8")
