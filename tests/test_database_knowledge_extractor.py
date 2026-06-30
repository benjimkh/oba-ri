from __future__ import annotations

from pathlib import Path

from oba.oae.database.business_rules import BusinessRuleExtractor
from oba.oae.database.candidate_kos import CandidateKOGenerator
from oba.oae.database.contracts import ContractExtractor
from oba.oae.database.crawler import DatabaseCrawler
from oba.oae.database.enums import EnumExtractor
from oba.oae.database.models import (
    CheckConstraintMetadata,
    ColumnMetadata,
    DatabaseInventory,
    ForeignKeyMetadata,
    FunctionMetadata,
    IndexMetadata,
    ProcedureMetadata,
    TableMetadata,
    TriggerMetadata,
    ViewMetadata,
)
from oba.oae.database.relationships import RelationshipExtractor
from oba.oae.database.service import DatabaseKnowledgeExtractor
from oba.oae.database.sync import IncrementalSyncEngine


class FakeConnector:
    server = "test-sql"
    database = "Neptune_Notification"

    def list_databases(self) -> list[str]:
        return ["Neptune_Notification"]

    def list_tables(self, database: str) -> list[tuple[str, str]]:
        return [("dbo", "NotificationPatterns"), ("dbo", "InTrackMessages")]

    def list_views(self, database: str) -> list[ViewMetadata]:
        return [ViewMetadata(schema="syncman", name="BIChangeTableView")]

    def list_procedures(self, database: str) -> list[ProcedureMetadata]:
        return []

    def list_functions(self, database: str) -> list[FunctionMetadata]:
        return []

    def list_triggers(self, database: str) -> list[TriggerMetadata]:
        return []

    def list_columns(self, database: str) -> list[ColumnMetadata]:
        return [
            ColumnMetadata("dbo", "NotificationPatterns", "Id", "bigint", 8, False, True),
            ColumnMetadata("dbo", "NotificationPatterns", "Title", "nvarchar", 400, True, False),
            ColumnMetadata("dbo", "NotificationPatterns", "Parameters", "nvarchar", -1, True, False),
            ColumnMetadata("dbo", "NotificationPatterns", "DeletedAt", "datetimeoffset", 10, True, False),
            ColumnMetadata("dbo", "NotificationPatterns", "IsDeleted", "bit", 1, False, False, "(CONVERT([bit],(0)))"),
            ColumnMetadata("dbo", "NotificationPatterns", "Version", "timestamp", 8, True, False),
            ColumnMetadata("dbo", "NotificationPatterns", "ThirdParties", "nvarchar", -1, True, False),
            ColumnMetadata("dbo", "InTrackMessages", "Id", "uniqueidentifier", 16, False, False),
            ColumnMetadata("dbo", "InTrackMessages", "Recipient", "nvarchar", 26, False, False),
            ColumnMetadata("dbo", "InTrackMessages", "TryCount", "int", 4, False, False),
            ColumnMetadata("dbo", "InTrackMessages", "LastTryAt", "datetimeoffset", 10, True, False),
            ColumnMetadata("dbo", "InTrackMessages", "Status", "tinyint", 1, False, False),
            ColumnMetadata("dbo", "InTrackMessages", "ResultCode", "int", 4, True, False),
        ]

    def list_foreign_keys(self, database: str) -> list[ForeignKeyMetadata]:
        return []

    def list_indexes(self, database: str) -> list[IndexMetadata]:
        return [
            IndexMetadata("dbo", "NotificationPatterns", "IX_NotificationPatterns_UniqId", True, False),
        ]

    def list_check_constraints(self, database: str) -> list[CheckConstraintMetadata]:
        return []

    def row_count(self, database: str, schema: str, table: str) -> int:
        return {"NotificationPatterns": 13, "InTrackMessages": 3}[table]

    def distinct_values(self, database: str, schema: str, table: str, column: str, limit: int = 25):
        if table == "InTrackMessages" and column == "Status":
            return [(1, 3)]
        if table == "NotificationPatterns" and column == "IsDeleted":
            return [(False, 13)]
        return []


