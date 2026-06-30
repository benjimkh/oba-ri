from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .query_planner import QueryPlan, SemanticFilter, WorkspaceQueryPlanner


@dataclass(frozen=True)
class ExecutionStage:
    order: int
    name: str
    objective: str
    tables: list[str]
    outputs: list[str]
    notes: list[str]


@dataclass(frozen=True)
class ExecutionPlan:
    question: str
    intent: str
    confidence: float
    fact_tables: list[str]
    dimension_tables: list[str]
    semantic_filters: list[SemanticFilter]
    time_scope: str
    required_checks: list[str]
    canonical_source_note: str
    stages: list[ExecutionStage]


class QueryExecutionPlanner:
    """Converts a routed QueryPlan into a staged pre-SQL BI execution plan."""

    def __init__(self, workspace_root: Path) -> None:
        self._query_planner = WorkspaceQueryPlanner(workspace_root)

    def plan(self, question: str) -> ExecutionPlan:
        query_plan = self._query_planner.plan(question)
        fact_tables = self._fact_tables(query_plan)
        dimension_tables = self._dimension_tables(query_plan, fact_tables)
        time_scope = self._time_scope(query_plan)
        required_checks = self._required_checks(query_plan)

        stages = [
            ExecutionStage(
                order=1,
                name="Resolve Metric Scope",
                objective="Confirm the primary KPI and reporting window before touching any query engine.",
                tables=[],
                outputs=["resolved-metric-scope", "time-window"],
                notes=[
                    f"Intent: {query_plan.intent}",
                    f"Canonical note: {query_plan.canonical_source_note}",
                ],
            ),
            ExecutionStage(
                order=2,
                name="Load Fact Tables",
                objective="Load the smallest fact-bearing table set that can answer the core question.",
                tables=fact_tables,
                outputs=["fact-frame"],
                notes=self._fact_notes(query_plan, fact_tables),
            ),
            ExecutionStage(
                order=3,
                name="Attach Dimensions",
                objective="Enrich facts with the minimum required dimensions for grouping, filtering, or explanation.",
                tables=dimension_tables,
                outputs=["enriched-frame"],
                notes=self._dimension_notes(query_plan, dimension_tables),
            ),
            ExecutionStage(
                order=4,
                name="Apply Cross-Database Paths",
                objective="Apply any cross-database reconciliation or correlation required by the intent.",
                tables=query_plan.source_tables,
                outputs=["joined-frame"],
                notes=self._join_notes(query_plan),
            ),
            ExecutionStage(
                order=5,
                name="Validate And Explain",
                objective="Run validation checks and prepare the explanation layer before result delivery.",
                tables=[],
                outputs=["validated-result", "explanation-brief"],
                notes=required_checks,
            ),
        ]

        return ExecutionPlan(
            question=question,
            intent=query_plan.intent,
            confidence=query_plan.confidence,
            fact_tables=fact_tables,
            dimension_tables=dimension_tables,
            semantic_filters=query_plan.semantic_filters,
            time_scope=time_scope,
            required_checks=required_checks,
            canonical_source_note=query_plan.canonical_source_note,
            stages=stages,
        )

    def _fact_tables(self, plan: QueryPlan) -> list[str]:
        priority_terms = (
            "subscriptions",
            "transactions",
            "paymenttransaction",
            "userwatchedcontents",
            "filmnetsubscriptions",
            "dailysubscription",
            "monthlysubscription",
            "filmnetusers",
            "usertickets",
            "contentvisitstatistic",
            "searchlog",
            "sessions",
        )
        facts: list[str] = []
        for table in plan.source_tables:
            lowered = table.lower()
            if any(term in lowered for term in priority_terms):
                facts.append(table)
        return facts or plan.source_tables[:2]

    def _dimension_tables(self, plan: QueryPlan, fact_tables: list[str]) -> list[str]:
        dimensions: list[str] = []
        for table in plan.source_tables:
            if table in fact_tables:
                continue
            dimensions.append(table)
        return dimensions

    def _time_scope(self, plan: QueryPlan) -> str:
        intent = plan.intent
        if any(term in intent for term in ["revenue", "today", "new-users"]):
            return "current-day"
        if "dau" in intent:
            return "daily-comparison-window"
        if "churn" in intent:
            return "next-7-days-plus-baseline"
        return "question-dependent"

    def _required_checks(self, plan: QueryPlan) -> list[str]:
        checks = [
            "Verify row scope matches the business question before aggregation.",
            "Confirm whether deleted or admin-issued records must be excluded.",
        ]
        for semantic_filter in plan.semantic_filters:
            checks.append(
                f"Validate semantic filter {semantic_filter.schema}.{semantic_filter.table}.{semantic_filter.column}="
                f"{semantic_filter.value} ({semantic_filter.meaning})."
            )
        if "dau" in plan.intent:
            checks.append("Compare Watchstat and Sessions populations before explaining movement.")
        if "revenue" in plan.intent:
            checks.append("Validate whether totals include both subscription and cinema components.")
        if "active-subscribers" in plan.intent or "churn" in plan.intent:
            checks.append("Confirm ActiveTo / expiration logic against the canonical subscription source.")
        return checks

    def _fact_notes(self, plan: QueryPlan, fact_tables: list[str]) -> list[str]:
        notes = [f"Primary facts should come from: {', '.join(fact_tables)}."]
        for semantic_filter in plan.semantic_filters:
            notes.append(
                f"Apply semantic filter {semantic_filter.schema}.{semantic_filter.table}.{semantic_filter.column}="
                f"{semantic_filter.value} ({semantic_filter.meaning})."
            )
        if "dau" in plan.intent:
            notes.append("Treat Watchstat fact tables as canonical for actual streaming behavior.")
        if "cinema" in plan.intent:
            notes.append("Cinema finance questions require ticket ownership plus transaction evidence.")
        return notes

    def _dimension_notes(self, plan: QueryPlan, dimension_tables: list[str]) -> list[str]:
        notes = []
        if dimension_tables:
            notes.append(f"Join only the dimensions needed for explanation: {', '.join(dimension_tables)}.")
        else:
            notes.append("No extra dimensions required unless the user asks for breakdowns.")
        if "content" in plan.intent or "watch" in plan.intent:
            notes.append("Content metadata dimensions should come from Filmnet-Scrat first.")
        return notes

    def _join_notes(self, plan: QueryPlan) -> list[str]:
        if not plan.join_path_ko_ids:
            return ["No cross-database join path is required for the resolved intent."]
        return [f"Apply join-path knowledge from: {', '.join(plan.join_path_ko_ids)}."]
