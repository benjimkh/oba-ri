from __future__ import annotations

from .models import DatabaseInventory, RelationshipFinding


class RelationshipExtractor:
    def extract(self, inventory: DatabaseInventory) -> list[RelationshipFinding]:
        findings: list[RelationshipFinding] = []
        for table in inventory.tables:
            for fk in table.foreign_keys:
                findings.append(
                    RelationshipFinding(
                        database=inventory.database,
                        from_object=f"{fk.schema}.{fk.table}.{fk.column}",
                        relationship_type="FOREIGN_KEY_TO",
                        to_object=f"{fk.referenced_schema}.{fk.referenced_table}.{fk.referenced_column}",
                        description=(
                            f"{fk.schema}.{fk.table}.{fk.column} references "
                            f"{fk.referenced_schema}.{fk.referenced_table}.{fk.referenced_column}"
                        ),
                        confidence=0.98,
                        evidence=[
                            f"fk:{fk.name}",
                            f"database://{inventory.server}/{inventory.database}/{fk.schema}.{fk.table}",
                        ],
                    )
                )
        return findings

