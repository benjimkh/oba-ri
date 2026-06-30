from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha1
from pathlib import Path

from oba.yaml_utils import load_yaml

from .models import CandidateKO, utc_now_iso
from .workspace import WorkspacePublishResult, WorkspacePublisher


@dataclass(frozen=True)
class TableCandidate:
    database: str
    schema: str
    table: str
    ko_id: str
    path: Path

    @property
    def fq_name(self) -> str:
        return f"{self.database}.{self.schema}.{self.table}"


@dataclass(frozen=True)
class RelationshipCandidate:
    from_ko_id: str
    to_ko_id: str
    description: str
    path: Path


@dataclass(frozen=True)
class SemanticMapping:
    concept_name: str
    concept_slug: str
    domain: str
    description: str
    query_intents: list[str]
    business_questions: list[str]


class WorkspaceSemanticExtractor:
    """Derives business-facing query knowledge from existing pending database CKOs."""

    def __init__(self, workspace_root: Path) -> None:
        self._workspace_root = workspace_root
        self._publisher = WorkspacePublisher(workspace_root)

    def publish(self, *, batch_id: str, source_batches: list[str]) -> WorkspacePublishResult:
        tables, relationships = self._load_batches(source_batches)
        candidates = self._build_candidates(batch_id=batch_id, tables=tables, relationships=relationships)
        return self._publisher.publish(batch_id=batch_id, candidates=candidates)

    def _load_batches(self, source_batches: list[str]) -> tuple[list[TableCandidate], list[RelationshipCandidate]]:
        tables: list[TableCandidate] = []
        relationships: list[RelationshipCandidate] = []
        for batch in source_batches:
            batch_dir = self._workspace_root / "_pending" / batch
            if not batch_dir.exists():
                continue
            for path in sorted(batch_dir.glob("*.cko.yaml")):
                payload = load_yaml(path.read_text(encoding="utf-8"))
                proposed = payload.get("proposed_ko", {})
                ko_type = proposed.get("ko_type")
                if ko_type == "entity" and proposed.get("entity_type") == "database-table":
                    table = self._parse_table(proposed, path)
                    if table is not None:
                        tables.append(table)
                elif ko_type == "relationship" and proposed.get("relationship_type") == "FOREIGN_KEY_TO":
                    relationships.append(
                        RelationshipCandidate(
                            from_ko_id=str(proposed.get("from_ko_id")),
                            to_ko_id=str(proposed.get("to_ko_id")),
                            description=str(proposed.get("description")),
                            path=path,
                        )
                    )
        return tables, relationships

    def _parse_table(self, proposed: dict[str, object], path: Path) -> TableCandidate | None:
        name = str(proposed.get("name", ""))
        parts = name.split(".")
        if len(parts) != 3:
            return None
        return TableCandidate(
            database=parts[0],
            schema=parts[1],
            table=parts[2],
            ko_id=str(proposed.get("ko_id")),
            path=path,
        )

    def _build_candidates(
        self,
        *,
        batch_id: str,
        tables: list[TableCandidate],
        relationships: list[RelationshipCandidate],
    ) -> list[CandidateKO]:
        created_at = utc_now_iso()
        candidates: list[CandidateKO] = []
        by_ko_id = {table.ko_id: table for table in tables}

        produced_entities: set[str] = set()
        for table in tables:
            mapping = self._mapping_for(table)
            if mapping is None:
                continue
            entity_ko_id = f"entity-filmnet-business-{mapping.concept_slug}"
            if entity_ko_id not in produced_entities:
                candidates.append(self._business_entity_candidate(batch_id, created_at, table, mapping, entity_ko_id))
                produced_entities.add(entity_ko_id)

            candidates.append(self._table_mapping_candidate(batch_id, created_at, table, mapping, entity_ko_id))
            related = self._related_tables(table, by_ko_id, relationships)
            candidates.append(self._query_anchor_candidate(batch_id, created_at, table, mapping, related))

        return candidates

    def _business_entity_candidate(
        self,
        batch_id: str,
        created_at: str,
        table: TableCandidate,
        mapping: SemanticMapping,
        entity_ko_id: str,
    ) -> CandidateKO:
        candidate_id = self._candidate_id(batch_id, f"{entity_ko_id}:entity")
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
                    "ko_id": entity_ko_id,
                    "ko_type": "entity",
                    "domain": mapping.domain,
                    "name": mapping.concept_name,
                    "entity_type": "business-entity",
                    "description": mapping.description,
                    "attributes": {
                        "query_intents": mapping.query_intents,
                        "seed_database": table.database,
                    },
                    "owner": "TBD",
                    "steward": "TBD",
                    "trust": {
                        "authority": 0.82,
                        "evidence": 0.86,
                        "freshness": 0.95,
                        "consistency": 0.9,
                        "composite": 0.88,
                    },
                },
                "extraction": {
                    "source_ref": str(table.path),
                    "extracted_by": "workspace-semantic-extractor",
                    "extracted_at": created_at,
                    "rationale": f"Derived business entity from database table naming and previously extracted database knowledge for {table.fq_name}.",
                    "transcript_ref": None,
                },
                "evidence": [str(table.path)],
                "similar_kos": [],
                "duplicate_probability": 0.15,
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

    def _table_mapping_candidate(
        self,
        batch_id: str,
        created_at: str,
        table: TableCandidate,
        mapping: SemanticMapping,
        entity_ko_id: str,
    ) -> CandidateKO:
        candidate_id = self._candidate_id(batch_id, f"{table.ko_id}:{entity_ko_id}:mapping")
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
                    "ko_id": f"rel-{self._slug(table.database)}-{self._slug(table.table)}-{mapping.concept_slug}",
                    "ko_type": "relationship",
                    "domain": mapping.domain,
                    "from_ko_id": table.ko_id,
                    "relationship_type": "MODELS_BUSINESS_ENTITY",
                    "to_ko_id": entity_ko_id,
                    "description": f"{table.fq_name} is a primary technical representation of the {mapping.concept_name} business concept.",
                    "owner": "TBD",
                    "steward": "TBD",
                    "trust": {
                        "authority": 0.84,
                        "evidence": 0.88,
                        "freshness": 0.95,
                        "consistency": 0.9,
                        "composite": 0.89,
                    },
                },
                "semantic_context": {
                    "query_intents": mapping.query_intents,
                    "business_questions": mapping.business_questions,
                },
                "extraction": {
                    "source_ref": str(table.path),
                    "extracted_by": "workspace-semantic-extractor",
                    "extracted_at": created_at,
                    "rationale": mapping.description,
                    "transcript_ref": None,
                },
                "evidence": [str(table.path)],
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

    def _query_anchor_candidate(
        self,
        batch_id: str,
        created_at: str,
        table: TableCandidate,
        mapping: SemanticMapping,
        related: list[TableCandidate],
    ) -> CandidateKO:
        candidate_id = self._candidate_id(batch_id, f"{table.ko_id}:query-anchor")
        neighbor_names = [item.fq_name for item in related[:6]]
        if not neighbor_names:
            neighbor_names = self._fallback_related_tables(table)
        statement = (
            f"{table.fq_name} should be treated as a primary query anchor for {mapping.concept_name} questions. "
            f"Common join neighbors: {neighbor_names}."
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
                    "ko_id": f"claim-{self._slug(table.database)}-{self._slug(table.table)}-query-anchor",
                    "ko_type": "claim",
                    "domain": "operations",
                    "subject_ko_id": table.ko_id,
                    "predicate": "PRIMARY_QUERY_ANCHOR_FOR",
                    "object": mapping.query_intents,
                    "statement": statement,
                    "confidence": 0.83,
                    "owner": "TBD",
                    "steward": "TBD",
                    "trust": {
                        "authority": 0.82,
                        "evidence": 0.85,
                        "freshness": 0.95,
                        "consistency": 0.88,
                        "composite": 0.88,
                    },
                },
                "query_context": {
                    "business_questions": mapping.business_questions,
                    "related_tables": neighbor_names,
                },
                "extraction": {
                    "source_ref": str(table.path),
                    "extracted_by": "workspace-semantic-extractor",
                    "extracted_at": created_at,
                    "rationale": "Inferred from table naming and observed foreign-key neighborhood.",
                    "transcript_ref": None,
                },
                "evidence": [str(table.path)] + [str(item.path) for item in related[:6]],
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

    def _related_tables(
        self,
        table: TableCandidate,
        by_ko_id: dict[str, TableCandidate],
        relationships: list[RelationshipCandidate],
    ) -> list[TableCandidate]:
        results: list[TableCandidate] = []
        seen: set[str] = set()
        for relationship in relationships:
            neighbor_ko_id: str | None = None
            if relationship.from_ko_id == table.ko_id:
                neighbor_ko_id = relationship.to_ko_id
            elif relationship.to_ko_id == table.ko_id:
                neighbor_ko_id = relationship.from_ko_id
            if neighbor_ko_id is None or neighbor_ko_id not in by_ko_id or neighbor_ko_id in seen:
                continue
            neighbor = by_ko_id[neighbor_ko_id]
            if neighbor.database != table.database:
                continue
            seen.add(neighbor_ko_id)
            results.append(neighbor)
        results.sort(key=lambda item: item.table.lower())
        return results

    def _mapping_for(self, table: TableCandidate) -> SemanticMapping | None:
        key = table.table.lower()
        mappings: dict[str, SemanticMapping] = {
            "subscriptions": SemanticMapping(
                concept_name="Subscription",
                concept_slug="subscription",
                domain="operations",
                description="Customer subscription lifecycle records, including activation, suspension, expiration, and renewal state.",
                query_intents=["active-subscriptions", "subscription-lifecycle", "subscription-status"],
                business_questions=[
                    "How many active subscriptions do we have?",
                    "Which subscriptions churned or suspended?",
                ],
            ),
            "subscriptionplans": SemanticMapping(
                concept_name="Subscription Plan",
                concept_slug="subscription-plan",
                domain="products",
                description="Commercial subscription offerings that determine duration, packaging, and pricing logic.",
                query_intents=["plan-performance", "plan-pricing", "plan-conversion"],
                business_questions=[
                    "Which plans convert best?",
                    "Which plan drives the most revenue?",
                ],
            ),
            "subscriptionplanprices": SemanticMapping(
                concept_name="Subscription Plan Pricing",
                concept_slug="subscription-plan-pricing",
                domain="finance",
                description="Plan price points and pricing variants used to calculate payable subscription amounts.",
                query_intents=["plan-pricing", "revenue-per-plan"],
                business_questions=[
                    "What is the current price per plan?",
                    "How does plan price affect conversion?",
                ],
            ),
            "transactions": SemanticMapping(
                concept_name="Subscription Transaction",
                concept_slug="subscription-transaction",
                domain="finance",
                description="Commercial transactions attached to subscription purchases, discounts, and payment outcomes.",
                query_intents=["payment-conversion", "revenue", "failed-payments"],
                business_questions=[
                    "How many subscription purchases succeeded?",
                    "Which transactions failed and why?",
                ],
            ),
            "tbl_paymenttransaction": SemanticMapping(
                concept_name="Payment Transaction",
                concept_slug="payment-transaction",
                domain="finance",
                description="Gateway-facing transaction records used to process and reconcile subscription payments.",
                query_intents=["gateway-failures", "gateway-reconciliation", "payment-latency"],
                business_questions=[
                    "Which gateways fail most often?",
                    "Which transactions require reconciliation?",
                ],
            ),
            "tbl_paymenttransactiondigipay": SemanticMapping(
                concept_name="Digipay Payment Transaction",
                concept_slug="digipay-payment-transaction",
                domain="finance",
                description="Digipay-specific payment records attached to the broader subscription payment flow.",
                query_intents=["digipay-failures", "gateway-comparison"],
                business_questions=[
                    "How is Digipay performing versus other gateways?",
                ],
            ),
            "vouchers": SemanticMapping(
                concept_name="Voucher",
                concept_slug="voucher",
                domain="marketing",
                description="Redeemable voucher artifacts used to grant or discount subscription purchases.",
                query_intents=["voucher-redemption", "promotion-performance"],
                business_questions=[
                    "Which vouchers are redeemed most often?",
                    "Which campaigns drive voucher usage?",
                ],
            ),
            "voucherpolicies": SemanticMapping(
                concept_name="Voucher Policy",
                concept_slug="voucher-policy",
                domain="marketing",
                description="Voucher policy and campaign rules controlling voucher eligibility, duration, and linked subscription plans.",
                query_intents=["voucher-policy-analysis", "promotion-impact"],
                business_questions=[
                    "Which voucher policy drives the best conversion?",
                ],
            ),
            "usertickets": SemanticMapping(
                concept_name="Cinema Ticket Ownership",
                concept_slug="cinema-ticket-ownership",
                domain="products",
                description="User-owned cinema or event ticket records linked to purchased ticket products.",
                query_intents=["ticket-redemption", "cinema-sales"],
                business_questions=[
                    "How many cinema tickets were purchased and used?",
                ],
            ),
            "tickets": SemanticMapping(
                concept_name="Ticket Product",
                concept_slug="ticket-product",
                domain="products",
                description="Ticket catalog entries and related commercial ticket products.",
                query_intents=["ticket-catalog", "cinema-sales"],
                business_questions=[
                    "Which ticket products sell most often?",
                ],
            ),
            "videocontents": SemanticMapping(
                concept_name="Content Title",
                concept_slug="content-title",
                domain="products",
                description="Core Filmnet content catalog entries representing movies, series, or other playable titles.",
                query_intents=["content-catalog", "content-performance", "playback-analysis"],
                business_questions=[
                    "Which titles drive the most engagement?",
                    "What metadata exists for a given content title?",
                ],
            ),
            "users": SemanticMapping(
                concept_name="User Account",
                concept_slug="user-account",
                domain="company",
                description="Primary Filmnet user account records used for identity, entitlement, and audience analysis.",
                query_intents=["user-segmentation", "audience-analysis", "account-activity"],
                business_questions=[
                    "How many unique users do we have?",
                    "Which users belong to a given segment?",
                ],
            ),
            "userprofiles": SemanticMapping(
                concept_name="User Profile",
                concept_slug="user-profile",
                domain="products",
                description="Per-account viewing profiles and profile-level personalization metadata.",
                query_intents=["profile-engagement", "household-usage"],
                business_questions=[
                    "How many profiles are active per account?",
                ],
            ),
            "devices": SemanticMapping(
                concept_name="Device",
                concept_slug="device",
                domain="technology",
                description="Registered user device records used for device footprint, access, and playback analysis.",
                query_intents=["device-footprint", "platform-analysis"],
                business_questions=[
                    "Which device classes dominate usage?",
                ],
            ),
            "bookmarks": SemanticMapping(
                concept_name="Bookmark",
                concept_slug="bookmark",
                domain="products",
                description="Saved content markers connecting users to titles they intend to return to.",
                query_intents=["bookmark-engagement", "content-intent"],
                business_questions=[
                    "Which titles are most frequently bookmarked?",
                ],
            ),
            "comments": SemanticMapping(
                concept_name="Comment",
                concept_slug="comment",
                domain="products",
                description="User-generated comment and discussion records attached to content or platform interactions.",
                query_intents=["community-engagement", "comment-activity"],
                business_questions=[
                    "Which titles generate the most comments?",
                ],
            ),
            "videocontentusersactions": SemanticMapping(
                concept_name="Content User Action",
                concept_slug="content-user-action",
                domain="analytics",
                description="Behavioral actions connecting users and content titles for engagement and recommendation analysis.",
                query_intents=["engagement-analysis", "recommendation-signals"],
                business_questions=[
                    "Which user actions correlate with retention?",
                ],
            ),
            "searchlog": SemanticMapping(
                concept_name="Search Event",
                concept_slug="search-event",
                domain="analytics",
                description="Search activity records used to understand discovery behavior and unmet content demand.",
                query_intents=["search-analysis", "discovery-funnel"],
                business_questions=[
                    "What are users searching for?",
                    "Which searches fail to convert into playback?",
                ],
            ),
            "userwatchedcontents": SemanticMapping(
                concept_name="Playback Session",
                concept_slug="playback-session",
                domain="analytics",
                description="Observed user playback records that anchor content consumption analysis.",
                query_intents=["watch-time", "playback-analysis", "completion-analysis"],
                business_questions=[
                    "Which titles were actually watched?",
                    "How much watch time did users generate?",
                ],
            ),
            "userwatchcontentdetail": SemanticMapping(
                concept_name="Playback Detail",
                concept_slug="playback-detail",
                domain="analytics",
                description="Playback detail rows that enrich session-level viewing events with finer-grained behavior.",
                query_intents=["playback-detail", "quality-analysis"],
                business_questions=[
                    "What detail-level playback data exists per watch session?",
                ],
            ),
            "contentvisitstatistic": SemanticMapping(
                concept_name="Content Visit Statistic",
                concept_slug="content-visit-statistic",
                domain="analytics",
                description="Aggregated title visitation metrics used to monitor title discovery and visits.",
                query_intents=["content-traffic", "visit-analysis"],
                business_questions=[
                    "Which titles get the most visits?",
                ],
            ),
            "dailysubscription": SemanticMapping(
                concept_name="Daily Subscription Snapshot",
                concept_slug="daily-subscription-snapshot",
                domain="analytics",
                description="Daily subscription aggregates used to track subscriber growth and churn over time.",
                query_intents=["daily-subscriber-trend", "churn-trend"],
                business_questions=[
                    "How did subscriptions change day by day?",
                ],
            ),
            "monthlysubscription": SemanticMapping(
                concept_name="Monthly Subscription Snapshot",
                concept_slug="monthly-subscription-snapshot",
                domain="analytics",
                description="Monthly subscription aggregates for executive trend reporting and retention analysis.",
                query_intents=["monthly-subscriber-trend", "retention-reporting"],
                business_questions=[
                    "How is subscription growth trending monthly?",
                ],
            ),
            "dailyvisit": SemanticMapping(
                concept_name="Daily Visit Snapshot",
                concept_slug="daily-visit-snapshot",
                domain="analytics",
                description="Daily visit aggregates used for top-line traffic and usage reporting.",
                query_intents=["daily-traffic", "visit-trend"],
                business_questions=[
                    "How many visits do we receive each day?",
                ],
            ),
            "monthlyvisit": SemanticMapping(
                concept_name="Monthly Visit Snapshot",
                concept_slug="monthly-visit-snapshot",
                domain="analytics",
                description="Monthly visit aggregates for executive usage trend reporting.",
                query_intents=["monthly-traffic", "visit-trend"],
                business_questions=[
                    "How do visits trend month over month?",
                ],
            ),
            "filmnetsubscriptions": SemanticMapping(
                concept_name="Analytics Subscription Fact",
                concept_slug="analytics-subscription-fact",
                domain="analytics",
                description="Analytics-oriented subscription fact table supporting downstream BI reporting.",
                query_intents=["subscriber-facts", "subscription-reporting"],
                business_questions=[
                    "Which analytics fact table should power subscriber reporting?",
                ],
            ),
            "filmnetusers": SemanticMapping(
                concept_name="Analytics User Fact",
                concept_slug="analytics-user-fact",
                domain="analytics",
                description="Analytics-oriented user fact table supporting audience and activity reporting.",
                query_intents=["user-facts", "audience-reporting"],
                business_questions=[
                    "Which analytics fact table should power user reporting?",
                ],
            ),
        }
        return mappings.get(key)

    def _fallback_related_tables(self, table: TableCandidate) -> list[str]:
        fallbacks: dict[str, list[str]] = {
            "subscriptions": [
                "Neptune_Subscription.dbo.SubscriptionPlans",
                "Neptune_Subscription.dbo.Transactions",
                "Neptune_Subscription.dbo.UsedDiscounts",
                "Neptune_Subscription.dbo.UsedVouchers",
            ],
            "subscriptionplans": [
                "Neptune_Subscription.dbo.SubscriptionPlanPrices",
                "Neptune_Subscription.dbo.SubscriptionPlanDiscounts",
                "Neptune_Subscription.dbo.SubscriptionPlanGroups",
                "Neptune_Subscription.dbo.VoucherPolicies",
            ],
            "transactions": [
                "Neptune_Subscription.dbo.Subscriptions",
                "Neptune_Subscription.dbo.DiscountPolicies",
                "Neptune_Subscription.dbo.VoucherPolicies",
                "Neptune_Subscription.payment.TBL_PaymentTransaction",
            ],
            "videocontents": [
                "Filmnet-Scrat.dbo.VideoContentCategories",
                "Filmnet-Scrat.dbo.VideoContentTags",
                "Filmnet-Scrat.dbo.Bookmarks",
                "Filmnet-Scrat.dbo.Comments",
                "Filmnet-Scrat.dbo.VideoContentUsersActions",
            ],
            "users": [
                "Filmnet-Scrat.dbo.UserProfiles",
                "Filmnet-Scrat.dbo.Devices",
                "Filmnet-Scrat.dbo.Bookmarks",
                "Filmnet-Scrat.dbo.Comments",
                "Filmnet-Scrat.dbo.WalletTransactions",
            ],
            "userwatchedcontents": [
                "Watchstat.dbo.UserWatchContentDetail",
                "Watchstat.dbo.VideoContents",
                "Watchstat.dbo.ContentVisitStatistic",
                "Watchstat.dbo.FilmnetUsers",
            ],
            "searchlog": [
                "Watchstat.dbo.VideoContents",
                "Watchstat.dbo.FilmnetUsers",
            ],
        }
        return fallbacks.get(table.table.lower(), ["none observed"])

    def _candidate_id(self, batch_id: str, seed: str) -> str:
        return f"cko-{batch_id}-{sha1(seed.encode('utf-8')).hexdigest()[:12]}"

    def _slug(self, value: str) -> str:
        slug = "".join(ch.lower() if ch.isalnum() else "-" for ch in value).strip("-")
        while "--" in slug:
            slug = slug.replace("--", "-")
        return slug
