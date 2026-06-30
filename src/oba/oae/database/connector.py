from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .models import (
    CheckConstraintMetadata,
    ColumnMetadata,
    ForeignKeyMetadata,
    FunctionMetadata,
    IndexMetadata,
    ProcedureMetadata,
    TriggerMetadata,
    ViewMetadata,
)


class SQLServerConnectorError(RuntimeError):
    """Raised when SQL Server connection or introspection fails."""


@dataclass(frozen=True)
class SQLServerConnectionConfig:
    server: str
    database: str
    user: str
    password: str
    port: int = 1433


class SQLServerConnector:
    """Thin SQL Server metadata adapter backed by python-tds."""

    def __init__(self, config: SQLServerConnectionConfig) -> None:
        self._config = config

    @property
    def server(self) -> str:
        return self._config.server

    @property
    def database(self) -> str:
        return self._config.database

    def list_databases(self) -> list[str]:
        rows = self._query(
            "master",
            """
            SELECT name
            FROM sys.databases
            WHERE database_id > 4
            ORDER BY name
            """,
        )
        return [str(row[0]) for row in rows]

    def list_tables(self, database: str) -> list[tuple[str, str]]:
        rows = self._query(
            database,
            """
            SELECT s.name, t.name
            FROM sys.tables t
            JOIN sys.schemas s ON t.schema_id=s.schema_id
            ORDER BY s.name, t.name
            """,
        )
        return [(str(row[0]), str(row[1])) for row in rows]

    def list_views(self, database: str) -> list[ViewMetadata]:
        rows = self._query(
            database,
            """
            SELECT s.name, v.name
            FROM sys.views v
            JOIN sys.schemas s ON v.schema_id=s.schema_id
            ORDER BY s.name, v.name
            """,
        )
        return [ViewMetadata(schema=str(row[0]), name=str(row[1])) for row in rows]

    def list_procedures(self, database: str) -> list[ProcedureMetadata]:
        rows = self._query(
            database,
            """
            SELECT s.name, p.name
            FROM sys.procedures p
            JOIN sys.schemas s ON p.schema_id=s.schema_id
            ORDER BY s.name, p.name
            """,
        )
        return [ProcedureMetadata(schema=str(row[0]), name=str(row[1])) for row in rows]

    def list_functions(self, database: str) -> list[FunctionMetadata]:
        rows = self._query(
            database,
            """
            SELECT s.name, o.name, o.type_desc
            FROM sys.objects o
            JOIN sys.schemas s ON o.schema_id=s.schema_id
            WHERE o.type IN ('FN', 'IF', 'TF')
            ORDER BY s.name, o.name
            """,
        )
        return [
            FunctionMetadata(schema=str(row[0]), name=str(row[1]), type_desc=str(row[2]))
            for row in rows
        ]

    def list_triggers(self, database: str) -> list[TriggerMetadata]:
        rows = self._query(
            database,
            """
            SELECT s.name, t.name, tr.name
            FROM sys.triggers tr
            JOIN sys.tables t ON tr.parent_id=t.object_id
            JOIN sys.schemas s ON t.schema_id=s.schema_id
            ORDER BY s.name, t.name, tr.name
            """,
        )
        return [
            TriggerMetadata(schema=str(row[0]), table=str(row[1]), name=str(row[2]))
            for row in rows
        ]

    def list_columns(self, database: str) -> list[ColumnMetadata]:
        rows = self._query(
            database,
            """
            SELECT
                s.name AS schema_name,
                t.name AS table_name,
                c.name AS column_name,
                ty.name AS type_name,
                c.max_length,
                c.is_nullable,
                c.is_identity,
                dc.definition AS default_definition,
                CAST(CASE WHEN pk.column_id IS NULL THEN 0 ELSE 1 END AS bit) AS is_primary_key,
                c.is_computed
            FROM sys.tables t
            JOIN sys.schemas s ON t.schema_id=s.schema_id
            JOIN sys.columns c ON c.object_id=t.object_id
            JOIN sys.types ty ON c.user_type_id=ty.user_type_id
            LEFT JOIN sys.default_constraints dc ON c.default_object_id=dc.object_id
            LEFT JOIN (
                SELECT ic.object_id, ic.column_id
                FROM sys.indexes i
                JOIN sys.index_columns ic ON i.object_id = ic.object_id AND i.index_id = ic.index_id
                WHERE i.is_primary_key = 1
            ) pk ON pk.object_id = c.object_id AND pk.column_id = c.column_id
            ORDER BY s.name, t.name, c.column_id
            """,
        )
        return [
            ColumnMetadata(
                schema=str(row[0]),
                table=str(row[1]),
                name=str(row[2]),
                data_type=str(row[3]),
                max_length=int(row[4]) if row[4] is not None else None,
                is_nullable=bool(row[5]),
                is_identity=bool(row[6]),
                default_definition=str(row[7]) if row[7] is not None else None,
                is_primary_key=bool(row[8]),
                is_computed=bool(row[9]),
            )
            for row in rows
        ]

    def list_foreign_keys(self, database: str) -> list[ForeignKeyMetadata]:
        rows = self._query(
            database,
            """
            SELECT
                sch1.name,
                tab1.name,
                fk.name,
                col1.name,
                sch2.name,
                tab2.name,
                col2.name
            FROM sys.foreign_keys fk
            JOIN sys.foreign_key_columns fkc ON fk.object_id = fkc.constraint_object_id
            JOIN sys.tables tab1 ON fk.parent_object_id = tab1.object_id
            JOIN sys.schemas sch1 ON tab1.schema_id = sch1.schema_id
            JOIN sys.columns col1 ON col1.object_id = tab1.object_id AND col1.column_id = fkc.parent_column_id
            JOIN sys.tables tab2 ON fk.referenced_object_id = tab2.object_id
            JOIN sys.schemas sch2 ON tab2.schema_id = sch2.schema_id
            JOIN sys.columns col2 ON col2.object_id = tab2.object_id AND col2.column_id = fkc.referenced_column_id
            ORDER BY sch1.name, tab1.name, fk.name
            """,
        )
        return [
            ForeignKeyMetadata(
                schema=str(row[0]),
                table=str(row[1]),
                name=str(row[2]),
                column=str(row[3]),
                referenced_schema=str(row[4]),
                referenced_table=str(row[5]),
                referenced_column=str(row[6]),
            )
            for row in rows
        ]

    def list_indexes(self, database: str) -> list[IndexMetadata]:
        rows = self._query(
            database,
            """
            SELECT s.name, t.name, i.name, i.is_unique, i.is_primary_key
            FROM sys.indexes i
            JOIN sys.tables t ON i.object_id=t.object_id
            JOIN sys.schemas s ON t.schema_id=s.schema_id
            WHERE i.name IS NOT NULL
            ORDER BY s.name, t.name, i.index_id
            """,
        )
        return [
            IndexMetadata(
                schema=str(row[0]),
                table=str(row[1]),
                name=str(row[2]),
                is_unique=bool(row[3]),
                is_primary_key=bool(row[4]),
            )
            for row in rows
        ]

    def list_check_constraints(self, database: str) -> list[CheckConstraintMetadata]:
        rows = self._query(
            database,
            """
            SELECT s.name, t.name, cc.name, cc.definition
            FROM sys.check_constraints cc
            JOIN sys.tables t ON cc.parent_object_id=t.object_id
            JOIN sys.schemas s ON t.schema_id=s.schema_id
            ORDER BY s.name, t.name, cc.name
            """,
        )
        return [
            CheckConstraintMetadata(
                schema=str(row[0]),
                table=str(row[1]),
                name=str(row[2]),
                definition=str(row[3]),
            )
            for row in rows
        ]

    def row_count(self, database: str, schema: str, table: str) -> int:
        rows = self._query(
            database,
            f"""
            SELECT COALESCE(SUM(p.rows), 0)
            FROM sys.tables t
            JOIN sys.schemas s ON t.schema_id = s.schema_id
            JOIN sys.partitions p ON p.object_id = t.object_id
            WHERE s.name = '{schema}'
              AND t.name = '{table}'
              AND p.index_id IN (0, 1)
            """,
        )
        return int(rows[0][0])

    def distinct_values(self, database: str, schema: str, table: str, column: str, limit: int = 25) -> list[tuple[Any, int]]:
        rows = self._query(
            database,
            f"""
            SELECT TOP {limit} [{column}], COUNT(*) AS frequency
            FROM [{schema}].[{table}]
            GROUP BY [{column}]
            ORDER BY COUNT(*) DESC, [{column}]
            """,
        )
        return [(row[0], int(row[1])) for row in rows]

    def _query(self, database: str, sql: str) -> list[tuple[Any, ...]]:
        try:
            import pytds  # type: ignore[import-not-found]
        except ImportError as exc:
            raise SQLServerConnectorError(
                "python-tds is required for SQL Server extraction"
            ) from exc

        try:
            conn = pytds.connect(
                server=self._config.server,
                database=database,
                user=self._config.user,
                password=self._config.password,
                port=self._config.port,
                cafile=None,
                validate_host=False,
                enc_login_only=False,
            )
        except Exception as exc:  # pragma: no cover - exercised in live use
            raise SQLServerConnectorError(f"Failed to connect to SQL Server database {database}: {exc}") from exc

        try:
            cur = conn.cursor()
            cur.execute(sql)
            return list(cur.fetchall())
        except Exception as exc:  # pragma: no cover - exercised in live use
            raise SQLServerConnectorError(f"Failed SQL query on {database}: {exc}") from exc
        finally:
            conn.close()
