from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from hashlib import sha256
from typing import TYPE_CHECKING, Any

import httpx

from app.api_models import CorrespondentIn, DocumentIn, DocumentTypeIn, TagIn
from app.config import Settings
from app.models import (
    Correspondent,
    Document,
    DocumentEmbedding,
    DocumentNote,
    DocumentType,
    SyncState,
    Tag,
)
from app.services.documents.note_ids import next_local_note_id
from app.services.documents.page_texts_merge import collect_page_texts
from app.services.integrations import paperless
from app.services.pipeline.sync_state import (
    claim_documents_sync,
    ensure_started,
    get_or_create_state,
    mark_running,
)
from app.services.runtime.time_utils import estimate_eta_seconds
from app.services.search.embedding_init import ensure_embedding_collection
from app.services.search.embeddings import (
    average_vectors,
    chunk_document_with_pages,
    delete_points_for_doc,
    embed_text,
    make_doc_point_id,
    make_point_id,
    record_source_chunk_count,
    upsert_points,
)

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

ResponseDict = dict[str, object]
ReferenceCache = dict[str, set[int]]
TaskBuilder = Callable[..., list[dict[str, object]]]
TaskEnqueuer = Callable[[Settings, list[dict[str, object]]], object]
TaskFrontEnqueuer = Callable[[Settings, list[dict[str, object]]], object]
PaperlessListDocuments = Callable[..., dict[str, object]]
PaperlessGetDocument = Callable[[Settings, int], dict[str, object]]
PaperlessGetDocumentForMark = Callable[[Settings, int], dict[str, object] | None]

logger = logging.getLogger(__name__)


def _revalidate_missing(
    settings: Settings,
    candidate_ids: list[int],
    get_document_for_mark_fn: PaperlessGetDocumentForMark,
) -> set[int]:
    """Return the subset of ``candidate_ids`` that Paperless confirms are gone.

    A document absent from the paginated walk is only marked deleted once a
    direct ``get_document`` fetch confirms a 404. This closes the race where a
    document created in Paperless (or concurrently upserted locally) after the
    last page was fetched would otherwise be flagged "DELETED in Paperless"
    despite still existing. A non-404 fetch error is treated as "not confirmed
    deleted" so a transient API failure never mass-deletes the library.
    """
    confirmed_missing: set[int] = set()
    for doc_id in candidate_ids:
        try:
            payload = get_document_for_mark_fn(settings, doc_id)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                confirmed_missing.add(doc_id)
            continue
        if payload is None:
            confirmed_missing.add(doc_id)
    return confirmed_missing


def _default_get_document_for_mark(
    settings: Settings, doc_id: int
) -> dict[str, object] | None:
    """Revalidate one missing candidate against Paperless.

    Returns the document payload if it still exists (not deleted) or ``None``
    if Paperless reports 404 (confirmed deleted). Other HTTP errors propagate
    so the caller can treat them as "not confirmed deleted".
    """
    try:
        return paperless.get_document(settings, doc_id)
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 404:
            return None
        raise


def build_sync_status_payload(db: Session) -> ResponseDict:
    """Build the route-facing sync status payload from persisted sync state."""
    state = db.get(SyncState, "documents")
    if not state:
        return {"last_synced_at": None, "status": "idle", "processed": 0, "total": 0}
    eta_seconds = estimate_eta_seconds(state.started_at, state.processed, state.total)
    return {
        "last_synced_at": state.last_synced_at,
        "status": state.status or "idle",
        "processed": state.processed or 0,
        "total": state.total or 0,
        "started_at": state.started_at,
        "cancel_requested": state.cancel_requested or False,
        "eta_seconds": eta_seconds,
    }


def cancel_documents_sync(db: Session) -> ResponseDict:
    """Persist a terminal cancel status for the document-sync state.

    A live sync loop observes ``cancel_requested`` and stops after its current
    page; writing the terminal status immediately also recovers a stuck
    ``'running'`` row (e.g. after a crashed run) without manual DB edits.
    """
    state = db.get(SyncState, "documents")
    if not state:
        return {"status": "idle"}
    state.cancel_requested = True
    state.status = "cancelled"
    db.commit()
    return {"status": "cancelled"}


def apply_note_fields(
    target: DocumentNote, *, note_body: str, created: str | None, user: dict[str, Any]
) -> None:
    target.note = note_body
    target.created = created
    target.user_id = user.get("id")
    target.user_username = user.get("username")
    target.user_first_name = user.get("first_name")
    target.user_last_name = user.get("last_name")


