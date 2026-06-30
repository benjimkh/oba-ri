from __future__ import annotations

from .connector import SQLServerConnector
from .models import DatabaseInventory, EnumFinding, EnumValue


ENUM_COLUMN_HINTS = ("status", "state", "type", "flag", "kind")
MAX_DISTINCT_SCAN_ROWS = 100_000


class EnumExtractor:
    def __init__(self, connector: SQLServerConnector) -> None:
        self._connector = connector

    def extract(self, inventory: DatabaseInventory) -> list[EnumFinding]:
        findings: list[EnumFinding] = []
        for table in inventory.tables:
            for column in table.columns:
                if not self._looks_like_enum(table.name, column.name, column.data_type):
                    continue
                values = []
                if self._should_scan_distinct_values(table.name, column.name, table.row_count):
                    try:
                        values = [
                            EnumValue(raw_value=value, frequency=count)
                            for value, count in self._connector.distinct_values(
                                inventory.database, table.schema, table.name, column.name
                            )
                        ]
                    except Exception:
                        values = []
                strategy = self._classify_strategy(table.name, column.name, column.data_type)
                confidence = self._confidence(values=values, strategy=strategy, row_count=table.row_count)
                findings.append(
                    EnumFinding(
                        database=inventory.database,
                        schema=table.schema,
                        table=table.name,
                        column=column.name,
                        strategy=strategy,
                        allowed_values=values,
                        business_meaning=self._business_meaning(table.name, column.name),
                        related_concepts=self._related_concepts(table.name, column.name),
                        confidence=confidence,
                        evidence=[
                            f"database://{inventory.server}/{inventory.database}/{table.schema}.{table.name}#{column.name}",
                            f"type={column.data_type}",
                        ],
                    )
                )
        return findings

    def _should_scan_distinct_values(
        self,
        table_name: str,
        column_name: str,
        row_count: int | None,
    ) -> bool:
        if row_count is None:
            return False
        if row_count <= MAX_DISTINCT_SCAN_ROWS:
            return True
        lowered = column_name.lower()
        return any(token in lowered for token in ("status", "state"))

    def _confidence(self, *, values: list[EnumValue], strategy: str, row_count: int | None) -> float:
        if values:
            return 0.9
        if row_count is not None and row_count > MAX_DISTINCT_SCAN_ROWS and strategy in {"numeric-state", "bit-flag"}:
            return 0.78
        return 0.65

    def _looks_like_enum(self, table_name: str, column_name: str, data_type: str) -> bool:
        lowered = column_name.lower()
        if any(hint in lowered for hint in ENUM_COLUMN_HINTS):
            return True
        if data_type.lower() in {"bit", "tinyint"}:
            return True
        if table_name.lower().endswith(("types", "statuses", "states", "lookup")):
            return True
        return False

    def _classify_strategy(self, table_name: str, column_name: str, data_type: str) -> str:
        lowered = column_name.lower()
        if data_type.lower() == "bit":
            return "bit-flag"
        if data_type.lower() in {"tinyint", "smallint", "int"} and any(
            token in lowered for token in ("status", "state", "type")
        ):
            return "numeric-state"
        if any(token in lowered for token in ("status", "state", "type", "kind")):
            return "string-or-coded-enum"
        return "lookup-heuristic"

    def _business_meaning(self, table_name: str, column_name: str) -> str:
        return (
            f"{table_name}.{column_name} behaves like a controlled business state or flag "
            "and should be interpreted as an enum-backed contract rather than free text."
        )

    def _related_concepts(self, table_name: str, column_name: str) -> list[str]:
        concepts = [table_name]
        lowered = column_name.lower()
        if "status" in lowered or "state" in lowered:
            concepts.append("lifecycle")
        if "deleted" in lowered:
            concepts.append("soft-delete")
        return concepts
