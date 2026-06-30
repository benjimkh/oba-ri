from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha1
from pathlib import Path

from oba.yaml_utils import load_yaml

from .models import CandidateKO, utc_now_iso
from .workspace import WorkspacePublishResult, WorkspacePublisher


@dataclass(frozen=True)
class MetricDefinition:
    name: str
    slug: str
    domain: str
    description: str
    formula: str
    business_questions: list[str]
    source_tables: list[str]
    related_entities: list[str]
    canonical_note: str | None = None


class WorkspaceMetricExtractor:
    """Publishes metric-definition and lineage Candidate KOs from existing Brain evidence."""

    def __init__(self, workspace_root: Path, brain_root: Path) -> None:
        self._workspace_root = workspace_root
        self._brain_root = brain_root
        self._publisher = WorkspacePublisher(workspace_root)

    def publish(self, *, batch_id: str) -> WorkspacePublishResult:
        table_ko_ids = self._load_table_ko_ids()
        candidates = self._build_candidates(batch_id=batch_id, table_ko_ids=table_ko_ids)
        return self._publisher.publish(batch_id=batch_id, candidates=candidates)

    def _load_table_ko_ids(self) -> dict[str, str]:
        batch_dir = self._workspace_root / "_pending" / "filmnet-db-semantics-v1-core"
        mapping: dict[str, str] = {}
        if not batch_dir.exists():
            return mapping
        for path in batch_dir.glob("*.cko.yaml"):
            payload = load_yaml(path.read_text(encoding="utf-8"))
            proposed = payload.get("proposed_ko", {})
            if proposed.get("ko_type") != "claim":
                continue
            if proposed.get("predicate") != "PRIMARY_QUERY_ANCHOR_FOR":
                continue
            subject_ko_id = proposed.get("subject_ko_id")
            query_object = proposed.get("object")
            if not isinstance(query_object, list):
                continue
            for item in query_object:
                mapping[str(item)] = str(subject_ko_id)
        return mapping

    def _build_candidates(self, *, batch_id: str, table_ko_ids: dict[str, str]) -> list[CandidateKO]:
        created_at = utc_now_iso()
        metrics = self._metric_catalog()
        candidates: list[CandidateKO] = []
        for metric in metrics:
            metric_ko_id = f"claim-filmnet-metric-{metric.slug}"
            candidates.append(self._metric_definition_candidate(batch_id, created_at, metric, metric_ko_id))
            seen_subject_ko_ids: set[str] = set()
            for query_intent in metric.related_entities:
                subject_ko_id = table_ko_ids.get(query_intent)
                if subject_ko_id is None or subject_ko_id in seen_subject_ko_ids:
                    continue
                seen_subject_ko_ids.add(subject_ko_id)
                candidates.append(
                    self._metric_lineage_candidate(
                        batch_id=batch_id,
                        created_at=created_at,
                        metric=metric,
                        metric_ko_id=metric_ko_id,
                        subject_ko_id=subject_ko_id,
                        query_intent=query_intent,
                    )
                )
        return candidates

    def _metric_definition_candidate(
        self,
        batch_id: str,
        created_at: str,
        metric: MetricDefinition,
        metric_ko_id: str,
    ) -> CandidateKO:
        candidate_id = self._candidate_id(batch_id, f"{metric.slug}:definition")
        evidence = self._metric_evidence_paths(metric)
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
                    "ko_id": metric_ko_id,
                    "ko_type": "claim",
                    "domain": metric.domain,
                    "subject_ko_id": "entity-filmnet-business-intelligence",
                    "predicate": "DEFINES_METRIC",
                    "object": metric.name,
                    "statement": f"{metric.name}: {metric.description} Formula: {metric.formula}",
                    "confidence": 0.9,
                    "owner": "TBD",
                    "steward": "TBD",
                    "trust": {
                        "authority": 0.88,
                        "evidence": 0.92,
                        "freshness": 0.9,
                        "consistency": 0.9,
                        "composite": 0.9,
                    },
                },
                "metric_context": {
                    "formula": metric.formula,
                    "source_tables": metric.source_tables,
                    "business_questions": metric.business_questions,
                    "canonical_note": metric.canonical_note,
                },
                "extraction": {
                    "source_ref": str(evidence[0]) if evidence else str(self._brain_root),
                    "extracted_by": "workspace-metric-extractor",
                    "extracted_at": created_at,
                    "rationale": "Derived from committed KPI reports and existing semantic database anchors.",
                    "transcript_ref": None,
                },
                "evidence": [str(item) for item in evidence],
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

    def _metric_lineage_candidate(
        self,
        *,
        batch_id: str,
        created_at: str,
        metric: MetricDefinition,
        metric_ko_id: str,
        subject_ko_id: str,
        query_intent: str,
    ) -> CandidateKO:
        candidate_id = self._candidate_id(batch_id, f"{metric.slug}:{subject_ko_id}:{query_intent}:lineage")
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
                    "ko_id": f"rel-filmnet-metric-{metric.slug}-{self._slug(subject_ko_id)}",
                    "ko_type": "relationship",
                    "domain": metric.domain,
                    "from_ko_id": metric_ko_id,
                    "relationship_type": "DERIVED_FROM_QUERY_ANCHOR",
                    "to_ko_id": subject_ko_id,
                    "description": f"{metric.name} depends on the query anchor represented by {query_intent}.",
                    "owner": "TBD",
                    "steward": "TBD",
                    "trust": {
                        "authority": 0.87,
                        "evidence": 0.89,
                        "freshness": 0.9,
                        "consistency": 0.9,
                        "composite": 0.89,
                    },
                },
                "lineage_context": {
                    "query_intent": query_intent,
                    "source_tables": metric.source_tables,
                },
                "extraction": {
                    "source_ref": str(self._brain_root / "05-Intelligence" / "kpi-report-2026-06-26.md"),
                    "extracted_by": "workspace-metric-extractor",
                    "extracted_at": created_at,
                    "rationale": f"Metric lineage inferred from KPI report logic and semantic query anchors for {query_intent}.",
                    "transcript_ref": None,
                },
                "evidence": [str(item) for item in self._metric_evidence_paths(metric)],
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

    def _metric_evidence_paths(self, metric: MetricDefinition) -> list[Path]:
        base = self._brain_root / "05-Intelligence"
        paths = [
            base / "kpi-report-2026-06-23.md",
            base / "kpi-report-2026-06-26.md",
        ]
        if metric.name in {"DAU (Watchstat)", "True Union DAU"}:
            return [base / "kpi-report-2026-06-26.md"]
        return paths

    def _metric_catalog(self) -> list[MetricDefinition]:
        return [
            MetricDefinition(
                name="Active Subscribers",
                slug="active-subscribers",
                domain="operations",
                description="Count of currently active, non-deleted subscriptions.",
                formula="COUNT(Subscriptions WHERE IsDeleted=0 AND ActiveTo > now)",
                business_questions=["How many active subscribers do we have right now?"],
                source_tables=["Neptune_Subscription.dbo.Subscriptions"],
                related_entities=["active-subscriptions", "subscription-status"],
            ),
            MetricDefinition(
                name="New Paid Subscriptions Today",
                slug="new-paid-subscriptions-today",
                domain="operations",
                description="Count of newly created paid subscriptions on the current date, excluding admin-issued and zero-value records.",
                formula="COUNT(Subscriptions WHERE IsDeleted=0 AND EffectiveAmount>0 AND IssueByAdmin=0 AND CreatedAt=today)",
                business_questions=["How many paid subscriptions were sold today?"],
                source_tables=["Neptune_Subscription.dbo.Subscriptions"],
                related_entities=["active-subscriptions", "subscription-lifecycle"],
            ),
            MetricDefinition(
                name="New Users Today",
                slug="new-users-today",
                domain="company",
                description="Count of newly registered non-deleted users on the current date.",
                formula="COUNT(Users WHERE IsDeleted=0 AND CreatedAt=today)",
                business_questions=["How many users registered today?"],
                source_tables=["Filmnet-Scrat.dbo.Users"],
                related_entities=["user-segmentation", "audience-analysis"],
            ),
            MetricDefinition(
                name="Total Registered Users",
                slug="total-registered-users",
                domain="company",
                description="Count of total registered non-deleted users.",
                formula="COUNT(Users WHERE IsDeleted=0)",
                business_questions=["How many registered users exist in total?"],
                source_tables=["Filmnet-Scrat.dbo.Users"],
                related_entities=["user-segmentation", "audience-analysis"],
            ),
            MetricDefinition(
                name="Expiring in 7 Days",
                slug="expiring-in-7-days",
                domain="operations",
                description="Count of active subscriptions whose `ActiveTo` falls within the next seven days.",
                formula="COUNT(Subscriptions WHERE IsDeleted=0 AND ActiveTo BETWEEN now AND now+7d)",
                business_questions=["How large is the near-term churn risk cohort?"],
                source_tables=["Neptune_Subscription.dbo.Subscriptions"],
                related_entities=["subscription-status", "subscription-lifecycle"],
            ),
            MetricDefinition(
                name="DAU (Watchstat)",
                slug="dau-watchstat",
                domain="analytics",
                description="Canonical daily active users who actually streamed content, as measured by Watchstat.",
                formula="COUNT(DISTINCT streaming users in Watchstat on report date)",
                business_questions=["How many users actually streamed content today?"],
                source_tables=["Watchstat.dbo.UserWatchedContents", "Watchstat.dbo.FilmnetUsers"],
                related_entities=["watch-time", "playback-analysis", "user-facts"],
                canonical_note="Use Watchstat as the canonical DAU source for streaming behavior.",
            ),
            MetricDefinition(
                name="DAU (Sessions)",
                slug="dau-sessions",
                domain="analytics",
                description="Secondary daily activity signal based on broader session-level updates, not limited to confirmed streaming.",
                formula="COUNT(DISTINCT session users on report date)",
                business_questions=["How many users were active by session-based activity today?"],
                source_tables=["Filmnet-Scrat.dbo.Sessions"],
                related_entities=["audience-analysis"],
                canonical_note="Sessions DAU is a secondary signal and should not replace Watchstat for streaming DAU.",
            ),
            MetricDefinition(
                name="True Union DAU",
                slug="true-union-dau",
                domain="analytics",
                description="Union of Watchstat and Sessions daily activity populations to capture total user activity across both measurement systems.",
                formula="COUNT(DISTINCT users in Watchstat UNION Sessions on report date)",
                business_questions=["What is the total daily active audience across both measurement systems?"],
                source_tables=["Watchstat.dbo.UserWatchedContents", "Filmnet-Scrat.dbo.Sessions"],
                related_entities=["watch-time", "audience-analysis"],
                canonical_note="Use when reporting total activity footprint; Watchstat remains canonical for actual streaming.",
            ),
            MetricDefinition(
                name="Subscription Revenue Today",
                slug="subscription-revenue-today",
                domain="finance",
                description="Total subscription revenue captured on the report day.",
                formula="SUM(subscription payment amounts for report date)",
                business_questions=["How much subscription revenue did we generate today?"],
                source_tables=[
                    "Neptune_Subscription.dbo.Transactions",
                    "Neptune_Subscription.payment.TBL_PaymentTransaction",
                ],
                related_entities=["revenue", "payment-conversion", "gateway-reconciliation"],
            ),
            MetricDefinition(
                name="Cinema Revenue Today",
                slug="cinema-revenue-today",
                domain="finance",
                description="Total cinema ticket revenue captured on the report day.",
                formula="SUM(cinema payment amounts for report date)",
                business_questions=["How much cinema revenue did we generate today?"],
                source_tables=[
                    "Neptune_Subscription.dbo.UserTickets",
                    "Neptune_Subscription.dbo.Tickets",
                    "Neptune_Subscription.dbo.Transactions",
                ],
                related_entities=["cinema-sales", "revenue"],
            ),
            MetricDefinition(
                name="Total Revenue Today",
                slug="total-revenue-today",
                domain="finance",
                description="Combined subscription and cinema revenue for the report day.",
                formula="Subscription Revenue Today + Cinema Revenue Today",
                business_questions=["What was total daily revenue today?"],
                source_tables=[
                    "Neptune_Subscription.dbo.Transactions",
                    "Neptune_Subscription.payment.TBL_PaymentTransaction",
                    "Neptune_Subscription.dbo.UserTickets",
                ],
                related_entities=["revenue", "payment-conversion", "cinema-sales"],
            ),
            MetricDefinition(
                name="Cinema Tickets Today",
                slug="cinema-tickets-today",
                domain="products",
                description="Count of cinema tickets issued or purchased on the report day.",
                formula="COUNT(UserTickets/Tickets for report date)",
                business_questions=["How many cinema tickets were sold today?"],
                source_tables=["Neptune_Subscription.dbo.UserTickets", "Neptune_Subscription.dbo.Tickets"],
                related_entities=["cinema-sales", "ticket-redemption"],
            ),
        ]

    def _candidate_id(self, batch_id: str, seed: str) -> str:
        return f"cko-{batch_id}-{sha1(seed.encode('utf-8')).hexdigest()[:12]}"

    def _slug(self, value: str) -> str:
        slug = "".join(ch.lower() if ch.isalnum() else "-" for ch in value).strip("-")
        while "--" in slug:
            slug = slug.replace("--", "-")
        return slug
