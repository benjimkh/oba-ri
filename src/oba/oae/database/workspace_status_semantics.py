from __future__ import annotations

import re
from dataclasses import dataclass
from hashlib import sha1
from pathlib import Path
from typing import Any

from oba.yaml_utils import load_yaml

from .models import CandidateKO, utc_now_iso
from .workspace import WorkspacePublishResult, WorkspacePublisher


ENUM_VALUE_PATTERN = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)=(-?\d+)")
LIFECYCLE_VALUE_PATTERN = re.compile(r"([A-Za-z_][A-Za-z0-9_]+)\s*/\s*(-?\d+)")
DB_EVIDENCE_PATTERN = re.compile(r"database://[^/]+/([^/]+)/([^.]+)\.([^#]+)#(.+)")
COMMON_TABLE_SUFFIXES = (
    "entity",
    "entities",
    "data",
    "datas",
    "model",
    "models",
    "tbl",
    "table",
)


@dataclass(frozen=True)
class DatabaseEnumContract:
    ko_id: str
    subject_ko_id: str
    database: str
    schema: str
    table: str
    column: str
    observed_values: list[str]
    evidence: list[str]
    source_batch: str


@dataclass(frozen=True)
class CodeEnumDefinition:
    ko_id: str
    enum_name: str
    values: dict[str, str]
    evidence: list[str]
    source_batch: str


@dataclass(frozen=True)
class LifecycleDefinition:
    ko_id: str
    subject_ko_id: str
    values: dict[str, str]
    evidence: list[str]
    source_batch: str


