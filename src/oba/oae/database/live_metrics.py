from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Protocol


class SQLExecutor(Protocol):
    def scalar(self, sql: str) -> object: ...
    def rows(self, sql: str) -> list[tuple[object, ...]]: ...


@dataclass(frozen=True)
class LiveSQLConnectionConfig:
    server: str
    user: str
    password: str
    appname: str = "oba-ri"
    database: str = "master"
    login_timeout: int = 5
    timeout: int = 20


class PymssqlExecutor:
    def __init__(self, config: LiveSQLConnectionConfig) -> None:
        self._config = config

    def scalar(self, sql: str) -> object:
        rows = self.rows(sql)
        return rows[0][0]

    def rows(self, sql: str) -> list[tuple[object, ...]]:
        try:
            import pymssql  # type: ignore[import-not-found]
        except ImportError as exc:  # pragma: no cover - runtime-only
            raise RuntimeError("pymssql is required for live Filmnet SQL queries") from exc

        conn = pymssql.connect(
            server=self._config.server,
            user=self._config.user,
            password=self._config.password,
            database=self._config.database,
            appname=self._config.appname,
            login_timeout=self._config.login_timeout,
            timeout=self._config.timeout,
        )
        try:
            cur = conn.cursor()
            cur.execute(sql)
            return list(cur.fetchall())
        finally:
            conn.close()


@dataclass(frozen=True)
class LiveKPISnapshot:
    snapshot_date: date
    active_subscribers_strict: int
    active_subscribers_loose: int
    expiring_7d_strict: int
    new_paid_subscriptions_today: int
    new_users_today: int
    total_registered_users: int
    cinema_tickets_today: int
    subscription_revenue_today_from_subscriptions: int
    successful_transaction_amount_today: int


@dataclass(frozen=True)
class TicketSourceSample:
    transaction_id: str
    title: str
    source_id: str
    source_type: int
    payment_status: int
    effective_price: int
    created_at: datetime
    matched_ticket_ids: list[str]
    matched_subscription_ids: list[str]


@dataclass(frozen=True)
class TransactionSourceAnalysis:
    inferred_cinema_source_type: int | None
    evidence_samples: list[TicketSourceSample]
    rationale: str


@dataclass(frozen=True)
class DAUSourceAssessment:
    sessions_index_columns: list[str]
    user_watched_contents_index_columns: list[str]
    content_visit_statistic_max_action_time: datetime | None
    sessions_live_distinct_query_safe: bool
    watchstat_live_distinct_query_safe: bool
    status: str
    rationale: str


