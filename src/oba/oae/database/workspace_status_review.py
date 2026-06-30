from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from oba.yaml_utils import load_yaml


@dataclass(frozen=True)
class StatusSemanticReviewEntry:
    database: str
    schema: str
    table: str
    column: str
    value: int | str
    meanings: list[str]
    ko_ids: list[str]


@dataclass(frozen=True)
class StatusSemanticReview:
    batch_id: str
    total_candidates: int
    total_alignment_edges: int
    entries: list[StatusSemanticReviewEntry]

    def to_markdown(self) -> str:
        lines = [
            f"# Status Semantic Review — {self.batch_id}",
            "",
            f"- Value-meaning candidates: {self.total_candidates}",
            f"- Enum alignment edges: {self.total_alignment_edges}",
            "",
            "| Database | Table | Column | Value | Meanings | Candidate KOs |",
            "| --- | --- | --- | --- | --- | --- |",
        ]
        for entry in self.entries:
            lines.append(
                f"| {entry.database} | {entry.schema}.{entry.table} | {entry.column} | {entry.value} | "
                f"{', '.join(entry.meanings)} | {', '.join(entry.ko_ids)} |"
            )
        return "\n".join(lines) + "\n"


class WorkspaceStatusSemanticReviewer:
    """Summarizes a status-semantics batch for steward review."""

    def __init__(self, workspace_root: Path) -> None:
        self._workspace_root = workspace_root

    def review(self, batch_id: str | None = None) -> StatusSemanticReview:
        resolved_batch = batch_id or self._latest_batch_id()
        batch_dir = self._workspace_root / "_pending" / resolved_batch
        if not batch_dir.exists():
            raise ValueError(f"Status semantic batch not found: {resolved_batch}")

        rows: dict[tuple[str, str, str, str, str], dict[str, list[str]]] = defaultdict(
            lambda: {"meanings": [], "ko_ids": []}
        )
        alignment_edges = 0
        for path in sorted(batch_dir.glob("*.cko.yaml")):
            payload = load_yaml(path.read_text(encoding="utf-8"))
            proposed = payload.get("proposed_ko", {})
            if proposed.get("predicate") == "COLUMN_VALUE_MEANS":
                context = payload.get("semantic_context", {})
                obj = proposed.get("object", {})
                key = (
                    str(context.get("database", "")),
                    str(context.get("schema", "")),
                    str(context.get("table", "")),
                    str(obj.get("column", "")),
                    str(obj.get("value")),
                )
                bucket = rows[key]
                meaning = str(obj.get("meaning", ""))
                ko_id = str(proposed.get("ko_id"))
                if meaning and meaning not in bucket["meanings"]:
                    bucket["meanings"].append(meaning)
                if ko_id and ko_id not in bucket["ko_ids"]:
                    bucket["ko_ids"].append(ko_id)
            elif proposed.get("relationship_type") == "SEMANTICALLY_ALIGNS_WITH_ENUM":
                alignment_edges += 1

        entries = [
            StatusSemanticReviewEntry(
                database=database,
                schema=schema,
                table=table,
                column=column,
                value=self._coerce_value(value),
                meanings=sorted(data["meanings"]),
                ko_ids=sorted(data["ko_ids"]),
            )
            for (database, schema, table, column, value), data in sorted(rows.items())
        ]
        return StatusSemanticReview(
            batch_id=resolved_batch,
            total_candidates=len(entries),
            total_alignment_edges=alignment_edges,
            entries=entries,
        )

    def write_markdown(self, output_path: Path, batch_id: str | None = None) -> Path:
        output_path.write_text(self.review(batch_id=batch_id).to_markdown(), encoding="utf-8")
        return output_path

    def _latest_batch_id(self) -> str:
        pending_root = self._workspace_root / "_pending"
        batches = sorted(
            path.name for path in pending_root.iterdir() if path.is_dir() and path.name.startswith("filmnet-status-semantics-v")
        )
        if not batches:
            raise ValueError("No filmnet status semantics batches found")
        return batches[-1]

    def _coerce_value(self, value: str) -> int | str:
        try:
            return int(value)
        except ValueError:
            return value