def merge_document_notes(db: Session, doc: Document, incoming_notes: Sequence[object]) -> None:
    """Merge Paperless note payloads into the local document note collection in place."""
    existing_by_id: dict[int, DocumentNote] = {int(note.id): note for note in (doc.notes or [])}
    incoming_ids: set[int] = set()
    saw_malformed_id = False

    for note in incoming_notes:
        note_obj = note
        try:
            note_id = int(note_obj.id)  # type: ignore[attr-defined]
        except (TypeError, ValueError):
            saw_malformed_id = True
            logger.warning(
                "Skipping malformed note id during sync doc_id=%s note_id=%s",
                getattr(doc, "id", None),
                getattr(note_obj, "id", None),
            )
            continue
        if note_id in incoming_ids:
            continue
        incoming_ids.add(note_id)
        user = getattr(note_obj, "user", None)
        normalized_user = user if isinstance(user, dict) else {}
        existing = existing_by_id.get(note_id)
        if existing is None:
            global_note = db.get(DocumentNote, note_id)
            if global_note is not None:
                if int(global_note.document_id) != int(doc.id):
                    global_note.id = next_local_note_id(db)
                    db.flush()
                else:
                    existing = global_note
                    existing_by_id[note_id] = global_note
        if existing:
            apply_note_fields(
                existing,
                note_body=str(getattr(note_obj, "note", "")),
                created=getattr(note_obj, "created", None),
                user=normalized_user,
            )
            continue
        created = DocumentNote(id=note_id)
        apply_note_fields(
            created,
            note_body=str(getattr(note_obj, "note", "")),
            created=getattr(note_obj, "created", None),
            user=normalized_user,
        )
        doc.notes.append(created)
        existing_by_id[note_id] = created

    if saw_malformed_id:
        logger.warning(
            "Skipping stale note cleanup due to malformed note ids doc_id=%s",
            getattr(doc, "id", None),
        )
        return

    for stale in [note for note in list(doc.notes or []) if int(note.id) not in incoming_ids]:
        doc.notes.remove(stale)


def upsert_document(
    db: Session,
    settings: Settings,
    data: DocumentIn,
    cache: ReferenceCache,
) -> None:
    """Insert or update one local document row and its referenced metadata records."""
    doc = db.get(Document, data.id)
    if not doc:
        doc = Document(id=data.id)
        db.add(doc)
    doc.title = data.title
    doc.content = data.content
    doc.correspondent_id = data.correspondent
    doc.document_type_id = data.document_type
    doc.document_date = data.document_date
    doc.created = data.created
    doc.modified = data.modified
    doc.added = data.added
    doc.deleted_at = data.deleted_at
    doc.archive_serial_number = data.archive_serial_number
    doc.original_file_name = data.original_file_name
    doc.mime_type = data.mime_type
    doc.page_count = data.page_count
    doc.owner_id = data.owner
    doc.user_can_change = data.user_can_change
    doc.is_shared_by_requester = data.is_shared_by_requester

    if data.correspondent is not None and data.correspondent not in cache["correspondents"]:
        correspondent = db.get(Correspondent, data.correspondent)
        if not correspondent:
            raw = paperless.get_correspondent(settings, data.correspondent)
            corr_data = CorrespondentIn.model_validate(raw)
            correspondent = Correspondent(
                id=corr_data.id,
                name=corr_data.name,
                slug=corr_data.slug,
                matching_algorithm=corr_data.matching_algorithm,
                is_insensitive=corr_data.is_insensitive,
            )
            db.merge(correspondent)
        cache["correspondents"].add(data.correspondent)

    if data.document_type is not None and data.document_type not in cache["document_types"]:
        doc_type = db.get(DocumentType, data.document_type)
        if not doc_type:
            raw = paperless.get_document_type(settings, data.document_type)
            doc_type_data = DocumentTypeIn.model_validate(raw)
            doc_type = DocumentType(
                id=doc_type_data.id,
                name=doc_type_data.name,
                slug=doc_type_data.slug,
                matching_algorithm=doc_type_data.matching_algorithm,
                is_insensitive=doc_type_data.is_insensitive,
            )
            db.merge(doc_type)
        cache["document_types"].add(data.document_type)

    merge_document_notes(db, doc, list(data.notes))

    doc.tags.clear()
    for tag_id in data.tags or []:
        if tag_id in cache["tags"]:
            tag = db.get(Tag, tag_id)
            if tag:
                doc.tags.append(tag)
            continue
        tag = db.get(Tag, tag_id)
        if not tag:
            raw = paperless.get_tag(settings, tag_id)
            tag_data = TagIn.model_validate(raw)
            tag = Tag(
                id=tag_data.id,
                name=tag_data.name,
                color=tag_data.color,
                is_inbox_tag=tag_data.is_inbox_tag,
                slug=tag_data.slug,
                matching_algorithm=tag_data.matching_algorithm,
                is_insensitive=tag_data.is_insensitive,
            )
            # merge() returns the session-attached copy; appending the transient original
            # would cascade a second INSERT for the same primary key.
            tag = db.merge(tag)
        cache["tags"].add(tag_id)
        doc.tags.append(tag)