def test_crawler_builds_inventory() -> None:
    crawler = DatabaseCrawler(FakeConnector())
    inventory = crawler.crawl_database("Neptune_Notification")
    assert inventory.database == "Neptune_Notification"
    assert len(inventory.tables) == 2
    assert inventory.tables[0].name == "NotificationPatterns"


def test_extractors_find_enums_contracts_and_rules() -> None:
    connector = FakeConnector()
    crawler = DatabaseCrawler(connector)
    inventory = crawler.crawl_database("Neptune_Notification")

    enums = EnumExtractor(connector).extract(inventory)
    contracts = ContractExtractor().extract(inventory)
    rules = BusinessRuleExtractor().extract(inventory, enums)
    relationships = RelationshipExtractor().extract(inventory)

    assert any(item.table == "InTrackMessages" and item.column == "Status" for item in enums)
    assert any(item.contract_type == "soft-delete" for item in contracts)
    assert any(item.rule_type == "retry-queue" for item in rules)
    assert relationships == []


def test_candidate_generator_outputs_workspace_ready_documents() -> None:
    connector = FakeConnector()
    inventory = DatabaseCrawler(connector).crawl_database("Neptune_Notification")
    enums = EnumExtractor(connector).extract(inventory)
    contracts = ContractExtractor().extract(inventory)
    rules = BusinessRuleExtractor().extract(inventory, enums)
    relationships = RelationshipExtractor().extract(inventory)

    candidates = CandidateKOGenerator().build(
        inventory=inventory,
        enums=enums,
        relationships=relationships,
        contracts=contracts,
        business_rules=rules,
        batch_id="batch-test",
    )

    assert candidates
    assert all(candidate.payload["status"] == "pending" for candidate in candidates)
    assert any(candidate.payload["proposed_ko"]["ko_type"] == "entity" for candidate in candidates)


def test_incremental_sync_detects_changes(tmp_path: Path) -> None:
    inventory = DatabaseInventory(
        server="test-sql",
        database="db",
        tables=[
            TableMetadata(
                schema="dbo",
                name="Example",
                columns=[ColumnMetadata("dbo", "Example", "Id", "int", 4, False, True)],
                row_count=1,
            )
        ],
        views=[],
        procedures=[],
        functions=[],
        triggers=[],
    )
    engine = IncrementalSyncEngine(tmp_path)
    first = engine.detect(inventory)
    second = engine.detect(inventory)
    assert first.changed is True
    assert second.changed is False


def test_end_to_end_service_publishes_candidates(tmp_path: Path) -> None:
    workspace_root = tmp_path / "_workspace"
    state_dir = tmp_path / "_state"
    workspace_root.mkdir()
    (workspace_root / "_pending").mkdir()
    (workspace_root / "_rejected").mkdir()
    (workspace_root / "_deferred").mkdir()

    service = DatabaseKnowledgeExtractor(
        connector=FakeConnector(), workspace_root=workspace_root, state_dir=state_dir
    )
    result = service.run(batch_id="batch-test")
    assert result.databases == ["Neptune_Notification"]
    assert result.published_files
    assert all(path.exists() for path in result.published_files)


def test_enum_extractor_skips_expensive_distinct_scan_for_large_non_state_columns() -> None:
    class LargeTableConnector(FakeConnector):
        def __init__(self) -> None:
            self.distinct_calls: list[tuple[str, str, str, str]] = []

        def list_tables(self, database: str) -> list[tuple[str, str]]:
            return [("dbo", "LargeMessages")]

        def list_columns(self, database: str) -> list[ColumnMetadata]:
            return [
                ColumnMetadata("dbo", "LargeMessages", "Id", "bigint", 8, False, True),
                ColumnMetadata("dbo", "LargeMessages", "TypeCode", "int", 4, False, False),
            ]

        def row_count(self, database: str, schema: str, table: str) -> int:
            return 5_000_000

        def distinct_values(self, database: str, schema: str, table: str, column: str, limit: int = 25):
            self.distinct_calls.append((database, schema, table, column))
            return [(1, 10)]

    connector = LargeTableConnector()
    inventory = DatabaseCrawler(connector).crawl_database("Neptune_Notification")
    enums = EnumExtractor(connector).extract(inventory)

    assert len(enums) == 1
    assert enums[0].column == "TypeCode"
    assert enums[0].allowed_values == []
    assert connector.distinct_calls == []
