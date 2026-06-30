from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from oba.yaml_utils import load_yaml


KO_TYPES = ("entity", "claim", "relationship", "evidence", "inference")


@dataclass(frozen=True)
class Violation:
    code: str
    path: str
    message: str


@dataclass(frozen=True)
class VerificationReport:
    brain_path: Path
    level: str
    violations: list[Violation]

    @property
    def passed(self) -> bool:
        return not self.violations


@dataclass(frozen=True)
class LayoutSpec:
    name: str
    governance_dir: str
    index_dir: str
    workspace_dir: str
    root_files: tuple[str, ...]
    required_files: tuple[str, ...]
    required_dirs: tuple[str, ...]


LEGACY_LAYOUT = LayoutSpec(
    name="legacy",
    governance_dir="_governance",
    index_dir="_index",
    workspace_dir="_workspace",
    root_files=("brain.manifest.yaml", "brain.index.yaml", "BRAIN.md"),
    required_files=(
        "_governance/authority-registry.yaml",
        "_governance/domain-registry.yaml",
        "_governance/agent-registry.yaml",
        "_governance/oba-manifest.md",
        "_governance/health-log.md",
        "_raw/sources.index.yaml",
        "_index/ko-by-type.yaml",
        "_index/ko-by-domain.yaml",
        "_index/ko-by-status.yaml",
        "_index/relationship-graph.yaml",
        "_index/search-hints.yaml",
        "_extensions/extensions.manifest.yaml",
    ),
    required_dirs=(
        "_governance",
        "_raw",
        "_index",
        "_imported",
        "_extensions",
        "_workspace",
        "_workspace/_pending",
        "_workspace/_rejected",
        "_workspace/_deferred",
    ),
)


DOT_LAYOUT = LayoutSpec(
    name="dot",
    governance_dir=".governance",
    index_dir=".index",
    workspace_dir=".workspace",
    root_files=("brain.manifest.yaml",),
    required_files=(
        ".governance/authority-registry.yaml",
        ".governance/domain-registry.yaml",
        ".governance/agent-registry.yaml",
        ".governance/health-log.md",
        ".governance/steward.yaml",
        ".index/claim-index.yaml",
        ".index/entity-index.yaml",
        ".index/evidence-index.yaml",
        ".index/inference-index.yaml",
        ".index/relationship-index.yaml",
        ".index/search-index.yaml",
    ),
    required_dirs=(
        ".governance",
        ".index",
        ".ko",
        ".workspace",
        ".workspace/_pending",
        ".workspace/_approved",
        ".workspace/_rejected",
        ".workspace/_deferred",
        "entities",
    ),
)


def verify_fast(root: Path) -> VerificationReport:
    violations: list[Violation] = []

    if not root.exists():
        violations.append(Violation("BRAIN_NOT_FOUND", str(root), "Brain path does not exist"))
        return VerificationReport(brain_path=root, level="fast", violations=violations)

    layout = _detect_layout(root)

    for relpath in layout.root_files + layout.required_files:
        if not (root / relpath).exists():
            violations.append(Violation("MISSING_PATH", relpath, "Required path is missing"))

    for relpath in layout.required_dirs:
        if not (root / relpath).exists():
            violations.append(Violation("MISSING_PATH", relpath, "Required path is missing"))

    manifest_path = root / "brain.manifest.yaml"
    manifest = _load_yaml(manifest_path, violations) if manifest_path.exists() else None
    domains = _extract_domains(manifest, manifest_path, violations)

    registry_path = root / layout.governance_dir / "domain-registry.yaml"
    registry = _load_yaml(registry_path, violations) if registry_path.exists() else None
    registry_domains = _extract_registry_domains(registry, registry_path, violations)

    if domains and registry_domains and set(domains) != set(registry_domains):
        violations.append(
            Violation(
                "DOMAIN_MISMATCH",
                f"{layout.governance_dir}/domain-registry.yaml",
                "brain.manifest.yaml domains do not match domain-registry.yaml domains",
            )
        )

    for domain in domains:
        _verify_domain(root, domain, layout, manifest, violations)

    _verify_domain_stewards(root, domains, layout, violations)

    for path in root.rglob("*.cko.yaml"):
        if layout.workspace_dir not in path.parts:
            violations.append(
                Violation(
                    "CKO_OUTSIDE_WORKSPACE",
                    _safe_relative(path, root),
                    f"Candidate KO file exists outside {layout.workspace_dir}",
                )
            )

    for path in root.rglob("*.ko.yaml"):
        if layout.workspace_dir in path.parts:
            violations.append(
                Violation(
                    "KO_INSIDE_WORKSPACE",
                    _safe_relative(path, root),
                    f"Committed KO file exists inside {layout.workspace_dir}",
                )
            )

    for path in root.rglob("*.yaml"):
        if layout.workspace_dir in path.parts and path.name.startswith("cko-") and not path.name.endswith(".cko.yaml"):
            violations.append(
                Violation(
                    "BAD_CKO_EXTENSION",
                    _safe_relative(path, root),
                    "Workspace candidate file must end with .cko.yaml",
                )
            )

    return VerificationReport(brain_path=root, level="fast", violations=violations)


def _detect_layout(root: Path) -> LayoutSpec:
    if (root / ".governance").exists() or (root / ".workspace").exists() or (root / ".ko").exists():
        return DOT_LAYOUT
    return LEGACY_LAYOUT