def embed_documents(
    db: Session,
    settings: Settings,
    documents: list[Document],
    force_embed: bool = False,
) -> int:
    """Embed a batch of local documents inline and persist sync progress while it runs."""
    if not documents:
        return 0
    if not settings.embedding_model:
        raise RuntimeError("EMBEDDING_MODEL not set")
    ensure_embedding_collection(settings)
    embedded = 0
    processed = 0
    state = get_or_create_state(db, "embeddings")
    mark_running(state, total=len(documents), processed=0, reset_cancel=False)
    db.commit()
    logger.info("Embedding run docs=%s", len(documents))
    try:
        for doc in documents:
            content_value = doc.content or ""
            baseline_pages, vision_pages, page_texts = collect_page_texts(
                settings,
                db,
                doc,
                force_vision=force_embed,
            )
            if not content_value and not page_texts:
                processed += 1
                state.processed = processed
                continue
            hash_source = (
                "\f".join(f"{page.source}:{page.text}" for page in page_texts)
                if page_texts
                else content_value
            )
            content_hash = sha256((hash_source or "").encode("utf-8")).hexdigest()
            existing = db.get(DocumentEmbedding, doc.id)
            if (
                (not force_embed)
                and existing
                and not existing.pending_reembed
                and existing.content_hash == content_hash
                and existing.embedding_model == settings.embedding_model
                and existing.chunk_count
            ):
                logger.info("Skip embed doc=%s (unchanged)", doc.id)
                processed += 1
                state.processed = processed
                if processed % 5 == 0 or processed == state.total:
                    db.commit()
                continue
            embedding_source = "vision" if vision_pages else "paperless"
            opposite_source = "paperless" if embedding_source == "vision" else "vision"
            if not existing:
                existing = DocumentEmbedding(doc_id=doc.id)
                db.add(existing)
            # Persist a re-embed intent before the non-transactional point
            # deletion so a mid-run embed failure cannot leave the doc with no
            # vector points while the skip guard still treats it as embedded.
            existing.pending_reembed = True
            db.commit()
            delete_points_for_doc(settings, doc.id, source=embedding_source)
            delete_points_for_doc(settings, doc.id, source=opposite_source)
            baseline_chunks = chunk_document_with_pages(settings, content_value, baseline_pages or None)
            vision_chunks = (
                chunk_document_with_pages(settings, content_value, vision_pages or None)
                if vision_pages
                else []
            )
            chunks = baseline_chunks + vision_chunks
            logger.info("Chunked doc=%s chunks=%s", doc.id, len(chunks))
            doc_points: list[dict[str, object]] = []
            doc_vectors: list[list[float]] = []
            for idx, chunk in enumerate(chunks):
                chunk_text_value = str(chunk["text"])
                vector = embed_text(settings, chunk_text_value)
                doc_vectors.append(vector)
                doc_points.append(
                    {
                        "id": make_point_id(doc.id, idx, embedding_source),
                        "vector": vector,
                        "payload": {
                            "doc_id": doc.id,
                            "chunk": idx,
                            "text": chunk_text_value,
                            "page": chunk.get("page"),
                            "source": chunk.get("source"),
                            "quality_score": chunk.get("quality_score"),
                            "bbox": chunk.get("bbox"),
                        },
                    }
                )
            if doc_vectors:
                doc_vector = average_vectors(doc_vectors)
                if doc_vector:
                    doc_points.append(
                        {
                            "id": make_doc_point_id(doc.id),
                            "vector": doc_vector,
                            "payload": {
                                "doc_id": doc.id,
                                "chunk": -1,
                                "type": "doc",
                                "source": embedding_source,
                            },
                        }
                    )
            if doc_points:
                upsert_points(settings, doc_points)
            existing.pending_reembed = False
            existing.content_hash = content_hash
            existing.embedding_model = settings.embedding_model
            existing.embedded_at = datetime.now(UTC).isoformat()
            previous_source = str(existing.embedding_source or "").strip().lower()
            is_both = bool(
                previous_source == "both"
                or (previous_source and previous_source != embedding_source)
            )
            previous_total = int(existing.chunk_count or 0)
            if is_both:
                existing.embedding_source = "both"
            else:
                existing.embedding_source = embedding_source
            record_source_chunk_count(
                existing,
                source=embedding_source,
                count=len(chunks),
                both=is_both,
                previous_total=previous_total,
            )
            embedded += 1
            processed += 1
            state.processed = processed
            if processed % 5 == 0 or processed == state.total:
                db.commit()
        state.status = "idle"
        state.last_synced_at = datetime.now(UTC).isoformat()
        db.commit()
        return embedded
    except Exception:
        db.rollback()
        failed_state = get_or_create_state(db, "embeddings")
        failed_state.status = "error"
        db.commit()
        raise


