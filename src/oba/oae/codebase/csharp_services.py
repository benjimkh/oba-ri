from __future__ import annotations

import json
import re
from dataclasses import dataclass
from hashlib import sha1
from pathlib import Path

from ..database.models import CandidateKO, utc_now_iso
from ..database.workspace import WorkspacePublishResult, WorkspacePublisher


DB_NAME_PATTERN = re.compile(
    r"(?:initial catalog|Database)\s*=\s*([A-Za-z0-9_\-]+)",
    re.IGNORECASE,
)
BRACKET_DB_PATTERN = re.compile(r"\[([A-Za-z0-9_\-]+)\]\.\[dbo\]", re.IGNORECASE)
ROUTE_PATTERN = re.compile(r'\[Route\("([^"]+)"\)\]')
HTTP_METHOD_PATTERN = re.compile(r'\[Http(Get|Post|Put|Delete|Patch)(?:\("([^"]*)"\))?(?:[^\]]*)\]')
GRPC_USING_PATTERN = re.compile(r"using\s+(Neptune\.[A-Za-z0-9_.]+);")
GRPC_CLIENT_PATTERN = re.compile(r"AddGrpcClientWithPollyIntegration<([A-Za-z0-9_.<>]+)>")
ENUM_PATTERN = re.compile(r"public\s+enum\s+([A-Za-z0-9_]+)(?:\s*:\s*\w+)?\s*\{(.*?)\}", re.DOTALL)
ENUM_VALUE_PATTERN = re.compile(r"([A-Za-z0-9_]+)\s*(?:=\s*([^,\n/]+))?")
HANDLER_PATTERN = re.compile(
    r"class\s+([A-Za-z0-9_]+(?:CommandHandler|QueryHandler|EventConsumer|DomainEventConsumer))",
)
WORKFLOW_SIGNAL_PATTERN = re.compile(
    r"(CreateSubscriptionWithInAppPurchase|VerifyPaymentCommand|SuspendSubscriptionCommand|"
    r"RecordStoreMessageAttempt|UpdateNoStoreMessageCheckStatus|HasActiveSubscriptionAsync|"
    r"GetLastActiveSubscriptionAsync|CinemaOnlineTicketBoughtEvent|ActivateNewSubscriptionEvent)",
)
IGNORED_DATABASE_NAMES = {
    "0",
    "database",
    "dbname",
    "_databasenumber",
    "connectionmultiplexer",
    "redisdatabase",
}


@dataclass(frozen=True)
class EnumDefinition:
    name: str
    values: list[str]
    source_path: Path


@dataclass(frozen=True)
class ServiceFacts:
    service_name: str
    root: Path
    databases: list[str]
    routes: list[str]
    http_routes: list[str]
    grpc_dependencies: list[str]
    enums: list[EnumDefinition]
    handlers: list[str]
    workflow_signals: list[str]


