from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from hashlib import sha256
from typing import Any


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


@dataclass(frozen=True)
class ColumnMetadata:
    schema: str
    table: str
    name: str
    data_type: str
    max_length: int | None
    is_nullable: bool
    is_identity: bool
    default_definition: str | None = None
    is_primary_key: bool = False
    is_computed: bool = False


@dataclass(frozen=True)
class ForeignKeyMetadata:
    schema: str
    table: str
    name: str
    column: str
    referenced_schema: str
    referenced_table: str
    referenced_column: str


@dataclass(frozen=True)
class IndexMetadata:
    schema: str
    table: str
    name: str
    is_unique: bool
    is_primary_key: bool


@dataclass(frozen=True)
class CheckConstraintMetadata:
    schema: str
    table: str
    name: str
    definition: str


@dataclass(frozen=True)
class TableMetadata:
    schema: str
    name: str
    columns: list[ColumnMetadata] = field(default_factory=list)
    foreign_keys: list[ForeignKeyMetadata] = field(default_factory=list)
    indexes: list[IndexMetadata] = field(default_factory=list)
    check_constraints: list[CheckConstraintMetadata] = field(default_factory=list)
    row_count: int | None = None

    @property
    def fq_name(self) -> str:
        return f"{self.schema}.{self.name}"


@dataclass(frozen=True)
class ViewMetadata:
    schema: str
    name: str


@dataclass(frozen=True)
class ProcedureMetadata:
    schema: str
    name: str


@dataclass(frozen=True)
class FunctionMetadata:
    schema: str
    name: str
    type_desc: str


@dataclass(frozen=True)
class TriggerMetadata:
    schema: str
    table: str
    name: str


@dataclass(frozen=True)
class DatabaseInventory:
    server: str
    database: str
    tables: list[TableMetadata]
    views: list[ViewMetadata]
    procedures: list[ProcedureMetadata]
    functions: list[FunctionMetadata]
    triggers: list[TriggerMetadata]
    extracted_at: str = field(default_factory=utc_now_iso)


@dataclass(frozen=True)
class EnumValue:
    raw_value: Any
    frequency: int | None = None


@dataclass(frozen=True)
class EnumFinding:
    database: str
    schema: str
    table: str
    column: str
    strategy: str
    allowed_values: list[EnumValue]
    business_meaning: str
    related_concepts: list[str]
    confidence: float
    evidence: list[str]


@dataclass(frozen=True)
class RelationshipFinding:
    database: str
    from_object: str
    relationship_type: str
    to_object: str
    description: str
    confidence: float
    evidence: list[str]


@dataclass(frozen=True)
class ContractFinding:
    database: str
    contract_type: str
    subject: str
    statement: str
    confidence: float
    evidence: list[str]


@dataclass(frozen=True)
class BusinessRuleFinding:
    database: str
    subject: str
    rule_type: str
    statement: str
    why_it_exists: str
    confidence: float
    evidence: list[str]


@dataclass(frozen=True)
class CandidateKO:
    candidate_id: str
    batch_id: str
    created_at: str
    payload: dict[str, Any]


def stable_hash(payload: dict[str, Any]) -> str:
    return sha256(repr(sorted(payload.items())).encode("utf-8")).hexdigest()

