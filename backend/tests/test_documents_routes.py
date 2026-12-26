from __future__ import annotations

import json
import os
from typing import Any

import httpx
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models import (
    Correspondent,
    Document,
    DocumentEmbedding,
    DocumentNote,
    DocumentPageAnchor,
    DocumentPageNote,
    DocumentPageText,
    DocumentPendingTag,
    DocumentSuggestion,
    SuggestionAudit,
    Tag,
    TaskRun,
)


def _insert_suggestion_audit(
    doc_id: int,
    created_at: str,
    action: str = "apply_to_document:title",
) -> None:
    engine = create_engine(os.environ["DATABASE_URL"], connect_args={"check_same_thread": False})
    with Session(engine) as db:
        db.add(
            SuggestionAudit(
                doc_id=doc_id,
                action=action,
                source="paperless_ocr",
                field="title",
                old_value="old",
                new_value="new",
                created_at=created_at,
            )
        )
        db.commit()


def _insert_local_document(
    doc_id: int,
    title: str,
    created: str,
    *,
    correspondent_id: int | None = None,
    analysis_model: str | None = None,
    analysis_processed_at: str | None = None,
) -> None:
    engine = create_engine(os.environ["DATABASE_URL"], connect_args={"check_same_thread": False})
    with Session(engine) as db:
        db.add(
            Document(
                id=doc_id,
                title=title,
                created=created,
                modified=created,
                correspondent_id=correspondent_id,
                analysis_model=analysis_model,
                analysis_processed_at=analysis_processed_at,
            )
        )
        db.commit()


def _insert_pending_tags(doc_id: int, names: list[str]) -> None:
    engine = create_engine(os.environ["DATABASE_URL"], connect_args={"check_same_thread": False})
    with Session(engine) as db:
        db.add(
            DocumentPendingTag(
                doc_id=doc_id,
                names_json=json.dumps(names, ensure_ascii=False),
                updated_at="2026-02-10T10:10:00+00:00",
            )
        )
        db.commit()


def _insert_suggestion(doc_id: int, source: str, payload: str) -> None:
    engine = create_engine(os.environ["DATABASE_URL"], connect_args={"check_same_thread": False})
    with Session(engine) as db:
        db.add(
            DocumentSuggestion(
                doc_id=doc_id,
                source=source,
                payload=payload,
                created_at="2026-02-10T10:20:00+00:00",
                processed_at="2026-02-10T10:20:00+00:00",
            )
        )
        db.commit()


def _insert_page_text(doc_id: int, page: int, source: str, text: str) -> None:
    engine = create_engine(os.environ["DATABASE_URL"], connect_args={"check_same_thread": False})
    with Session(engine) as db:
        db.add(
            DocumentPageText(
                doc_id=doc_id,
                page=page,
                source=source,
                text=text,
                raw_text=text,
                clean_text=text,
            )
        )
        db.commit()


def _insert_page_note(doc_id: int, page: int, source: str, status: str) -> None:
    engine = create_engine(os.environ["DATABASE_URL"], connect_args={"check_same_thread": False})
    with Session(engine) as db:
        db.add(
            DocumentPageNote(
                doc_id=doc_id,
                page=page,
                source=source,
                status=status,
                notes_text=f"note-{page}-{source}",
            )
        )
        db.commit()


def test_get_local_document_missing(api_client: Any) -> None:
    response = api_client.get("/documents/999/local")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "missing"


def test_dashboard_uses_grouped_correspondent_counts(api_client: Any) -> None:
    from app.services.documents import dashboard_cache

    dashboard_cache.invalidate_dashboard_cache()

    engine = create_engine(os.environ["DATABASE_URL"], connect_args={"check_same_thread": False})
    with Session(engine) as db:
        alpha = Correspondent(id=7001, name="Alpha")
        beta = Correspondent(id=7002, name="Beta")
        db.add_all([alpha, beta])
        db.add_all(
            [
                Document(id=7101, title="Processed A", created="2026-02-01T00:00:00+00:00", correspondent_id=7001),
                Document(id=7102, title="Pending A", created="2026-02-02T00:00:00+00:00", correspondent_id=7001),
                Document(id=7103, title="Processed B", created="2026-02-03T00:00:00+00:00", correspondent_id=7002),
                Document(id=7104, title="Unassigned pending", created="2026-02-04T00:00:00+00:00"),
            ]
        )
        db.add_all(
            [
                DocumentEmbedding(doc_id=7101, embedding_source="paperless", chunk_count=1),
                DocumentEmbedding(doc_id=7103, embedding_source="paperless", chunk_count=1),
                DocumentPageText(doc_id=7101, page=1, source="vision_ocr", text="a", raw_text="a", clean_text="a"),
                DocumentPageText(doc_id=7103, page=1, source="vision_ocr", text="b", raw_text="b", clean_text="b"),
                DocumentSuggestion(
                    doc_id=7101,
                    source="paperless_ocr",
                    payload="{}",
                    created_at="2026-02-01T00:00:00+00:00",
                    processed_at="2026-02-01T00:00:00+00:00",
                ),
                DocumentSuggestion(
                    doc_id=7103,
                    source="paperless_ocr",
                    payload="{}",
                    created_at="2026-02-03T00:00:00+00:00",
                    processed_at="2026-02-03T00:00:00+00:00",
                ),
            ]
        )
        db.commit()

    response = api_client.get("/documents/dashboard")
    assert response.status_code == 200
    payload = response.json()

    assert payload["stats"]["total"] == 4
    assert payload["stats"]["embeddings"] == 2
    assert payload["stats"]["fully_processed"] == 2
    assert payload["stats"]["unprocessed"] == 2
    correspondents = {row["name"]: row["count"] for row in payload["correspondents"]}
    assert correspondents["Alpha"] == 2
    assert correspondents["Beta"] == 1
    assert correspondents["Unassigned correspondent"] == 1

    unprocessed = {row["name"]: row["count"] for row in payload["unprocessed_by_correspondent"]}
    assert unprocessed["Alpha"] == 1
    assert unprocessed["Unassigned correspondent"] == 1
    assert "Beta" not in unprocessed
    page_counts = {row["label"]: row["count"] for row in payload["page_counts"]}
    assert page_counts["Unknown"] == 4


def test_dashboard_cache_invalidates_after_suggestion_delete(api_client: Any) -> None:
    from app.services.documents import dashboard_cache

    dashboard_cache.invalidate_dashboard_cache()
    engine = create_engine(os.environ["DATABASE_URL"], connect_args={"check_same_thread": False})
    with Session(engine) as db:
        db.add(Document(id=7201, title="Cached Dashboard Doc", created="2026-02-01T00:00:00+00:00"))
        db.add(
            DocumentSuggestion(
                doc_id=7201,
                source="paperless_ocr",
                payload="{}",
                created_at="2026-02-01T00:00:00+00:00",
                processed_at="2026-02-01T00:00:00+00:00",
            )
        )
        db.commit()

    first = api_client.get("/documents/dashboard")
    assert first.status_code == 200
    assert first.json()["stats"]["suggestions"] == 1

    deleted = api_client.post("/documents/delete/suggestions", params={"doc_id": 7201})
    assert deleted.status_code == 200

    second = api_client.get("/documents/dashboard")
    assert second.status_code == 200
    assert second.json()["stats"]["suggestions"] == 0


def test_document_stats_cache_invalidates_after_suggestion_delete(api_client: Any) -> None:
    from app.services.documents import document_stats_cache

    document_stats_cache.invalidate_document_stats_cache()
    engine = create_engine(os.environ["DATABASE_URL"], connect_args={"check_same_thread": False})
    with Session(engine) as db:
        db.add(Document(id=7202, title="Cached Stats Doc", created="2026-02-01T00:00:00+00:00"))
        db.add(
            DocumentSuggestion(
                doc_id=7202,
                source="paperless_ocr",
                payload="{}",
                created_at="2026-02-01T00:00:00+00:00",
                processed_at="2026-02-01T00:00:00+00:00",
            )
        )
        db.commit()

    first = api_client.get("/documents/stats")
    assert first.status_code == 200
    assert first.json()["suggestions"] == 1

    deleted = api_client.post("/documents/delete/suggestions", params={"doc_id": 7202})
    assert deleted.status_code == 200

    second = api_client.get("/documents/stats")
    assert second.status_code == 200
    assert second.json()["suggestions"] == 0


def test_document_stats_and_dashboard_gate_vision_on_setting(
    api_client: Any, monkeypatch: Any
) -> None:
    """fully_processed must not require a vision_ocr page when vision OCR is disabled."""
    from app.services.documents import dashboard_cache, document_stats_cache

    monkeypatch.setenv("ENABLE_VISION_OCR", "0")
    document_stats_cache.invalidate_document_stats_cache()
    dashboard_cache.invalidate_dashboard_cache()

    engine = create_engine(os.environ["DATABASE_URL"], connect_args={"check_same_thread": False})
    with Session(engine) as db:
        # 7401: embedding + suggestion, NO vision_ocr page -> processed when vision off
        db.add(Document(id=7401, title="No Vision Doc", created="2026-02-01T00:00:00+00:00"))
        db.add(DocumentEmbedding(doc_id=7401, embedding_source="paperless", chunk_count=1))
        db.add(
            DocumentSuggestion(
                doc_id=7401,
                source="paperless_ocr",
                payload="{}",
                created_at="2026-02-01T00:00:00+00:00",
                processed_at="2026-02-01T00:00:00+00:00",
            )
        )
        # 7402: embedding + vision_ocr page, NO suggestion -> unprocessed (suggestion required)
        db.add(Document(id=7402, title="Vision Only Doc", created="2026-02-01T00:00:00+00:00"))
        db.add(DocumentEmbedding(doc_id=7402, embedding_source="vision", chunk_count=1))
        db.add(
            DocumentPageText(
                doc_id=7402,
                page=1,
                source="vision_ocr",
                text="vision text",
                raw_text="vision text",
                clean_text="vision text",
            )
        )
        db.commit()

    stats = api_client.get("/documents/stats")
    assert stats.status_code == 200
    body = stats.json()
    assert body["fully_processed"] == 1
    assert body["vision"] == 1
    assert body["unprocessed"] == 1

    dashboard = api_client.get("/documents/dashboard")
    assert dashboard.status_code == 200
    dash_stats = dashboard.json()["stats"]
    assert dash_stats["fully_processed"] == 1
    assert dash_stats["unprocessed"] == 1


