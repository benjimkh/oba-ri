from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .workspace_status_review import StatusSemanticReviewEntry, WorkspaceStatusSemanticReviewer


@dataclass(frozen=True)
class StatusPriorityEntry:
    priority_score: int
    rationale: list[str]
    entry: StatusSemanticReviewEntry


@dataclass(frozen=True)
class StatusPriorityReview:
    batch_id: str
    total_entries: int
    prioritized_entries: list[StatusPriorityEntry]

    def to_markdown(self) -> str:
        lines = [
            f"# Status Semantic Priority Queue — {self.batch_id}",
            "",
            f"- Total prioritized entries: {len(self.prioritized_entries)} / {self.total_entries}",
            "",
            "| Priority | Database | Table | Column | Value | Meanings | Why Review First |",
            "| --- | --- | --- | --- | --- | --- | --- |",
        ]
        for item in self.prioritized_entries:
            entry = item.entry
            lines.append(
                f"| {item.priority_score} | {entry.database} | {entry.schema}.{entry.table} | {entry.column} | "
                f"{entry.value} | {', '.join(entry.meanings)} | {'; '.join(item.rationale)} |"
            )
        return "\n".join(lines) + "\n"


class WorkspaceStatusPriorityReviewer:
    """Ranks status-semantics candidates by BI impact for steward approval."""

    def __init__(self, workspace_root: Path) -> None:
        self._workspace_root = workspace_root
        self._reviewer = WorkspaceStatusSemanticReviewer(workspace_root)

    def review(self, batch_id: str | None = None) -> StatusPriorityReview:
        review = self._reviewer.review(batch_id=batch_id)
        prioritized = [
            StatusPriorityEntry(
                priority_score=score,
                rationale=rationale,
                entry=entry,
            )
            for entry in review.entries
            for score, rationale in [self._score(entry)]
            if score > 0
        ]
        prioritized.sort(
            key=lambda item: (
                -item.priority_score,
                item.entry.database,
                item.entry.schema,
                item.entry.table,
                item.entry.column,
                str(item.entry.value),
            )
        )
        return StatusPriorityReview(
            batch_id=review.batch_id,
            total_entries=review.total_candidates,
            prioritized_entries=prioritized,
        )

    def write_markdown(self, output_path: Path, batch_id: str | None = None) -> Path:
        output_path.write_text(self.review(batch_id=batch_id).to_markdown(), encoding="utf-8")
        return output_path

    def _score(self, entry: StatusSemanticReviewEntry) -> tuple[int, list[str]]:
        score = 0
        rationale: list[str] = []

        table_key = f"{entry.database}.{entry.schema}.{entry.table}".lower()
        column_key = entry.column.lower()
        meanings = {item.lower() for item in entry.meanings}

        if table_key in {
            "neptune_subscription.dbo.subscriptions",
            "watchstat.dbo.filmnetsubscriptions",
            "watchstat.dbo.filmnetsubscriptionshort",
        }:
            score += 100
            rationale.append("core subscriber-state table")
        if table_key in {
            "neptune_subscription.dbo.usertickets",
            "neptune_subscription.dbo.tickets",
        }:
            score += 90
            rationale.append("cinema ticket lifecycle")
        if table_key in {
            "neptune_subscription.dbo.transactions",
            "neptune_subscription.payment.tbl_paymenttransaction",
            "neptune_subscription.payment.tbl_subscriptionbystoremessage",
            "neptune_subscription.payment.tbl_directdebitaccount",
            "neptune_subscription.payment.tbl_directdebittransaction",
            "neptune_subscription.payment.tbl_paymenttransactiondigipay",
        }:
            score += 85
            rationale.append("payment or settlement lifecycle")
        if table_key in {
            "neptune_subscription.dbo.discountpolicies",
            "neptune_subscription.dbo.voucherpolicies",
        }:
            score += 70
            rationale.append("discount or voucher policy lifecycle")

        if column_key in {"status", "ticketstatus", "paymentstatus", "checkstatus", "transaction_status", "directdebit_status"}:
            score += 25
            rationale.append("canonical lifecycle/status field")
        if column_key in {"resultstatus", "httpstatus", "digipay_verify_status", "digipay_delivery_status", "digipay_refund_status"}:
            score += 10
            rationale.append("external outcome/status field")

        if meanings & {"active", "success", "succeeded", "pending", "failed", "unsubscribe", "suspend", "expired", "ready"}:
            score += 15
            rationale.append("contains executive-facing business state")

        if score == 0:
            return 0, []
        return score, rationale

