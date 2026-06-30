from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha1
from pathlib import Path

from oba.yaml_utils import load_yaml

from .models import CandidateKO, utc_now_iso
from .workspace import WorkspacePublishResult, WorkspacePublisher


@dataclass(frozen=True)
class MappingEdge:
    table_ko_id: str
    business_entity_ko_id: str
    path: Path


@dataclass(frozen=True)
class JoinPathDefinition:
    slug: str
    name: str
    description: str
    query_intents: list[str]
    table_ko_ids: list[str]
    business_questions: list[str]
    confidence: float


class WorkspaceCrossDatabaseExtractor:
    """Builds cross-database table equivalence and join-path knowledge from semantic batches."""

    def __init__(self, workspace_root: Path) -> None:
        self._workspace_root = workspace_root
        self._publisher = WorkspacePublisher(workspace_root)

    def publish(self, *, batch_id: str) -> WorkspacePublishResult:
        edges = self._load_mapping_edges()
        candidates = self._build_candidates(batch_id=batch_id, edges=edges)
        return self._publisher.publish(batch_id=batch_id, candidates=candidates)

    def _load_mapping_edges(self) -> list[MappingEdge]:
        batch_dir = self._workspace_root / "_pending" / "filmnet-db-semantics-v1-core"
        edges: list[MappingEdge] = []
        if not batch_dir.exists():
            return edges
        for path in batch_dir.glob("*.cko.yaml"):
            payload = load_yaml(path.read_text(encoding="utf-8"))
            proposed = payload.get("proposed_ko", {})
            if proposed.get("ko_type") != "relationship":
                continue
            if proposed.get("relationship_type") != "MODELS_BUSINESS_ENTITY":
                continue
            edges.append(
                MappingEdge(
                    table_ko_id=str(proposed.get("from_ko_id")),
                    business_entity_ko_id=str(proposed.get("to_ko_id")),
                    path=path,
                )
            )
        return edges

    def _build_candidates(self, *, batch_id: str, edges: list[MappingEdge]) -> list[CandidateKO]:
        created_at = utc_now_iso()
        by_business_entity: dict[str, list[MappingEdge]] = {}
        for edge in edges:
            by_business_entity.setdefault(edge.business_entity_ko_id, []).append(edge)

        candidates: list[CandidateKO] = []
        for business_entity_ko_id, items in by_business_entity.items():
            databases = {self._database_from_ko_id(item.table_ko_id) for item in items}
            if len(databases) < 2:
                continue
            candidates.extend(
                self._equivalence_candidates(
                    batch_id=batch_id,
                    created_at=created_at,
                    business_entity_ko_id=business_entity_ko_id,
                    items=items,
                )
            )

        for definition in self._join_paths():
            candidates.append(self._join_path_candidate(batch_id=batch_id, created_at=created_at, definition=definition))
        return candidates

    def _equivalence_candidates(
        self,
        *,
        batch_id: str,
        created_at: str,
        business_entity_ko_id: str,
        items: list[MappingEdge],
    ) -> list[CandidateKO]:
        candidates: list[CandidateKO] = []
        sorted_items = sorted(items, key=lambda item: item.table_ko_id)
        for left_index in range(len(sorted_items)):
            for right_index in range(left_index + 1, len(sorted_items)):
                left = sorted_items[left_index]
                right = sorted_items[right_index]
                candidate_id = self._candidate_id(batch_id, f"{left.table_ko_id}:{right.table_ko_id}:equivalent")
                candidates.append(
                    CandidateKO(
                        candidate_id=candidate_id,
                        batch_id=batch_id,
                        created_at=created_at,
                        payload={
                            "candidate_id": candidate_id,
                            "status": "pending",
                            "batch_id": batch_id,
                            "created_at": created_at,
                            "proposed_ko": {
                                "ko_id": f"rel-crossdb-{self._slug(left.table_ko_id)}-{self._slug(right.table_ko_id)}",
                                "ko_type": "relationship",
                                "domain": "operations",
                                "from_ko_id": left.table_ko_id,
                                "relationship_type": "CROSS_DATABASE_EQUIVALENT_OF",
                                "to_ko_id": right.table_ko_id,
                                "description": (
                                    f"{left.table_ko_id} and {right.table_ko_id} both model "
                                    f"{business_entity_ko_id} across different databases."
                                ),
                                "owner": "TBD",
                                "steward": "TBD",
                                "trust": {
                                    "authority": 0.85,
                                    "evidence": 0.88,
                                    "freshness": 0.95,
                                    "consistency": 0.9,
                                    "composite": 0.9,
                                },
                            },
                            "cross_database_context": {
                                "shared_business_entity": business_entity_ko_id,
                                "left_database": self._database_from_ko_id(left.table_ko_id),
                                "right_database": self._database_from_ko_id(right.table_ko_id),
                            },
                            "extraction": {
                                "source_ref": str(left.path),
                                "extracted_by": "workspace-crossdb-extractor",
                                "extracted_at": created_at,
                                "rationale": "Both technical tables were independently mapped to the same business entity.",
                                "transcript_ref": None,
                            },
                            "evidence": [str(left.path), str(right.path)],
                            "similar_kos": [],
                            "duplicate_probability": 0.08,
                            "merge_candidate": None,
                            "split_suggestion": None,
                            "steward": {
                                "action": "pending",
                                "notes": None,
                                "reviewed_by": None,
                                "reviewed_at": None,
                                "edit_applied": False,
                            },
                        },
                    )
                )
        return candidates

    def _join_path_candidate(
        self,
        *,
        batch_id: str,
        created_at: str,
        definition: JoinPathDefinition,
    ) -> CandidateKO:
        candidate_id = self._candidate_id(batch_id, f"{definition.slug}:join-path")
        return CandidateKO(
            candidate_id=candidate_id,
            batch_id=batch_id,
            created_at=created_at,
            payload={
                "candidate_id": candidate_id,
                "status": "pending",
                "batch_id": batch_id,
                "created_at": created_at,
                "proposed_ko": {
                    "ko_id": f"claim-filmnet-crossdb-{definition.slug}",
                    "ko_type": "claim",
                    "domain": "operations",
                    "subject_ko_id": "entity-filmnet-business-intelligence",
                    "predicate": "USES_CROSS_DATABASE_JOIN_PATH",
                    "object": definition.query_intents,
                    "statement": definition.description,
                    "confidence": round(definition.confidence, 2),
                    "owner": "TBD",
                    "steward": "TBD",
                    "trust": {
                        "authority": 0.84,
                        "evidence": definition.confidence,
                        "freshness": 0.95,
                        "consistency": 0.88,
                        "composite": round((0.84 + definition.confidence + 0.95 + 0.88) / 4, 2),
                    },
                },
                "join_path_context": {
                    "query_intents": definition.query_intents,
                    "table_ko_ids": definition.table_ko_ids,
                    "business_questions": definition.business_questions,
                },
                "extraction": {
                    "source_ref": str(self._workspace_root / "_pending" / "filmnet-db-semantics-v1-core"),
                    "extracted_by": "workspace-crossdb-extractor",
                    "extracted_at": created_at,
                    "rationale": "Curated cross-database join path built from previously extracted semantic table anchors.",
                    "transcript_ref": None,
                },
                "evidence": [
                    str(self._workspace_root / "_pending" / "filmnet-db-semantics-v1-core"),
                    str(self._workspace_root / "_pending" / "filmnet-metrics-v1-core"),
                ],
                "similar_kos": [],
                "duplicate_probability": 0.1,
                "merge_candidate": None,
                "split_suggestion": None,
                "steward": {
                    "action": "pending",
                    "notes": None,
                    "reviewed_by": None,
                    "reviewed_at": None,
                    "edit_applied": False,
                },
            },
        )

    def _join_paths(self) -> list[JoinPathDefinition]:
        return [
            JoinPathDefinition(
                slug="subscription-user-activity",
                name="Subscription to User Activity",
                description=(
                    "For subscriber activity and retention questions, start from Neptune_Subscription subscriptions, "
                    "bridge to Filmnet-Scrat users, then connect to Watchstat watched-content activity."
                ),
                query_intents=["retention-analysis", "subscriber-engagement", "active-subscribers-vs-watchers"],
                table_ko_ids=[
                    "entity-neptune_subscription-dbo-subscriptions",
                    "entity-filmnet-scrat-dbo-users",
                    "entity-watchstat-dbo-userwatchedcontents",
                    "entity-watchstat-dbo-filmnetusers",
                ],
                business_questions=[
                    "How many active subscribers actually watched content?",
                    "What is the engagement profile of active subscribers?",
                ],
                confidence=0.78,
            ),
            JoinPathDefinition(
                slug="content-catalog-to-playback",
                name="Content Catalog to Playback",
                description=(
                    "For title performance questions, use Filmnet-Scrat content metadata as the catalog anchor and "
                    "join to Watchstat content and watched-content tables for actual streaming behavior."
                ),
                query_intents=["content-performance", "watch-time", "playback-analysis"],
                table_ko_ids=[
                    "entity-filmnet-scrat-dbo-videocontents",
                    "entity-watchstat-dbo-videocontents",
                    "entity-watchstat-dbo-userwatchedcontents",
                    "entity-watchstat-dbo-contentvisitstatistic",
                ],
                business_questions=[
                    "Which titles drove the most watch time?",
                    "How does catalog metadata connect to actual playback volume?",
                ],
                confidence=0.86,
            ),
            JoinPathDefinition(
                slug="ticket-sales-and-cinema-revenue",
                name="Ticket Sales and Cinema Revenue",
                description=(
                    "For cinema sales questions, connect Neptune_Subscription ticket ownership and transaction tables "
                    "with the shared ticket product model also represented in Filmnet-Scrat."
                ),
                query_intents=["cinema-sales", "cinema-revenue", "ticket-redemption"],
                table_ko_ids=[
                    "entity-neptune_subscription-dbo-usertickets",
                    "entity-neptune_subscription-dbo-tickets",
                    "entity-neptune_subscription-dbo-transactions",
                    "entity-filmnet-scrat-dbo-tickets",
                ],
                business_questions=[
                    "How many cinema tickets sold today produced revenue?",
                    "Which ticket products convert into actual cinema purchases?",
                ],
                confidence=0.82,
            ),
            JoinPathDefinition(
                slug="subscription-operational-vs-analytics-facts",
                name="Operational Subscriptions to Analytics Facts",
                description=(
                    "For executive subscriber reporting, reconcile operational subscription records in Neptune_Subscription "
                    "with Watchstat subscription analytics facts."
                ),
                query_intents=["subscriber-facts", "subscription-reporting", "executive-kpi-reconciliation"],
                table_ko_ids=[
                    "entity-neptune_subscription-dbo-subscriptions",
                    "entity-watchstat-dbo-filmnetsubscriptions",
                    "entity-watchstat-dbo-dailysubscription",
                    "entity-watchstat-dbo-monthlysubscription",
                ],
                business_questions=[
                    "How do operational subscriptions reconcile with analytics snapshots?",
                    "Which data source should feed executive subscriber trend reporting?",
                ],
                confidence=0.84,
            ),
        ]

    def _database_from_ko_id(self, ko_id: str) -> str:
        parts = ko_id.split("-")
        if len(parts) < 3:
            return "unknown"
        return parts[1]

    def _candidate_id(self, batch_id: str, seed: str) -> str:
        return f"cko-{batch_id}-{sha1(seed.encode('utf-8')).hexdigest()[:12]}"

    def _slug(self, value: str) -> str:
        slug = "".join(ch.lower() if ch.isalnum() else "-" for ch in value).strip("-")
        while "--" in slug:
            slug = slug.replace("--", "-")
        return slug