def test_document_stats_requires_vision_page_when_enabled(api_client: Any) -> None:
    """With vision OCR enabled, a document lacking a vision_ocr page is not fully processed."""
    from app.services.documents import document_stats_cache

    document_stats_cache.invalidate_document_stats_cache()

    engine = create_engine(os.environ["DATABASE_URL"], connect_args={"check_same_thread": False})
    with Session(engine) as db:
        db.add(Document(id=7403, title="Vision Required Doc", created="2026-02-01T00:00:00+00:00"))
        db.add(DocumentEmbedding(doc_id=7403, embedding_source="paperless", chunk_count=1))
        db.add(
            DocumentSuggestion(
                doc_id=7403,
                source="paperless_ocr",
                payload="{}",
                created_at="2026-02-01T00:00:00+00:00",
                processed_at="2026-02-01T00:00:00+00:00",
            )
        )
        db.commit()

    stats = api_client.get("/documents/stats")
    assert stats.status_code == 200
    assert stats.json()["fully_processed"] == 0


def test_dashboard_excludes_deleted_paperless_copies_from_operational_counts(api_client: Any) -> None:
    from app.services.documents import dashboard_cache, document_stats_cache

    dashboard_cache.invalidate_dashboard_cache()
    document_stats_cache.invalidate_document_stats_cache()

    engine = create_engine(os.environ["DATABASE_URL"], connect_args={"check_same_thread": False})
    with Session(engine) as db:
        db.add(Correspondent(id=7301, name="BS|ENERGY"))
        db.add_all(
            [
                Document(
                    id=7302,
                    title="Active pending",
                    created="2026-02-01T00:00:00+00:00",
                    correspondent_id=7301,
                ),
                Document(
                    id=7303,
                    title="Deleted copy",
                    created="2026-02-02T00:00:00+00:00",
                    correspondent_id=7301,
                    deleted_at="DELETED in Paperless (copy kept) @ 2026-02-03T20:14:49.154744+00:00",
                ),
            ]
        )
        db.add_all(
            [
                DocumentEmbedding(doc_id=7303, embedding_source="vision", chunk_count=4),
                DocumentSuggestion(
                    doc_id=7303,
                    source="paperless_ocr",
                    payload="{}",
                    created_at="2026-02-02T00:00:00+00:00",
                    processed_at="2026-02-02T00:00:00+00:00",
                ),
            ]
        )
        db.commit()

    dashboard = api_client.get("/documents/dashboard")
    assert dashboard.status_code == 200
    dashboard_payload = dashboard.json()
    assert dashboard_payload["stats"]["total"] == 1
    assert dashboard_payload["stats"]["unprocessed"] == 1
    unprocessed = {row["name"]: row["count"] for row in dashboard_payload["unprocessed_by_correspondent"]}
    assert unprocessed == {"BS|ENERGY": 1}

    stats = api_client.get("/documents/stats")
    assert stats.status_code == 200
    stats_payload = stats.json()
    assert stats_payload["total"] == 1
    assert stats_payload["unprocessed"] == 1


def test_process_missing_queue_disabled(api_client: Any) -> None:
    response = api_client.post("/documents/process-missing", params={"dry_run": True})
    assert response.status_code == 200
    payload = response.json()
    assert payload["enabled"] is False
    assert payload["dry_run"] is True


def test_process_missing_rejects_invalid_embeddings_mode(api_client: Any, monkeypatch: Any) -> None:
    from app.routes import documents_actions

    monkeypatch.setattr(documents_actions, "require_queue_enabled", lambda _settings: True)
    response = api_client.post(
        "/documents/process-missing",
        params={"embeddings_mode": "invalid"},
    )
    assert response.status_code == 400
    assert "Invalid embeddings_mode" in str(response.json().get("detail"))


def test_process_missing_rejects_invalid_limit(api_client: Any, monkeypatch: Any) -> None:
    from app.routes import documents_actions

    monkeypatch.setattr(documents_actions, "require_queue_enabled", lambda _settings: True)
    response = api_client.post("/documents/process-missing", params={"limit": 0})
    assert response.status_code == 400
    assert "limit must be >= 1" in str(response.json().get("detail"))


def test_get_document_suggestions_empty(api_client: Any, monkeypatch: Any) -> None:
    from app.services.integrations import meta_cache, paperless

    monkeypatch.setattr(paperless, "get_document", lambda *args, **kwargs: {"content": ""})
    monkeypatch.setattr(meta_cache, "get_cached_tags", lambda *args, **kwargs: [])
    monkeypatch.setattr(meta_cache, "get_cached_correspondents", lambda *args, **kwargs: [])

    response = api_client.get("/documents/123/suggestions")
    assert response.status_code == 200
    payload = response.json()
    assert payload["doc_id"] == 123
    assert payload["suggestions"] == {}
    assert payload["suggestions_meta"] == {}