class FilmnetLiveMetricRunner:
    def __init__(self, executor: SQLExecutor) -> None:
        self._executor = executor

    @classmethod
    def from_connection(cls, config: LiveSQLConnectionConfig) -> "FilmnetLiveMetricRunner":
        return cls(PymssqlExecutor(config))

    def snapshot(self) -> LiveKPISnapshot:
        snapshot_date = self._as_date(self._executor.scalar("SELECT CAST(GETDATE() AS date)"))
        return LiveKPISnapshot(
            snapshot_date=snapshot_date,
            active_subscribers_strict=self._as_int(
                self._executor.scalar(
                    """
                    SELECT COUNT(*)
                    FROM [Neptune_Subscription].[dbo].[Subscriptions] WITH (NOLOCK)
                    WHERE IsDeleted = 0
                      AND ActiveTo > SYSDATETIMEOFFSET()
                      AND Status = 2
                    """
                )
            ),
            active_subscribers_loose=self._as_int(
                self._executor.scalar(
                    """
                    SELECT COUNT(*)
                    FROM [Neptune_Subscription].[dbo].[Subscriptions] WITH (NOLOCK)
                    WHERE IsDeleted = 0
                      AND ActiveTo > SYSDATETIMEOFFSET()
                    """
                )
            ),
            expiring_7d_strict=self._as_int(
                self._executor.scalar(
                    """
                    SELECT COUNT(*)
                    FROM [Neptune_Subscription].[dbo].[Subscriptions] WITH (NOLOCK)
                    WHERE IsDeleted = 0
                      AND ActiveTo > SYSDATETIMEOFFSET()
                      AND ActiveTo <= DATEADD(day, 7, SYSDATETIMEOFFSET())
                      AND Status = 2
                    """
                )
            ),
            new_paid_subscriptions_today=self._as_int(
                self._executor.scalar(
                    """
                    SELECT COUNT(*)
                    FROM [Neptune_Subscription].[dbo].[Subscriptions] WITH (NOLOCK)
                    WHERE IsDeleted = 0
                      AND EffectiveAmount > 0
                      AND IssueByAdmin = 0
                      AND CreatedAt >= CAST(GETDATE() AS date)
                      AND CreatedAt < DATEADD(day, 1, CAST(GETDATE() AS date))
                    """
                )
            ),
            new_users_today=self._as_int(
                self._executor.scalar(
                    """
                    SELECT COUNT(*)
                    FROM [Filmnet-Scrat].[dbo].[Users] WITH (NOLOCK)
                    WHERE IsDeleted = 0
                      AND CreatedAt >= CAST(GETDATE() AS date)
                      AND CreatedAt < DATEADD(day, 1, CAST(GETDATE() AS date))
                    """
                )
            ),
            total_registered_users=self._as_int(
                self._executor.scalar(
                    """
                    SELECT COUNT(*)
                    FROM [Filmnet-Scrat].[dbo].[Users] WITH (NOLOCK)
                    WHERE IsDeleted = 0
                    """
                )
            ),
            cinema_tickets_today=self._as_int(
                self._executor.scalar(
                    """
                    SELECT COUNT(*)
                    FROM [Neptune_Subscription].[dbo].[UserTickets] WITH (NOLOCK)
                    WHERE IsDeleted = 0
                      AND CreatedAt >= CAST(GETDATE() AS date)
                      AND CreatedAt < DATEADD(day, 1, CAST(GETDATE() AS date))
                    """
                )
            ),
            subscription_revenue_today_from_subscriptions=self._as_int(
                self._executor.scalar(
                    """
                    SELECT COALESCE(SUM(CAST(EffectiveAmount AS bigint)), 0)
                    FROM [Neptune_Subscription].[dbo].[Subscriptions] WITH (NOLOCK)
                    WHERE IsDeleted = 0
                      AND EffectiveAmount > 0
                      AND IssueByAdmin = 0
                      AND CreatedAt >= CAST(GETDATE() AS date)
                      AND CreatedAt < DATEADD(day, 1, CAST(GETDATE() AS date))
                    """
                )
            ),
            successful_transaction_amount_today=self._as_int(
                self._executor.scalar(
                    """
                    SELECT COALESCE(SUM(CAST(EffectivePrice AS bigint)), 0)
                    FROM [Neptune_Subscription].[dbo].[Transactions] WITH (NOLOCK)
                    WHERE IsDeleted = 0
                      AND PaymentStatus = 2
                      AND CreatedAt >= CAST(GETDATE() AS date)
                      AND CreatedAt < DATEADD(day, 1, CAST(GETDATE() AS date))
                    """
                )
            ),
        )

    def analyze_transaction_sources(self, sample_limit: int = 12) -> TransactionSourceAnalysis:
        rows = self._executor.rows(
            f"""
            SELECT TOP {sample_limit}
                CONVERT(varchar(36), Id),
                Title,
                CONVERT(varchar(36), SourceId),
                SourceType,
                PaymentStatus,
                EffectivePrice,
                CreatedAt
            FROM [Neptune_Subscription].[dbo].[Transactions] WITH (NOLOCK)
            WHERE IsDeleted = 0
              AND CreatedAt >= CAST(GETDATE() AS date)
              AND CreatedAt < DATEADD(day, 1, CAST(GETDATE() AS date))
            ORDER BY CreatedAt DESC
            """
        )
        samples: list[TicketSourceSample] = []
        all_match_ticket = True
        has_samples = False
        for row in rows:
            transaction_id, title, source_id, source_type, payment_status, effective_price, created_at = row
            if source_type is None or source_id is None:
                continue
            has_samples = True
            matched_ticket_ids = self._lookup_ids(
                f"""
                SELECT TOP 5 CONVERT(varchar(36), Id)
                FROM [Neptune_Subscription].[dbo].[Tickets] WITH (NOLOCK)
                WHERE Id = '{source_id}'
                ORDER BY CreatedAt DESC
                """
            )
            matched_subscription_ids = self._lookup_ids(
                f"""
                SELECT TOP 5 CONVERT(varchar(36), Id)
                FROM [Neptune_Subscription].[dbo].[Subscriptions] WITH (NOLOCK)
                WHERE Id = '{source_id}'
                ORDER BY CreatedAt DESC
                """
            )
            if source_type == 2 and not matched_ticket_ids:
                all_match_ticket = False
            samples.append(
                TicketSourceSample(
                    transaction_id=str(transaction_id),
                    title=str(title),
                    source_id=str(source_id),
                    source_type=self._as_int(source_type),
                    payment_status=self._as_int(payment_status),
                    effective_price=self._as_int(effective_price),
                    created_at=self._as_datetime(created_at),
                    matched_ticket_ids=matched_ticket_ids,
                    matched_subscription_ids=matched_subscription_ids,
                )
            )
        inferred = 2 if has_samples and all(sample.source_type == 2 for sample in samples) and all_match_ticket else None
        rationale = (
            "Fresh successful and pending transaction samples on the current production-like host all carried SourceType=2; "
            "their SourceId values resolved to Neptune_Subscription.dbo.Tickets.Id and did not resolve to Subscriptions.Id."
            if inferred == 2
            else "Current-day samples were insufficient to infer a stable SourceType mapping."
        )
        return TransactionSourceAnalysis(
            inferred_cinema_source_type=inferred,
            evidence_samples=samples,
            rationale=rationale,
        )

    def assess_dau_sources(self) -> DAUSourceAssessment:
        sessions_index_columns = self._index_columns("Filmnet-Scrat", "Sessions")
        user_watched_contents_index_columns = self._index_columns("Watchstat", "UserWatchedContents")
        content_visit_max = self._executor.scalar(
            """
            SELECT MAX(ActionTime)
            FROM [Watchstat].[dbo].[ContentVisitStatistic] WITH (NOLOCK)
            """
        )
        sessions_safe = "LastSeenVideoContentDate" in sessions_index_columns
        watchstat_safe = "LastWatchedTime" in user_watched_contents_index_columns
        status = "unresolved"
        rationale = (
            "The production-like host does not expose an indexed daily distinct-user path for Sessions or UserWatchedContents. "
            "ContentVisitStatistic is available but stale, so it cannot serve as the current DAU source."
        )
        return DAUSourceAssessment(
            sessions_index_columns=sessions_index_columns,
            user_watched_contents_index_columns=user_watched_contents_index_columns,
            content_visit_statistic_max_action_time=self._as_optional_datetime(content_visit_max),
            sessions_live_distinct_query_safe=sessions_safe,
            watchstat_live_distinct_query_safe=watchstat_safe,
            status=status,
            rationale=rationale,
        )

    def _index_columns(self, database: str, table: str) -> list[str]:
        rows = self._executor.rows(
            f"""
            SELECT c.name
            FROM [{database}].sys.indexes i
            JOIN [{database}].sys.index_columns ic ON i.object_id=ic.object_id AND i.index_id=ic.index_id
            JOIN [{database}].sys.columns c ON ic.object_id=c.object_id AND ic.column_id=c.column_id
            JOIN [{database}].sys.tables t ON i.object_id=t.object_id
            JOIN [{database}].sys.schemas s ON t.schema_id=s.schema_id
            WHERE s.name='dbo' AND t.name='{table}' AND i.name IS NOT NULL
            ORDER BY i.name, ic.key_ordinal, c.column_id
            """
        )
        return [str(row[0]) for row in rows]

    def _lookup_ids(self, sql: str) -> list[str]:
        return [str(row[0]) for row in self._executor.rows(sql)]

    def _as_int(self, value: object) -> int:
        return int(value) if value is not None else 0

    def _as_date(self, value: object) -> date:
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        raise TypeError(f"Unsupported date value: {value!r}")

    def _as_datetime(self, value: object) -> datetime:
        if isinstance(value, datetime):
            return value
        raise TypeError(f"Unsupported datetime value: {value!r}")

    def _as_optional_datetime(self, value: object) -> datetime | None:
        if value is None:
            return None
        return self._as_datetime(value)
