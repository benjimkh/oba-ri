from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path

from oba.oae.database.live_evidence import FilmnetLiveEvidenceExtractor
from oba.oae.database.live_metrics import (
    DAUSourceAssessment,
    LiveKPISnapshot,
    TicketSourceSample,
    TransactionSourceAnalysis,
)
from oba.yaml_utils import load_yaml


class FakeRunner:
    def snapshot(self) -> LiveKPISnapshot:
        return LiveKPISnapshot(
            snapshot_date=date(2026, 6, 30),
            active_subscribers_strict=124643,
            active_subscribers_loose=125002,
            expiring_7d_strict=15605,
            new_paid_subscriptions_today=182,
            new_users_today=316,
            total_registered_users=14332495,
            cinema_tickets_today=64,
            subscription_revenue_today_from_subscriptions=155683000,
            successful_transaction_amount_today=16500000,
        )

    def analyze_transaction_sources(self) -> TransactionSourceAnalysis:
        return TransactionSourceAnalysis(
            inferred_cinema_source_type=2,
            evidence_samples=[
                TicketSourceSample(
                    transaction_id="tx-1",
                    title="Ticket A",
                    source_id="ticket-1",
                    source_type=2,
                    payment_status=2,
                    effective_price=825000,
                    created_at=datetime(2026, 6, 30, 9, 53, tzinfo=timezone.utc),
                    matched_ticket_ids=["ticket-1"],
                    matched_subscription_ids=[],
                )
            ],
            rationale="type 2 maps to tickets",
        )

    def assess_dau_sources(self) -> DAUSourceAssessment:
        return DAUSourceAssessment(
            sessions_index_columns=["SeqId", "UserId", "Id"],
            user_watched_contents_index_columns=["Id"],
            content_visit_statistic_max_action_time=datetime(2023, 11, 16, 22, 37, 58, tzinfo=timezone.utc),
            sessions_live_distinct_query_safe=False,
            watchstat_live_distinct_query_safe=False,
            status="unresolved",
            rationale="No indexed distinct-user path; stale fallback table.",
        )


def test_live_evidence_extractor_publishes_approved_candidates(tmp_path: Path) -> None:
    workspace_root = tmp_path / ".workspace"
    extractor = FilmnetLiveEvidenceExtractor(
        workspace_root=workspace_root,
        runner=FakeRunner(),
        source_host="10.101.6.62",
    )

    result = extractor.publish(batch_id="filmnet-live-sql-v1-core")

    assert result.files
    payload = load_yaml(result.files[0].read_text(encoding="utf-8"))
    assert payload["status"] == "approved"
    assert payload["steward"]["action"] == "approved"
    assert payload["extraction"]["source_ref"] == "sqlserver://10.101.6.62"
