from __future__ import annotations

import json
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

from .models import DatabaseInventory


@dataclass(frozen=True)
class SyncDelta:
    database: str
    fingerprint: str
    changed: bool


class IncrementalSyncEngine:
    def __init__(self, state_dir: Path) -> None:
        self._state_dir = state_dir
        self._state_dir.mkdir(parents=True, exist_ok=True)

    def fingerprint(self, inventory: DatabaseInventory) -> str:
        parts: list[str] = [inventory.database]
        for table in sorted(inventory.tables, key=lambda item: item.fq_name):
            parts.append(table.fq_name)
            for column in table.columns:
                parts.append(
                    "|".join(
                        [
                            column.name,
                            column.data_type,
                            str(column.is_nullable),
                            str(column.is_identity),
                            str(column.default_definition),
                            str(column.is_primary_key),
                            str(column.is_computed),
                        ]
                    )
                )
        return sha256("\n".join(parts).encode("utf-8")).hexdigest()

    def detect(self, inventory: DatabaseInventory) -> SyncDelta:
        fingerprint = self.fingerprint(inventory)
        path = self._state_dir / f"{inventory.database}.json"
        old = None
        if path.exists():
            old = json.loads(path.read_text(encoding="utf-8")).get("fingerprint")
        changed = old != fingerprint
        path.write_text(json.dumps({"database": inventory.database, "fingerprint": fingerprint}, indent=2), encoding="utf-8")
        return SyncDelta(database=inventory.database, fingerprint=fingerprint, changed=changed)

