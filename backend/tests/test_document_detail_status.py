from __future__ import annotations

from typing import Any

from sqlalchemy import event

from app.config import load_settings
from app.models import (
    Document,
    DocumentPageNote,
    DocumentPageText,
    DocumentSuggestion,
    SuggestionAudit,
)
from app.services.documents.read_models import build_local_document_payload
from app.services.integrations import paperless


def test_detail_status_counts_each_relation_on_its_own(session_factory: Any, monkeypatch: Any) -> None:
    monkeypatch.setattr(paperless, "get_document_cached", lambda *_a, **_k: {"title": "Doc", "tags": []})
    with session_factory() as db:
        db.add(Document(id=1, title="Doc", page_count=3))
        for page in (1, 2, 3):
            db.add(DocumentPageText(doc_id=1, page=page, source="vision_ocr", text="t"))
            # The last page is empty: its note is "skipped" and must still count as done.
            status = "skipped" if page == 3 else "ok"
            db.add(DocumentPageNote(doc_id=1, page=page, source="vision_ocr", status=status))
        db.add(DocumentPageNote(doc_id=1, page=1, source="paperless_ocr", status="error"))
        db.add(DocumentSuggestion(doc_id=1, source="hier_summary", payload="{}"))
        db.add_all(
            SuggestionAudit(doc_id=1, action=action, created_at=created_at)
            for action, created_at in (
                ("apply_to_document:title", "2026-01-01"),
                ("mark_reviewed", "2026-01-02"),
                ("something_else", "2026-01-03"),
            )
        )
        db.commit()

        statements: list[str] = []
        event.listen(db.get_bind(), "before_cursor_execute", lambda *args: statements.append(args[2]))
        payload = build_local_document_payload(doc_id=1, settings=load_settings(), db=db)

    assert payload["vision_pages_done"] == 3
    assert payload["page_notes_vision_done"] == 3
    assert payload["has_complete_page_notes_vision"] is True
    assert payload["page_notes_paperless_done"] == 0
    assert payload["has_hierarchical_summary"] is True
    assert payload["has_suggestions_vision"] is False
    assert payload["has_embeddings"] is False
    assert payload["reviewed_at"] == "2026-01-02"
    # A join of both page tables multiplies the rows (200 pages took 1.4 s).
    assert not [s for s in statements if "document_page_texts" in s and "document_page_notes" in s]
