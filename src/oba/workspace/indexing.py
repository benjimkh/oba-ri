from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from oba.yaml_utils import dump_yaml, load_yaml


@dataclass(frozen=True)
class BrainIndexes:
    entity_index: Path
    claim_index: Path
    relationship_index: Path
    evidence_index: Path
    inference_index: Path
    search_index: Path


class FilmnetIndexWriter:
    def __init__(self, brain_root: Path) -> None:
        self._brain_root = brain_root
        self._index_root = brain_root / ".index"

    def rebuild(self) -> BrainIndexes:
        self._index_root.mkdir(parents=True, exist_ok=True)
        entity_entries = self._entity_entries()
        claim_entries = self._ko_entries("claim")
        relationship_entries = self._ko_entries("relationship")
        evidence_entries = self._ko_entries("evidence")
        inference_entries = self._ko_entries("inference")
        search_entries = self._search_entries(entity_entries, claim_entries, relationship_entries)

        paths = BrainIndexes(
            entity_index=self._write_index("entity-index.yaml", "entity", entity_entries),
            claim_index=self._write_index("claim-index.yaml", "claim", claim_entries),
            relationship_index=self._write_index("relationship-index.yaml", "relationship", relationship_entries),
            evidence_index=self._write_index("evidence-index.yaml", "evidence", evidence_entries),
            inference_index=self._write_index("inference-index.yaml", "inference", inference_entries),
            search_index=self._write_index("search-index.yaml", "search", search_entries),
        )
        return paths

    def _write_index(self, filename: str, ko_type: str, entries: list[dict[str, Any]]) -> Path:
        path = self._index_root / filename
        path.write_text(
            dump_yaml(
                {
                    "version": "1.0",
                    "last_updated": _today_iso(),
                    "ko_type": ko_type,
                    "count": len(entries),
                    "entries": entries,
                }
            ),
            encoding="utf-8",
        )
        return path

    def _entity_entries(self) -> list[dict[str, Any]]:
        entries: list[dict[str, Any]] = []
        entities_root = self._brain_root / "entities"
        if not entities_root.exists():
            return entries

        for path in sorted(entities_root.rglob("*.md")):
            data = _read_frontmatter(path)
            if not data:
                continue
            entries.append(
                {
                    "ko_id": data.get("ko_id"),
                    "domain": data.get("domain"),
                    "name": data.get("name"),
                    "entity_type": data.get("entity_type"),
                    "status": data.get("status"),
                }
            )
        return [entry for entry in entries if entry.get("ko_id")]

    def _ko_entries(self, ko_type: str) -> list[dict[str, Any]]:
        entries: list[dict[str, Any]] = []
        ko_root = self._brain_root / ".ko"
        if not ko_root.exists():
            return entries

        for path in sorted(ko_root.glob(f"*/{ko_type}/*.ko.yaml")):
            data = load_yaml(path.read_text(encoding="utf-8"))
            if ko_type == "claim":
                entries.append(
                    {
                        "ko_id": data.get("ko_id") or data.get("id"),
                        "domain": data.get("domain"),
                        "subject": data.get("subject_ko_id"),
                        "predicate": data.get("predicate"),
                        "status": data.get("status"),
                    }
                )
            elif ko_type == "relationship":
                entries.append(
                    {
                        "ko_id": data.get("ko_id"),
                        "domain": data.get("domain"),
                        "from": data.get("from_ko_id"),
                        "type": data.get("relationship_type"),
                        "to": data.get("to_ko_id"),
                        "status": data.get("status"),
                    }
                )
            else:
                entries.append(
                    {
                        "ko_id": data.get("ko_id"),
                        "domain": data.get("domain"),
                        "status": data.get("status"),
                    }
                )
        return [entry for entry in entries if entry.get("ko_id")]

    def _search_entries(
        self,
        entity_entries: list[dict[str, Any]],
        claim_entries: list[dict[str, Any]],
        relationship_entries: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        entries: list[dict[str, Any]] = []
        for item in entity_entries:
            entries.append(
                {
                    "ko_id": item["ko_id"],
                    "kind": "entity",
                    "terms": [term for term in [item.get("name"), item.get("entity_type"), item.get("domain")] if term],
                }
            )
        for item in claim_entries:
            entries.append(
                {
                    "ko_id": item["ko_id"],
                    "kind": "claim",
                    "terms": [term for term in [item.get("predicate"), item.get("domain")] if term],
                }
            )
        for item in relationship_entries:
            entries.append(
                {
                    "ko_id": item["ko_id"],
                    "kind": "relationship",
                    "terms": [term for term in [item.get("type"), item.get("domain")] if term],
                }
            )
        return entries


def _read_frontmatter(path: Path) -> dict[str, Any] | None:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        return None
    _, _, remainder = text.partition("---\n")
    frontmatter, _, _ = remainder.partition("\n---")
    return load_yaml(frontmatter)


def _today_iso() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).date().isoformat()
