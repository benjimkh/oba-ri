from __future__ import annotations

from dataclasses import asdict
from hashlib import sha1
from typing import Iterable

from .models import (
    BusinessRuleFinding,
    CandidateKO,
    ContractFinding,
    DatabaseInventory,
    EnumFinding,
    RelationshipFinding,
    utc_now_iso,
)


class CandidateKOGenerator:
    def __init__(self, extractor_name: str = "database-knowledge-extractor") -> None:
        self._extractor_name = extractor_name

    def build(
        self,
        inventory: DatabaseInventory,
        enums: Iterable[EnumFinding],
        relationships: Iterable[RelationshipFinding],
        contracts: Iterable[ContractFinding],
        business_rules: Iterable[BusinessRuleFinding],
        batch_id: str,
    ) -> list[CandidateKO]:
        candidates: list[CandidateKO] = []
        candidates.extend(self._entity_candidates(inventory, batch_id))
        candidates.extend(self._enum_candidates(enums, batch_id))
        candidates.extend(self._relationship_candidates(relationships, batch_id))
        candidates.extend(self._contract_candidates(contracts, batch_id))
        candidates.extend(self._business_rule_candidates(business_rules, batch_id))
        return candidates

    def _entity_candidates(self, inventory: DatabaseInventory, batch_id: str) -> list[CandidateKO]:
        candidates: list[CandidateKO] = []
        created_at = utc_now_iso()
        for table in inventory.tables:
            candidate_id = self._candidate_id(batch_id, f"{inventory.database}:{table.schema}.{table.name}:entity")
            ko_id = f"entity-{inventory.database.lower()}-{table.schema.lower()}-{table.name.lower()}"
            description = (
                f"Database table {table.schema}.{table.name} in {inventory.database}. "
                f"Contains {len(table.columns)} columns and {table.row_count if table.row_count is not None else 'unknown'} rows."
            )
            payload = {
                "candidate_id": candidate_id,
                "status": "pending",
                "batch_id": batch_id,
                "created_at": created_at,
                "proposed_ko": {
                    "ko_id": ko_id,
                    "ko_type": "entity",
                    "domain": "technology",
                    "name": f"{inventory.database}.{table.schema}.{table.name}",
                    "entity_type": "database-table",
                    "description": description,
                    "attributes": {
                        "database": inventory.database,
                        "schema": table.schema,
                        "table": table.name,
                        "row_count": table.row_count,
                        "column_count": len(table.columns),
                    },
                    "owner": "TBD",
                    "steward": "TBD",
                    "trust": {
                        "authority": 0.9,
                        "evidence": 0.98,
                        "freshness": 1.0,
                        "consistency": 1.0,
                        "composite": 0.96,
                    },
                },
                "extraction": {
                    "source_ref": f"sqlserver://{inventory.server}/{inventory.database}",
                    "extracted_by": self._extractor_name,
                    "extracted_at": created_at,
                    "rationale": "Direct SQL Server schema introspection.",
                    "transcript_ref": None,
                },
                "evidence": [
                    f"database://{inventory.server}/{inventory.database}/{table.schema}.{table.name}",
                ],
                "similar_kos": [],
                "duplicate_probability": 0.0,
                "merge_candidate": None,
                "split_suggestion": None,
                "steward": {
                    "action": "pending",
                    "notes": None,
                    "reviewed_by": None,
                    "reviewed_at": None,
                    "edit_applied": False,
                },
            }
            candidates.append(CandidateKO(candidate_id=candidate_id, batch_id=batch_id, created_at=created_at, payload=payload))
        return candidates

    def _enum_candidates(self, enums: Iterable[EnumFinding], batch_id: str) -> list[CandidateKO]:
        created_at = utc_now_iso()
        results: list[CandidateKO] = []
        for item in enums:
            candidate_id = self._candidate_id(batch_id, f"{item.database}:{item.schema}.{item.table}.{item.column}:enum")
            payload = {
                "candidate_id": candidate_id,
                "status": "pending",
                "batch_id": batch_id,
                "created_at": created_at,
                "proposed_ko": {
                    "ko_id": f"claim-{item.database.lower()}-{item.schema.lower()}-{item.table.lower()}-{item.column.lower()}-enum",
                    "ko_type": "claim",
                    "domain": "operations",
                    "subject_ko_id": f"entity-{item.database.lower()}-{item.schema.lower()}-{item.table.lower()}",
                    "predicate": "USES_ENUM_CONTRACT",
                    "object": item.column,
                    "statement": (
                        f"{item.schema}.{item.table}.{item.column} behaves as a {item.strategy} "
                        f"with observed values {[value.raw_value for value in item.allowed_values]}."
                    ),
                    "confidence": round(item.confidence, 2),
                    "owner": "TBD",
                    "steward": "TBD",
                    "trust": {
                        "authority": 0.85,
                        "evidence": item.confidence,
                        "freshness": 1.0,
                        "consistency": 0.95,
                        "composite": round(item.confidence, 2),
                    },
                },
                "extraction": {
                    "source_ref": f"sqlserver://{item.database}/{item.schema}.{item.table}",
                    "extracted_by": self._extractor_name,
                    "extracted_at": created_at,
                    "rationale": item.business_meaning,
                    "transcript_ref": None,
                },
                "evidence": item.evidence,
                "similar_kos": [],
                "duplicate_probability": 0.1,
                "merge_candidate": None,
                "split_suggestion": None,
                "steward": {"action": "pending", "notes": None, "reviewed_by": None, "reviewed_at": None, "edit_applied": False},
            }
            results.append(CandidateKO(candidate_id, batch_id, created_at, payload))
        return results

    def _relationship_candidates(self, relationships: Iterable[RelationshipFinding], batch_id: str) -> list[CandidateKO]:
        created_at = utc_now_iso()
        results: list[CandidateKO] = []
        for item in relationships:
            candidate_id = self._candidate_id(batch_id, f"{item.database}:{item.from_object}:{item.relationship_type}:{item.to_object}")
            payload = {
                "candidate_id": candidate_id,
                "status": "pending",
                "batch_id": batch_id,
                "created_at": created_at,
                "proposed_ko": {
                    "ko_id": f"rel-{item.database.lower()}-{self._slug(item.from_object)}-{self._slug(item.to_object)}",
                    "ko_type": "relationship",
                    "domain": "technology",
                    "from_ko_id": f"entity-{item.database.lower()}-{self._slug(item.from_object.rsplit('.', 1)[0])}",
                    "relationship_type": item.relationship_type,
                    "to_ko_id": f"entity-{item.database.lower()}-{self._slug(item.to_object.rsplit('.', 1)[0])}",
                    "description": item.description,
                    "owner": "TBD",
                    "steward": "TBD",
                    "trust": {
                        "authority": 0.9,
                        "evidence": item.confidence,
                        "freshness": 1.0,
                        "consistency": 1.0,
                        "composite": round(item.confidence, 2),
                    },
                },
                "extraction": {
                    "source_ref": f"sqlserver://{item.database}",
                    "extracted_by": self._extractor_name,
                    "extracted_at": created_at,
                    "rationale": item.description,
                    "transcript_ref": None,
                },
                "evidence": item.evidence,
                "similar_kos": [],
                "duplicate_probability": 0.05,
                "merge_candidate": None,
                "split_suggestion": None,
                "steward": {"action": "pending", "notes": None, "reviewed_by": None, "reviewed_at": None, "edit_applied": False},
            }
            results.append(CandidateKO(candidate_id, batch_id, created_at, payload))
        return results

    def _contract_candidates(self, contracts: Iterable[ContractFinding], batch_id: str) -> list[CandidateKO]:
        created_at = utc_now_iso()
        results: list[CandidateKO] = []
        for item in contracts:
            candidate_id = self._candidate_id(batch_id, f"{item.database}:{item.subject}:{item.contract_type}")
            payload = {
                "candidate_id": candidate_id,
                "status": "pending",
                "batch_id": batch_id,
                "created_at": created_at,
                "proposed_ko": {
                    "ko_id": f"claim-{item.database.lower()}-{self._slug(item.subject)}-{item.contract_type}",
                    "ko_type": "claim",
                    "domain": "operations",
                    "subject_ko_id": f"entity-{item.database.lower()}-{self._slug(item.subject.split('.', 1)[0] if '.' not in item.subject else item.subject.rsplit('.', 1)[0])}",
                    "predicate": "USES_CONTRACT",
                    "object": item.contract_type,
                    "statement": item.statement,
                    "confidence": round(item.confidence, 2),
                    "owner": "TBD",
                    "steward": "TBD",
                    "trust": {
                        "authority": 0.85,
                        "evidence": item.confidence,
                        "freshness": 1.0,
                        "consistency": 0.95,
                        "composite": round(item.confidence, 2),
                    },
                },
                "extraction": {
                    "source_ref": f"sqlserver://{item.database}",
                    "extracted_by": self._extractor_name,
                    "extracted_at": created_at,
                    "rationale": item.statement,
                    "transcript_ref": None,
                },
                "evidence": item.evidence,
                "similar_kos": [],
                "duplicate_probability": 0.05,
                "merge_candidate": None,
                "split_suggestion": None,
                "steward": {"action": "pending", "notes": None, "reviewed_by": None, "reviewed_at": None, "edit_applied": False},
            }
            results.append(CandidateKO(candidate_id, batch_id, created_at, payload))
        return results

    def _business_rule_candidates(self, rules: Iterable[BusinessRuleFinding], batch_id: str) -> list[CandidateKO]:
        created_at = utc_now_iso()
        results: list[CandidateKO] = []
        for item in rules:
            candidate_id = self._candidate_id(batch_id, f"{item.database}:{item.subject}:{item.rule_type}")
            payload = {
                "candidate_id": candidate_id,
                "status": "pending",
                "batch_id": batch_id,
                "created_at": created_at,
                "proposed_ko": {
                    "ko_id": f"claim-{item.database.lower()}-{self._slug(item.subject)}-{item.rule_type}",
                    "ko_type": "claim",
                    "domain": "operations",
                    "subject_ko_id": f"entity-{item.database.lower()}-{self._slug(item.subject.split('.', 1)[0] if '.' not in item.subject else item.subject.rsplit('.', 1)[0])}",
                    "predicate": "ENFORCES_BUSINESS_RULE",
                    "object": item.rule_type,
                    "statement": item.statement,
                    "confidence": round(item.confidence, 2),
                    "owner": "TBD",
                    "steward": "TBD",
                    "trust": {
                        "authority": 0.85,
                        "evidence": item.confidence,
                        "freshness": 1.0,
                        "consistency": 0.95,
                        "composite": round(item.confidence, 2),
                    },
                },
                "extraction": {
                    "source_ref": f"sqlserver://{item.database}",
                    "extracted_by": self._extractor_name,
                    "extracted_at": created_at,
                    "rationale": item.why_it_exists,
                    "transcript_ref": None,
                },
                "evidence": item.evidence,
                "similar_kos": [],
                "duplicate_probability": 0.05,
                "merge_candidate": None,
                "split_suggestion": None,
                "steward": {"action": "pending", "notes": None, "reviewed_by": None, "reviewed_at": None, "edit_applied": False},
            }
            results.append(CandidateKO(candidate_id, batch_id, created_at, payload))
        return results

    def _candidate_id(self, batch_id: str, seed: str) -> str:
        digest = sha1(seed.encode("utf-8")).hexdigest()[:12]
        return f"cko-{batch_id}-{digest}"

    def _slug(self, value: str) -> str:
        slug = "".join(ch.lower() if ch.isalnum() else "-" for ch in value).strip("-")
        while "--" in slug:
            slug = slug.replace("--", "-")
        return slug

