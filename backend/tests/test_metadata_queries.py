"""Overviews must not load the OCR text, and search filters belong into the vector store."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import event

from app.config import load_settings
from app.models import Correspondent, Document, Tag
from app.routes.documents_similarity import _build_document_summary_payload
from app.services.ai import chat
from app.services.documents.duplicates import _doc_summary, _load_documents
from app.services.documents.embedding_operations import build_embedding_search_response
from app.services.integrations import paperless
from app.services.search.similarity import aggregate_similar_metadata

SOURCE_FILTER = {"key": "source", "match": {"value": "vision_ocr"}}


@pytest.fixture()
def db(session_factory: Any) -> Any:
    with session_factory() as session:
        session.add(
            Document(
                id=1,
                title="Rechnung",
                content="OCR " * 1000,
                correspondent=Correspondent(id=5, name="Stadtwerke"),
                tags=[Tag(id=7, name="Strom")],
            )
        )
        session.commit()
        yield session


def _search(db: Any, *, text: str = "x", **params: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    seen: dict[str, Any] = {}

    def search_points(_settings: Any, _vector: Any, **kwargs: Any) -> dict[str, object]:
        seen.update(kwargs["filter_payload"])
        hit = {"doc_id": 1, "page": 1, "text": text, "source": "vision_ocr"}
        return {"result": [{"score": 0.5, "payload": hit}]}

    options: dict[str, Any] = {"q": "x", "source": None, "include_doc": False} | params
    response = build_embedding_search_response(
        top_k=5,
        dedupe=True,
        rerank=True,
        min_quality=None,
        settings=load_settings(),
        db=db,
        embed_text_fn=lambda *_args: [0.1],
        search_points_fn=search_points,
        **options,
    )
    return response, seen


def test_overviews_do_not_load_the_ocr_text(db: Any, monkeypatch: Any) -> None:
    monkeypatch.setattr(paperless, "get_documents_cached", lambda *_a, **_k: {})
    statements: list[str] = []
    event.listen(db.get_bind(), "before_cursor_execute", lambda *args: statements.append(args[2]))

    summary = _doc_summary(_load_documents(db, {1})[1])
    db.expunge_all()
    metadata = aggregate_similar_metadata(db, doc_ids=[1], score_by_doc={1: 0.9})
    db.expunge_all()
    similar = _build_document_summary_payload(load_settings(), db, [1])
    db.expunge_all()
    found, _ = _search(db, include_doc=True)

    assert summary["title"] == "Rechnung"
    assert summary["correspondent_name"] == "Stadtwerke"
    assert metadata["tags"] == ["Strom"]
    assert similar[1]["correspondent_name"] == "Stadtwerke"
    assert found["matches"][0]["document"]["correspondent_name"] == "Stadtwerke"
    assert statements
    assert not [s for s in statements if "documents.content" in s]


def test_similar_documents_tolerate_a_document_missing_in_paperless(db: Any, monkeypatch: Any) -> None:
    def get_documents(_settings: Any, _ids: Any, *, skip_not_found: bool = False) -> dict[int, Any]:
        if not skip_not_found:
            raise RuntimeError("404 for one document")
        return {1: {"id": 1, "title": "Remote title", "tags": []}}

    monkeypatch.setattr(paperless, "get_documents_cached", get_documents)
    db.add(Document(id=2, title="Deleted in Paperless"))
    db.commit()
    payload = _build_document_summary_payload(load_settings(), db, [1, 2])
    # The title of the remote row is used for the comparison, so a difference shows up as override.
    assert payload[1]["local_overrides"] is True
    assert payload[2]["title"] == "Deleted in Paperless"


def test_search_sends_the_source_filter_to_the_vector_store(db: Any) -> None:
    _, with_source = _search(db, source="vision_ocr")
    _, without_source = _search(db)
    assert with_source["must"] == [SOURCE_FILTER]
    assert "must" not in without_source


def test_rerank_keeps_words_with_umlauts_whole(db: Any) -> None:
    # "llabfuhr" is what is left of "müllabfuhr" when only a-z counts as a letter.
    response, _ = _search(db, q="Müllabfuhr 2024", text="llabfuhr")
    assert response["matches"][0]["combined_score"] == pytest.approx(0.5)
    response, _ = _search(db, q="Müllabfuhr 2024", text="Gebühr Müllabfuhr")
    assert response["matches"][0]["combined_score"] == pytest.approx(0.5 + 0.35 / 2)


def test_chat_sends_the_source_filter_to_the_vector_store(monkeypatch: Any) -> None:
    seen: dict[str, Any] = {}

    def search_points(_settings: Any, _vector: Any, **kwargs: Any) -> dict[str, object]:
        seen.update(kwargs["filter_payload"])
        return {"result": []}

    monkeypatch.setattr(chat, "ensure_chat_llm_ready", lambda _settings: None)
    monkeypatch.setattr(chat, "ensure_qdrant_ready", lambda _settings: None)
    monkeypatch.setattr(chat, "embed_text", lambda *_args: [0.1])
    monkeypatch.setattr(chat, "search_points", search_points)
    monkeypatch.setattr(chat.llm_client, "chat_completion", lambda *_a, **_k: "ok")
    chat.answer_question(load_settings(), question="x", source="vision_ocr", doc_id=3)
    assert seen["must"] == [{"key": "doc_id", "match": {"value": 3}}, SOURCE_FILTER]