class CSharpServiceExtractor:
    def __init__(self, workspace_root: Path) -> None:
        self._publisher = WorkspacePublisher(workspace_root)

    def extract(self, *, service_name: str, root: Path) -> ServiceFacts:
        databases: set[str] = set()
        routes: set[str] = set()
        http_routes: set[str] = set()
        grpc_dependencies: set[str] = set()
        enums: list[EnumDefinition] = []
        handlers: set[str] = set()
        workflow_signals: set[str] = set()

        for path in root.rglob("*"):
            if path.is_dir():
                if path.name in {".git", "bin", "obj", "node_modules"}:
                    continue
                continue
            if path.suffix.lower() == ".json" and path.name.startswith("appsettings"):
                databases.update(self._extract_databases_from_json(path))
            elif path.suffix.lower() == ".cs":
                text = path.read_text(encoding="utf-8", errors="ignore")
                databases.update(DB_NAME_PATTERN.findall(text))
                databases.update(BRACKET_DB_PATTERN.findall(text))
                routes.update(ROUTE_PATTERN.findall(text))
                http_routes.update(self._extract_http_routes(text))
                grpc_dependencies.update(GRPC_USING_PATTERN.findall(text))
                grpc_dependencies.update(GRPC_CLIENT_PATTERN.findall(text))
                enums.extend(self._extract_enums(text, path))
                handlers.update(HANDLER_PATTERN.findall(text))
                workflow_signals.update(WORKFLOW_SIGNAL_PATTERN.findall(text))
            elif path.suffix.lower() == ".proto":
                text = path.read_text(encoding="utf-8", errors="ignore")
                grpc_dependencies.add(path.stem)

        databases = {item for item in databases if self._is_useful_database_name(item)}
        return ServiceFacts(
            service_name=service_name,
            root=root,
            databases=sorted(databases),
            routes=sorted(routes),
            http_routes=sorted(http_routes),
            grpc_dependencies=sorted(grpc_dependencies),
            enums=enums,
            handlers=sorted(handlers),
            workflow_signals=sorted(workflow_signals),
        )

    def publish(self, *, service_name: str, root: Path, batch_id: str) -> WorkspacePublishResult:
        facts = self.extract(service_name=service_name, root=root)
        candidates = self._build_candidates(facts, batch_id)
        return self._publisher.publish(batch_id=batch_id, candidates=candidates)

    def _extract_databases_from_json(self, path: Path) -> set[str]:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return set()
        values: list[str] = []
        self._collect_string_values(payload, values)
        databases: set[str] = set()
        for value in values:
            databases.update(DB_NAME_PATTERN.findall(value))
        return databases

    def _is_useful_database_name(self, value: str) -> bool:
        lowered = value.strip().lower()
        if lowered in IGNORED_DATABASE_NAMES:
            return False
        if lowered.endswith("-acl-"):
            return False
        return any(ch.isalpha() for ch in lowered)

    def _collect_string_values(self, value: object, sink: list[str]) -> None:
        if isinstance(value, str):
            sink.append(value)
        elif isinstance(value, dict):
            for item in value.values():
                self._collect_string_values(item, sink)
        elif isinstance(value, list):
            for item in value:
                self._collect_string_values(item, sink)

    def _extract_enums(self, text: str, path: Path) -> list[EnumDefinition]:
        results: list[EnumDefinition] = []
        for match in ENUM_PATTERN.finditer(text):
            name = match.group(1)
            body = match.group(2)
            values: list[str] = []
            for raw_name, raw_value in ENUM_VALUE_PATTERN.findall(body):
                if raw_name in {"public", "private", "internal"}:
                    continue
                value = raw_name.strip()
                if raw_value:
                    value = f"{value}={raw_value.strip()}"
                values.append(value)
            if values:
                results.append(EnumDefinition(name=name, values=values, source_path=path))
        return results

    def _extract_http_routes(self, text: str) -> list[str]:
        base_route_match = ROUTE_PATTERN.search(text)
        base_route = base_route_match.group(1).strip("/") if base_route_match else ""
        results: list[str] = []
        for method, suffix in HTTP_METHOD_PATTERN.findall(text):
            method_name = method.upper()
            suffix = suffix.strip("/")
            if suffix:
                route = f"{method_name} /{base_route}/{suffix}" if base_route else f"{method_name} /{suffix}"
            else:
                route = f"{method_name} /{base_route}" if base_route else f"{method_name} /"
            results.append(route.replace("//", "/"))
        return results

    def _build_candidates(self, facts: ServiceFacts, batch_id: str) -> list[CandidateKO]:
        created_at = utc_now_iso()
        service_slug = self._slug(facts.service_name)
        service_ko_id = f"entity-filmnet-{service_slug}"
        candidates: list[CandidateKO] = []

        service_candidate_id = self._candidate_id(batch_id, f"{facts.root}:service")
        candidates.append(
            CandidateKO(
                candidate_id=service_candidate_id,
                batch_id=batch_id,
                created_at=created_at,
                payload={
                    "candidate_id": service_candidate_id,
                    "status": "pending",
                    "batch_id": batch_id,
                    "created_at": created_at,
                    "proposed_ko": {
                        "ko_id": service_ko_id,
                        "ko_type": "entity",
                        "domain": "products",
                        "name": facts.service_name,
                        "entity_type": "backend-service",
                        "description": f"Service extracted from {facts.root}",
                        "attributes": {
                            "repo_root": str(facts.root),
                            "database_count": len(facts.databases),
                            "route_count": len(facts.routes),
                            "http_route_count": len(facts.http_routes),
                            "grpc_dependency_count": len(facts.grpc_dependencies),
                            "enum_count": len(facts.enums),
                            "handler_count": len(facts.handlers),
                            "workflow_signal_count": len(facts.workflow_signals),
                        },
                        "owner": "TBD",
                        "steward": "TBD",
                        "trust": {"authority": 0.9, "evidence": 0.96, "freshness": 0.9, "consistency": 0.9, "composite": 0.92},
                    },
                    "extraction": self._extraction(str(facts.root), created_at, "Service-level codebase extraction."),
                    "evidence": [str(facts.root)],
                    "similar_kos": [],
                    "duplicate_probability": 0.1,
                    "merge_candidate": None,
                    "split_suggestion": None,
                    "steward": self._steward(),
                },
            )
        )

        for database in facts.databases:
            candidate_id = self._candidate_id(batch_id, f"{facts.root}:{database}:db")
            candidates.append(
                CandidateKO(
                    candidate_id=candidate_id,
                    batch_id=batch_id,
                    created_at=created_at,
                    payload={
                        "candidate_id": candidate_id,
                        "status": "pending",
                        "batch_id": batch_id,
                        "created_at": created_at,
                        "proposed_ko": {
                            "ko_id": f"claim-filmnet-{service_slug}-{self._slug(database)}-uses-db",
                            "ko_type": "claim",
                            "domain": "technology",
                            "subject_ko_id": service_ko_id,
                            "predicate": "USES_DATABASE",
                            "object": database,
                            "statement": f"{facts.service_name} uses database {database}.",
                            "confidence": 0.95,
                            "owner": "TBD",
                            "steward": "TBD",
                            "trust": {"authority": 0.9, "evidence": 0.97, "freshness": 0.9, "consistency": 0.92, "composite": 0.94},
                        },
                        "extraction": self._extraction(str(facts.root), created_at, "Database name extracted from appsettings or source."),
                        "evidence": [str(facts.root)],
                        "similar_kos": [],
                        "duplicate_probability": 0.05,
                        "merge_candidate": None,
                        "split_suggestion": None,
                        "steward": self._steward(),
                    },
                )
            )

        for route in facts.routes:
            candidate_id = self._candidate_id(batch_id, f"{facts.root}:{route}:route")
            candidates.append(
                CandidateKO(
                    candidate_id=candidate_id,
                    batch_id=batch_id,
                    created_at=created_at,
                    payload={
                        "candidate_id": candidate_id,
                        "status": "pending",
                        "batch_id": batch_id,
                        "created_at": created_at,
                        "proposed_ko": {
                            "ko_id": f"claim-filmnet-{service_slug}-{self._slug(route)}-route",
                            "ko_type": "claim",
                            "domain": "technology",
                            "subject_ko_id": service_ko_id,
                            "predicate": "EXPOSES_ROUTE",
                            "object": route,
                            "statement": f"{facts.service_name} exposes route {route}.",
                            "confidence": 0.86,
                            "owner": "TBD",
                            "steward": "TBD",
                            "trust": {"authority": 0.88, "evidence": 0.9, "freshness": 0.9, "consistency": 0.88, "composite": 0.89},
                        },
                        "extraction": self._extraction(str(facts.root), created_at, "Route attribute extracted from controller source."),
                        "evidence": [str(facts.root)],
                        "similar_kos": [],
                        "duplicate_probability": 0.08,
                        "merge_candidate": None,
                        "split_suggestion": None,
                        "steward": self._steward(),
                    },
                )
            )

        for route in facts.http_routes:
            candidate_id = self._candidate_id(batch_id, f"{facts.root}:{route}:http-route")
            candidates.append(
                CandidateKO(
                    candidate_id=candidate_id,
                    batch_id=batch_id,
                    created_at=created_at,
                    payload={
                        "candidate_id": candidate_id,
                        "status": "pending",
                        "batch_id": batch_id,
                        "created_at": created_at,
                        "proposed_ko": {
                            "ko_id": f"claim-filmnet-{service_slug}-{self._slug(route)}-http-route",
                            "ko_type": "claim",
                            "domain": "technology",
                            "subject_ko_id": service_ko_id,
                            "predicate": "EXPOSES_HTTP_OPERATION",
                            "object": route,
                            "statement": f"{facts.service_name} exposes HTTP operation {route}.",
                            "confidence": 0.9,
                            "owner": "TBD",
                            "steward": "TBD",
                            "trust": {"authority": 0.9, "evidence": 0.93, "freshness": 0.9, "consistency": 0.9, "composite": 0.91},
                        },
                        "extraction": self._extraction(str(facts.root), created_at, "HTTP method attribute extracted from controller source."),
                        "evidence": [str(facts.root)],
                        "similar_kos": [],
                        "duplicate_probability": 0.06,
                        "merge_candidate": None,
                        "split_suggestion": None,
                        "steward": self._steward(),
                    },
                )
            )

        for dependency in facts.grpc_dependencies:
            candidate_id = self._candidate_id(batch_id, f"{facts.root}:{dependency}:grpc")
            candidates.append(
                CandidateKO(
                    candidate_id=candidate_id,
                    batch_id=batch_id,
                    created_at=created_at,
                    payload={
                        "candidate_id": candidate_id,
                        "status": "pending",
                        "batch_id": batch_id,
                        "created_at": created_at,
                        "proposed_ko": {
                            "ko_id": f"claim-filmnet-{service_slug}-{self._slug(dependency)}-grpc",
                            "ko_type": "claim",
                            "domain": "technology",
                            "subject_ko_id": service_ko_id,
                            "predicate": "USES_GRPC_CONTRACT",
                            "object": dependency,
                            "statement": f"{facts.service_name} uses gRPC dependency {dependency}.",
                            "confidence": 0.84,
                            "owner": "TBD",
                            "steward": "TBD",
                            "trust": {"authority": 0.85, "evidence": 0.88, "freshness": 0.9, "consistency": 0.88, "composite": 0.88},
                        },
                        "extraction": self._extraction(str(facts.root), created_at, "gRPC namespace or client registration extracted from source."),
                        "evidence": [str(facts.root)],
                        "similar_kos": [],
                        "duplicate_probability": 0.08,
                        "merge_candidate": None,
                        "split_suggestion": None,
                        "steward": self._steward(),
                    },
                )
            )

        for handler in facts.handlers:
            candidate_id = self._candidate_id(batch_id, f"{facts.root}:{handler}:handler")
            candidates.append(
                CandidateKO(
                    candidate_id=candidate_id,
                    batch_id=batch_id,
                    created_at=created_at,
                    payload={
                        "candidate_id": candidate_id,
                        "status": "pending",
                        "batch_id": batch_id,
                        "created_at": created_at,
                        "proposed_ko": {
                            "ko_id": f"claim-filmnet-{service_slug}-{self._slug(handler)}-handler",
                            "ko_type": "claim",
                            "domain": "operations",
                            "subject_ko_id": service_ko_id,
                            "predicate": "IMPLEMENTS_WORKFLOW_HANDLER",
                            "object": handler,
                            "statement": f"{facts.service_name} implements workflow handler {handler}.",
                            "confidence": 0.87,
                            "owner": "TBD",
                            "steward": "TBD",
                            "trust": {"authority": 0.88, "evidence": 0.9, "freshness": 0.9, "consistency": 0.88, "composite": 0.89},
                        },
                        "extraction": self._extraction(str(facts.root), created_at, "Command/query/domain-event handler extracted from source."),
                        "evidence": [str(facts.root)],
                        "similar_kos": [],
                        "duplicate_probability": 0.08,
                        "merge_candidate": None,
                        "split_suggestion": None,
                        "steward": self._steward(),
                    },
                )
            )

        for signal in facts.workflow_signals:
            candidate_id = self._candidate_id(batch_id, f"{facts.root}:{signal}:workflow-signal")
            candidates.append(
                CandidateKO(
                    candidate_id=candidate_id,
                    batch_id=batch_id,
                    created_at=created_at,
                    payload={
                        "candidate_id": candidate_id,
                        "status": "pending",
                        "batch_id": batch_id,
                        "created_at": created_at,
                        "proposed_ko": {
                            "ko_id": f"claim-filmnet-{service_slug}-{self._slug(signal)}-workflow-signal",
                            "ko_type": "claim",
                            "domain": "operations",
                            "subject_ko_id": service_ko_id,
                            "predicate": "USES_WORKFLOW_SIGNAL",
                            "object": signal,
                            "statement": f"{facts.service_name} uses workflow signal {signal}.",
                            "confidence": 0.83,
                            "owner": "TBD",
                            "steward": "TBD",
                            "trust": {"authority": 0.84, "evidence": 0.86, "freshness": 0.9, "consistency": 0.86, "composite": 0.86},
                        },
                        "extraction": self._extraction(str(facts.root), created_at, "Workflow signal extracted from source usage."),
                        "evidence": [str(facts.root)],
                        "similar_kos": [],
                        "duplicate_probability": 0.1,
                        "merge_candidate": None,
                        "split_suggestion": None,
                        "steward": self._steward(),
                    },
                )
            )

        for enum in facts.enums:
            candidate_id = self._candidate_id(batch_id, f"{enum.source_path}:{enum.name}:enum")
            candidates.append(
                CandidateKO(
                    candidate_id=candidate_id,
                    batch_id=batch_id,
                    created_at=created_at,
                    payload={
                        "candidate_id": candidate_id,
                        "status": "pending",
                        "batch_id": batch_id,
                        "created_at": created_at,
                        "proposed_ko": {
                            "ko_id": f"claim-filmnet-{service_slug}-{self._slug(enum.name)}-enum",
                            "ko_type": "claim",
                            "domain": "operations",
                            "subject_ko_id": service_ko_id,
                            "predicate": "DECLARES_ENUM",
                            "object": enum.name,
                            "statement": f"{facts.service_name} declares enum {enum.name} with values {enum.values}.",
                            "confidence": 0.93,
                            "owner": "TBD",
                            "steward": "TBD",
                            "trust": {"authority": 0.9, "evidence": 0.95, "freshness": 0.9, "consistency": 0.92, "composite": 0.92},
                        },
                        "extraction": self._extraction(str(enum.source_path), created_at, "Enum declaration extracted from source."),
                        "evidence": [str(enum.source_path)],
                        "similar_kos": [],
                        "duplicate_probability": 0.1,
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

    def _extraction(self, source_ref: str, created_at: str, rationale: str) -> dict[str, object]:
        return {
            "source_ref": source_ref,
            "extracted_by": "csharp-service-extractor",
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
