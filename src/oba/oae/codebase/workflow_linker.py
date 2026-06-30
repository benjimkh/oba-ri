from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from ..database.models import CandidateKO, utc_now_iso
from ..database.workspace import WorkspacePublishResult, WorkspacePublisher
from .csharp_services import CSharpServiceExtractor, ServiceFacts


@dataclass(frozen=True)
class WorkflowLink:
    workflow_name: str
    service_name: str
    summary: str
    databases: list[str]
    http_operations: list[str]
    grpc_dependencies: list[str]
    handlers: list[str]
    handler_evidence: list[str]
    http_evidence: list[str]
    evidence: list[str]
    confidence: float


class WorkflowLinker:
    def __init__(self, workspace_root: Path) -> None:
        self._publisher = WorkspacePublisher(workspace_root)
        self._service_extractor = CSharpServiceExtractor(workspace_root)

    def link(self, *, service_name: str, root: Path) -> list[WorkflowLink]:
        facts = self._service_extractor.extract(service_name=service_name, root=root)
        links: list[WorkflowLink] = []
        links.extend(self._build_subscription_purchase_links(facts))
        links.extend(self._build_payment_retry_links(facts))
        links.extend(self._build_access_check_links(facts))
        links.extend(self._build_activation_event_links(facts))
        return links

    def publish(self, *, service_name: str, root: Path, batch_id: str) -> WorkspacePublishResult:
        links = self.link(service_name=service_name, root=root)
        candidates = self._build_candidates(service_name=service_name, root=root, links=links, batch_id=batch_id)
        return self._publisher.publish(batch_id=batch_id, candidates=candidates)

    def _build_subscription_purchase_links(self, facts: ServiceFacts) -> list[WorkflowLink]:
        if "CreateSubscriptionWithInAppPurchase" not in facts.workflow_signals:
            return []
        handlers = [
            item for item in facts.handlers
            if "CreateSubscriptionWithInAppPurchase" in item or "CreateSubscription" in item
        ][:12]
        relevant_http = [
            item
            for item in facts.http_routes
            if "subscription" in item.lower() or "payment" in item.lower() or "ticket" in item.lower()
        ][:20]
        return [
            WorkflowLink(
                workflow_name=f"{facts.service_name}-in-app-subscription-purchase",
                service_name=facts.service_name,
                summary=(
                    f"{facts.service_name} participates in in-app subscription purchase flows via "
                    "CreateSubscriptionWithInAppPurchase."
                ),
                databases=facts.databases,
                http_operations=relevant_http,
                grpc_dependencies=[item for item in facts.grpc_dependencies if "Subscriptions" in item][:10],
                handlers=handlers,
                handler_evidence=self._find_source_lines(
                    facts.root,
                    [
                        "CreateSubscriptionWithInAppPurchaseCommandHandler",
                        "CreateSubscriptionWithInAppPurchaseAsync",
                        "CreateSubscriptionWithInAppPurchase",
                    ],
                ),
                http_evidence=self._find_source_lines(
                    facts.root,
                    [
                        "[HttpPost",
                        "[HttpGet",
                        "subscription",
                        "payment",
                        "ticket",
                    ],
                ),
                evidence=self._workflow_evidence(
                    facts.root,
                    [
                        "CreateSubscriptionWithInAppPurchase",
                        "CreateSubscriptionWithInAppPurchaseCommandHandler",
                        "CreateSubscriptionWithInAppPurchaseAsync",
                    ],
                ),
                confidence=0.86,
            )
        ]

    def _build_payment_retry_links(self, facts: ServiceFacts) -> list[WorkflowLink]:
        required = {"RecordStoreMessageAttempt", "UpdateNoStoreMessageCheckStatus"}
        if not required.issubset(set(facts.workflow_signals)):
            return []
        handlers = [item for item in facts.handlers if "Payment" in item or "Subscription" in item][:12]
        return [
            WorkflowLink(
                workflow_name=f"{facts.service_name}-store-message-retry-loop",
                service_name=facts.service_name,
                summary=(
                    f"{facts.service_name} implements retry and dead-letter handling for store purchase "
                    "messages using CheckStatus and attempt tracking."
                ),
                databases=[item for item in facts.databases if "subscription" in item.lower() or "watchstat" in item.lower()],
                http_operations=[item for item in facts.http_routes if "digipay" in item.lower() or "snapp" in item.lower()][:10],
                grpc_dependencies=[item for item in facts.grpc_dependencies if "Subscriptions" in item][:10],
                handlers=handlers,
                handler_evidence=self._find_source_lines(
                    facts.root,
                    [
                        "RecordStoreMessageAttempt",
                        "UpdateNoStoreMessageCheckStatus",
                        "AcquireStoreMessageBatchAsync",
                        "CafebazaarInAppConsumer",
                    ],
                ),
                http_evidence=self._find_source_lines(
                    facts.root,
                    [
                        "digipay",
                        "snapp",
                        "[HttpPost",
                        "[HttpGet",
                    ],
                ),
                evidence=self._workflow_evidence(
                    facts.root,
                    [
                        "RecordStoreMessageAttempt",
                        "UpdateNoStoreMessageCheckStatus",
                        "CheckStatus",
                        "AcquireStoreMessageBatchAsync",
                    ],
                ),
                confidence=0.92,
            )
        ]

    def _build_access_check_links(self, facts: ServiceFacts) -> list[WorkflowLink]:
        required = {"HasActiveSubscriptionAsync", "GetLastActiveSubscriptionAsync"}
        if not required.intersection(set(facts.workflow_signals)):
            return []
        handlers = [item for item in facts.handlers if "Subscription" in item or "Access" in item][:12]
        return [
            WorkflowLink(
                workflow_name=f"{facts.service_name}-subscription-access-check",
                service_name=facts.service_name,
                summary=(
                    f"{facts.service_name} consumes subscription state remotely to decide access or lifecycle behavior."
                ),
                databases=[item for item in facts.databases if "scrat" in item.lower() or "subscription" in item.lower()],
                http_operations=[item for item in facts.http_routes if "access-token" in item.lower() or "subscription" in item.lower()][:15],
                grpc_dependencies=[item for item in facts.grpc_dependencies if "Subscriptions" in item or "CinemaOnlineTicket" in item][:10],
                handlers=handlers,
                handler_evidence=self._find_source_lines(
                    facts.root,
                    [
                        "HasActiveSubscriptionAsync",
                        "GetLastActiveSubscriptionAsync",
                        "ConditionalFlagService",
                        "VideoFileController",
                    ],
                ),
                http_evidence=self._find_source_lines(
                    facts.root,
                    [
                        "access-token",
                        "subscription",
                        "[HttpPost",
                        "[HttpGet",
                    ],
                ),
                evidence=self._workflow_evidence(
                    facts.root,
                    [
                        "HasActiveSubscriptionAsync",
                        "GetLastActiveSubscriptionAsync",
                        "ConditionalFlagService",
                        "VideoFileController",
                    ],
                ),
                confidence=0.84,
            )
        ]

    def _build_activation_event_links(self, facts: ServiceFacts) -> list[WorkflowLink]:
        if "ActivateNewSubscriptionEvent" not in facts.workflow_signals and "CinemaOnlineTicketBoughtEvent" not in facts.workflow_signals:
            return []
        handlers = [item for item in facts.handlers if "Activate" in item or "CinemaOnlineTicketBought" in item][:12]
        return [
            WorkflowLink(
                workflow_name=f"{facts.service_name}-activation-and-ticket-events",
                service_name=facts.service_name,
                summary=(
                    f"{facts.service_name} emits or consumes activation and ticket lifecycle events "
                    "to finalize subscription or cinema-online purchase workflows."
                ),
                databases=[item for item in facts.databases if "subscription" in item.lower() or "scrat" in item.lower()],
                http_operations=[item for item in facts.http_routes if "cinema" in item.lower() or "subscription" in item.lower()][:15],
                grpc_dependencies=[item for item in facts.grpc_dependencies if "Notification" in item or "Subscriptions" in item][:10],
                handlers=handlers,
                handler_evidence=self._find_source_lines(
                    facts.root,
                    [
                        "ActivateNewSubscriptionEventConsumer",
                        "ActivateNewSubscriptionEvent",
                        "CinemaOnlineTicketBoughtEventConsumer",
                        "CinemaOnlineTicketBoughtEvent",
                    ],
                ),
                http_evidence=self._find_source_lines(
                    facts.root,
                    [
                        "cinema",
                        "subscription",
                        "[HttpPost",
                        "[HttpGet",
                    ],
                ),
                evidence=self._workflow_evidence(
                    facts.root,
                    [
                        "ActivateNewSubscriptionEvent",
                        "ActivateNewSubscriptionEventConsumer",
                        "CinemaOnlineTicketBoughtEvent",
                        "CinemaOnlineTicketBoughtEventConsumer",
                    ],
                ),
                confidence=0.88,
            )
        ]

    def _workflow_evidence(self, root: Path, needles: list[str]) -> list[str]:
        evidence: list[str] = []
        for path in root.rglob("*.cs"):
            if any(part in {".git", "bin", "obj"} for part in path.parts):
                continue
            try:
                text = path.read_text(encoding="utf-8", errors="ignore")
            except Exception:
                continue
            matched = [needle for needle in needles if needle in text]
            if matched:
                evidence.append(f"{path}: {', '.join(matched[:4])}")
            if len(evidence) >= 12:
                break
        return evidence

    def _find_source_lines(self, root: Path, needles: list[str], *, limit: int = 12) -> list[str]:
        matches: list[str] = []
        for path in root.rglob("*.cs"):
            if any(part in {".git", "bin", "obj"} for part in path.parts):
                continue
            try:
                lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
            except Exception:
                continue
            for line_number, line in enumerate(lines, start=1):
                if any(needle in line for needle in needles):
                    matches.append(f"{path}:{line_number}: {line.strip()}")
                    if len(matches) >= limit:
                        return matches
        return matches

    def _build_candidates(
        self,
        *,
        service_name: str,
        root: Path,
        links: list[WorkflowLink],
        batch_id: str,
    ) -> list[CandidateKO]:
        created_at = utc_now_iso()
        service_slug = self._slug(service_name)
        service_ko_id = f"entity-filmnet-{service_slug}"
        candidates: list[CandidateKO] = []
        for link in links:
            candidate_id = self._candidate_id(batch_id, f"{root}:{link.workflow_name}")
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
                            "ko_id": f"claim-filmnet-{service_slug}-{self._slug(link.workflow_name)}",
                            "ko_type": "claim",
                            "domain": "operations",
                            "subject_ko_id": service_ko_id,
                            "predicate": "IMPLEMENTS_WORKFLOW",
                            "object": link.workflow_name,
                            "statement": link.summary,
                            "confidence": round(link.confidence, 2),
                            "owner": "TBD",
                            "steward": "TBD",
                            "trust": {
                                "authority": 0.88,
                                "evidence": link.confidence,
                                "freshness": 0.9,
                                "consistency": 0.9,
                                "composite": round((0.88 + link.confidence + 0.9 + 0.9) / 4, 2),
                            },
                        },
                        "workflow_context": {
                            "databases": link.databases,
                            "http_operations": link.http_operations,
                            "http_evidence": link.http_evidence,
                            "grpc_dependencies": link.grpc_dependencies,
                            "handlers": link.handlers,
                            "handler_evidence": link.handler_evidence,
                        },
                        "extraction": {
                            "source_ref": str(root),
                            "extracted_by": "workflow-linker",
                            "extracted_at": created_at,
                            "rationale": "Linked code-extracted signals into a higher-level business workflow claim.",
                            "transcript_ref": None,
                        },
                        "evidence": link.evidence,
                        "similar_kos": [],
                        "duplicate_probability": 0.12,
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
            )
        return candidates

    def _candidate_id(self, batch_id: str, seed: str) -> str:
        import hashlib

        return f"cko-{batch_id}-{hashlib.sha1(seed.encode('utf-8')).hexdigest()[:12]}"

    def _slug(self, value: str) -> str:
        slug = "".join(ch.lower() if ch.isalnum() else "-" for ch in value).strip("-")
        while "--" in slug:
            slug = slug.replace("--", "-")
        return slug
