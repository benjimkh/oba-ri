from __future__ import annotations

from pathlib import Path

from oba.oae.docs.filmnet_business_logic import (
    FilmnetBusinessLogicCandidateGenerator,
    FilmnetBusinessLogicExtractor,
    FilmnetBusinessLogicParser,
)


SAMPLE = """---
id: test-doc
type: business-logic
---

# Neptune Subscriptions Service — Business Logic

**Service type:** DDD Subscription Service

## Purpose

Manages subscriptions in Neptune_Subscription and exposes admin APIs.

## Core Business Entities

### SubscriptionDataEntity
Core aggregate for a user subscription.
**States:** None/0 -> Pending/1 -> Active/2

### UserTicketEntity
Cinema ticket purchase.
**States:** None/0 -> Active/1 -> Expired/4

## Business Workflows

1. GET /subscriptions/getPaymentGateway/{approachId}
2. POST /subscriptions/redeem-voucher
"""


def test_parser_extracts_entities_databases_and_endpoints(tmp_path: Path) -> None:
    path = tmp_path / "business-logic-subscriptions.md"
    path.write_text(SAMPLE, encoding="utf-8")

    parsed = FilmnetBusinessLogicParser().parse(path)

    assert parsed.title == "Neptune Subscriptions Service — Business Logic"
    assert parsed.service_type == "DDD Subscription Service"
    assert parsed.databases == ["Neptune_Subscription"]
    assert "GET /subscriptions/getPaymentGateway/{approachId}" in parsed.endpoints
    assert len(parsed.entities) == 2
    assert parsed.entities[0].name == "SubscriptionDataEntity"
    assert parsed.entities[0].states == "None/0 -> Pending/1 -> Active/2"


def test_candidate_generator_produces_service_entity_and_claims(tmp_path: Path) -> None:
    path = tmp_path / "business-logic-subscriptions.md"
    path.write_text(SAMPLE, encoding="utf-8")
    parsed = FilmnetBusinessLogicParser().parse(path)

    candidates = FilmnetBusinessLogicCandidateGenerator().build(parsed, batch_id="filmnet-docs")

    assert candidates
    assert any(item.payload["proposed_ko"]["ko_type"] == "entity" for item in candidates)
    assert any(item.payload["proposed_ko"]["predicate"] == "USES_DATABASE" for item in candidates if item.payload["proposed_ko"]["ko_type"] == "claim")
    assert any(item.payload["proposed_ko"]["predicate"] == "EXPOSES_API_ENDPOINT" for item in candidates if item.payload["proposed_ko"]["ko_type"] == "claim")


def test_extractor_publishes_workspace_documents(tmp_path: Path) -> None:
    docs_dir = tmp_path / "docs"
    docs_dir.mkdir()
    doc = docs_dir / "business-logic-subscriptions.md"
    doc.write_text(SAMPLE, encoding="utf-8")

    workspace_root = tmp_path / "_workspace"
    workspace_root.mkdir()
    (workspace_root / "_pending").mkdir()
    (workspace_root / "_rejected").mkdir()
    (workspace_root / "_deferred").mkdir()

    result = FilmnetBusinessLogicExtractor(workspace_root).run(
        document_paths=[doc],
        batch_id="filmnet-docs",
    )

    assert result.files
    assert all(path.exists() for path in result.files)