def _verify_domain(
    root: Path,
    domain: str,
    layout: LayoutSpec,
    manifest: dict | list | None,
    violations: list[Violation],
) -> None:
    if layout is LEGACY_LAYOUT:
        domain_dir = root / domain
        if not domain_dir.exists():
            violations.append(Violation("MISSING_DOMAIN_DIR", domain, "Registered domain directory is missing"))
            return
        for relpath in [f"{domain}/domain.manifest.yaml", f"{domain}/domain.glossary.yaml"]:
            if not (root / relpath).exists():
                violations.append(Violation("MISSING_PATH", relpath, "Required domain file is missing"))
        for ko_type in KO_TYPES:
            expected = root / domain / ko_type
            if not expected.exists():
                violations.append(Violation("MISSING_PATH", str(expected.relative_to(root)), "Required KO type directory is missing"))
        return

    ko_dir = root / ".ko" / domain
    entity_dir = _dot_layout_entity_dir(root, domain, manifest)
    if not ko_dir.exists() and entity_dir is None:
        violations.append(Violation("MISSING_DOMAIN_DIR", domain, "Registered domain has neither .ko nor entities storage"))


def _dot_layout_entity_dir(root: Path, domain: str, manifest: dict | list | None) -> Path | None:
    candidates = [root / "entities" / domain]
    if isinstance(manifest, dict):
        storage = manifest.get("entity_storage")
        if isinstance(storage, str):
            if "{" in storage and "}" in storage:
                prefix, _, rest = storage.partition("{")
                values, _, suffix = rest.partition("}")
                for raw_value in values.split(","):
                    value = raw_value.strip()
                    if value and value == domain:
                        candidates.append(root / prefix / value / suffix)
            else:
                candidates.append(root / storage.replace("{domain}", domain))
    for candidate in candidates:
        normalized = Path(str(candidate).rstrip("/"))
        if normalized.exists():
            return normalized
    return None


def _verify_domain_stewards(root: Path, domains: list[str], layout: LayoutSpec, violations: list[Violation]) -> None:
    if layout is LEGACY_LAYOUT:
        for domain in domains:
            steward = root / layout.governance_dir / "stewards" / f"{domain}.steward.yaml"
            if not steward.exists():
                violations.append(Violation("MISSING_PATH", str(steward.relative_to(root)), "Missing domain steward file"))
        return

    steward_path = root / layout.governance_dir / "steward.yaml"
    steward_doc = _load_yaml(steward_path, violations) if steward_path.exists() else None
    if not isinstance(steward_doc, dict):
        violations.append(Violation("INVALID_STEWARD_REGISTRY", f"{layout.governance_dir}/steward.yaml", "Steward registry must be a mapping"))
        return
    domain_stewards = steward_doc.get("domain_stewards")
    if not isinstance(domain_stewards, dict):
        violations.append(Violation("INVALID_STEWARD_REGISTRY", f"{layout.governance_dir}/steward.yaml", "domain_stewards must be a mapping"))
        return
    for domain in domains:
        if domain not in domain_stewards:
            violations.append(Violation("MISSING_DOMAIN_STEWARD", f"{layout.governance_dir}/steward.yaml", f"Missing steward entry for domain '{domain}'"))


def _load_yaml(path: Path, violations: list[Violation]) -> dict | list | None:
    try:
        data = load_yaml(path.read_text(encoding="utf-8"))
    except Exception as exc:
        violations.append(Violation("INVALID_YAML", str(path), f"Failed to parse YAML: {exc}"))
        return None
    return data


def _extract_domains(manifest: object, path: Path, violations: list[Violation]) -> list[str]:
    if not isinstance(manifest, dict):
        violations.append(Violation("INVALID_MANIFEST", "brain.manifest.yaml", "Manifest must be a mapping"))
        return []
    domains = manifest.get("domains")
    if not isinstance(domains, list) or not all(isinstance(item, str) and item for item in domains):
        violations.append(Violation("INVALID_MANIFEST", "brain.manifest.yaml", "Manifest domains must be a non-empty list of strings"))
        return []
    return domains


def _extract_registry_domains(registry: object, path: Path, violations: list[Violation]) -> list[str]:
    if not isinstance(registry, dict):
        violations.append(Violation("INVALID_DOMAIN_REGISTRY", str(path.relative_to(path.parent.parent)), "Domain registry must be a mapping"))
        return []
    domains = registry.get("domains")
    if isinstance(domains, list):
        extracted: list[str] = []
        for item in domains:
            if isinstance(item, dict) and isinstance(item.get("slug"), str) and item["slug"]:
                extracted.append(item["slug"])
            else:
                violations.append(Violation("INVALID_DOMAIN_REGISTRY", str(path.relative_to(path.parent.parent)), "Each domain registry entry must contain a non-empty slug"))
                return []
        return extracted
    if isinstance(domains, dict):
        extracted = []
        for slug, metadata in domains.items():
            if not isinstance(slug, str) or not slug or not isinstance(metadata, dict):
                violations.append(Violation("INVALID_DOMAIN_REGISTRY", str(path.relative_to(path.parent.parent)), "Each domain registry mapping entry must use a non-empty slug key and mapping value"))
                return []
            extracted.append(slug)
        return extracted
    violations.append(Violation("INVALID_DOMAIN_REGISTRY", str(path.relative_to(path.parent.parent)), "Domain registry must contain a domains list or mapping"))
    return []


def _safe_relative(path: Path, root: Path) -> str:
    try:
        return str(path.relative_to(root))
    except ValueError:
        return str(path)