def test_cleanup_texts_queue_disabled(api_client: Any) -> None:
    response = api_client.post(
        "/documents/cleanup-texts",
        json={"enqueue": True, "clear_first": True},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["queued"] is False
    assert payload["enqueued"] == 0


def test_cleanup_texts_rejects_invalid_source(api_client: Any) -> None:
    response = api_client.post(
        "/documents/cleanup-texts",
        json={"enqueue": False, "source": "invalid_source"},
    )
    assert response.status_code == 400
    assert "Invalid source" in str(response.json().get("detail"))


def test_enqueue_document_task_rejects_invalid_task(api_client: Any) -> None:
    response = api_client.post(
        "/documents/1/operations/enqueue-task",
        json={"task": "invalid_task"},
    )
    assert response.status_code == 400
    assert "Invalid task" in str(response.json().get("detail"))


def test_enqueue_document_task_queue_disabled(api_client: Any) -> None:
    response = api_client.post(
        "/documents/1/operations/enqueue-task",
        json={"task": "sync"},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["enabled"] is False
    assert payload["enqueued"] == 0
    assert payload["task"] == "sync"
    assert payload["doc_id"] == 1


def test_list_documents_review_status_unreviewed(api_client: Any, monkeypatch: Any) -> None:
    from app.services.integrations import paperless

    monkeypatch.setattr(
        paperless,
        "list_documents",
        lambda *args, **kwargs: {
            "count": 2,
            "next": None,
            "previous": None,
            "results": [
                {"id": 1, "title": "Doc A", "modified": "2026-02-10T10:00:00+00:00", "tags": []},
                {"id": 2, "title": "Doc B", "modified": "2026-02-10T10:00:00+00:00", "tags": []},
            ],
        },
    )
    _insert_suggestion_audit(doc_id=2, created_at="2026-02-10T10:05:00+00:00")

    response = api_client.get("/documents", params={"include_derived": True, "review_status": "unreviewed"})
    assert response.status_code == 200
    payload = response.json()
    assert payload["count"] == 1
    assert len(payload["results"]) == 1
    assert payload["results"][0]["id"] == 1
    assert payload["results"][0]["review_status"] == "unreviewed"


def test_list_documents_review_status_paging_does_not_rewalk(
    api_client: Any, monkeypatch: Any
) -> None:
    """Paging a review-status list must not re-walk the Paperless library.

    The expensive full-library walk is cached under a page-independent key, so
    requesting page 2 after page 1 is a cache hit and must not call
    ``list_documents_cached`` again.
    """
    from app.services.integrations import paperless

    call_count = 0

    def _fake_list_cached(*args: Any, **kwargs: Any) -> dict[str, Any]:
        nonlocal call_count
        call_count += 1
        return {
            "count": 250,
            "next": None,
            "previous": None,
            "results": [
                {
                    "id": doc_id,
                    "title": f"Doc {doc_id}",
                    "modified": "2026-02-10T10:00:00+00:00",
                    "tags": [],
                }
                for doc_id in range(1, 251)
            ],
        }

    monkeypatch.setattr(paperless, "list_documents_cached", _fake_list_cached)

    page1 = api_client.get(
        "/documents",
        params={
            "include_derived": True,
            "review_status": "unreviewed",
            "page": 1,
            "page_size": 100,
        },
    )
    assert page1.status_code == 200
    page1_payload = page1.json()
    assert page1_payload["count"] == 250
    assert len(page1_payload["results"]) == 100
    assert page1_payload["results"][0]["id"] == 1

    page2 = api_client.get(
        "/documents",
        params={
            "include_derived": True,
            "review_status": "unreviewed",
            "page": 2,
            "page_size": 100,
        },
    )
    assert page2.status_code == 200
    page2_payload = page2.json()
    assert len(page2_payload["results"]) == 100
    assert page2_payload["results"][0]["id"] == 101

    assert call_count == 1


def test_list_documents_filters_analysis_and_model_across_all_pages(
    api_client: Any, monkeypatch: Any
) -> None:
    """The filters apply to the whole library, not just to the requested page (issue #480)."""
    from app.services.integrations import paperless

    pages = {1: [1, 2, 3], 2: [4, 5, 6]}
    monkeypatch.setattr(
        paperless,
        "list_documents_cached",
        lambda *_args, page=1, **_kwargs: {
            "count": 6,
            "next": "more" if page == 1 else None,
            "previous": None,
            "results": [
                {"id": doc_id, "title": f"Doc {doc_id}", "tags": []} for doc_id in pages[page]
            ],
        },
    )
    for doc_id in (3, 6):
        _insert_local_document(doc_id=doc_id, title=f"Doc {doc_id}", created="2026-02-10T10:00:00+00:00")
        _insert_suggestion_audit(doc_id=doc_id, created_at="2026-02-10T10:05:00+00:00")
    engine = create_engine(os.environ["DATABASE_URL"], connect_args={"check_same_thread": False})
    with Session(engine) as db:
        db.query(Document).filter(Document.id == 6).update({"analysis_model": "GPT-oss:20b"})
        db.add(DocumentSuggestion(doc_id=3, source="paperless_ocr", payload="{}"))
        db.add(DocumentSuggestion(doc_id=6, source="paperless_ocr", payload="{}"))
        db.commit()

    def _ids(**params: Any) -> tuple[int, list[int]]:
        payload = api_client.get("/documents", params={"page_size": 2, **params}).json()
        return payload["count"], [row["id"] for row in payload["results"]]

    assert _ids(analysis_status="analyzed") == (2, [3, 6])
    assert _ids(analysis_status="not_analyzed", page=2) == (4, [4, 5])
    assert _ids(model="gpt", include_derived=True) == (1, [6])
    assert _ids(analysis_status="not_analyzed", model="gpt") == (0, [])
    assert api_client.get("/documents", params={"analysis_status": "x"}).status_code == 422


def test_mark_reviewed_moves_document_out_of_unreviewed(api_client: Any, monkeypatch: Any) -> None:
    from app.services.integrations import paperless

    _insert_local_document(doc_id=41, title="Doc 41", created="2026-02-10T10:00:00+00:00")
    monkeypatch.setattr(
        paperless,
        "list_documents",
        lambda *args, **kwargs: {
            "count": 1,
            "next": None,
            "previous": None,
            "results": [
                {"id": 41, "title": "Doc 41", "modified": "2026-02-10T10:00:00+00:00", "tags": []},
            ],
        },
    )

    before = api_client.get("/documents", params={"include_derived": True, "review_status": "unreviewed"})
    assert before.status_code == 200
    assert before.json()["count"] == 1

    marked = api_client.post("/documents/41/review/mark")
    assert marked.status_code == 200
    marked_payload = marked.json()
    assert marked_payload["status"] == "ok"
    assert marked_payload["doc_id"] == 41
    assert isinstance(marked_payload["reviewed_at"], str)
    assert marked_payload["reviewed_at"]

    after = api_client.get("/documents", params={"include_derived": True, "review_status": "unreviewed"})
    assert after.status_code == 200
    assert after.json()["count"] == 0


def test_documents_list_cache_invalidates_after_mark_reviewed(
    api_client: Any, monkeypatch: Any
) -> None:
    from app.services.documents import documents_list_cache
    from app.services.integrations import paperless

    documents_list_cache.invalidate_documents_list_cache()
    _insert_local_document(doc_id=47, title="Doc 47", created="2026-02-10T10:00:00+00:00")
    monkeypatch.setattr(
        paperless,
        "list_documents_cached",
        lambda *args, **kwargs: {
            "count": 1,
            "next": None,
            "previous": None,
            "results": [
                {
                    "id": 47,
                    "title": "Doc 47",
                    "created": "2026-02-10T10:00:00+00:00",
                    "modified": "2026-02-10T10:00:00+00:00",
                    "correspondent": None,
                    "tags": [],
                },
            ],
        },
    )

    first = api_client.get(
        "/documents",
        params={"include_derived": True, "review_status": "unreviewed"},
    )
    assert first.status_code == 200
    assert first.json()["count"] == 1

    marked = api_client.post("/documents/47/review/mark")
    assert marked.status_code == 200
    assert marked.json()["status"] == "ok"

    second = api_client.get(
        "/documents",
        params={"include_derived": True, "review_status": "unreviewed"},
    )
    assert second.status_code == 200
    assert second.json()["count"] == 0


def test_mark_reviewed_updates_local_review_status(api_client: Any, monkeypatch: Any) -> None:
    from app.services.integrations import paperless

    _insert_local_document(doc_id=45, title="Doc 45", created="2026-02-10T10:00:00+00:00")
    monkeypatch.setattr(
        paperless,
        "get_document_cached",
        lambda *args, **kwargs: {
            "id": 45,
            "title": "Doc 45",
            "created": "2026-02-10T10:00:00+00:00",
            "modified": "2026-02-10T10:00:00+00:00",
            "correspondent": None,
            "tags": [],
            "notes": [],
        },
    )

    before = api_client.get("/documents/45/local")
    assert before.status_code == 200
    before_payload = before.json()
    assert before_payload["review_status"] == "unreviewed"
    assert before_payload["reviewed_at"] is None

    marked = api_client.post("/documents/45/review/mark")
    assert marked.status_code == 200
    assert marked.json()["status"] == "ok"

    after = api_client.get("/documents/45/local")
    assert after.status_code == 200
    after_payload = after.json()
    assert after_payload["review_status"] == "reviewed"
    assert isinstance(after_payload["reviewed_at"], str)
    assert after_payload["reviewed_at"]


def test_delete_vision_ocr_invalidates_page_text_cache(api_client: Any, monkeypatch: Any) -> None:
    from app.models import DocumentPageText
    from app.services.documents import page_texts_payload
    from app.services.integrations import paperless

    _insert_local_document(doc_id=47, title="Doc 47", created="2026-02-10T10:00:00+00:00")
    _insert_page_text(doc_id=47, page=1, source="vision_ocr", text="vision page")
    engine = create_engine(os.environ["DATABASE_URL"], connect_args={"check_same_thread": False})
    with Session(engine) as db:
        row = (
            db.query(DocumentPageText)
            .filter(DocumentPageText.doc_id == 47, DocumentPageText.source == "vision_ocr")
            .one()
        )
        row.quality_score = 0.9
        db.commit()

    monkeypatch.setattr(
        paperless,
        "get_document_cached",
        lambda *_args, **_kwargs: {"id": 47, "content": "", "page_count": 1},
    )
    monkeypatch.setattr(
        page_texts_payload,
        "get_baseline_page_texts",
        lambda *_args, **_kwargs: [],
    )

    before = api_client.get("/documents/47/page-texts")
    assert before.status_code == 200
    assert len(before.json()["pages"]) == 1

    deleted = api_client.post("/documents/delete/vision-ocr", params={"doc_id": 47})
    assert deleted.status_code == 200

    after = api_client.get("/documents/47/page-texts")
    assert after.status_code == 200
    assert after.json()["pages"] == []


def test_delete_embeddings_invalidates_local_document_cache(
    api_client: Any, monkeypatch: Any
) -> None:
    from app.routes import documents_actions
    from app.services.integrations import paperless

    _insert_local_document(doc_id=48, title="Doc 48", created="2026-02-10T10:00:00+00:00")
    engine = create_engine(os.environ["DATABASE_URL"], connect_args={"check_same_thread": False})
    with Session(engine) as db:
        db.add(DocumentEmbedding(doc_id=48, embedding_source="paperless", chunk_count=2))
        db.commit()

    monkeypatch.setattr(
        paperless,
        "get_document_cached",
        lambda *_args, **_kwargs: {
            "id": 48,
            "title": "Doc 48",
            "created": "2026-02-10T10:00:00+00:00",
            "modified": "2026-02-10T10:00:00+00:00",
            "correspondent": None,
            "tags": [],
            "notes": [],
        },
    )
    monkeypatch.setattr(documents_actions, "delete_points_for_doc", lambda *_args, **_kwargs: None)

    before = api_client.get("/documents/48/local")
    assert before.status_code == 200
    assert before.json()["has_embeddings"] is True
    assert before.json()["embedding_chunk_count"] == 2

    deleted = api_client.post("/documents/delete/embeddings", params={"doc_id": 48})
    assert deleted.status_code == 200

    after = api_client.get("/documents/48/local")
    assert after.status_code == 200
    assert after.json()["has_embeddings"] is False
    assert after.json()["embedding_chunk_count"] == 0


def test_delete_embeddings_doc_keeps_db_row_when_vector_delete_fails(
    api_client: Any, monkeypatch: Any
) -> None:
    from app.routes import documents_actions

    _insert_local_document(doc_id=48, title="Doc 48", created="2026-02-10T10:00:00+00:00")
    engine = create_engine(os.environ["DATABASE_URL"], connect_args={"check_same_thread": False})
    with Session(engine) as db:
        db.add(DocumentEmbedding(doc_id=48, embedding_source="paperless", chunk_count=2))
        db.commit()

    def raise_vector_error(*_args: Any, **_kwargs: Any) -> None:
        raise httpx.HTTPError("vector store down")

    monkeypatch.setattr(documents_actions, "delete_points_for_doc", raise_vector_error)

    failed = api_client.post("/documents/delete/embeddings", params={"doc_id": 48})
    assert failed.status_code == 200
    payload = failed.json()
    assert payload["deleted"] == 0
    assert payload["qdrant_deleted"] == 0
    assert payload["qdrant_errors"] == 1

    with Session(engine) as db:
        assert db.get(DocumentEmbedding, 48) is not None

    # Recovery + retry: once the vector store is back, a retry removes the row.
    retry_calls: list[Any] = []

    def recovered_delete(*args: Any, **_kwargs: Any) -> None:
        retry_calls.append(args)

    monkeypatch.setattr(documents_actions, "delete_points_for_doc", recovered_delete)

    retried = api_client.post("/documents/delete/embeddings", params={"doc_id": 48})
    assert retried.status_code == 200
    retry_payload = retried.json()
    assert retry_payload["deleted"] == 1
    assert retry_payload["qdrant_deleted"] == 1
    assert retry_payload["qdrant_errors"] == 0

    assert len(retry_calls) == 1
    assert retry_calls[0][1] == 48
    with Session(engine) as db:
        assert db.get(DocumentEmbedding, 48) is None


def test_mark_reviewed_returns_missing_when_document_not_local(api_client: Any) -> None:
    response = api_client.post("/documents/9999/review/mark")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "missing"
    assert payload["doc_id"] == 9999
    assert payload["reviewed_at"] is None


def test_list_documents_review_status_needs_review(api_client: Any, monkeypatch: Any) -> None:
    from app.services.integrations import paperless

    monkeypatch.setattr(
        paperless,
        "list_documents",
        lambda *args, **kwargs: {
            "count": 1,
            "next": None,
            "previous": None,
            "results": [
                {"id": 3, "title": "Doc C", "modified": "2026-02-10T10:10:00+00:00", "tags": []},
            ],
        },
    )
    _insert_suggestion_audit(doc_id=3, created_at="2026-02-10T10:05:00+00:00")

    response = api_client.get("/documents", params={"include_derived": True, "review_status": "needs_review"})
    assert response.status_code == 200
    payload = response.json()
    assert payload["count"] == 1
    assert len(payload["results"]) == 1
    assert payload["results"][0]["id"] == 3
    assert payload["results"][0]["review_status"] == "needs_review"


def test_list_documents_local_overrides_force_needs_review(
    api_client: Any, monkeypatch: Any
) -> None:
    from app.services.integrations import paperless

    _insert_local_document(doc_id=4, title="Local override title", created="2026-02-10")
    _insert_suggestion_audit(doc_id=4, created_at="2026-02-10T10:20:00+00:00")
    monkeypatch.setattr(
        paperless,
        "list_documents",
        lambda *args, **kwargs: {
            "count": 1,
            "next": None,
            "previous": None,
            "results": [
                {
                    "id": 4,
                    "title": "Remote title",
                    "created": "2026-02-10",
                    "modified": "2026-02-10T10:00:00+00:00",
                    "correspondent": None,
                    "tags": [],
                },
            ],
        },
    )
    response = api_client.get("/documents", params={"include_derived": True, "review_status": "needs_review"})
    assert response.status_code == 200
    payload = response.json()
    assert payload["count"] == 1
    assert len(payload["results"]) == 1
    assert payload["results"][0]["id"] == 4
    assert payload["results"][0]["review_status"] == "needs_review"


def test_pending_new_tags_force_needs_review(api_client: Any, monkeypatch: Any) -> None:
    from app.services.integrations import paperless

    _insert_local_document(doc_id=5, title="Doc 5", created="2026-02-10")
    _insert_pending_tags(doc_id=5, names=["BrandNewTag"])
    _insert_suggestion_audit(doc_id=5, created_at="2026-02-10T10:20:00+00:00")
    monkeypatch.setattr(
        paperless,
        "list_documents",
        lambda *args, **kwargs: {
            "count": 1,
            "next": None,
            "previous": None,
            "results": [
                {
                    "id": 5,
                    "title": "Doc 5",
                    "created": "2026-02-10",
                    "modified": "2026-02-10T10:00:00+00:00",
                    "correspondent": None,
                    "tags": [],
                },
            ],
        },
    )

    response = api_client.get("/documents", params={"include_derived": True, "review_status": "needs_review"})
    assert response.status_code == 200
    payload = response.json()
    assert payload["count"] == 1
    assert payload["results"][0]["id"] == 5
    assert payload["results"][0]["review_status"] == "needs_review"


def test_list_documents_filter_without_correspondent(api_client: Any, monkeypatch: Any) -> None:
    from app.services.integrations import paperless

    # The no-correspondent filter is pushed into the local SQL query, so the
    # upstream Paperless list must NOT be consulted.
    paperless_called = {"list": False, "cached": False}

    def _record_list(*args: Any, **kwargs: Any) -> dict[str, object]:
        paperless_called["list"] = True
        return {"count": 0, "next": None, "previous": None, "results": []}

    def _record_cached(*args: Any, **kwargs: Any) -> dict[str, object]:
        paperless_called["cached"] = True
        return {"count": 0, "next": None, "previous": None, "results": []}

    monkeypatch.setattr(paperless, "list_documents", _record_list)
    monkeypatch.setattr(paperless, "list_documents_cached", _record_cached)

    # One doc without a correspondent, one with, and one soft-deleted without
    # a correspondent (must be excluded by the active-document predicate).
    _insert_local_document(doc_id=11, title="No Corr", created="2026-02-10T10:00:00+00:00")
    _insert_local_document(
        doc_id=12, title="Has Corr", created="2026-02-10T10:00:00+00:00", correspondent_id=3
    )
    _insert_local_document(doc_id=13, title="Deleted No Corr", created="2026-02-10T10:00:00+00:00")
    engine = create_engine(os.environ["DATABASE_URL"], connect_args={"check_same_thread": False})
    with Session(engine) as db:
        deleted = db.get(Document, 13)
        assert deleted is not None
        deleted.deleted_at = "DELETED in Paperless (copy kept) @ 2026-02-10T11:00:00+00:00"
        db.commit()

    response = api_client.get("/documents", params={"correspondent__id": -1})
    assert response.status_code == 200
    payload = response.json()
    assert payload["count"] == 1
    assert len(payload["results"]) == 1
    assert payload["results"][0]["id"] == 11
    assert payload["results"][0]["correspondent"] is None
    # Pushdown proof: the upstream collection was never walked.
    assert paperless_called == {"list": False, "cached": False}


def test_list_documents_forwards_q_param(api_client: Any, monkeypatch: Any) -> None:
    """A search query must be forwarded to the upstream Paperless call."""
    from app.services.integrations import paperless

    captured: dict[str, Any] = {}

    def _fake_list_documents(*args: Any, **kwargs: Any) -> dict[str, Any]:
        captured.update(kwargs)
        return {
            "count": 1,
            "next": None,
            "previous": None,
            "results": [
                {
                    "id": 101,
                    "title": "Matching Doc",
                    "modified": "2026-02-10T10:00:00+00:00",
                    "tags": [],
                },
            ],
        }

    monkeypatch.setattr(paperless, "list_documents", _fake_list_documents)

    response = api_client.get("/documents", params={"q": "matching"})
    assert response.status_code == 200
    payload = response.json()
    assert payload["count"] == 1
    assert payload["results"][0]["id"] == 101
    # The search query must be forwarded to the upstream Paperless call.
    assert captured.get("q") == "matching"


def test_list_documents_omits_q_when_absent(api_client: Any, monkeypatch: Any) -> None:
    """No search query means no `q` param is forwarded upstream."""
    from app.services.integrations import paperless

    captured: dict[str, Any] = {}

    def _fake_list_documents(*args: Any, **kwargs: Any) -> dict[str, Any]:
        captured.update(kwargs)
        return {"count": 0, "next": None, "previous": None, "results": []}

    monkeypatch.setattr(paperless, "list_documents", _fake_list_documents)

    response = api_client.get("/documents", params={"include_derived": True})
    assert response.status_code == 200
    # `q` should not be present (or should be None) when no query is supplied.
    assert captured.get("q") is None


def test_document_pipeline_fanout_returns_ordered_items(api_client: Any, monkeypatch: Any) -> None:
    from app.services.integrations import paperless

    _insert_local_document(doc_id=21, title="Fanout Doc", created="2026-02-10T10:00:00+00:00")
    engine = create_engine(os.environ["DATABASE_URL"], connect_args={"check_same_thread": False})
    with Session(engine) as db:
        doc = db.get(Document, 21)
        assert doc is not None
        doc.modified = "2026-02-10T10:00:00+00:00"
        db.add(
            TaskRun(
                doc_id=21,
                task="vision_ocr",
                source=None,
                status="running",
                worker_id="worker:test",
                attempt=1,
                checkpoint_json='{"stage":"vision_ocr","current":5,"total":20}',
                started_at="2026-02-12T10:00:00+00:00",
                created_at="2026-02-12T10:00:00+00:00",
                updated_at="2026-02-12T10:00:00+00:00",
            )
        )
        db.commit()

    monkeypatch.setattr(
        paperless,
        "get_document",
        lambda *args, **kwargs: {"id": 21, "modified": "2026-02-10T09:00:00+00:00"},
    )

    response = api_client.get("/documents/21/pipeline-fanout")
    assert response.status_code == 200
    payload = response.json()
    assert payload["doc_id"] == 21
    assert isinstance(payload["items"], list)
    assert len(payload["items"]) > 0
    assert payload["items"][0]["order"] == 1
    assert any(item["task"] == "sync" for item in payload["items"])
    vision_item = next((item for item in payload["items"] if item["task"] == "vision_ocr"), None)
    assert vision_item is not None
    assert vision_item["status"] in {"running", "missing", "done", "failed", "retrying"}


def test_document_pipeline_fanout_rejects_invalid_embeddings_mode(api_client: Any) -> None:
    _insert_local_document(doc_id=22, title="Fanout Invalid Mode", created="2026-02-10T10:00:00+00:00")
    response = api_client.get(
        "/documents/22/pipeline-fanout",
        params={"embeddings_mode": "invalid"},
    )
    assert response.status_code == 400
    assert "Invalid embeddings_mode" in str(response.json().get("detail"))


def test_continue_document_pipeline_rejects_invalid_embeddings_mode(api_client: Any) -> None:
    _insert_local_document(doc_id=23, title="Continue Invalid Mode", created="2026-02-10T10:00:00+00:00")
    response = api_client.post(
        "/documents/23/pipeline/continue",
        params={"embeddings_mode": "invalid"},
    )
    assert response.status_code == 400
    assert "Invalid embeddings_mode" in str(response.json().get("detail"))


def test_continue_document_pipeline_queue_disabled(api_client: Any) -> None:
    _insert_local_document(doc_id=24, title="Continue Queue Disabled", created="2026-02-10T10:00:00+00:00")
    response = api_client.post("/documents/24/pipeline/continue", params={"dry_run": True})
    assert response.status_code == 200
    payload = response.json()
    assert payload["enabled"] is False
    assert payload["doc_id"] == 24
    assert payload["dry_run"] is True
    assert payload["missing_tasks"] == 0
    assert payload["enqueued"] == 0


def _insert_local_note(doc_id: int, note: str, note_id: int = -1) -> None:
    engine = create_engine(os.environ["DATABASE_URL"], connect_args={"check_same_thread": False})
    with Session(engine) as db:
        db.add(
            DocumentNote(
                id=note_id,
                document_id=doc_id,
                note=note,
                created="2026-02-10T10:15:00+00:00",
            )
        )
        db.commit()


def test_pipeline_status_ignores_metadata_only_modified_for_processing(
    api_client: Any, monkeypatch: Any
) -> None:
    from app.services.integrations import paperless

    _insert_local_document(doc_id=31, title="Stable Doc", created="2026-02-10T10:00:00+00:00")
    engine = create_engine(os.environ["DATABASE_URL"], connect_args={"check_same_thread": False})
    with Session(engine) as db:
        doc = db.get(Document, 31)
        assert doc is not None
        # Simulate metadata-only update (e.g. writeback) after existing processing artifacts.
        doc.modified = "2026-02-12T10:00:00+00:00"
        doc.page_count = 1
        db.add(
            DocumentEmbedding(
                doc_id=31,
                embedding_source="both",
                embedded_at="2026-02-10T10:05:00+00:00",
                chunk_count=5,
            )
        )
        db.add(
            DocumentPageText(
                doc_id=31,
                page=1,
                source="vision_ocr",
                text="Vision text",
                created_at="2026-02-10T10:04:00+00:00",
                processed_at="2026-02-10T10:04:00+00:00",
            )
        )
        db.add(
            DocumentPageAnchor(
                doc_id=31,
                page=1,
                source="paperless_pdf",
                anchors_json='[{"text":"Stable","bbox":[1,2,3,4]}]',
                token_count=1,
                status="ok",
                created_at="2026-02-10T10:04:00+00:00",
                processed_at="2026-02-10T10:04:00+00:00",
            )
        )
        db.add(
            DocumentSuggestion(
                doc_id=31,
                source="paperless_ocr",
                payload='{"title":"Stable Doc"}',
                created_at="2026-02-10T10:06:00+00:00",
                processed_at="2026-02-10T10:06:00+00:00",
            )
        )
        db.add(
            DocumentSuggestion(
                doc_id=31,
                source="vision_ocr",
                payload='{"title":"Stable Doc"}',
                created_at="2026-02-10T10:06:00+00:00",
                processed_at="2026-02-10T10:06:00+00:00",
            )
        )
        db.add(
            TaskRun(
                doc_id=31,
                task="similarity_index",
                source=None,
                status="completed",
                worker_id="worker:test",
                attempt=1,
                started_at="2026-02-10T10:06:30+00:00",
                finished_at="2026-02-10T10:06:35+00:00",
                created_at="2026-02-10T10:06:30+00:00",
                updated_at="2026-02-10T10:06:35+00:00",
            )
        )
        db.commit()

    monkeypatch.setattr(
        paperless,
        "get_document",
        lambda *args, **kwargs: {"id": 31, "modified": "2026-02-12T10:00:00+00:00"},
    )

    response = api_client.get("/documents/31/pipeline-status")
    assert response.status_code == 200
    payload = response.json()
    assert payload["sync_ok"] is True
    assert payload["paperless_ok"] is True
    assert payload["missing_tasks"] == []


def test_pipeline_status_marks_evidence_optional_for_no_text_layer(
    api_client: Any, monkeypatch: Any
) -> None:
    from app.services.integrations import paperless

    _insert_local_document(doc_id=32, title="Image Only", created="2026-02-10T10:00:00+00:00")
    engine = create_engine(os.environ["DATABASE_URL"], connect_args={"check_same_thread": False})
    with Session(engine) as db:
        doc = db.get(Document, 32)
        assert doc is not None
        doc.page_count = 1
        db.add(
            DocumentPageAnchor(
                doc_id=32,
                page=1,
                source="paperless_pdf",
                anchors_json="[]",
                token_count=0,
                status="no_text_layer",
                created_at="2026-02-10T10:04:00+00:00",
                processed_at="2026-02-10T10:04:00+00:00",
            )
        )
        db.commit()

    monkeypatch.setattr(
        paperless,
        "get_document",
        lambda *args, **kwargs: {"id": 32, "modified": "2026-02-10T10:00:00+00:00"},
    )

    response = api_client.get("/documents/32/pipeline-status")
    assert response.status_code == 200
    payload = response.json()
    evidence_step = next((item for item in payload["steps"] if item["key"] == "evidence"), None)
    assert evidence_step is not None
    assert evidence_step["required"] is False
    assert evidence_step["done"] is True
    assert payload["evidence_ok"] is True
    assert all(task.get("task") != "evidence_index" for task in payload["missing_tasks"])


def test_reset_and_reprocess_clears_doc_task_runs(api_client: Any, monkeypatch: Any) -> None:
    from app.routes import documents_actions
    from app.services.integrations import paperless

    _insert_local_document(doc_id=67, title="Reset TaskRuns", created="2026-02-10T10:00:00+00:00")
    engine = create_engine(os.environ["DATABASE_URL"], connect_args={"check_same_thread": False})
    with Session(engine) as db:
        db.add(
            TaskRun(
                doc_id=67,
                task="embeddings_vision",
                source=None,
                status="completed",
                worker_id="worker:test",
                attempt=1,
                started_at="2026-02-20T09:16:44+00:00",
                finished_at="2026-02-20T09:17:16+00:00",
                created_at="2026-02-20T09:16:44+00:00",
                updated_at="2026-02-20T09:17:16+00:00",
            )
        )
        db.commit()

    monkeypatch.setattr(
        paperless,
        "get_document",
        lambda *_args, **_kwargs: {
            "id": 67,
            "title": "Reset TaskRuns",
            "created": "2026-02-10T10:00:00+00:00",
            "modified": "2026-02-10T10:00:00+00:00",
            "content": "example",
            "tags": [],
            "correspondent": None,
            "document_type": None,
            "document_date": "2026-02-10",
        },
    )
    monkeypatch.setattr(documents_actions, "require_queue_enabled", lambda _settings: False)

    response = api_client.post("/documents/67/operations/reset-and-reprocess")
    assert response.status_code == 200
    payload = response.json()
    assert payload["reset"] is True

    with Session(engine) as db:
        assert db.query(TaskRun).filter(TaskRun.doc_id == 67).count() == 0


def test_delete_similarity_index_clears_similarity_task_runs(
    api_client: Any, monkeypatch: Any
) -> None:
    from app.routes import documents_actions

    _insert_local_document(doc_id=77, title="Similarity Reset", created="2026-02-10T10:00:00+00:00")
    engine = create_engine(os.environ["DATABASE_URL"], connect_args={"check_same_thread": False})
    with Session(engine) as db:
        db.add(
            TaskRun(
                doc_id=77,
                task="similarity_index",
                source=None,
                status="completed",
                worker_id="worker:test",
                attempt=1,
                started_at="2026-02-20T09:16:44+00:00",
                finished_at="2026-02-20T09:17:16+00:00",
                created_at="2026-02-20T09:16:44+00:00",
                updated_at="2026-02-20T09:17:16+00:00",
            )
        )
        db.add(
            TaskRun(
                doc_id=77,
                task="embeddings_vision",
                source=None,
                status="completed",
                worker_id="worker:test",
                attempt=1,
                started_at="2026-02-20T09:16:00+00:00",
                finished_at="2026-02-20T09:16:30+00:00",
                created_at="2026-02-20T09:16:00+00:00",
                updated_at="2026-02-20T09:16:30+00:00",
            )
        )
        db.commit()

    monkeypatch.setattr(documents_actions, "delete_similarity_points", lambda *_args, **_kwargs: None)

    response = api_client.post("/documents/delete/similarity-index")
    assert response.status_code == 200
    payload = response.json()
    assert payload["qdrant_deleted"] == 1
    assert payload["qdrant_errors"] == 0
    assert payload["deleted"] >= 1

    with Session(engine) as db:
        assert db.query(TaskRun).filter(TaskRun.doc_id == 77, TaskRun.task == "similarity_index").count() == 0
        assert db.query(TaskRun).filter(TaskRun.doc_id == 77, TaskRun.task == "embeddings_vision").count() == 1


def test_delete_similarity_index_keeps_task_runs_when_vector_delete_fails(
    api_client: Any, monkeypatch: Any
) -> None:
    from app.routes import documents_actions

    _insert_local_document(doc_id=77, title="Similarity Reset", created="2026-02-10T10:00:00+00:00")
    engine = create_engine(os.environ["DATABASE_URL"], connect_args={"check_same_thread": False})
    with Session(engine) as db:
        db.add(
            TaskRun(
                doc_id=77,
                task="similarity_index",
                source=None,
                status="completed",
                worker_id="worker:test",
                attempt=1,
                started_at="2026-02-20T09:16:44+00:00",
                finished_at="2026-02-20T09:17:16+00:00",
                created_at="2026-02-20T09:16:44+00:00",
                updated_at="2026-02-20T09:17:16+00:00",
            )
        )
        db.add(
            TaskRun(
                doc_id=77,
                task="embeddings_vision",
                source=None,
                status="completed",
                worker_id="worker:test",
                attempt=1,
                started_at="2026-02-20T09:16:00+00:00",
                finished_at="2026-02-20T09:16:30+00:00",
                created_at="2026-02-20T09:16:00+00:00",
                updated_at="2026-02-20T09:16:30+00:00",
            )
        )
        db.commit()

    def raise_vector_error(*_args: Any, **_kwargs: Any) -> None:
        raise httpx.HTTPError("vector store down")

    monkeypatch.setattr(documents_actions, "delete_similarity_points", raise_vector_error)

    response = api_client.post("/documents/delete/similarity-index")
    assert response.status_code == 200
    payload = response.json()
    assert payload["deleted"] == 0
    assert payload["qdrant_deleted"] == 0
    assert payload["qdrant_errors"] == 1

    with Session(engine) as db:
        assert db.query(TaskRun).filter(TaskRun.doc_id == 77, TaskRun.task == "similarity_index").count() == 1
        assert db.query(TaskRun).filter(TaskRun.doc_id == 77, TaskRun.task == "embeddings_vision").count() == 1


def test_delete_embeddings_returns_success_when_vector_backend_is_empty(
    api_client: Any, monkeypatch: Any
) -> None:
    from app.routes import documents_actions

    monkeypatch.setattr(documents_actions, "delete_all_chunk_points", lambda *_args, **_kwargs: None)

    response = api_client.post("/documents/delete/embeddings")
    assert response.status_code == 200
    payload = response.json()
    assert payload["deleted"] == 1
    assert payload["qdrant_deleted"] == 1
    assert payload["qdrant_errors"] == 0


def test_delete_embeddings_all_keeps_db_rows_when_vector_delete_fails(
    api_client: Any, monkeypatch: Any
) -> None:
    from app.routes import documents_actions

    _insert_local_document(doc_id=50, title="Doc 50", created="2026-02-10T10:00:00+00:00")
    _insert_local_document(doc_id=51, title="Doc 51", created="2026-02-10T10:00:00+00:00")
    engine = create_engine(os.environ["DATABASE_URL"], connect_args={"check_same_thread": False})
    with Session(engine) as db:
        db.add(DocumentEmbedding(doc_id=50, embedding_source="paperless", chunk_count=2))
        db.add(DocumentEmbedding(doc_id=51, embedding_source="paperless", chunk_count=3))
        db.commit()

    def raise_vector_error(*_args: Any, **_kwargs: Any) -> None:
        raise httpx.HTTPError("vector store down")

    monkeypatch.setattr(documents_actions, "delete_all_chunk_points", raise_vector_error)

    response = api_client.post("/documents/delete/embeddings")
    assert response.status_code == 200
    payload = response.json()
    assert payload["deleted"] == 0
    assert payload["qdrant_deleted"] == 0
    assert payload["qdrant_errors"] == 1

    with Session(engine) as db:
        assert db.get(DocumentEmbedding, 50) is not None
        assert db.get(DocumentEmbedding, 51) is not None


def test_get_local_document_note_override_sets_needs_review(
    api_client: Any, monkeypatch: Any
) -> None:
    from app.services.integrations import paperless

    _insert_local_document(doc_id=41, title="Doc 41", created="2026-02-10T10:00:00+00:00")
    _insert_local_note(
        doc_id=41,
        note="Local summary text\n\nModel:gpt\nKI-Zusammenfassung",
        note_id=-41,
    )
    monkeypatch.setattr(
        paperless,
        "get_document",
        lambda *args, **kwargs: {
            "id": 41,
            "title": "Doc 41",
            "created": "2026-02-10T10:00:00+00:00",
            "modified": "2026-02-10T10:00:00+00:00",
            "correspondent": None,
            "tags": [],
            "notes": [],
        },
    )

    response = api_client.get("/documents/41/local")
    assert response.status_code == 200
    payload = response.json()
    assert payload["local_overrides"] is True
    assert payload["review_status"] == "needs_review"


def test_list_documents_detects_correspondent_clear_as_override(
    api_client: Any, monkeypatch: Any
) -> None:
    from app.services.integrations import paperless

    _insert_local_document(
        doc_id=42,
        title="Doc 42",
        created="2026-02-10T10:00:00+00:00",
        correspondent_id=None,
    )
    monkeypatch.setattr(
        paperless,
        "list_documents",
        lambda *args, **kwargs: {
            "count": 1,
            "next": None,
            "previous": None,
            "results": [
                {
                    "id": 42,
                    "title": "Doc 42",
                    "created": "2026-02-10T10:00:00+00:00",
                    "modified": "2026-02-10T10:00:00+00:00",
                    "correspondent": 7,
                    "tags": [],
                },
            ],
        },
    )

    response = api_client.get("/documents", params={"include_derived": True, "review_status": "needs_review"})
    assert response.status_code == 200
    payload = response.json()
    assert payload["count"] == 1
    assert payload["results"][0]["id"] == 42
    assert payload["results"][0]["local_overrides"] is True
    assert payload["results"][0]["review_status"] == "needs_review"


def test_get_local_document_detects_empty_title_as_override(
    api_client: Any, monkeypatch: Any
) -> None:
    from app.services.integrations import paperless

    _insert_local_document(doc_id=43, title="", created="2026-02-10T10:00:00+00:00")
    monkeypatch.setattr(
        paperless,
        "get_document",
        lambda *args, **kwargs: {
            "id": 43,
            "title": "Remote title",
            "created": "2026-02-10T10:00:00+00:00",
            "modified": "2026-02-10T10:00:00+00:00",
            "correspondent": None,
            "tags": [],
            "notes": [],
        },
    )

    response = api_client.get("/documents/43/local")
    assert response.status_code == 200
    payload = response.json()
    assert payload["local_overrides"] is True
    assert payload["review_status"] == "needs_review"


def test_get_local_document_includes_derived_processing_flags(
    api_client: Any, monkeypatch: Any
) -> None:
    from app.services.integrations import paperless

    _insert_local_document(doc_id=46, title="Doc 46", created="2026-02-10T10:00:00+00:00")
    _insert_suggestion(doc_id=46, source="paperless_ocr", payload='{"title":"Doc 46"}')
    _insert_suggestion(doc_id=46, source="vision_ocr", payload='{"title":"Doc 46"}')
    _insert_suggestion(doc_id=46, source="hier_summary", payload='{"summary":"Kurz"}')
    _insert_page_text(doc_id=46, page=1, source="vision_ocr", text="eins")
    _insert_page_text(doc_id=46, page=2, source="vision_ocr", text="zwei")
    _insert_page_note(doc_id=46, page=1, source="paperless_ocr", status="ok")
    _insert_page_note(doc_id=46, page=2, source="vision_ocr", status="ok")
    _insert_suggestion_audit(doc_id=46, created_at="2026-02-10T10:05:00+00:00")

    engine = create_engine(os.environ["DATABASE_URL"], connect_args={"check_same_thread": False})
    with Session(engine) as db:
        db.add(DocumentEmbedding(doc_id=46, embedding_source="vision", chunk_count=3))
        local_doc = db.get(Document, 46)
        assert local_doc is not None
        local_doc.page_count = 2
        db.commit()

    monkeypatch.setenv("ENABLE_VISION_OCR", "1")
    monkeypatch.setattr(
        paperless,
        "get_document",
        lambda *args, **kwargs: {
            "id": 46,
            "title": "Doc 46",
            "created": "2026-02-10T10:00:00+00:00",
            "modified": "2026-02-10T10:00:00+00:00",
            "correspondent": None,
            "tags": [],
            "notes": [],
        },
    )

    response = api_client.get("/documents/46/local")
    assert response.status_code == 200
    payload = response.json()
    assert payload["has_embeddings"] is True
    assert payload["embedding_source"] == "vision"
    assert payload["embedding_chunk_count"] == 3
    assert payload["has_embedding_for_preferred_source"] is True
    assert payload["has_suggestions_paperless"] is True
    assert payload["has_suggestions_vision"] is True
    assert payload["has_hierarchical_summary"] is True
    assert payload["vision_pages_done"] == 2
    assert payload["has_complete_vision_pages"] is True
    assert payload["page_notes_paperless_done"] == 1
    assert payload["page_notes_vision_done"] == 1
    assert payload["has_page_notes_paperless"] is True
    assert payload["has_page_notes_vision"] is True
    assert payload["review_status"] == "reviewed"


def test_list_documents_summary_preview_only_when_requested(
    api_client: Any, monkeypatch: Any
) -> None:
    from app.services.integrations import paperless

    _insert_suggestion(
        doc_id=44,
        source="paperless_ocr",
        payload='{"summary":"Kurzfassung fuer Vorschau","title":"Doc 44"}',
    )
    monkeypatch.setattr(
        paperless,
        "list_documents",
        lambda *args, **kwargs: {
            "count": 1,
            "next": None,
            "previous": None,
            "results": [
                {
                    "id": 44,
                    "title": "Doc 44",
                    "created": "2026-02-10T10:00:00+00:00",
                    "modified": "2026-02-10T10:00:00+00:00",
                    "correspondent": None,
                    "tags": [],
                },
            ],
        },
    )

    without_preview = api_client.get("/documents", params={"include_derived": True})
    assert without_preview.status_code == 200
    without_payload = without_preview.json()
    assert without_payload["count"] == 1
    assert without_payload["results"][0].get("ai_summary_preview") in (None, "")

    with_preview = api_client.get(
        "/documents",
        params={"include_derived": True, "include_summary_preview": True},
    )
    assert with_preview.status_code == 200
    with_payload = with_preview.json()
    assert with_payload["count"] == 1
    assert with_payload["results"][0].get("ai_summary_preview") == "Kurzfassung fuer Vorschau"


def test_list_documents_includes_local_analysis_fields(api_client: Any, monkeypatch: Any) -> None:
    from app.services.integrations import paperless

    _insert_local_document(
        doc_id=45,
        title="Doc 45",
        created="2026-02-10T10:00:00+00:00",
        analysis_model="gpt-local",
        analysis_processed_at="2026-02-11T12:30:00+00:00",
    )
    monkeypatch.setattr(
        paperless,
        "list_documents",
        lambda *args, **kwargs: {
            "count": 1,
            "next": None,
            "previous": None,
            "results": [
                {
                    "id": 45,
                    "title": "Doc 45",
                    "created": "2026-02-10T10:00:00+00:00",
                    "modified": "2026-02-10T10:00:00+00:00",
                    "correspondent": None,
                    "tags": [],
                },
            ],
        },
    )

    response = api_client.get("/documents", params={"include_derived": True})
    assert response.status_code == 200
    payload = response.json()
    assert payload["count"] == 1
    assert payload["results"][0]["analysis_model"] == "gpt-local"
    assert payload["results"][0]["analysis_processed_at"] == "2026-02-11T12:30:00+00:00"


def test_list_documents_includes_suggestion_and_vision_flags(
    api_client: Any, monkeypatch: Any
) -> None:
    from app.services.integrations import paperless

    _insert_local_document(
        doc_id=46,
        title="Doc 46",
        created="2026-02-10T10:00:00+00:00",
    )
    _insert_suggestion(doc_id=46, source="paperless_ocr", payload='{"title":"Doc 46"}')
    _insert_suggestion(doc_id=46, source="vision_ocr", payload='{"title":"Doc 46 Vision"}')
    _insert_page_text(doc_id=46, page=1, source="vision_ocr", text="Vision page 1")
    _insert_page_text(doc_id=46, page=2, source="vision_ocr", text="Vision page 2")
    monkeypatch.setattr(
        paperless,
        "list_documents",
        lambda *args, **kwargs: {
            "count": 1,
            "next": None,
            "previous": None,
            "results": [
                {
                    "id": 46,
                    "title": "Doc 46",
                    "created": "2026-02-10T10:00:00+00:00",
                    "modified": "2026-02-10T10:00:00+00:00",
                    "correspondent": None,
                    "tags": [],
                },
            ],
        },
    )

    response = api_client.get("/documents", params={"include_derived": True})
    assert response.status_code == 200
    payload = response.json()
    assert payload["count"] == 1
    row = payload["results"][0]
    assert row["has_suggestions"] is True
    assert row["has_suggestions_paperless"] is True
    assert row["has_suggestions_vision"] is True
    assert row["has_vision_pages"] is True


def test_similar_documents_preserve_reviewed_status_from_remote_fields(
    api_client: Any, monkeypatch: Any
) -> None:
    from app.routes import documents_similarity
    from app.services.integrations import paperless

    _insert_local_document(doc_id=671, title="Source Doc", created="2026-02-10T10:00:00+00:00")
    _insert_local_document(
        doc_id=1777,
        title="Rechnung 6005603054",
        created="2025-08-09",
        correspondent_id=146,
    )
    _insert_suggestion_audit(doc_id=1777, created_at="2026-03-15T21:03:43.775519+00:00")

    engine = create_engine(os.environ["DATABASE_URL"], connect_args={"check_same_thread": False})
    with Session(engine) as db:
        correspondent = Correspondent(id=146, name="Example Corp")
        tag_one = Tag(id=1, name="one", color="#111111")
        tag_two = Tag(id=14, name="two", color="#222222")
        doc = db.get(Document, 1777)
        assert doc is not None
        doc.document_date = "2025-08-11"
        doc.correspondent = correspondent
        doc.tags = [tag_one, tag_two]
        db.add_all([correspondent, tag_one, tag_two])
        db.commit()

    monkeypatch.setattr(documents_similarity, "fetch_doc_point_vector", lambda *_args, **_kwargs: [0.1, 0.2])
    monkeypatch.setattr(
        documents_similarity,
        "search_similar_doc_points",
        lambda *_args, **_kwargs: [{"doc_id": 1777, "score": 0.98}],
    )
    monkeypatch.setattr(
        paperless,
        "get_documents_cached",
        lambda *_args, **_kwargs: {
            1777: {
                "id": 1777,
                "title": "Rechnung 6005603054",
                "created": "2025-08-11",
                "modified": "2026-02-20T19:18:33.894343+01:00",
                "document_date": None,
                "correspondent": 146,
                "document_type": None,
                "tags": [14, 1],
                "notes": [{"note": "remote note"}],
            }
        },
    )

    response = api_client.get("/documents/671/similar")
    assert response.status_code == 200
    payload = response.json()
    assert len(payload["matches"]) == 1
    match = payload["matches"][0]["document"]
    assert match["id"] == 1777
    assert match["local_overrides"] is False
    assert match["review_status"] == "reviewed"


def test_similar_documents_exclude_reviewed_oversamples_before_top_k(
    api_client: Any, monkeypatch: Any
) -> None:
    from app.routes import documents_similarity
    from app.services.integrations import paperless

    _insert_local_document(doc_id=671, title="Source Doc", created="2026-02-10T10:00:00+00:00")
    _insert_local_document(
        doc_id=1777, title="Rechnung 6005603054", created="2025-08-09", correspondent_id=146
    )
    _insert_local_document(doc_id=1778, title="Open", created="2025-08-10")
    _insert_suggestion_audit(doc_id=1777, created_at="2026-03-15T21:03:43.775519+00:00")

    engine = create_engine(os.environ["DATABASE_URL"], connect_args={"check_same_thread": False})
    with Session(engine) as db:
        correspondent = Correspondent(id=146, name="Example Corp")
        tag_one = Tag(id=1, name="one", color="#111111")
        tag_two = Tag(id=14, name="two", color="#222222")
        doc = db.get(Document, 1777)
        assert doc is not None
        doc.document_date = "2025-08-11"
        doc.correspondent = correspondent
        doc.tags = [tag_one, tag_two]
        db.add_all([correspondent, tag_one, tag_two])
        db.commit()

    requested: dict[str, Any] = {}

    def fake_search(*_args: Any, **kwargs: Any) -> list[dict[str, Any]]:
        requested["top_k"] = kwargs.get("top_k")
        return [{"doc_id": 1777, "score": 0.99}, {"doc_id": 1778, "score": 0.9}]

    monkeypatch.setattr(documents_similarity, "fetch_doc_point_vector", lambda *_a, **_k: [0.1])
    monkeypatch.setattr(documents_similarity, "search_similar_doc_points", fake_search)
    monkeypatch.setattr(
        paperless,
        "get_documents_cached",
        lambda *_a, **_k: {
            1777: {
                "id": 1777,
                "title": "Rechnung 6005603054",
                "created": "2025-08-11",
                "modified": "2026-02-20T19:18:33.894343+01:00",
                "document_date": None,
                "correspondent": 146,
                "document_type": None,
                "tags": [14, 1],
                "notes": [{"note": "remote note"}],
            }
        },
    )

    all_matches = api_client.get("/documents/671/similar?top_k=1")
    assert all_matches.status_code == 200
    assert [m["doc_id"] for m in all_matches.json()["matches"]] == [1777]
    assert all_matches.json()["hidden_reviewed"] == 0
    assert requested["top_k"] == 2

    filtered = api_client.get("/documents/671/similar?top_k=1&exclude_reviewed=true")
    assert filtered.status_code == 200
    payload = filtered.json()
    assert [m["doc_id"] for m in payload["matches"]] == [1778]
    assert payload["hidden_reviewed"] == 1
    assert requested["top_k"] > 2

def _mock_remote_document(monkeypatch: Any, doc_id: int, *, notes: list[dict[str, Any]]) -> None:
    from app.services.integrations import paperless

    remote = {
        "id": doc_id,
        "title": "Doc",
        "created": "2026-02-10T10:00:00+00:00",
        "modified": "2026-02-10T10:00:00+00:00",
        "correspondent": None,
        "tags": [],
        "notes": notes,
    }
    monkeypatch.setattr(paperless, "get_document", lambda *a, **k: dict(remote))
    monkeypatch.setattr(paperless, "get_document_cached", lambda *a, **k: dict(remote))
    monkeypatch.setattr(
        paperless, "get_documents_cached", lambda *a, **k: {doc_id: dict(remote)}
    )
    monkeypatch.setattr(
        paperless,
        "list_documents",
        lambda *a, **k: {
            "count": 1,
            "next": None,
            "previous": None,
            "results": [
                {
                    "id": doc_id,
                    "title": remote["title"],
                    "created": remote["created"],
                    "modified": remote["modified"],
                    "correspondent": remote["correspondent"],
                    "tags": remote["tags"],
                }
            ],
        },
    )
    monkeypatch.setattr(
        paperless,
        "list_documents_cached",
        lambda *a, **k: {
            "count": 1,
            "next": None,
            "previous": None,
            "results": [
                {
                    "id": doc_id,
                    "title": remote["title"],
                    "created": remote["created"],
                    "modified": remote["modified"],
                    "correspondent": remote["correspondent"],
                    "tags": remote["tags"],
                }
            ],
        },
    )


def test_list_and_detail_review_status_consistent_ai_summary_override(
    api_client: Any, monkeypatch: Any
) -> None:
    """A doc whose only local difference is an AI summary must show the same
    review_status (needs_review) in both the list and detail endpoints."""
    _insert_local_document(doc_id=47, title="Doc", created="2026-02-10T10:00:00+00:00")
    _insert_local_note(
        doc_id=47,
        note="Local summary text\n\nModel:gpt\nKI-Zusammenfassung",
        note_id=-47,
    )
    # Remote has no AI summary note -> local AI summary is an override.
    _mock_remote_document(monkeypatch, 47, notes=[])

    list_response = api_client.get(
        "/documents", params={"include_derived": True, "review_status": "needs_review"}
    )
    assert list_response.status_code == 200
    list_payload = list_response.json()
    assert list_payload["count"] == 1
    assert list_payload["results"][0]["local_overrides"] is True
    assert list_payload["results"][0]["review_status"] == "needs_review"

    detail_response = api_client.get("/documents/47/local")
    assert detail_response.status_code == 200
    detail_payload = detail_response.json()
    assert detail_payload["local_overrides"] is True
    assert detail_payload["review_status"] == "needs_review"
    # List and detail must agree.
    assert (
        list_payload["results"][0]["review_status"] == detail_payload["review_status"]
    )


def test_list_and_detail_review_status_consistent_no_ai_summary(
    api_client: Any, monkeypatch: Any
) -> None:
    """A reviewed doc with no overrides must show the same review_status
    (reviewed) in both endpoints — the fix must not introduce false overrides."""
    _insert_local_document(doc_id=48, title="Doc", created="2026-02-10T10:00:00+00:00")
    _insert_suggestion_audit(doc_id=48, created_at="2026-02-11T10:00:00+00:00")
    # Remote and local both lack an AI summary -> no override.
    _mock_remote_document(monkeypatch, 48, notes=[])

    list_response = api_client.get(
        "/documents", params={"include_derived": True, "review_status": "reviewed"}
    )
    assert list_response.status_code == 200
    list_payload = list_response.json()
    assert list_payload["count"] == 1
    assert list_payload["results"][0]["local_overrides"] is False
    assert list_payload["results"][0]["review_status"] == "reviewed"

    detail_response = api_client.get("/documents/48/local")
    assert detail_response.status_code == 200
    detail_payload = detail_response.json()
    assert detail_payload["local_overrides"] is False
    assert detail_payload["review_status"] == "reviewed"
    assert (
        list_payload["results"][0]["review_status"] == detail_payload["review_status"]
    )


def _mock_import_date_rows(monkeypatch: Any) -> None:
    from app.services.integrations import paperless

    # Local rows overlay the remote ones, so their `created` must match the remote rows.
    for doc_id, created in ((51, "2026-09-20"), (52, "2026-09-05"), (53, "2026-09-20")):
        _insert_local_document(doc_id=doc_id, title=f"Doc {doc_id}", created=created)
    rows = [
        # issue date (created) == import day -> Paperless fell back to the import date
        {
            "id": 51,
            "title": "Doc 51",
            "created": "2026-09-20",
            "added": "2026-09-20T08:00:00+00:00",
            "modified": "2026-09-20T08:00:00+00:00",
            "tags": [],
        },
        # issue date differs from the import day
        {
            "id": 52,
            "title": "Doc 52",
            "created": "2026-09-05",
            "added": "2026-09-20T08:00:00+00:00",
            "modified": "2026-09-20T08:00:00+00:00",
            "tags": [],
        },
        # a recognized document date wins over `created`
        {
            "id": 53,
            "title": "Doc 53",
            "created": "2026-09-20",
            "document_date": "2026-09-18",
            "added": "2026-09-20T08:00:00+00:00",
            "modified": "2026-09-20T08:00:00+00:00",
            "tags": [],
        },
    ]
    monkeypatch.setattr(
        paperless,
        "list_documents",
        lambda *args, **kwargs: {"count": len(rows), "next": None, "previous": None, "results": rows},
    )


def test_list_documents_filters_issue_date_equal_to_import_date(
    api_client: Any, monkeypatch: Any
) -> None:
    _mock_import_date_rows(monkeypatch)

    everything = api_client.get("/documents", params={"include_derived": True})
    assert everything.status_code == 200
    assert everything.json()["count"] == 3

    response = api_client.get(
        "/documents", params={"include_derived": True, "issue_date_is_import_date": True}
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["count"] == 1
    assert [row["id"] for row in payload["results"]] == [51]


def test_issue_date_import_filter_combines_with_review_status_and_paging(
    api_client: Any, monkeypatch: Any
) -> None:
    _mock_import_date_rows(monkeypatch)

    unreviewed = api_client.get(
        "/documents",
        params={
            "include_derived": True,
            "review_status": "unreviewed",
            "issue_date_is_import_date": True,
            "page_size": 1,
        },
    )
    assert unreviewed.status_code == 200
    assert [row["id"] for row in unreviewed.json()["results"]] == [51]

    marked = api_client.post("/documents/51/review/mark")
    assert marked.status_code == 200

    after = api_client.get(
        "/documents",
        params={
            "include_derived": True,
            "review_status": "unreviewed",
            "issue_date_is_import_date": True,
        },
    )
    assert after.status_code == 200
    assert after.json()["count"] == 0


def test_local_document_payload_exposes_the_import_date(api_client: Any, monkeypatch: Any) -> None:
    from app.services.integrations import paperless

    _insert_local_document(doc_id=61, title="Doc 61", created="2026-09-05")
    engine = create_engine(os.environ["DATABASE_URL"], connect_args={"check_same_thread": False})
    with Session(engine) as db:
        doc = db.get(Document, 61)
        assert doc is not None
        doc.added = "2026-09-20T08:00:00+00:00"
        db.commit()
    monkeypatch.setattr(
        paperless,
        "get_document",
        lambda *_a, **_k: {"id": 61, "title": "Doc 61", "created": "2026-09-05", "tags": []},
    )

    response = api_client.get("/documents/61/local")

    assert response.status_code == 200
    payload = response.json()
    assert payload["added"] == "2026-09-20T08:00:00+00:00"
    assert payload["created"] == "2026-09-05"


def test_review_summary_route_counts_library_in_one_walk(api_client: Any, monkeypatch: Any) -> None:
    _mock_import_date_rows(monkeypatch)

    response = api_client.get("/documents/review-summary")

    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 3
    assert payload["reviewed"] == 0
    assert payload["unreviewed"] + payload["needs_review"] == 3
    assert payload["issue_date_is_import_date"] == 1


def test_ocr_scores_route_recommends_the_cleaner_source(api_client: Any, monkeypatch: Any) -> None:
    import os

    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app.models import Document, DocumentOcrScore, DocumentPageText

    engine = create_engine(os.environ["DATABASE_URL"], connect_args={"check_same_thread": False})
    with Session(engine) as db:
        db.add(Document(id=931, title="d", content="Rechnung Getränkemarkt Gesamtbetrag Euro"))
        db.add(
            DocumentPageText(
                doc_id=931, page=1, source="vision_ocr", text="Rechnung Getränkemarkt Betrag Euro"
            )
        )
        for source, score in (("paperless_ocr", 40.0), ("vision_ocr", 5.0)):
            db.add(
                DocumentOcrScore(
                    doc_id=931,
                    source=source,
                    content_hash="x",
                    quality_score=score,
                    verdict="good",
                    components_json="{}",
                    noise_json="{}",
                    ppl_json='{"supported": false, "reason": "disabled"}',
                    created_at="2026-10-11T10:00:00+00:00",
                    processed_at="2026-10-11T10:00:00+00:00",
                )
            )
        db.commit()
    monkeypatch.setattr(
        "app.routes.documents.ensure_document_ocr_score",
        lambda _settings, db, doc, src, force=False: db.get(DocumentOcrScore, (doc.id, src)),
    )

    response = api_client.get("/documents/931/ocr-scores")

    assert response.status_code == 200
    payload = response.json()
    assert payload["recommended_source"] == "vision_ocr"
    assert 0.0 < payload["agreement"] <= 1.0
    assert "Readability" in payload["recommendation_reason"]
    assert payload["scores"][0]["ppl"]["supported"] is False
