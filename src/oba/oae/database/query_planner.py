from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re

from oba.yaml_utils import load_yaml


@dataclass(frozen=True)
class QueryPlanStep:
    order: int
    kind: str
    description: str
    refs: list[str]


@dataclass(frozen=True)
class SemanticFilter:
    ko_id: str
    database: str
    schema: str
    table: str
    column: str
    value: int | str
    meaning: str
    rationale: str


@dataclass(frozen=True)
class QueryPlan:
    question: str
    intent: str
    confidence: float
    metric_ko_ids: list[str]
    join_path_ko_ids: list[str]
    anchor_ko_ids: list[str]
    source_tables: list[str]
    semantic_filters: list[SemanticFilter]
    canonical_source_note: str
    steps: list[QueryPlanStep]


@dataclass(frozen=True)
class _RoutingCandidate:
    ko_id: str
    intent: str
    aliases: list[str]
    metric_ko_ids: list[str]
    join_path_ko_ids: list[str]
    anchor_ko_ids: list[str]
    canonical_source_note: str
    business_questions: list[str]
    path: Path


class WorkspaceQueryPlanner:
    """Builds deterministic BI query plans from workspace routing knowledge."""

    def __init__(self, workspace_root: Path) -> None:
        self._workspace_root = workspace_root

    def plan(self, question: str) -> QueryPlan:
        routing_candidates = self._load_routing_candidates()
        if not routing_candidates:
            raise ValueError("No routing candidates found in workspace")

        scored = [
            (self._score(question, candidate), candidate)
            for candidate in routing_candidates
        ]
        scored.sort(key=lambda item: item[0], reverse=True)
        score, winner = scored[0]
        if score <= 0:
            raise ValueError(f"No BI routing intent matched question: {question}")

        metric_contexts = self._metric_contexts()
        join_contexts = self._join_contexts()
        table_name_index = self._table_name_index()
        source_tables = self._source_tables(
            metric_ko_ids=winner.metric_ko_ids,
            join_path_ko_ids=winner.join_path_ko_ids,
            metric_contexts=metric_contexts,
            join_contexts=join_contexts,
            table_name_index=table_name_index,
        )
        semantic_filters = self._semantic_filters(question=question, source_tables=source_tables)

        steps = [
            QueryPlanStep(
                order=1,
                kind="intent-resolution",
                description=f"Resolve question to BI intent '{winner.intent}'.",
                refs=[winner.ko_id],
            ),
            QueryPlanStep(
                order=2,
                kind="metric-selection",
                description="Select the canonical metric definitions for the resolved intent.",
                refs=winner.metric_ko_ids,
            ),
            QueryPlanStep(
                order=3,
                kind="anchor-selection",
                description="Start from the primary query anchors associated with the intent.",
                refs=winner.anchor_ko_ids,
            ),
            QueryPlanStep(
                order=4,
                kind="join-path-selection",
                description="Apply any required cross-database join paths.",
                refs=winner.join_path_ko_ids,
            ),
            QueryPlanStep(
                order=5,
                kind="source-table-assembly",
                description="Assemble the source table set that should be queried before SQL generation.",
                refs=source_tables,
            ),
        ]
        if semantic_filters:
            steps.append(
                QueryPlanStep(
                    order=6,
                    kind="semantic-filter-selection",
                    description="Apply status/state semantics inferred from workspace knowledge.",
                    refs=[item.ko_id for item in semantic_filters],
                )
            )

        confidence = min(0.99, 0.55 + min(score / 20.0, 0.35) + (0.05 if winner.join_path_ko_ids else 0.0))
        return QueryPlan(
            question=question,
            intent=winner.intent,
            confidence=round(confidence, 2),
            metric_ko_ids=winner.metric_ko_ids,
            join_path_ko_ids=winner.join_path_ko_ids,
            anchor_ko_ids=winner.anchor_ko_ids,
            source_tables=source_tables,
            semantic_filters=semantic_filters,
            canonical_source_note=winner.canonical_source_note,
            steps=steps,
        )

    def _load_routing_candidates(self) -> list[_RoutingCandidate]:
        candidates: list[_RoutingCandidate] = []
        for path in self._batch_candidate_paths("filmnet-routing-v1-core"):
            payload = load_yaml(path.read_text(encoding="utf-8"))
            proposed = payload.get("proposed_ko", {})
            if proposed.get("predicate") != "ROUTES_BI_QUESTION_INTENT":
                continue
            context = payload.get("routing_context", {})
            candidates.append(
                _RoutingCandidate(
                    ko_id=str(proposed.get("ko_id")),
                    intent=str(context.get("intent")),
                    aliases=list(context.get("aliases", [])),
                    metric_ko_ids=list(context.get("metric_ko_ids", [])),
                    join_path_ko_ids=list(context.get("join_path_ko_ids", [])),
                    anchor_ko_ids=list(context.get("anchor_ko_ids", [])),
                    canonical_source_note=str(context.get("canonical_source_note", "")),
                    business_questions=list(context.get("business_questions", [])),
                    path=path,
                )
            )
        return candidates

    def _metric_contexts(self) -> dict[str, dict]:
        contexts: dict[str, dict] = {}
        for path in self._batch_candidate_paths("filmnet-metrics-v1-core"):
            payload = load_yaml(path.read_text(encoding="utf-8"))
            proposed = payload.get("proposed_ko", {})
            if proposed.get("predicate") != "DEFINES_METRIC":
                continue
            contexts[str(proposed.get("ko_id"))] = dict(payload.get("metric_context", {}))
        return contexts

    def _join_contexts(self) -> dict[str, dict]:
        contexts: dict[str, dict] = {}
        for path in self._batch_candidate_paths("filmnet-crossdb-v1-core"):
            payload = load_yaml(path.read_text(encoding="utf-8"))
            proposed = payload.get("proposed_ko", {})
            if proposed.get("predicate") != "USES_CROSS_DATABASE_JOIN_PATH":
                continue
            contexts[str(proposed.get("ko_id"))] = dict(payload.get("join_path_context", {}))
        return contexts

    def _source_tables(
        self,
        *,
        metric_ko_ids: list[str],
        join_path_ko_ids: list[str],
        metric_contexts: dict[str, dict],
        join_contexts: dict[str, dict],
        table_name_index: dict[str, str],
    ) -> list[str]:
        results: list[str] = []
        for ko_id in metric_ko_ids:
            context = metric_contexts.get(ko_id, {})
            for item in context.get("source_tables", []):
                if item not in results:
                    results.append(item)
        for ko_id in join_path_ko_ids:
            context = join_contexts.get(ko_id, {})
            for item in context.get("table_ko_ids", []):
                resolved = table_name_index.get(item, item)
                if resolved not in results:
                    results.append(resolved)
        return results

    def _table_name_index(self) -> dict[str, str]:
        index: dict[str, str] = {}
        for path in self._all_candidate_paths():
            payload = load_yaml(path.read_text(encoding="utf-8"))
            proposed = payload.get("proposed_ko", {})
            if proposed.get("ko_type") != "entity":
                continue
            ko_id = proposed.get("ko_id")
            name = proposed.get("name")
            if ko_id and name:
                index[str(ko_id)] = str(name)
        entities_root = self._workspace_root.parent / "entities"
        if entities_root.exists():
            for path in entities_root.rglob("*.md"):
                text = path.read_text(encoding="utf-8")
                if not text.startswith("---\n"):
                    continue
                _, _, remainder = text.partition("---\n")
                frontmatter, _, _ = remainder.partition("\n---")
                payload = load_yaml(frontmatter)
                ko_id = payload.get("ko_id")
                name = payload.get("name")
                if ko_id and name:
                    index[str(ko_id)] = str(name)
        return index

    def _semantic_filters(self, *, question: str, source_tables: list[str]) -> list[SemanticFilter]:
        question_tokens = set(self._normalize(question).split())
        allowed_tables = {self._canonical_table_key(item) for item in source_tables}
        filters: list[SemanticFilter] = []
        seen: set[tuple[str, str, str, str, str]] = set()
        for path in self._status_semantic_paths():
            payload = load_yaml(path.read_text(encoding="utf-8"))
            proposed = payload.get("proposed_ko", {})
            if proposed.get("predicate") != "COLUMN_VALUE_MEANS":
                continue
            obj = proposed.get("object", {})
            context = payload.get("semantic_context", {})
            meaning = str(obj.get("meaning", ""))
            database = str(context.get("database", ""))
            schema = str(context.get("schema", ""))
            table = str(context.get("table", ""))
            column = str(obj.get("column", context.get("column", "")))
            if not meaning or not database or not schema or not table or not column:
                continue
            meaning_tokens = set(self._normalize(meaning).split())
            if not meaning_tokens or not meaning_tokens <= question_tokens:
                continue
            if self._canonical_table_key(f"{database}.{schema}.{table}") not in allowed_tables:
                continue
            key = (database, schema, table, column, str(obj.get("value")))
            if key in seen:
                continue
            seen.add(key)
            filters.append(
                SemanticFilter(
                    ko_id=str(proposed.get("ko_id")),
                    database=database,
                    schema=schema,
                    table=table,
                    column=column,
                    value=obj.get("value"),
                    meaning=meaning,
                    rationale=f"Question mentions semantic state '{meaning}' for {schema}.{table}.{column}.",
                )
            )
        return filters

    def _status_semantic_paths(self) -> list[Path]:
        batches = sorted(self._batch_dirs("filmnet-status-semantics-v", include_prefix_match=True))
        if not batches:
            return []
        return sorted(batches[-1].glob("*.cko.yaml"))

    def _all_candidate_paths(self) -> list[Path]:
        paths: list[Path] = []
        for root_name in ("_pending", "_approved"):
            root = self._workspace_root / root_name
            if not root.exists():
                continue
            paths.extend(sorted(root.glob("*/*.cko.yaml")))
        return paths

    def _batch_candidate_paths(self, batch_name: str) -> list[Path]:
        for root_name in ("_pending", "_approved"):
            batch_dir = self._workspace_root / root_name / batch_name
            if batch_dir.exists():
                return sorted(batch_dir.glob("*.cko.yaml"))
        return []

    def _batch_dirs(self, prefix: str, *, include_prefix_match: bool = False) -> list[Path]:
        matches: list[Path] = []
        for root_name in ("_pending", "_approved"):
            root = self._workspace_root / root_name
            if not root.exists():
                continue
            for path in root.iterdir():
                if not path.is_dir():
                    continue
                if include_prefix_match and path.name.startswith(prefix):
                    matches.append(path)
                elif path.name == prefix:
                    matches.append(path)
        return matches

    def _canonical_table_key(self, table_name: str) -> str:
        return ".".join(part.lower() for part in table_name.split("."))

    def _score(self, question: str, candidate: _RoutingCandidate) -> int:
        normalized_question = self._normalize(question)
        question_tokens = set(normalized_question.split())
        score = 0

        for alias in candidate.aliases:
            normalized_alias = self._normalize(alias)
            if normalized_alias and normalized_alias in normalized_question:
                score += 8
            alias_tokens = set(normalized_alias.split())
            score += 2 * len(alias_tokens & question_tokens)

        intent_tokens = set(self._normalize(candidate.intent).split())
        score += 3 * len(intent_tokens & question_tokens)

        for business_question in candidate.business_questions:
            tokens = set(self._normalize(business_question).split())
            overlap = len(tokens & question_tokens)
            if overlap >= 2:
                score += overlap

        return score

    def _normalize(self, value: str) -> str:
        lowered = value.lower()
        normalized = re.sub(r"[^a-z0-9]+", " ", lowered)
        return " ".join(normalized.split())