def run_documents_sync(
    *,
    db: Session,
    settings: Settings,
    page_size: int,
    incremental: bool,
    embed: bool,
    page: int,
    page_only: bool,
    force_embed: bool,
    mark_missing: bool,
    insert_only: bool,
    list_documents_fn: PaperlessListDocuments,
    build_task_sequence_fn: TaskBuilder,
    enqueue_task_sequence_fn: TaskEnqueuer,
    get_document_for_mark_fn: PaperlessGetDocumentForMark = _default_get_document_for_mark,
) -> ResponseDict:
    """Run the main paged Paperless-to-local document sync and optional embed follow-up."""
    if not claim_documents_sync(db):
        # A document sync is already in flight; skip without touching its state.
        return {
            "count": 0,
            "upserted": 0,
            "incremental": incremental,
            "embedded": 0,
            "status": "running",
        }
    normalized_page = max(1, page)
    mark_missing_allowed = (
        mark_missing and not incremental and not page_only and normalized_page == 1
    )
    modified_since: str | None = None
    if incremental:
        state = db.get(SyncState, "documents")
        modified_since = state.last_synced_at if state else None

    state = get_or_create_state(db, "documents")
    mark_running(state, total=None, processed=0)
    db.commit()
    # The next incremental sync asks for changes since this time. Taken before the first page is
    # read, so that a document changed during the walk is picked up next time.
    walk_started_at = datetime.now(UTC).isoformat()
    # A partial walk (or one that skips existing documents) leaves changes behind.
    covers_all_changes = not page_only and normalized_page == 1 and not insert_only

    try:
        upserted = 0
        processed = 0
        seen_ids: set[int] = set()
        cache: ReferenceCache = {"correspondents": set(), "document_types": set(), "tags": set()}
        total = 0
        embed_ids: list[int] = []
        while True:
            payload = list_documents_fn(
                settings,
                page=normalized_page,
                page_size=page_size,
                modified__gte=modified_since,
            )
            if normalized_page == 1:
                raw_total = payload.get("count", 0)
                total = int(raw_total) if isinstance(raw_total, int | str) else 0
                state.total = total
                db.commit()
            raw_results = payload.get("results", [])
            results = raw_results if isinstance(raw_results, list) else []
            if not results:
                break
            inserted_ids: list[int] = []
            db.refresh(state)
            if state.cancel_requested:
                state.status = "cancelled"
                db.commit()
                return {
                    "count": total,
                    "upserted": upserted,
                    "incremental": incremental,
                    "embedded": 0,
                    "status": "cancelled",
                }
            for raw in results:
                data = DocumentIn.model_validate(raw)
                if mark_missing_allowed:
                    seen_ids.add(data.id)
                if insert_only:
                    existing = db.get(Document, data.id)
                    if existing:
                        processed += 1
                        state.processed = processed
                        continue
                upsert_document(db, settings, data, cache)
                inserted_ids.append(data.id)
                upserted += 1
                processed += 1
                state.processed = processed
            db.commit()
            if embed:
                ids = inserted_ids if insert_only else [DocumentIn.model_validate(raw).id for raw in results]
                if ids:
                    embed_ids.extend(ids)
            if not payload.get("next") or page_only:
                break
            normalized_page += 1

        if covers_all_changes:
            state.last_synced_at = walk_started_at
        state.status = "idle"
        db.commit()
        marked_deleted = 0
        if mark_missing_allowed and seen_ids:
            timestamp = datetime.now(UTC).isoformat()
            # Diff in Python: `NOT IN (every seen id)` overflows the database's bind
            # parameter limit (~32k) on big libraries.
            # Documents marked earlier are left out: each candidate costs one request.
            missing_ids = sorted(
                int(doc_id)
                for doc_id, deleted_at in db.query(Document.id, Document.deleted_at)
                if doc_id not in seen_ids
                and not str(deleted_at or "").startswith("DELETED in Paperless")
            )
            confirmed_missing = sorted(
                _revalidate_missing(settings, missing_ids, get_document_for_mark_fn)
            )
            for start in range(0, len(confirmed_missing), 500):
                chunk = confirmed_missing[start : start + 500]
                marked_deleted += (
                    db.query(Document)
                    .filter(Document.id.in_(chunk))
                    .update(
                        {Document.deleted_at: f"DELETED in Paperless (copy kept) @ {timestamp}"},
                        synchronize_session=False,
                    )
                )
            if marked_deleted:
                db.commit()
        elif mark_missing_allowed:
            # An empty remote walk is ambiguous (transient API gap vs. a truly
            # emptied library). Marking every local document deleted on `in_([])`
            # would mass-delete the whole library, so skip and surface the cause.
            logger.warning(
                "mark_missing skipped: remote document walk returned no documents; "
                "refusing to mass-delete the local library on an empty list"
            )
        embedded = 0
        if embed and embed_ids:
            if settings.queue_enabled:
                # Ids only: ORM objects are expired by commit(), so touching `doc.id`
                # would cost one SELECT per document.
                for doc_id in embed_ids:
                    tasks = build_task_sequence_fn(
                        settings, doc_id, include_sync=False, force=bool(force_embed)
                    )
                    enqueue_task_sequence_fn(settings, tasks)
                embed_state = get_or_create_state(db, "embeddings")
                embed_state.status = "running"
                ensure_started(embed_state)
                embed_state.last_synced_at = datetime.now(UTC).isoformat()
                db.commit()
            else:
                embed_queue: list[Document] = []
                for start in range(0, len(embed_ids), 500):
                    chunk = embed_ids[start : start + 500]
                    embed_queue.extend(db.query(Document).filter(Document.id.in_(chunk)).all())
                embedded = embed_documents(db, settings, embed_queue, force_embed=force_embed)
        return {
            "count": total,
            "upserted": upserted,
            "incremental": incremental,
            "embedded": embedded,
            "marked_deleted": marked_deleted if mark_missing_allowed else None,
        }
    except Exception:
        db.rollback()
        failed_state = get_or_create_state(db, "documents")
        failed_state.status = "error"
        failed_state.cancel_requested = False
        db.commit()
        raise


