from __future__ import annotations

import re
from dataclasses import dataclass
from hashlib import sha1
from pathlib import Path

from oba.yaml_utils import load_yaml

from ..database.models import CandidateKO, utc_now_iso
from ..database.workspace import WorkspacePublishResult, WorkspacePublisher


DATABASE_PATTERN = re.compile(
    r"\b("
    r"Neptune_[A-Za-z0-9_]+|"
    r"Filmnet[-_][A-Za-z0-9_]+|"
    r"Watchstat|AdminPanelDb|GateKeeper|IPLocator|MediaDiagnostics"
    r")\b"
)
ENDPOINT_PATTERN = re.compile(r"\b(GET|POST|PUT|PATCH|DELETE)\s+(/[A-Za-z0-9_\-{}:/\.]+)")


@dataclass(frozen=True)
class DocumentedEntity:
    name: str
    description: str
    states: str | None


@dataclass(frozen=True)
class BusinessLogicDocument:
    path: Path
    title: str
    doc_type: str | None
    service_type: str | None
    purpose: str | None
    databases: list[str]
    endpoints: list[str]
    entities: list[DocumentedEntity]


class FilmnetBusinessLogicParser:
    def parse_many(self, paths: list[Path]) -> list[BusinessLogicDocument]:
        return [self.parse(path) for path in paths]

    def parse(self, path: Path) -> BusinessLogicDocument:
        text = path.read_text(encoding="utf-8")
        frontmatter = self._frontmatter(text)
        body = self._body(text)
        title = self._title(body) or path.stem
        service_type = self._service_type(body)
        purpose = self._section_text(body, "Purpose")
        entities = self._entities(body)
        databases = sorted(set(DATABASE_PATTERN.findall(body)))
        endpoints = sorted(set(f"{method} {route}" for method, route in ENDPOINT_PATTERN.findall(body)))
        return BusinessLogicDocument(
            path=path,
            title=title,
            doc_type=frontmatter.get("type") if isinstance(frontmatter, dict) else None,
            service_type=service_type,
            purpose=purpose,
            databases=databases,
            endpoints=endpoints,
            entities=entities,
        )

    def _frontmatter(self, text: str) -> dict[str, object]:
        if not text.startswith("---\n"):
            return {}
        parts = text.split("\n---\n", 1)
        if len(parts) != 2:
            return {}
        try:
            loaded = load_yaml(parts[0][4:])
            return loaded if isinstance(loaded, dict) else {}
        except Exception:
            return {}

    def _body(self, text: str) -> str:
        if not text.startswith("---\n"):
            return text
        parts = text.split("\n---\n", 1)
        return parts[1] if len(parts) == 2 else text

    def _title(self, body: str) -> str | None:
        for line in body.splitlines():
            if line.startswith("# "):
                return line[2:].strip()
        return None

    def _service_type(self, body: str) -> str | None:
        match = re.search(r"\*\*Service type:\*\*\s*(.+)", body)
        return match.group(1).strip() if match else None

    def _section_text(self, body: str, heading: str) -> str | None:
        pattern = re.compile(rf"^## {re.escape(heading)}\n(.*?)(?=^## |\Z)", re.MULTILINE | re.DOTALL)
        match = pattern.search(body)
        if not match:
            return None
        text = match.group(1).strip()
        first_paragraph = text.split("\n\n", 1)[0].strip()
        return re.sub(r"\s+", " ", first_paragraph) if first_paragraph else None

    def _entities(self, body: str) -> list[DocumentedEntity]:
        pattern = re.compile(r"^### (.+?)\n(.*?)(?=^### |^## |\Z)", re.MULTILINE | re.DOTALL)
        entities: list[DocumentedEntity] = []
        for match in pattern.finditer(body):
            name = match.group(1).strip()
            block = match.group(2).strip()
            states_match = re.search(r"\*\*States:\*\*\s*(.+)", block)
            description = block.split("\n\n", 1)[0].strip()
            entities.append(
                DocumentedEntity(
                    name=name,
                    description=re.sub(r"\s+", " ", description),
                    states=states_match.group(1).strip() if states_match else None,
                )
            )
        return entities


