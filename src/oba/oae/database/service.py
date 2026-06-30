from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .business_rules import BusinessRuleExtractor
from .candidate_kos import CandidateKOGenerator
from .connector import SQLServerConnectionConfig, SQLServerConnector
from .contracts import ContractExtractor
from .crawler import DatabaseCrawler
from .enums import EnumExtractor
from .relationships import RelationshipExtractor
from .sync import IncrementalSyncEngine, SyncDelta
from .workspace import WorkspacePublishResult, WorkspacePublisher


@dataclass(frozen=True)
class ExtractionRunResult:
    databases: list[str]
    published_files: list[Path]
    sync_deltas: list[SyncDelta]


class DatabaseKnowledgeExtractor:
    """End-to-end orchestration for SQL Server database knowledge extraction."""

    def __init__(self, connector: SQLServerConnector, workspace_root: Path, state_dir: Path) -> None:
        self._connector = connector
        self._crawler = DatabaseCrawler(connector)
        self._enum_extractor = EnumExtractor(connector)
        self._relationship_extractor = RelationshipExtractor()
        self._contract_extractor = ContractExtractor()
        self._business_rule_extractor = BusinessRuleExtractor()
        self._ko_generator = CandidateKOGenerator()
        self._publisher = WorkspacePublisher(workspace_root)
        self._sync = IncrementalSyncEngine(state_dir)

    @classmethod
    def from_connection(
        cls,
        *,
        server: str,
        database: str,
        user: str,
        password: str,
        workspace_root: Path,
        state_dir: Path,
        port: int = 1433,
    ) -> "DatabaseKnowledgeExtractor":
        connector = SQLServerConnector(
            SQLServerConnectionConfig(
                server=server,
                database=database,
                user=user,
                password=password,
                port=port,
            )
        )
        return cls(connector=connector, workspace_root=workspace_root, state_dir=state_dir)

    def run(self, *, databases: list[str] | None = None, batch_id: str) -> ExtractionRunResult:
        inventories = self._crawler.crawl_server(include=databases)
        published_files: list[Path] = []
        sync_deltas: list[SyncDelta] = []
        extracted_databases: list[str] = []

        for inventory in inventories:
            extracted_databases.append(inventory.database)
            sync_deltas.append(self._sync.detect(inventory))
            enums = self._enum_extractor.extract(inventory)
            relationships = self._relationship_extractor.extract(inventory)
            contracts = self._contract_extractor.extract(inventory)
            business_rules = self._business_rule_extractor.extract(inventory, enums)
            candidates = self._ko_generator.build(
                inventory=inventory,
                enums=enums,
                relationships=relationships,
                contracts=contracts,
                business_rules=business_rules,
                batch_id=batch_id,
            )
            publish_result = self._publisher.publish(batch_id=f"{batch_id}-{inventory.database}", candidates=candidates)
            published_files.extend(publish_result.files)

        return ExtractionRunResult(
            databases=extracted_databases,
            published_files=published_files,
            sync_deltas=sync_deltas,
        )