class WorkspaceStatusSemanticExtractor:
    """Resolves database status columns to semantic meanings using workspace evidence."""

    def __init__(self, workspace_root: Path) -> None:
        self._workspace_root = workspace_root
        self._publisher = WorkspacePublisher(workspace_root)

    def publish(self, *, batch_id: str) -> WorkspacePublishResult:
        db_contracts = self._load_database_enum_contracts()
        code_enums = self._load_code_enums()
        lifecycle_definitions = self._load_lifecycles()

        candidates: list[CandidateKO] = []
        created_at = utc_now_iso()
        for contract in db_contracts:
            match = self._best_code_enum_match(contract, code_enums)
            lifecycle = self._best_lifecycle_match(contract, lifecycle_definitions)
            merged_values = self._merge_value_maps(
                match.values if match else {},
                lifecycle.values if lifecycle else {},
            )
            if not merged_values:
                continue

            evidence = list(contract.evidence)
            rationale_parts = [
                f"Resolved semantic meanings for {contract.schema}.{contract.table}.{contract.column}",
            ]
            if match:
                evidence.extend(match.evidence)
                rationale_parts.append(f"matched code enum {match.enum_name}")
                candidates.append(
                    self._enum_alignment_candidate(
                        batch_id=batch_id,
                        created_at=created_at,
                        contract=contract,
                        enum_def=match,
                    )
                )
            if lifecycle:
                evidence.extend(lifecycle.evidence)
                rationale_parts.append("corroborated by documented lifecycle")

            for value, meaning in sorted(merged_values.items(), key=lambda item: self._sort_key(item[0])):
                candidates.append(
                    self._value_meaning_candidate(
                        batch_id=batch_id,
                        created_at=created_at,
                        contract=contract,
                        value=value,
                        meaning=meaning,
                        evidence=sorted(set(evidence)),
                        rationale="; ".join(rationale_parts) + f"; value {value} means {meaning}.",
                    )
                )

        return self._publisher.publish(batch_id=batch_id, candidates=candidates)

    def _load_database_enum_contracts(self) -> list[DatabaseEnumContract]:
        contracts: list[DatabaseEnumContract] = []
        for batch_dir in self._pending_dirs(prefix="filmnet-db-bootstrap-"):
            for path in batch_dir.glob("*.cko.yaml"):
                payload = load_yaml(path.read_text(encoding="utf-8"))
                proposed = payload.get("proposed_ko", {})
                if proposed.get("predicate") != "USES_ENUM_CONTRACT":
                    continue
                parsed = self._parse_db_evidence(payload.get("evidence", []))
                if parsed is None:
                    continue
                database, schema, table, column = parsed
                if not self._is_status_column(column):
                    continue
                contracts.append(
                    DatabaseEnumContract(
                        ko_id=str(proposed.get("ko_id")),
                        subject_ko_id=str(proposed.get("subject_ko_id")),
                        database=database,
                        schema=schema,
                        table=table,
                        column=column,
                        observed_values=self._parse_observed_values(str(proposed.get("statement", ""))),
                        evidence=[str(item) for item in payload.get("evidence", [])],
                        source_batch=batch_dir.name,
                    )
                )
        return contracts

    def _load_code_enums(self) -> list[CodeEnumDefinition]:
        enums: list[CodeEnumDefinition] = []
        for batch_dir in self._pending_dirs(prefix="filmnet-code-"):
            for path in batch_dir.glob("*.cko.yaml"):
                payload = load_yaml(path.read_text(encoding="utf-8"))
                proposed = payload.get("proposed_ko", {})
                if proposed.get("predicate") != "DECLARES_ENUM":
                    continue
                values = self._parse_enum_values(str(proposed.get("statement", "")))
                if not values:
                    continue
                enums.append(
                    CodeEnumDefinition(
                        ko_id=str(proposed.get("ko_id")),
                        enum_name=str(proposed.get("object")),
                        values=values,
                        evidence=[str(item) for item in payload.get("evidence", [])],
                        source_batch=batch_dir.name,
                    )
                )
        return enums

    def _load_lifecycles(self) -> list[LifecycleDefinition]:
        lifecycles: list[LifecycleDefinition] = []
        for batch_dir in self._pending_dirs(prefix="filmnet-docs-"):
            for path in batch_dir.glob("*.cko.yaml"):
                payload = load_yaml(path.read_text(encoding="utf-8"))
                proposed = payload.get("proposed_ko", {})
                if proposed.get("predicate") != "HAS_LIFECYCLE":
                    continue
                values = self._parse_lifecycle_values(
                    str(proposed.get("object", "")) or str(proposed.get("statement", ""))
                )
                if not values:
                    continue
                lifecycles.append(
                    LifecycleDefinition(
                        ko_id=str(proposed.get("ko_id")),
                        subject_ko_id=str(proposed.get("subject_ko_id")),
                        values=values,
                        evidence=[str(item) for item in payload.get("evidence", [])],
                        source_batch=batch_dir.name,
                    )
                )
        return lifecycles

    def _best_code_enum_match(
        self,
        contract: DatabaseEnumContract,
        enums: list[CodeEnumDefinition],
    ) -> CodeEnumDefinition | None:
        scored = [
            (self._enum_match_score(contract, enum_def), enum_def)
            for enum_def in enums
        ]
        scored = [item for item in scored if item[0] >= 5]
        if not scored:
            return None
        return max(scored, key=lambda item: item[0])[1]

    def _best_lifecycle_match(
        self,
        contract: DatabaseEnumContract,
        lifecycles: list[LifecycleDefinition],
    ) -> LifecycleDefinition | None:
        scored = [
            (self._lifecycle_match_score(contract, definition), definition)
            for definition in lifecycles
        ]
        scored = [item for item in scored if item[0] >= 4]
        if not scored:
            return None
        return max(scored, key=lambda item: item[0])[1]

    def _enum_match_score(self, contract: DatabaseEnumContract, enum_def: CodeEnumDefinition) -> int:
        if not self._is_status_column(contract.column):
            return 0
        if not enum_def.enum_name.lower().endswith(("status", "state")):
            return 0
        table_tokens = set(self._clean_tokens(contract.table))
        enum_tokens = set(self._clean_tokens(enum_def.enum_name))
        column_tokens = set(self._clean_tokens(contract.column))
        score = 0
        if self._normalized_identifier(contract.column) == self._normalized_identifier(enum_def.enum_name):
            score += 10
        if self._base_name(contract.column) and self._base_name(contract.column) == self._base_name(enum_def.enum_name):
            score += 6
        if contract.column.lower() in enum_def.enum_name.lower():
            score += 2
        if contract.column.lower() in {"status", "state"} and enum_def.enum_name.lower().endswith(contract.column.lower()):
            score += 3
        if table_tokens & enum_tokens:
            score += 4 + len(table_tokens & enum_tokens)
        if column_tokens & enum_tokens:
            score += 3 + len(column_tokens & enum_tokens)
        if self._base_name(contract.table) and self._base_name(contract.table) == self._base_name(enum_def.enum_name):
            score += 4
        if contract.observed_values and any(value in enum_def.values for value in contract.observed_values):
            score += 2
        elif contract.observed_values:
            return 0
        return score

    def _lifecycle_match_score(self, contract: DatabaseEnumContract, definition: LifecycleDefinition) -> int:
        if not self._is_status_column(contract.column):
            return 0
        subject = definition.subject_ko_id.lower()
        table_tokens = set(self._clean_tokens(contract.table))
        score = 0
        if contract.column.lower() in {"status", "state"}:
            score += 1
        if any(token in subject for token in table_tokens):
            score += 4
        if any(value in definition.values for value in contract.observed_values):
            score += 2
        return score

    def _merge_value_maps(self, primary: dict[str, str], secondary: dict[str, str]) -> dict[str, str]:
        merged = dict(primary)
        for value, meaning in secondary.items():
            merged.setdefault(value, meaning)
        return merged

    def _enum_alignment_candidate(
        self,
        *,
        batch_id: str,
        created_at: str,
        contract: DatabaseEnumContract,
        enum_def: CodeEnumDefinition,
    ) -> CandidateKO:
        candidate_id = self._candidate_id(batch_id, f"{contract.ko_id}:{enum_def.ko_id}:alignment")
        return CandidateKO(
            candidate_id=candidate_id,
            batch_id=batch_id,
            created_at=created_at,
            payload={
                "candidate_id": candidate_id,
                "status": "pending",
                "batch_id": batch_id,
                "created_at": created_at,
                "proposed_ko": {
                    "ko_id": f"rel-{self._slug(contract.ko_id)}-semantic-aligns-with-{self._slug(enum_def.ko_id)}",
                    "ko_type": "relationship",
                    "domain": "operations",
                    "from_ko_id": contract.ko_id,
                    "relationship_type": "SEMANTICALLY_ALIGNS_WITH_ENUM",
                    "to_ko_id": enum_def.ko_id,
                    "description": (
                        f"{contract.schema}.{contract.table}.{contract.column} aligns semantically with code enum "
                        f"{enum_def.enum_name}."
                    ),
                    "owner": "TBD",
                    "steward": "TBD",
                    "trust": {
                        "authority": 0.84,
                        "evidence": 0.92,
                        "freshness": 0.9,
                        "consistency": 0.9,
                        "composite": 0.89,
                    },
                },
                "extraction": {
                    "source_ref": str(self._workspace_root),
                    "extracted_by": "workspace-status-semantic-extractor",
                    "extracted_at": created_at,
                    "rationale": "Matched database enum contract to code enum declaration.",
                    "transcript_ref": None,
                },
                "evidence": sorted(set(contract.evidence + enum_def.evidence)),
                "similar_kos": [],
                "duplicate_probability": 0.06,
                "merge_candidate": None,
                "split_suggestion": None,
                "steward": {
                    "action": "pending",
                    "notes": None,
                    "reviewed_by": None,
                    "reviewed_at": None,
                    "edit_applied": False,
                },
            },
        )

    def _value_meaning_candidate(
        self,
        *,
        batch_id: str,
        created_at: str,
        contract: DatabaseEnumContract,
        value: str,
        meaning: str,
        evidence: list[str],
        rationale: str,
    ) -> CandidateKO:
        candidate_id = self._candidate_id(
            batch_id,
            f"{contract.database}:{contract.schema}.{contract.table}.{contract.column}:{value}:{meaning}",
        )
        return CandidateKO(
            candidate_id=candidate_id,
            batch_id=batch_id,
            created_at=created_at,
            payload={
                "candidate_id": candidate_id,
                "status": "pending",
                "batch_id": batch_id,
                "created_at": created_at,
                "proposed_ko": {
                    "ko_id": (
                        f"claim-{contract.database.lower()}-{self._slug(contract.schema)}-"
                        f"{self._slug(contract.table)}-{self._slug(contract.column)}-{self._slug(value)}-meaning"
                    ),
                    "ko_type": "claim",
                    "domain": "operations",
                    "subject_ko_id": contract.subject_ko_id,
                    "predicate": "COLUMN_VALUE_MEANS",
                    "object": {
                        "column": contract.column,
                        "value": value,
                        "meaning": meaning,
                    },
                    "statement": (
                        f"{contract.schema}.{contract.table}.{contract.column} value {value} means '{meaning}'."
                    ),
                    "confidence": 0.91,
                    "owner": "TBD",
                    "steward": "TBD",
                    "trust": {
                        "authority": 0.86,
                        "evidence": 0.94,
                        "freshness": 0.9,
                        "consistency": 0.92,
                        "composite": 0.91,
                    },
                },
                "semantic_context": {
                    "database": contract.database,
                    "schema": contract.schema,
                    "table": contract.table,
                    "column": contract.column,
                    "observed_values": contract.observed_values,
                },
                "extraction": {
                    "source_ref": str(self._workspace_root),
                    "extracted_by": "workspace-status-semantic-extractor",
                    "extracted_at": created_at,
                    "rationale": rationale,
                    "transcript_ref": None,
                },
                "evidence": evidence,
                "similar_kos": [],
                "duplicate_probability": 0.05,
                "merge_candidate": None,
                "split_suggestion": None,
                "steward": {
                    "action": "pending",
                    "notes": None,
                    "reviewed_by": None,
                    "reviewed_at": None,
                    "edit_applied": False,
                },
            },
        )

    def _pending_dirs(self, *, prefix: str) -> list[Path]:
        pending_root = self._workspace_root / "_pending"
        if not pending_root.exists():
            return []
        return sorted(path for path in pending_root.iterdir() if path.is_dir() and path.name.startswith(prefix))

    def _parse_db_evidence(self, evidence: Any) -> tuple[str, str, str, str] | None:
        if not isinstance(evidence, list):
            return None
        for item in evidence:
            match = DB_EVIDENCE_PATTERN.match(str(item))
            if match:
                return match.group(1), match.group(2), match.group(3), match.group(4)
        return None

    def _parse_observed_values(self, statement: str) -> list[str]:
        match = re.search(r"observed values \[(.*)\]", statement)
        if not match:
            return []
        raw = match.group(1)
        values = [item.strip().strip("'\"") for item in raw.split(",")]
        return [item for item in values if item]

    def _parse_enum_values(self, statement: str) -> dict[str, str]:
        return {value: name for name, value in ENUM_VALUE_PATTERN.findall(statement)}

    def _parse_lifecycle_values(self, text: str) -> dict[str, str]:
        return {value: name for name, value in LIFECYCLE_VALUE_PATTERN.findall(text)}

    def _clean_tokens(self, value: str) -> list[str]:
        raw_tokens = [token for token in re.split(r"[^A-Za-z0-9]+", self._split_camel_case(value).lower()) if token]
        return [token for token in raw_tokens if token not in COMMON_TABLE_SUFFIXES]

    def _split_camel_case(self, value: str) -> str:
        return re.sub(r"(?<!^)(?=[A-Z])", " ", value.replace("_", " "))

    def _base_name(self, value: str) -> str:
        tokens = self._clean_tokens(value)
        filtered = [token for token in tokens if token not in {"status", "state", "type", "flag"}]
        return "-".join(filtered)

    def _normalized_identifier(self, value: str) -> str:
        return "".join(self._clean_tokens(value))

    def _sort_key(self, value: str) -> tuple[int, str]:
        try:
            return int(value), value
        except ValueError:
            return 999999, value

    def _is_status_column(self, column_name: str) -> bool:
        tokens = [token for token in re.split(r"[^A-Za-z0-9]+", self._split_camel_case(column_name).lower()) if token]
        return "status" in tokens or "state" in tokens

    def _candidate_id(self, batch_id: str, suffix: str) -> str:
        digest = sha1(f"{batch_id}:{suffix}".encode("utf-8")).hexdigest()[:12]
        return f"cko-{batch_id}-{digest}"

    def _slug(self, value: str) -> str:
        return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
