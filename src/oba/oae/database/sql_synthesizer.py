from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .execution_planner import ExecutionPlan, QueryExecutionPlanner


@dataclass(frozen=True)
class QueryFilter:
    field: str
    operator: str
    value: str
    rationale: str


@dataclass(frozen=True)
class QueryAggregation:
    name: str
    expression: str
    rationale: str


@dataclass(frozen=True)
class QueryJoin:
    table: str
    join_type: str
    condition_hint: str
    rationale: str


@dataclass(frozen=True)
class SQLQuerySpec:
    database: str
    purpose: str
    fact_table: str
    dimensions: list[str]
    aggregations: list[QueryAggregation]
    filters: list[QueryFilter]
    joins: list[QueryJoin]
    group_by: list[str]
    order_by: list[str]
    limit: int | None
    notes: list[str]


@dataclass(frozen=True)
class SQLSynthesisPlan:
    question: str
    intent: str
    confidence: float
    canonical_source_note: str
    specs: list[SQLQuerySpec]
    reconciliation_notes: list[str]


class SQLSpecSynthesizer:
    """Builds deterministic per-database SQL specs from an ExecutionPlan."""

    def __init__(self, workspace_root: Path) -> None:
        self._execution_planner = QueryExecutionPlanner(workspace_root)

    def plan(self, question: str) -> SQLSynthesisPlan:
        execution_plan = self._execution_planner.plan(question)
        specs = self._specs_for(execution_plan)
        return SQLSynthesisPlan(
            question=question,
            intent=execution_plan.intent,
            confidence=execution_plan.confidence,
            canonical_source_note=execution_plan.canonical_source_note,
            specs=specs,
            reconciliation_notes=self._reconciliation_notes(execution_plan),
        )

    def _specs_for(self, plan: ExecutionPlan) -> list[SQLQuerySpec]:
        builders = {
            "active-subscribers": self._active_subscribers_specs,
            "churn-risk": self._churn_risk_specs,
            "new-users-and-conversion": self._new_users_and_conversion_specs,
            "dau-and-engagement": self._dau_specs,
            "watch-time-and-title-performance": self._watch_time_specs,
            "subscription-revenue": self._subscription_revenue_specs,
            "cinema-revenue": self._cinema_revenue_specs,
            "voucher-performance": self._voucher_performance_specs,
        }
        builder = builders.get(plan.intent, self._generic_specs)
        return builder(plan)

    def _active_subscribers_specs(self, plan: ExecutionPlan) -> list[SQLQuerySpec]:
        return [
            SQLQuerySpec(
                database="Neptune_Subscription",
                purpose="Current operational subscriber count and near-term expiry cohort.",
                fact_table="Neptune_Subscription.dbo.Subscriptions",
                dimensions=[],
                aggregations=[
                    QueryAggregation("active_subscribers", "COUNT(*)", "Primary active subscriber KPI."),
                    QueryAggregation("expiring_in_7_days", "COUNT(*) WITH expiry window", "Seven-day churn-risk cohort."),
                ],
                filters=self._merge_semantic_filters(
                    base_filters=[
                        QueryFilter("IsDeleted", "=", "0", "Exclude deleted subscriptions."),
                        QueryFilter("ActiveTo", ">", "now", "Keep currently active subscriptions."),
                    ],
                    plan=plan,
                    fact_table="Neptune_Subscription.dbo.Subscriptions",
                ),
                joins=[],
                group_by=[],
                order_by=[],
                limit=None,
                notes=[
                    "Use Neptune_Subscription as canonical operational source.",
                    "If expiry analysis is requested, add a second windowed aggregation on ActiveTo BETWEEN now AND now+7d.",
                ],
            ),
            SQLQuerySpec(
                database="Watchstat",
                purpose="Analytics-side subscriber trend reconciliation.",
                fact_table="Watchstat.dbo.FilmnetSubscriptions",
                dimensions=["Watchstat.dbo.DailySubscription", "Watchstat.dbo.MonthlySubscription"],
                aggregations=[
                    QueryAggregation("analytics_subscription_population", "COUNT(*) or latest snapshot", "Reconcile operational vs analytics subscriber counts."),
                ],
                filters=[],
                joins=[
                    QueryJoin("Watchstat.dbo.DailySubscription", "LEFT", "snapshot-date alignment", "Daily trend comparison."),
                    QueryJoin("Watchstat.dbo.MonthlySubscription", "LEFT", "snapshot-month alignment", "Monthly trend comparison."),
                ],
                group_by=[],
                order_by=[],
                limit=None,
                notes=["Run only when reconciliation or trend comparison is requested."],
            ),
        ]

    def _churn_risk_specs(self, plan: ExecutionPlan) -> list[SQLQuerySpec]:
        return [
            SQLQuerySpec(
                database="Neptune_Subscription",
                purpose="Identify expiring subscriptions and churn-risk cohorts.",
                fact_table="Neptune_Subscription.dbo.Subscriptions",
                dimensions=[],
                aggregations=[
                    QueryAggregation("expiring_in_7_days", "COUNT(*)", "Primary churn-risk cohort size."),
                ],
                filters=self._merge_semantic_filters(
                    base_filters=[
                        QueryFilter("IsDeleted", "=", "0", "Exclude deleted subscriptions."),
                        QueryFilter("ActiveTo", "BETWEEN", "now..now+7d", "Focus on near-term expirations."),
                    ],
                    plan=plan,
                    fact_table="Neptune_Subscription.dbo.Subscriptions",
                ),
                joins=[],
                group_by=[],
                order_by=["ActiveTo ASC"],
                limit=None,
                notes=["If behavioral context is needed, reconcile with Watchstat using the subscription-user-activity path."],
            )
        ]

    def _new_users_and_conversion_specs(self, plan: ExecutionPlan) -> list[SQLQuerySpec]:
        return [
            SQLQuerySpec(
                database="Filmnet-Scrat",
                purpose="Daily new user registrations and total user base.",
                fact_table="Filmnet-Scrat.dbo.Users",
                dimensions=[],
                aggregations=[
                    QueryAggregation("new_users_today", "COUNT(*)", "Daily registration count."),
                    QueryAggregation("total_registered_users", "COUNT(*)", "Total non-deleted user base."),
                ],
                filters=self._merge_semantic_filters(
                    base_filters=[
                        QueryFilter("IsDeleted", "=", "0", "Exclude deleted users."),
                    ],
                    plan=plan,
                    fact_table="Filmnet-Scrat.dbo.Users",
                ),
                joins=[],
                group_by=[],
                order_by=[],
                limit=None,
                notes=["Use CreatedAt=current day for new user counts."],
            ),
            SQLQuerySpec(
                database="Neptune_Subscription",
                purpose="Daily paid conversion from subscription issuance.",
                fact_table="Neptune_Subscription.dbo.Subscriptions",
                dimensions=[],
                aggregations=[
                    QueryAggregation("new_paid_subscriptions_today", "COUNT(*)", "Daily paid subscription conversion."),
                ],
                filters=self._merge_semantic_filters(
                    base_filters=[
                        QueryFilter("IsDeleted", "=", "0", "Exclude deleted subscriptions."),
                        QueryFilter("EffectiveAmount", ">", "0", "Keep paid subscriptions only."),
                        QueryFilter("IssueByAdmin", "=", "0", "Exclude admin-issued subscriptions."),
                    ],
                    plan=plan,
                    fact_table="Neptune_Subscription.dbo.Subscriptions",
                ),
                joins=[],
                group_by=[],
                order_by=[],
                limit=None,
                notes=["Use CreatedAt=current day for same-day conversion comparison."],
            ),
        ]

    def _dau_specs(self, plan: ExecutionPlan) -> list[SQLQuerySpec]:
        return [
            SQLQuerySpec(
                database="Watchstat",
                purpose="Candidate streaming DAU source that requires a steward-approved query path before live execution.",
                fact_table="Watchstat.dbo.UserWatchedContents",
                dimensions=["Watchstat.dbo.FilmnetUsers", "Watchstat.dbo.ContentVisitStatistic", "Watchstat.dbo.VideoContents"],
                aggregations=[
                    QueryAggregation("dau_watchstat_candidate", "COUNT(DISTINCT user)", "Candidate streaming DAU if a DBA-approved path exists."),
                ],
                filters=self._merge_semantic_filters(
                    base_filters=[
                        QueryFilter("watch_date", "=", "report-day", "Daily streaming population."),
                    ],
                    plan=plan,
                    fact_table="Watchstat.dbo.UserWatchedContents",
                ),
                joins=[
                    QueryJoin("Watchstat.dbo.FilmnetUsers", "LEFT", "user identity bridge", "Attach user population context."),
                    QueryJoin("Watchstat.dbo.VideoContents", "LEFT", "content identity bridge", "Enable title-level segmentation."),
                    QueryJoin("Watchstat.dbo.ContentVisitStatistic", "LEFT", "content/date alignment", "Investigate title traffic impact."),
                ],
                group_by=[],
                order_by=[],
                limit=None,
                notes=[
                    "Raw DISTINCT-user queries against UserWatchedContents are not assumed safe on production-like hosts without steward-approved indexing or DBA guidance.",
                    "Use as the semantic DAU source only after validating the physical query path.",
                ],
            ),
            SQLQuerySpec(
                database="Filmnet-Scrat",
                purpose="Secondary session-based DAU signal that also requires a production-safe query path.",
                fact_table="Filmnet-Scrat.dbo.Sessions",
                dimensions=["Filmnet-Scrat.dbo.Users"],
                aggregations=[
                    QueryAggregation("dau_sessions_candidate", "COUNT(DISTINCT user)", "Secondary session-driven activity signal."),
                ],
                filters=self._merge_semantic_filters(
                    base_filters=[
                        QueryFilter("LastSeenVideoContentDate", "=", "report-day", "Approximate session-side daily activity."),
                    ],
                    plan=plan,
                    fact_table="Filmnet-Scrat.dbo.Sessions",
                ),
                joins=[
                    QueryJoin("Filmnet-Scrat.dbo.Users", "LEFT", "user identity bridge", "Attach account context."),
                ],
                group_by=[],
                order_by=[],
                limit=None,
                notes=[
                    "Do not treat this as canonical streaming DAU without Watchstat comparison.",
                    "LastSeenVideoContentDate queryability must be verified on the live host before using this path in production.",
                ],
            ),
        ]

    def _watch_time_specs(self, plan: ExecutionPlan) -> list[SQLQuerySpec]:
        return [
            SQLQuerySpec(
                database="Watchstat",
                purpose="Title-level playback behavior and watch-time analysis.",
                fact_table="Watchstat.dbo.UserWatchedContents",
                dimensions=["Watchstat.dbo.VideoContents", "Watchstat.dbo.ContentVisitStatistic"],
                aggregations=[
                    QueryAggregation("watch_sessions", "COUNT(*)", "Playback volume per title."),
                    QueryAggregation("watch_time", "SUM(duration or watched seconds)", "Core watch-time measure if available."),
                ],
                filters=[],
                joins=[
                    QueryJoin("Watchstat.dbo.VideoContents", "LEFT", "content identity bridge", "Connect playback to title identifiers."),
                    QueryJoin("Watchstat.dbo.ContentVisitStatistic", "LEFT", "content/date alignment", "Compare playback to visit volume."),
                ],
                group_by=["content"],
                order_by=["watch_time DESC", "watch_sessions DESC"],
                limit=100,
                notes=["After Watchstat ranking, enrich titles from Filmnet-Scrat metadata if needed."],
            ),
            SQLQuerySpec(
                database="Filmnet-Scrat",
                purpose="Catalog metadata enrichment for top titles.",
                fact_table="Filmnet-Scrat.dbo.VideoContents",
                dimensions=[],
                aggregations=[],
                filters=[],
                joins=[],
                group_by=[],
                order_by=[],
                limit=None,
                notes=["Use only for metadata enrichment, not canonical playback volume."],
            ),
        ]

    def _subscription_revenue_specs(self, plan: ExecutionPlan) -> list[SQLQuerySpec]:
        return [
            SQLQuerySpec(
                database="Neptune_Subscription",
                purpose="Subscription revenue from issued subscription records, with transaction data used only for reconciliation.",
                fact_table="Neptune_Subscription.dbo.Subscriptions",
                dimensions=["Neptune_Subscription.dbo.Transactions", "Neptune_Subscription.payment.TBL_PaymentTransaction"],
                aggregations=[
                    QueryAggregation("subscription_revenue_today", "SUM(EffectiveAmount)", "Primary subscription revenue measure."),
                    QueryAggregation("paid_subscription_count", "COUNT(*)", "Volume of revenue-contributing subscriptions."),
                ],
                filters=self._merge_semantic_filters(
                    base_filters=[
                        QueryFilter("CreatedAt", "=", "report-day", "Daily subscription issuance window."),
                        QueryFilter("EffectiveAmount", ">", "0", "Keep paid subscriptions only."),
                        QueryFilter("IssueByAdmin", "=", "0", "Exclude admin-issued subscriptions."),
                    ],
                    plan=plan,
                    fact_table="Neptune_Subscription.dbo.Subscriptions",
                ),
                joins=[
                    QueryJoin(
                        "Neptune_Subscription.dbo.Transactions",
                        "LEFT",
                        "Subscriptions.Transaction_Fk -> Transactions.Id",
                        "Use only for payment-event reconciliation when needed.",
                    ),
                    QueryJoin(
                        "Neptune_Subscription.payment.TBL_PaymentTransaction",
                        "LEFT",
                        "transaction/payment bridge",
                        "Attach gateway-side payment details and reconciliation context.",
                    ),
                ],
                group_by=[],
                order_by=[],
                limit=None,
                notes=[
                    "Use Subscriptions as the primary current-day subscription revenue source.",
                    "Use payment transaction detail only when the question asks about gateway behavior or reconciliation.",
                ],
            )
        ]

    def _cinema_revenue_specs(self, plan: ExecutionPlan) -> list[SQLQuerySpec]:
        return [
            SQLQuerySpec(
                database="Neptune_Subscription",
                purpose="Cinema ticket revenue and transaction analysis.",
                fact_table="Neptune_Subscription.dbo.Transactions",
                dimensions=["Neptune_Subscription.dbo.UserTickets", "Neptune_Subscription.dbo.Tickets"],
                aggregations=[
                    QueryAggregation("cinema_transactions_today", "COUNT(*)", "Successful cinema transaction volume."),
                    QueryAggregation("cinema_revenue_today", "SUM(EffectivePrice)", "Daily cinema revenue from successful transaction records."),
                ],
                filters=self._merge_semantic_filters(
                    base_filters=[
                        QueryFilter("CreatedAt", "=", "report-day", "Current-day cinema sales window."),
                        QueryFilter("PaymentStatus", "=", "2", "Keep successful cinema payments."),
                        QueryFilter("SourceType", "=", "2", "Live evidence on 10.101.6.62 shows SourceType=2 maps to cinema ticket transactions."),
                    ],
                    plan=plan,
                    fact_table="Neptune_Subscription.dbo.Transactions",
                ),
                joins=[
                    QueryJoin(
                        "Neptune_Subscription.dbo.UserTickets",
                        "LEFT",
                        "UserTickets.TransactionId -> Transactions.Id",
                        "Resolve the ticket ownership records attached to successful cinema transactions.",
                    ),
                    QueryJoin(
                        "Neptune_Subscription.dbo.Tickets",
                        "LEFT",
                        "Transactions.SourceId -> Tickets.Id",
                        "Resolve ticket product metadata.",
                    ),
                ],
                group_by=[],
                order_by=[],
                limit=None,
                notes=[
                    "Live evidence on 10.101.6.62 indicates cinema revenue should be anchored on Transactions where SourceType=2.",
                    "Filmnet-Scrat.dbo.Tickets may be used afterward for catalog enrichment only.",
                ],
            ),
            SQLQuerySpec(
                database="Filmnet-Scrat",
                purpose="Ticket product enrichment for cinema reporting.",
                fact_table="Filmnet-Scrat.dbo.Tickets",
                dimensions=[],
                aggregations=[],
                filters=self._merge_semantic_filters(
                    base_filters=[],
                    plan=plan,
                    fact_table="Neptune_Subscription.dbo.Vouchers",
                ),
                joins=[],
                group_by=[],
                order_by=[],
                limit=None,
                notes=["Use only to add ticket product metadata, not as canonical cinema revenue source."],
            ),
        ]

    def _voucher_performance_specs(self, plan: ExecutionPlan) -> list[SQLQuerySpec]:
        fact_table = "Neptune_Subscription.dbo.Vouchers"
        return [
            SQLQuerySpec(
                database="Neptune_Subscription",
                purpose="Voucher redemption, policy performance, and discount impact.",
                fact_table=fact_table,
                dimensions=[
                    "Neptune_Subscription.dbo.VoucherPolicies",
                    "Neptune_Subscription.dbo.UsedVouchers",
                    "Neptune_Subscription.dbo.Transactions",
                ],
                aggregations=[
                    QueryAggregation("voucher_redemptions", "COUNT(*)", "Voucher usage volume."),
                    QueryAggregation("voucher_attributed_revenue", "SUM(transaction amount)", "Revenue affected by voucher usage."),
                ],
                filters=self._merge_semantic_filters(
                    base_filters=[],
                    plan=plan,
                    fact_table=fact_table,
                ),
                joins=[
                    QueryJoin(
                        "Neptune_Subscription.dbo.VoucherPolicies",
                        "LEFT",
                        "Vouchers.VoucherPolicyId -> VoucherPolicies.Id",
                        "Resolve voucher policy and campaign rules.",
                    ),
                    QueryJoin(
                        "Neptune_Subscription.dbo.UsedVouchers",
                        "LEFT",
                        "policy or voucher redemption bridge",
                        "Resolve redeemed voucher events.",
                    ),
                    QueryJoin(
                        "Neptune_Subscription.dbo.Transactions",
                        "LEFT",
                        "voucher transaction bridge",
                        "Measure revenue impact.",
                    ),
                ],
                group_by=["voucher_policy"],
                order_by=["voucher_redemptions DESC", "voucher_attributed_revenue DESC"],
                limit=100,
                notes=["Start from voucher policy if the question is campaign-oriented instead of voucher-code-oriented."],
            )
        ]

    def _generic_specs(self, plan: ExecutionPlan) -> list[SQLQuerySpec]:
        fact_table = plan.fact_tables[0] if plan.fact_tables else (plan.dimension_tables[0] if plan.dimension_tables else "unknown")
        return [
            SQLQuerySpec(
                database=self._database_of(fact_table),
                purpose="Generic BI query spec derived from execution plan.",
                fact_table=fact_table,
                dimensions=plan.dimension_tables,
                aggregations=[],
                filters=[],
                joins=[QueryJoin(table, "LEFT", "to be derived from planner context", "Attach supporting dimensions.") for table in plan.dimension_tables],
                group_by=[],
                order_by=[],
                limit=None,
                notes=[plan.canonical_source_note],
            )
        ]

    def _reconciliation_notes(self, plan: ExecutionPlan) -> list[str]:
        notes = list(plan.required_checks)
        if len({self._database_of(table) for table in plan.fact_tables + plan.dimension_tables if table != "unknown"}) > 1:
            notes.append("This plan crosses database boundaries and requires explicit identity or entity reconciliation.")
        if "Watchstat" in " ".join(plan.fact_tables + plan.dimension_tables) and "Filmnet-Scrat" in " ".join(plan.fact_tables + plan.dimension_tables):
            notes.append("When Watchstat and Filmnet-Scrat disagree, prefer Watchstat for actual streaming behavior and Scrat for metadata.")
        if "Neptune_Subscription" in " ".join(plan.fact_tables + plan.dimension_tables):
            notes.append("Operational subscription and payment records remain the source of truth for current-state subscriber and revenue answers.")
        return notes

    def _database_of(self, table: str) -> str:
        if "." not in table:
            return "unknown"
        return table.split(".", 1)[0]

    def _merge_semantic_filters(
        self,
        *,
        base_filters: list[QueryFilter],
        plan: ExecutionPlan,
        fact_table: str,
    ) -> list[QueryFilter]:
        results = list(base_filters)
        seen = {(item.field, item.operator, item.value) for item in results}
        fact_key = self._canonical_table_key(fact_table)
        for semantic_filter in plan.semantic_filters:
            semantic_key = self._canonical_table_key(
                f"{semantic_filter.database}.{semantic_filter.schema}.{semantic_filter.table}"
            )
            if semantic_key != fact_key:
                continue
            candidate = QueryFilter(
                semantic_filter.column,
                "=",
                str(semantic_filter.value),
                f"Semantic state filter for '{semantic_filter.meaning}'.",
            )
            identity = (candidate.field, candidate.operator, candidate.value)
            if identity in seen:
                continue
            seen.add(identity)
            results.append(candidate)
        return results

    def _canonical_table_key(self, table_name: str) -> str:
        return ".".join(part.lower() for part in table_name.split("."))
