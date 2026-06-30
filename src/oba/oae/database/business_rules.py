from __future__ import annotations

from .models import BusinessRuleFinding, DatabaseInventory, EnumFinding


class BusinessRuleExtractor:
    def extract(self, inventory: DatabaseInventory, enums: list[EnumFinding]) -> list[BusinessRuleFinding]:
        findings: list[BusinessRuleFinding] = []
        enum_map = {(item.schema, item.table, item.column): item for item in enums}
        for table in inventory.tables:
            fq_name = f"{table.schema}.{table.name}"
            column_names = {column.name.lower(): column for column in table.columns}

            if {"isdeleted", "deletedat"} <= set(column_names):
                findings.append(
                    BusinessRuleFinding(
                        database=inventory.database,
                        subject=fq_name,
                        rule_type="deletion-policy",
                        statement=(
                            f"{fq_name} preserves deleted records and marks logical deletion with "
                            "IsDeleted and DeletedAt."
                        ),
                        why_it_exists="Preserves auditability and allows undelete or historical review.",
                        confidence=0.99,
                        evidence=[
                            f"database://{inventory.server}/{inventory.database}/{fq_name}#IsDeleted",
                            f"database://{inventory.server}/{inventory.database}/{fq_name}#DeletedAt",
                        ],
                    )
                )

            if {"trycount", "lasttryat", "status"} <= set(column_names):
                findings.append(
                    BusinessRuleFinding(
                        database=inventory.database,
                        subject=fq_name,
                        rule_type="retry-queue",
                        statement=(
                            f"{fq_name} behaves like an outbound retry queue, with TryCount "
                            "and LastTryAt tracking delivery attempts and Status tracking outcome."
                        ),
                        why_it_exists="Supports resilient delivery to an external downstream system.",
                        confidence=0.94,
                        evidence=[
                            f"database://{inventory.server}/{inventory.database}/{fq_name}#TryCount",
                            f"database://{inventory.server}/{inventory.database}/{fq_name}#LastTryAt",
                            f"database://{inventory.server}/{inventory.database}/{fq_name}#Status",
                        ],
                    )
                )

            if {"textpattern", "parameters", "thirdparties"} <= set(column_names):
                findings.append(
                    BusinessRuleFinding(
                        database=inventory.database,
                        subject=fq_name,
                        rule_type="notification-template",
                        statement=(
                            f"{fq_name} stores parameterized notification templates whose "
                            "delivery provider mappings are persisted as JSON."
                        ),
                        why_it_exists="Centralizes reusable message patterns and third-party pattern-code mappings.",
                        confidence=0.95,
                        evidence=[
                            f"database://{inventory.server}/{inventory.database}/{fq_name}#TextPattern",
                            f"database://{inventory.server}/{inventory.database}/{fq_name}#Parameters",
                            f"database://{inventory.server}/{inventory.database}/{fq_name}#ThirdParties",
                        ],
                    )
                )

            if fq_name == "syncman.BIChangeTrackingTablesTbl":
                findings.append(
                    BusinessRuleFinding(
                        database=inventory.database,
                        subject=fq_name,
                        rule_type="cross-database-sync",
                        statement=(
                            "The notification service maintains a change-tracking sync contract "
                            "for source tables it imports from other databases."
                        ),
                        why_it_exists="Supports incremental BI or data movement synchronization across services.",
                        confidence=0.97,
                        evidence=[
                            f"database://{inventory.server}/{inventory.database}/{fq_name}#TableName",
                            f"database://{inventory.server}/{inventory.database}/{fq_name}#DataBaseName",
                            f"database://{inventory.server}/{inventory.database}/{fq_name}#ActionType",
                        ],
                    )
                )

            for column in table.columns:
                key = (table.schema, table.name, column.name)
                enum = enum_map.get(key)
                if enum and enum.allowed_values:
                    findings.append(
                        BusinessRuleFinding(
                            database=inventory.database,
                            subject=f"{fq_name}.{column.name}",
                            rule_type="enum-contract",
                            statement=(
                                f"{fq_name}.{column.name} is a controlled state field with "
                                f"{len(enum.allowed_values)} observed values."
                            ),
                            why_it_exists="The column acts as a compact lifecycle or delivery-status contract.",
                            confidence=enum.confidence,
                            evidence=enum.evidence,
                        )
                    )
        return findings

