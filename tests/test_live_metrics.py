from __future__ import annotations

from datetime import date, datetime, timezone

from oba.oae.database.live_metrics import FilmnetLiveMetricRunner


class FakeExecutor:
    def __init__(self, scalar_map: dict[str, object], rows_map: dict[str, list[tuple[object, ...]]]) -> None:
        self.scalar_map = scalar_map
        self.rows_map = rows_map

    def scalar(self, sql: str) -> object:
        normalized_sql = " ".join(sql.split())
        matches = [
            (key, value)
            for key, value in self.scalar_map.items()
            if " ".join(key.split()) in normalized_sql
        ]
        if matches:
            matches.sort(key=lambda item: len(item[0]), reverse=True)
            return matches[0][1]
        raise KeyError(sql)

    def rows(self, sql: str) -> list[tuple[object, ...]]:
        normalized_sql = " ".join(sql.split())
        matches = [
            (key, value)
            for key, value in self.rows_map.items()
            if " ".join(key.split()) in normalized_sql
        ]
        if matches:
            matches.sort(key=lambda item: len(item[0]), reverse=True)
            return matches[0][1]
        raise KeyError(sql)


def test_snapshot_uses_proven_kpi_queries() -> None:
    runner = FilmnetLiveMetricRunner(
        FakeExecutor(
            scalar_map={
                "SELECT CAST(GETDATE() AS date)": date(2026, 6, 30),
                "WHERE IsDeleted = 0 AND ActiveTo > SYSDATETIMEOFFSET() AND Status = 2": 124643,
                "WHERE IsDeleted = 0 AND ActiveTo > SYSDATETIMEOFFSET()": 125002,
                "AND ActiveTo <= DATEADD(day, 7, SYSDATETIMEOFFSET())": 15605,
                "SELECT COUNT(*) FROM [Neptune_Subscription].[dbo].[Subscriptions] WITH (NOLOCK) WHERE IsDeleted = 0 AND EffectiveAmount > 0 AND IssueByAdmin = 0": 182,
                "FROM [Filmnet-Scrat].[dbo].[Users] WITH (NOLOCK) WHERE IsDeleted = 0 AND CreatedAt": 316,
                "FROM [Filmnet-Scrat].[dbo].[Users] WITH (NOLOCK) WHERE IsDeleted = 0": 14332495,
                "FROM [Neptune_Subscription].[dbo].[UserTickets] WITH (NOLOCK)": 64,
                "SELECT COALESCE(SUM(CAST(EffectiveAmount AS bigint)), 0) FROM [Neptune_Subscription].[dbo].[Subscriptions] WITH (NOLOCK)": 155683000,
                "SELECT COALESCE(SUM(CAST(EffectivePrice AS bigint)), 0) FROM [Neptune_Subscription].[dbo].[Transactions] WITH (NOLOCK)": 16500000,
            },
            rows_map={},
        )
    )

    snapshot = runner.snapshot()

    assert snapshot.snapshot_date == date(2026, 6, 30)
    assert snapshot.active_subscribers_strict == 124643
    assert snapshot.subscription_revenue_today_from_subscriptions == 155683000
    assert snapshot.successful_transaction_amount_today == 16500000


def test_transaction_source_analysis_inferrs_cinema_ticket_mapping() -> None:
    created_at = datetime(2026, 6, 30, 9, 53, tzinfo=timezone.utc)
    runner = FilmnetLiveMetricRunner(
        FakeExecutor(
            scalar_map={},
            rows_map={
                "FROM [Neptune_Subscription].[dbo].[Transactions]": [
                    ("tx-1", "Ticket A", "ticket-1", 2, 2, 825000, created_at),
                    ("tx-2", "Ticket B", "ticket-2", 2, 1, 1650000, created_at),
                ],
                "FROM [Neptune_Subscription].[dbo].[Tickets]": [("ticket-1",), ("ticket-2",)],
                "FROM [Neptune_Subscription].[dbo].[Subscriptions]": [],
            },
        )
    )

    analysis = runner.analyze_transaction_sources()

    assert analysis.inferred_cinema_source_type == 2
    assert all(sample.matched_ticket_ids for sample in analysis.evidence_samples)
    assert all(not sample.matched_subscription_ids for sample in analysis.evidence_samples)


def test_dau_source_assessment_flags_stale_and_unindexed_sources() -> None:
    runner = FilmnetLiveMetricRunner(
        FakeExecutor(
            scalar_map={
                "SELECT MAX(ActionTime)": datetime(2023, 11, 16, 22, 37, 58, tzinfo=timezone.utc),
            },
            rows_map={
                "t.name='Sessions'": [("SeqId",), ("UserId",), ("Id",)],
                "t.name='UserWatchedContents'": [("Id",)],
            },
        )
    )

    assessment = runner.assess_dau_sources()

    assert assessment.status == "unresolved"
    assert assessment.sessions_live_distinct_query_safe is False
    assert assessment.watchstat_live_distinct_query_safe is False
    assert assessment.content_visit_statistic_max_action_time == datetime(2023, 11, 16, 22, 37, 58, tzinfo=timezone.utc)