def run_single_document_sync(
    *,
    doc_id: int,
    db: Session,
    settings: Settings,
    embed: bool,
    force_embed: bool,
    priority: bool,
    get_document_fn: PaperlessGetDocument,
    build_task_sequence_fn: TaskBuilder,
    enqueue_task_sequence_fn: TaskEnqueuer,
    enqueue_task_sequence_front_fn: TaskFrontEnqueuer,
) -> ResponseDict:
    """Synchronize one Paperless document and optionally enqueue its downstream processing."""
    logger.info("Sync doc=%s embed=%s force_embed=%s", doc_id, embed, force_embed)
    raw = get_document_fn(settings, doc_id)
    data = DocumentIn.model_validate(raw)
    cache: ReferenceCache = {"correspondents": set(), "document_types": set(), "tags": set()}
    upsert_document(db, settings, data, cache)
    db.commit()
    embedded = 0
    if embed:
        doc = db.get(Document, doc_id)
        if doc:
            if settings.queue_enabled:
                tasks = build_task_sequence_fn(
                    settings, doc.id, include_sync=False, force=bool(force_embed)
                )
                if priority:
                    enqueue_task_sequence_front_fn(settings, tasks)
                else:
                    enqueue_task_sequence_fn(settings, tasks)
                embed_state = get_or_create_state(db, "embeddings")
                embed_state.status = "running"
                ensure_started(embed_state)
                embed_state.last_synced_at = datetime.now(UTC).isoformat()
                db.commit()
            else:
                embedded = embed_documents(db, settings, [doc], force_embed=force_embed)
    logger.info("Sync doc=%s done embedded=%s", doc_id, embedded)
    return {"id": doc_id, "status": "synced", "embedded": embedded}
