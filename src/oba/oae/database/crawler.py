from __future__ import annotations

from collections import defaultdict

from .connector import SQLServerConnector
from .models import DatabaseInventory, TableMetadata


class DatabaseCrawler:
    """Builds a normalized database inventory from SQL Server metadata."""

    def __init__(self, connector: SQLServerConnector) -> None:
        self._connector = connector

    def crawl_database(self, database: str) -> DatabaseInventory:
        columns = self._connector.list_columns(database)
        foreign_keys = self._connector.list_foreign_keys(database)
        indexes = self._connector.list_indexes(database)
        checks = self._connector.list_check_constraints(database)

        grouped_columns = defaultdict(list)
        grouped_fks = defaultdict(list)
        grouped_indexes = defaultdict(list)
        grouped_checks = defaultdict(list)

        for item in columns:
            grouped_columns[(item.schema, item.table)].append(item)
        for item in foreign_keys:
            grouped_fks[(item.schema, item.table)].append(item)
        for item in indexes:
            grouped_indexes[(item.schema, item.table)].append(item)
        for item in checks:
            grouped_checks[(item.schema, item.table)].append(item)

        tables: list[TableMetadata] = []
        for schema, table in self._connector.list_tables(database):
            try:
                row_count = self._connector.row_count(database, schema, table)
            except Exception:
                row_count = None
            tables.append(
                TableMetadata(
                    schema=schema,
                    name=table,
                    columns=grouped_columns[(schema, table)],
                    foreign_keys=grouped_fks[(schema, table)],
                    indexes=grouped_indexes[(schema, table)],
                    check_constraints=grouped_checks[(schema, table)],
                    row_count=row_count,
                )
            )

        return DatabaseInventory(
            server=self._connector.server,
            database=database,
            tables=tables,
            views=self._connector.list_views(database),
            procedures=self._connector.list_procedures(database),
            functions=self._connector.list_functions(database),
            triggers=self._connector.list_triggers(database),
        )

    def crawl_server(self, include: list[str] | None = None) -> list[DatabaseInventory]:
        databases = include or self._connector.list_databases()
        return [self.crawl_database(name) for name in databases]

