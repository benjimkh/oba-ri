from __future__ import annotations

from .models import ContractFinding, DatabaseInventory


class ContractExtractor:
    def extract(self, inventory: DatabaseInventory) -> list[ContractFinding]:
        findings: list[ContractFinding] = []
        for table in inventory.tables:
            column_names = {column.name.lower(): column for column in table.columns}
            fq_name = f"{table.schema}.{table.name}"
            if "isdeleted" in column_names and "deletedat" in column_names:
                findings.append(
                    ContractFinding(
                        database=inventory.database,
                        contract_type="soft-delete",
                        subject=fq_name,
                        statement=(
                            f"{fq_name} uses a soft delete pattern via IsDeleted + DeletedAt "
                            "instead of hard-deleting rows."
                        ),
                        confidence=0.99,
                        evidence=[
                            f"database://{inventory.server}/{inventory.database}/{fq_name}#IsDeleted",
                            f"database://{inventory.server}/{inventory.database}/{fq_name}#DeletedAt",
                        ],
                    )
                )
            if "createdat" in column_names or "modifiedat" in column_names:
                findings.append(
                    ContractFinding(
                        database=inventory.database,
                        contract_type="audit",
                        subject=fq_name,
                        statement=(
                            f"{fq_name} carries audit timestamps that encode record lifecycle "
                            "and operational traceability."
                        ),
                        confidence=0.9,
                        evidence=[
                            f"database://{inventory.server}/{inventory.database}/{fq_name}",
                        ],
                    )
                )
            if any(column.data_type == "timestamp" for column in table.columns):
                findings.append(
                    ContractFinding(
                        database=inventory.database,
                        contract_type="versioning",
                        subject=fq_name,
                        statement=(
                            f"{fq_name} includes a SQL Server timestamp/rowversion column for "
                            "optimistic concurrency or change tracking."
                        ),
                        confidence=0.95,
                        evidence=[
                            f"database://{inventory.server}/{inventory.database}/{fq_name}",
                        ],
                    )
                )
            for column in table.columns:
                lowered = column.name.lower()
                if lowered in {"msisdn", "mobile", "phone", "recipient"}:
                    findings.append(
                        ContractFinding(
                            database=inventory.database,
                            contract_type="phone-format",
                            subject=f"{fq_name}.{column.name}",
                            statement=(
                                f"{fq_name}.{column.name} is a phone or recipient identifier and "
                                "therefore carries a phone-number formatting contract."
                            ),
                            confidence=0.8,
                            evidence=[
                                f"database://{inventory.server}/{inventory.database}/{fq_name}#{column.name}",
                            ],
                        )
                    )
                if column.data_type == "datetimeoffset":
                    findings.append(
                        ContractFinding(
                            database=inventory.database,
                            contract_type="timezone-policy",
                            subject=f"{fq_name}.{column.name}",
                            statement=(
                                f"{fq_name}.{column.name} stores timezone-aware timestamps "
                                "using datetimeoffset."
                            ),
                            confidence=0.96,
                            evidence=[
                                f"database://{inventory.server}/{inventory.database}/{fq_name}#{column.name}",
                            ],
                        )
                    )
        return findings

