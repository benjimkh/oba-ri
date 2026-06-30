from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha1
from pathlib import Path

from oba.yaml_utils import load_yaml

from .models import CandidateKO, utc_now_iso
from .workspace import WorkspacePublishResult, WorkspacePublisher


@dataclass(frozen=True)
class RoutingIntent:
    intent: str
    aliases: list[str]
    metric_names: list[str]
    join_path_slugs: list[str]
    anchor_intents: list[str]
    canonical_source_note: str
    business_questions: list[str]


class WorkspaceRoutingExtractor:
    """Publishes BI question-routing knowledge from existing semantic, metric, and cross-db batches."""

    def __init__(self, workspace_root: Path) -> None:
        self._workspace_root = workspace_root
        self._publisher = WorkspacePublisher(workspace_root)

    def publish(self, *, batch_id: str) -> WorkspacePublishResult:
        metric_ids, join_path_ids, anchor_subjects = self._load_indices()
        candidates = self._build_candidates(
            batch_id=batch_id,
            metric_ids=metric_ids,
            join_path_ids=join_path_ids,
            anchor_subjects=anchor_subjects,
        )
        return self._publisher.publish(batch_id=batch_id, candidates=candidates)

    def _load_indices(self) -> tuple[dict[str, str], dict[str, str], dict[str, list[str]]]:
        metric_ids: dict[str, str] = {}
        join_path_ids: dict[str, str] = {}
        anchor_subjects: dict[str, list[str]] = {}

        metrics_dir = self._workspace_root / "_pending" / "filmnet-metrics-v1-core"
        if metrics_dir.exists():
            for path in metrics_dir.glob("*.cko.yaml"):
                payload = load_yaml(path.read_text(encoding="utf-8"))
                proposed = payload.get("proposed_ko", {})
                if proposed.get("predicate") == "DEFINES_METRIC":
                    metric_ids[str(proposed.get("object"))] = str(proposed.get("ko_id"))

        crossdb_dir = self._workspace_root / "_pending" / "filmnet-crossdb-v1-core"
        if crossdb_dir.exists():
            for path in crossdb_dir.glob("*.cko.yaml"):
                payload = load_yaml(path.read_text(encoding="utf-8"))
                proposed = payload.get("proposed_ko", {})
                if proposed.get("predicate") == "USES_CROSS_DATABASE_JOIN_PATH":
                    ko_id = str(proposed.get("ko_id"))
                    slug = ko_id.removeprefix("claim-filmnet-crossdb-")
                    join_path_ids[slug] = ko_id

        semantics_dir = self._workspace_root / "_pending" / "filmnet-db-semantics-v1-core"
        if semantics_dir.exists():
            for path in semantics_dir.glob("*.cko.yaml"):
                payload = load_yaml(path.read_text(encoding="utf-8"))
                proposed = payload.get("proposed_ko", {})
                if proposed.get("predicate") != "PRIMARY_QUERY_ANCHOR_FOR":
                    continue
                intents = proposed.get("object")
                if not isinstance(intents, list):
                    continue
                for item in intents:
                    anchor_subjects.setdefault(str(item), []).append(str(proposed.get("subject_ko_id")))

        return metric_ids, join_path_ids, anchor_subjects

    def _build_candidates(
        self,
        *,
        batch_id: str,
        metric_ids: dict[str, str],
        join_path_ids: dict[str, str],
        anchor_subjects: dict[str, list[str]],
    ) -> list[CandidateKO]:
        created_at = utc_now_iso()
        candidates: list[CandidateKO] = []
        for intent in self._intent_catalog():
            route_ko_id = f"claim-filmnet-routing-{self._slug(intent.intent)}"
            metric_ko_refs = [metric_ids[name] for name in intent.metric_names if name in metric_ids]
            join_ko_refs = [join_path_ids[slug] for slug in intent.join_path_slugs if slug in join_path_ids]
            anchor_ko_refs: list[str] = []
            for anchor_intent in intent.anchor_intents:
                anchor_ko_refs.extend(anchor_subjects.get(anchor_intent, []))
            anchor_ko_refs = sorted(set(anchor_ko_refs))

            candidates.append(
                self._route_definition_candidate(
                    batch_id=batch_id,
                    created_at=created_at,
                    intent=intent,
                    route_ko_id=route_ko_id,
                    metric_ko_refs=metric_ko_refs,
                    join_ko_refs=join_ko_refs,
                    anchor_ko_refs=anchor_ko_refs,
                )
            )
            candidates.extend(
                self._route_edges(
                    batch_id=batch_id,
                    created_at=created_at,
                    route_ko_id=route_ko_id,
                    metric_ko_refs=metric_ko_refs,
                    join_ko_refs=join_ko_refs,
                    anchor_ko_refs=anchor_ko_refs,
                )
            )
        return candidates

    def _route_definition_candidate(
        self,
        *,
        batch_id: str,
        created_at: str,
        intent: RoutingIntent,
        route_ko_id: str,
        metric_ko_refs: list[str],
        join_ko_refs: list[str],
        anchor_ko_refs: list[str],
    ) -> CandidateKO:
        candidate_id = self._candidate_id(batch_id, f"{intent.intent}:route")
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
                    "ko_id": route_ko_id,
                    "ko_type": "claim",
                    "domain": "operations",
                    "subject_ko_id": "entity-filmnet-business-intelligence",
                    "predicate": "ROUTES_BI_QUESTION_INTENT",
                    "object": intent.aliases,
                    "statement": (
                        f"Questions about '{intent.intent}' should route to metrics {intent.metric_names}, "
                        f"join paths {intent.join_path_slugs}, and anchors {intent.anchor_intents}."
                    ),
                    "confidence": 0.89,
                    "owner": "TBD",
                    "steward": "TBD",
                    "trust": {
                        "authority": 0.86,
                        "evidence": 0.9,
                        "freshness": 0.95,
                        "consistency": 0.9,
                        "composite": 0.9,
                    },
                },
                "routing_context": {
                    "intent": intent.intent,
                    "aliases": intent.aliases,
                    "metric_ko_ids": metric_ko_refs,
                    "join_path_ko_ids": join_ko_refs,
                    "anchor_ko_ids": anchor_ko_refs,
                    "canonical_source_note": intent.canonical_source_note,
                    "business_questions": intent.business_questions,
                },
                "extraction": {
                    "source_ref": str(self._workspace_root),
                    "extracted_by": "workspace-routing-extractor",
                    "extracted_at": created_at,
                    "rationale": "Mapped BI natural-language intents onto previously extracted metric, anchor, and cross-database knowledge.",
                    "transcript_ref": None,
                },
                "evidence": [
                    str(self._workspace_root / "_pending" / "filmnet-metrics-v1-core"),
                    str(self._workspace_root / "_pending" / "filmnet-crossdb-v1-core"),
                    str(self._workspace_root / "_pending" / "filmnet-db-semantics-v1-core"),
                ],
                "similar_kos": [],
                "duplicate_probability": 0.08,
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

    def _route_edges(
        self,
        *,
        batch_id: str,
        created_at: str,
        route_ko_id: str,
        metric_ko_refs: list[str],
        join_ko_refs: list[str],
        anchor_ko_refs: list[str],
    ) -> list[CandidateKO]:
        candidates: list[CandidateKO] = []
        for target in metric_ko_refs:
            candidates.append(self._edge_candidate(batch_id, created_at, route_ko_id, "RESOLVES_TO_METRIC", target))
        for target in join_ko_refs:
            candidates.append(self._edge_candidate(batch_id, created_at, route_ko_id, "USES_JOIN_PATH", target))
        for target in anchor_ko_refs:
            candidates.append(self._edge_candidate(batch_id, created_at, route_ko_id, "STARTS_FROM_QUERY_ANCHOR", target))
        return candidates

    def _edge_candidate(
        self,
        batch_id: str,
        created_at: str,
        from_ko_id: str,
        relationship_type: str,
        to_ko_id: str,
    ) -> CandidateKO:
        candidate_id = self._candidate_id(batch_id, f"{from_ko_id}:{relationship_type}:{to_ko_id}")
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
                    "ko_id": f"rel-{self._slug(from_ko_id)}-{self._slug(relationship_type)}-{self._slug(to_ko_id)}",
                    "ko_type": "relationship",
                    "domain": "operations",
                    "from_ko_id": from_ko_id,
                    "relationship_type": relationship_type,
                    "to_ko_id": to_ko_id,
                    "description": f"{from_ko_id} {relationship_type} {to_ko_id}.",
                    "owner": "TBD",
                    "steward": "TBD",
                    "trust": {
                        "authority": 0.85,
                        "evidence": 0.88,
                        "freshness": 0.95,
                        "consistency": 0.9,
                        "composite": 0.9,
                    },
                },
                "extraction": {
                    "source_ref": str(self._workspace_root),
                    "extracted_by": "workspace-routing-extractor",
                    "extracted_at": created_at,
                    "rationale": "Routing edge generated from the BI question-intent routing catalog.",
                    "transcript_ref": None,
                },
                "evidence": [str(self._workspace_root)],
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

    def _intent_catalog(self) -> list[RoutingIntent]:
        return [
            RoutingIntent(
                intent="active-subscribers",
                aliases=["active subscribers", "subscriber base", "current subs"],
                metric_names=["Active Subscribers", "Expiring in 7 Days"],
                join_path_slugs=["subscription-operational-vs-analytics-facts"],
                anchor_intents=["active-subscriptions", "subscription-status"],
                canonical_source_note="Use Neptune_Subscription operational records for current-state subscriber counts.",
                business_questions=[
                    "How many active subscribers do we have?",
                    "How large is the expiring cohort?",
                ],
            ),
            RoutingIntent(
                intent="churn-risk",
                aliases=["churn", "expiring subs", "renewal risk"],
                metric_names=["Expiring in 7 Days", "Active Subscribers"],
                join_path_slugs=["subscription-user-activity", "subscription-operational-vs-analytics-facts"],
                anchor_intents=["subscription-lifecycle", "subscription-status"],
                canonical_source_note="Start from Neptune_Subscription, then add Watchstat activity only if the question asks about behavior before churn.",
                business_questions=[
                    "Which cohort is at risk of churn?",
                    "How big is the seven-day renewal pressure window?",
                ],
            ),
            RoutingIntent(
                intent="new-users-and-conversion",
                aliases=["new users", "user growth", "signup conversion"],
                metric_names=["New Users Today", "New Paid Subscriptions Today", "Total Registered Users"],
                join_path_slugs=["subscription-user-activity"],
                anchor_intents=["user-segmentation", "audience-analysis", "subscription-lifecycle"],
                canonical_source_note="User creation comes from Filmnet-Scrat; paid conversion comes from Neptune_Subscription.",
                business_questions=[
                    "How many new users registered today?",
                    "How many converted into paid subscriptions?",
                ],
            ),
            RoutingIntent(
                intent="dau-and-engagement",
                aliases=["DAU", "daily active users", "engagement"],
                metric_names=["DAU (Watchstat)", "DAU (Sessions)", "True Union DAU"],
                join_path_slugs=["subscription-user-activity", "content-catalog-to-playback"],
                anchor_intents=["watch-time", "playback-analysis", "audience-analysis"],
                canonical_source_note="Use Watchstat as canonical streaming DAU; Sessions is secondary; union only when total footprint is required.",
                business_questions=[
                    "How many users actually streamed today?",
                    "What is the total daily active audience footprint?",
                ],
            ),
            RoutingIntent(
                intent="watch-time-and-title-performance",
                aliases=["watch time", "title performance", "content performance"],
                metric_names=["DAU (Watchstat)"],
                join_path_slugs=["content-catalog-to-playback"],
                anchor_intents=["content-performance", "watch-time", "playback-analysis"],
                canonical_source_note="Start from Filmnet-Scrat content metadata and resolve playback behavior in Watchstat.",
                business_questions=[
                    "Which titles drove the most streaming activity?",
                    "How does title metadata connect to playback?",
                ],
            ),
            RoutingIntent(
                intent="subscription-revenue",
                aliases=["subscription revenue", "svod revenue", "paid revenue"],
                metric_names=["Subscription Revenue Today", "Total Revenue Today"],
                join_path_slugs=["subscription-operational-vs-analytics-facts"],
                anchor_intents=["revenue", "payment-conversion", "gateway-reconciliation"],
                canonical_source_note="Revenue comes from Neptune_Subscription transaction and payment tables.",
                business_questions=[
                    "How much subscription revenue did we generate?",
                    "Which payment path produced that revenue?",
                ],
            ),
            RoutingIntent(
                intent="cinema-revenue",
                aliases=["cinema revenue", "ticket revenue", "cinema sales"],
                metric_names=["Cinema Revenue Today", "Cinema Tickets Today", "Total Revenue Today"],
                join_path_slugs=["ticket-sales-and-cinema-revenue"],
                anchor_intents=["cinema-sales", "cinema-revenue", "ticket-redemption"],
                canonical_source_note="Use Neptune_Subscription ticket ownership and transaction tables; use Filmnet-Scrat ticket product data only for catalog context.",
                business_questions=[
                    "How much cinema revenue did we generate?",
                    "How many tickets sold and which products drove them?",
                ],
            ),
            RoutingIntent(
                intent="voucher-performance",
                aliases=["voucher", "discount", "promotion performance"],
                metric_names=["Subscription Revenue Today"],
                join_path_slugs=[],
                anchor_intents=["voucher-redemption", "promotion-performance", "promotion-impact"],
                canonical_source_note="Voucher and discount analysis should start from Neptune_Subscription voucher, policy, and transaction tables.",
                business_questions=[
                    "Which voucher policy performs best?",
                    "How do discounts affect subscription revenue?",
                ],
            ),
        ]

    def _candidate_id(self, batch_id: str, seed: str) -> str:
        return f"cko-{batch_id}-{sha1(seed.encode('utf-8')).hexdigest()[:12]}"

    def _slug(self, value: str) -> str:
        slug = "".join(ch.lower() if ch.isalnum() else "-" for ch in value).strip("-")
        while "--" in slug:
            slug = slug.replace("--", "-")
        return slug
