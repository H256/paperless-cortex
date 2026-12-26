from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

from app.config import load_settings
from app.models import Document, SyncState
from app.services.documents.sync_operations import run_documents_sync


def _run(db: Any, *, during_walk: Any = None, checked: list[int] | None = None, **params: Any) -> Any:
    def list_documents(_settings: Any, **_kwargs: Any) -> dict[str, Any]:
        if during_walk:
            during_walk()
        return {"count": 1, "next": None, "results": [{"id": 1, "title": "Remote"}]}

    def get_document(_settings: Any, doc_id: int) -> None:
        if checked is not None:
            checked.append(doc_id)

    options: dict[str, Any] = {"page_only": False, "mark_missing": False, "insert_only": False} | params
    return run_documents_sync(
        db=db,
        settings=load_settings(),
        page_size=50,
        incremental=False,
        embed=False,
        page=1,
        force_embed=False,
        list_documents_fn=list_documents,
        build_task_sequence_fn=lambda *_a, **_k: [],
        enqueue_task_sequence_fn=lambda *_a, **_k: None,
        get_document_for_mark_fn=get_document,
        **options,
    )


def test_watermark_is_the_start_of_the_walk(session_factory: Any) -> None:
    walk_times: list[str] = []
    with session_factory() as db:
        _run(db, during_walk=lambda: walk_times.append(datetime.now(UTC).isoformat()))
        state = db.get(SyncState, "documents")
        # A change made while the first page was read must be newer than the watermark.
        assert state.last_synced_at <= walk_times[0]
        assert state.status == "idle"


@pytest.mark.parametrize("option", ["page_only", "insert_only"])
def test_partial_walk_keeps_the_watermark(session_factory: Any, option: str) -> None:
    with session_factory() as db:
        db.add(SyncState(key="documents", status="idle", last_synced_at="2026-01-01T00:00:00+00:00"))
        db.commit()
        _run(db, **{option: True})
        assert db.get(SyncState, "documents").last_synced_at == "2026-01-01T00:00:00+00:00"


def test_known_deleted_documents_are_not_requested_again(session_factory: Any) -> None:
    checked: list[int] = []
    marked = "DELETED in Paperless (copy kept) @ 2026-01-01"
    with session_factory() as db:
        db.add_all([Document(id=2, title="Gone", deleted_at=marked), Document(id=3, title="New gap")])
        db.commit()
        result = _run(db, checked=checked, mark_missing=True)
        db.expire_all()
        assert checked == [3]
        assert result["marked_deleted"] == 1
        assert db.get(Document, 2).deleted_at == marked
        assert db.get(Document, 3).deleted_at.startswith("DELETED in Paperless")