class FilmnetBusinessLogicCandidateGenerator:
    def __init__(self, extractor_name: str = "filmnet-business-logic-extractor") -> None:
        self._extractor_name = extractor_name

    def build(self, document: BusinessLogicDocument, batch_id: str) -> list[CandidateKO]:
        created_at = utc_now_iso()
        candidates: list[CandidateKO] = []
        service_slug = self._slug(document.title)
        service_ko_id = f"entity-filmnet-{service_slug}"

        candidates.append(
            CandidateKO(
                candidate_id=self._candidate_id(batch_id, f"{document.path}:service"),
                batch_id=batch_id,
                created_at=created_at,
                payload={
                    "candidate_id": self._candidate_id(batch_id, f"{document.path}:service"),
                    "status": "pending",
                    "batch_id": batch_id,
                    "created_at": created_at,
                    "proposed_ko": {
                        "ko_id": service_ko_id,
                        "ko_type": "entity",
                        "domain": "products",
                        "name": document.title,
                        "entity_type": "backend-service",
                        "description": document.purpose or document.service_type or "Filmnet backend service",
                        "attributes": {
                            "source_document": str(document.path),
                            "service_type": document.service_type,
                            "document_type": document.doc_type,
                            "database_count": len(document.databases),
                            "endpoint_count": len(document.endpoints),
                            "entity_count": len(document.entities),
                        },
                        "owner": "TBD",
                        "steward": "TBD",
                        "trust": {
                            "authority": 0.8,
                            "evidence": 0.9,
                            "freshness": 0.9,
                            "consistency": 0.9,
                            "composite": 0.87,
                        },
                    },
                    "extraction": self._extraction(document.path, created_at, "Business logic document service summary."),
                    "evidence": [str(document.path)],
                    "similar_kos": [],
                    "duplicate_probability": 0.15,
                    "merge_candidate": None,
                    "split_suggestion": None,
                    "steward": self._steward(),
                },
            )
        )

        for entity in document.entities:
            entity_slug = self._slug(entity.name)
            entity_ko_id = f"entity-filmnet-{service_slug}-{entity_slug}"
            entity_candidate_id = self._candidate_id(batch_id, f"{document.path}:{entity.name}:entity")
            candidates.append(
                CandidateKO(
                    candidate_id=entity_candidate_id,
                    batch_id=batch_id,
                    created_at=created_at,
                    payload={
                        "candidate_id": entity_candidate_id,
                        "status": "pending",
                        "batch_id": batch_id,
                        "created_at": created_at,
                        "proposed_ko": {
                            "ko_id": entity_ko_id,
                            "ko_type": "entity",
                            "domain": "products",
                            "name": entity.name,
                            "entity_type": "business-entity",
                            "description": entity.description,
                            "attributes": {
                                "service": document.title,
                                "source_document": str(document.path),
                            },
                            "owner": "TBD",
                            "steward": "TBD",
                            "trust": {
                                "authority": 0.75,
                                "evidence": 0.88,
                                "freshness": 0.9,
                                "consistency": 0.85,
                                "composite": 0.84,
                            },
                        },
                        "extraction": self._extraction(document.path, created_at, f"Documented entity in {document.title}."),
                        "evidence": [str(document.path)],
                        "similar_kos": [],
                        "duplicate_probability": 0.2,
                        "merge_candidate": None,
                        "split_suggestion": None,
                        "steward": self._steward(),
                    },
                )
            )
            if entity.states:
                state_candidate_id = self._candidate_id(batch_id, f"{document.path}:{entity.name}:states")
                candidates.append(
                    CandidateKO(
                        candidate_id=state_candidate_id,
                        batch_id=batch_id,
                        created_at=created_at,
                        payload={
                            "candidate_id": state_candidate_id,
                            "status": "pending",
                            "batch_id": batch_id,
                            "created_at": created_at,
                            "proposed_ko": {
                                "ko_id": f"claim-filmnet-{service_slug}-{entity_slug}-states",
                                "ko_type": "claim",
                                "domain": "operations",
                                "subject_ko_id": entity_ko_id,
                                "predicate": "HAS_LIFECYCLE",
                                "object": entity.states,
                                "statement": f"{entity.name} lifecycle: {entity.states}",
                                "confidence": 0.88,
                                "owner": "TBD",
                                "steward": "TBD",
                                "trust": {
                                    "authority": 0.75,
                                    "evidence": 0.9,
                                    "freshness": 0.9,
                                    "consistency": 0.85,
                                    "composite": 0.85,
                                },
                            },
                            "extraction": self._extraction(document.path, created_at, f"State machine documented for {entity.name}."),
                            "evidence": [str(document.path)],
                            "similar_kos": [],
                            "duplicate_probability": 0.1,
                            "merge_candidate": None,
                            "split_suggestion": None,
                            "steward": self._steward(),
                        },
                    )
                )

        for database in document.databases:
            database_candidate_id = self._candidate_id(batch_id, f"{document.path}:{database}:database")
            candidates.append(
                CandidateKO(
                    candidate_id=database_candidate_id,
                    batch_id=batch_id,
                    created_at=created_at,
                    payload={
                        "candidate_id": database_candidate_id,
                        "status": "pending",
                        "batch_id": batch_id,
                        "created_at": created_at,
                        "proposed_ko": {
                            "ko_id": f"claim-filmnet-{service_slug}-{self._slug(database)}-database-ownership",
                            "ko_type": "claim",
                            "domain": "technology",
                            "subject_ko_id": service_ko_id,
                            "predicate": "USES_DATABASE",
                            "object": database,
                            "statement": f"{document.title} uses database {database}.",
                            "confidence": 0.9,
                            "owner": "TBD",
                            "steward": "TBD",
                            "trust": {
                                "authority": 0.8,
                                "evidence": 0.92,
                                "freshness": 0.9,
                                "consistency": 0.9,
                                "composite": 0.89,
                            },
                        },
                        "extraction": self._extraction(document.path, created_at, f"Database reference found in {document.title}."),
                        "evidence": [str(document.path)],
                        "similar_kos": [],
                        "duplicate_probability": 0.08,
                        "merge_candidate": None,
                        "split_suggestion": None,
                        "steward": self._steward(),
                    },
                )
            )

        for endpoint in document.endpoints:
            endpoint_candidate_id = self._candidate_id(batch_id, f"{document.path}:{endpoint}:endpoint")
            candidates.append(
                CandidateKO(
                    candidate_id=endpoint_candidate_id,
                    batch_id=batch_id,
                    created_at=created_at,
                    payload={
                        "candidate_id": endpoint_candidate_id,
                        "status": "pending",
                        "batch_id": batch_id,
                        "created_at": created_at,
                        "proposed_ko": {
                            "ko_id": f"claim-filmnet-{service_slug}-{self._slug(endpoint)}-endpoint",
                            "ko_type": "claim",
                            "domain": "technology",
                            "subject_ko_id": service_ko_id,
                            "predicate": "EXPOSES_API_ENDPOINT",
                            "object": endpoint,
                            "statement": f"{document.title} exposes or depends on endpoint {endpoint}.",
                            "confidence": 0.82,
                            "owner": "TBD",
                            "steward": "TBD",
                            "trust": {
                                "authority": 0.75,
                                "evidence": 0.86,
                                "freshness": 0.9,
                                "consistency": 0.85,
                                "composite": 0.84,
                            },
                        },
                        "extraction": self._extraction(document.path, created_at, f"Endpoint reference found in {document.title}."),
                        "evidence": [str(document.path)],
                        "similar_kos": [],
                        "duplicate_probability": 0.12,
                        "merge_candidate": None,
                        "split_suggestion": None,
                        "steward": self._steward(),
                    },
                )
            )

        return candidates

    def _candidate_id(self, batch_id: str, seed: str) -> str:
        return f"cko-{batch_id}-{sha1(seed.encode('utf-8')).hexdigest()[:12]}"

    def _slug(self, value: str) -> str:
        slug = "".join(ch.lower() if ch.isalnum() else "-" for ch in value).strip("-")
        while "--" in slug:
            slug = slug.replace("--", "-")
        return slug

    def _extraction(self, path: Path, created_at: str, rationale: str) -> dict[str, object]:
        return {
            "source_ref": str(path),
            "extracted_by": self._extractor_name,
            "extracted_at": created_at,
            "rationale": rationale,
            "transcript_ref": None,
        }

    def _steward(self) -> dict[str, object]:
        return {
            "action": "pending",
            "notes": None,
            "reviewed_by": None,
            "reviewed_at": None,
            "edit_applied": False,
        }


class FilmnetBusinessLogicExtractor:
    def __init__(self, workspace_root: Path) -> None:
        self._parser = FilmnetBusinessLogicParser()
        self._generator = FilmnetBusinessLogicCandidateGenerator()
        self._publisher = WorkspacePublisher(workspace_root)

    def run(self, *, document_paths: list[Path], batch_id: str) -> WorkspacePublishResult:
        documents = self._parser.parse_many(document_paths)
        candidates: list[CandidateKO] = []
        for document in documents:
            candidates.extend(self._generator.build(document, batch_id=batch_id))
        return self._publisher.publish(batch_id=batch_id, candidates=candidates)

