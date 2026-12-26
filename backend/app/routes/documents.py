from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Literal

from fastapi import APIRouter, Depends, Response

from app.api_models import (
    DocumentDashboardResponse,
    DocumentLocalResponse,
    DocumentMarkReviewedResponse,
    DocumentOcrScoresResponse,
    DocumentsPageResponse,
    DocumentStatsResponse,
    DocumentTextQualityResponse,
    PageTextsResponse,
    PaperlessDocument,
    ReviewSummaryResponse,
)
from app.db import get_db
from app.deps import get_settings
from app.models import DocumentPageText, SuggestionAudit
from app.services.ai.ocr_scoring import ensure_document_ocr_score
from app.services.ai.source_comparison import recommend_source, token_agreement
from app.services.documents.dashboard import build_dashboard_payload
from app.services.documents.dashboard_cache import (
    get_cached_dashboard_payload,
    invalidate_dashboard_cache,
)
from app.services.documents.document_stats import compute_document_stats
from app.services.documents.document_stats_cache import (
    get_cached_document_stats,
    invalidate_document_stats_cache,
)
from app.services.documents.documents import fetch_pdf_bytes, get_document_or_none
from app.services.documents.documents_list_cache import (
    DocumentsPageKey,
    get_cached_documents_page,
    invalidate_documents_list_cache,
)
from app.services.documents.local_document_cache import (
    get_cached_local_document_payload,
    invalidate_local_document_cache,
)
from app.services.documents.page_texts_cache import get_cached_page_texts_payload
from app.services.documents.page_texts_payload import build_page_texts_payload
from app.services.documents.read_models import (
    REVIEW_ACTION_MANUAL,
    apply_derived_fields_and_review_status,
    build_local_document_payload,
    list_documents_from_paperless,
    normalize_review_status,
)
from app.services.documents.review_summary import (
    issue_date_is_import_date,
    summarize_review_rows,
)
from app.services.documents.text_pages import score_text_quality
from app.services.integrations import paperless
from app.services.pipeline.queue import enqueue_docs_front
from app.services.pipeline.queue_access import is_queue_enabled
from app.services.runtime.json_utils import parse_json_object

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from app.config import Settings

require_queue_enabled = is_queue_enabled
router = APIRouter(prefix="/documents", tags=["documents"])
logger = logging.getLogger(__name__)


def _documents_list_cache_key(
    *,
    page: int,
    page_size: int,
    ordering: str | None,
    correspondent_id: int | None,
    tags_id: int | None,
    document_date_gte: str | None,
    document_date_lte: str | None,
    q: str | None,
    include_derived: bool,
    include_summary_preview: bool,
    review_status: str,
    issue_date_is_import_date: bool = False,
    analysis_status: str = "all",
    model: str = "",
) -> DocumentsPageKey:
    return (
        int(page),
        int(page_size),
        ordering,
        correspondent_id,
        tags_id,
        document_date_gte,
        document_date_lte,
        q,
        include_derived,
        include_summary_preview,
        review_status,
        bool(issue_date_is_import_date),
        analysis_status,
        model,
    )


_issue_date_is_import_date = issue_date_is_import_date


@router.get("/", response_model=DocumentsPageResponse)
def list_documents(
    page: int = 1,
    page_size: int = 20,
    ordering: str | None = None,
    correspondent__id: int | None = None,
    tags__id: int | None = None,
    document_date__gte: str | None = None,
    document_date__lte: str | None = None,
    q: str | None = None,
    include_derived: bool = False,
    include_summary_preview: bool = False,
    review_status: str = "all",
    issue_date_is_import_date: bool = False,
    analysis_status: Literal["all", "analyzed", "not_analyzed"] = "all",
    model: str | None = None,
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    """List Paperless documents with optional local derived state overlays.

    The route preserves the upstream Paperless pagination contract for the
    unfiltered path and falls back to local post-filtering when review-status
    semantics, the analysis state or the analysis model (case-insensitive part
    of the name) require derived state from the local cache.
    """
    normalized_review_status = normalize_review_status(review_status)
    model_needle = (model or "").strip().lower()
    needs_local_filter = (
        normalized_review_status != "all"
        or issue_date_is_import_date
        or analysis_status != "all"
        or bool(model_needle)
    )

    def _matches(row: dict[str, Any]) -> bool:
        if normalized_review_status != "all" and row.get("review_status") != normalized_review_status:
            return False
        if issue_date_is_import_date and not _issue_date_is_import_date(row):
            return False
        if analysis_status != "all":
            analyzed = any(
                row.get(key) for key in ("has_embeddings", "has_suggestions", "has_vision_pages")
            )
            if analyzed != (analysis_status == "analyzed"):
                return False
        return model_needle in str(row.get("analysis_model") or "").lower()

    def _build_review_full() -> dict[str, object]:
        """Walk every Paperless page and return the full filtered list.

        This is the expensive part of the review-status path; it is cached
        under a page-independent key so paging does not re-walk the library.
        """
        missing_correspondent_only = correspondent__id == -1
        effective_correspondent = None if missing_correspondent_only else correspondent__id
        current_page = 1
        fetch_size = max(page_size, 200)
        filtered_total = 0
        full_results: list[dict] = []
        while True:
            batch_payload = paperless.list_documents_cached(
                settings,
                page=current_page,
                page_size=fetch_size,
                ordering=ordering,
                correspondent__id=effective_correspondent,
                tags__id=tags__id,
                document_date__gte=document_date__gte,
                document_date__lte=document_date__lte,
                q=q,
            )
            enriched_payload = apply_derived_fields_and_review_status(
                payload={"results": batch_payload.get("results", []) or []},
                db=db,
                settings=settings,
                include_derived=True,
                include_summary_preview=include_summary_preview,
                review_status="all",
                page=1,
                page_size=fetch_size,
            )
            enriched_results = enriched_payload.get("results", [])
            batch_results = [
                row for row in enriched_results if isinstance(row, dict)
            ] if isinstance(enriched_results, list) else []
            if missing_correspondent_only:
                batch_results = [row for row in batch_results if row.get("correspondent") is None]
            matching = [row for row in batch_results if _matches(row)]
            batch_count = len(matching)
            full_results.extend(matching)
            filtered_total += batch_count
            if not batch_payload.get("next"):
                break
            current_page += 1
        return {"count": filtered_total, "results": full_results}

    def _build_payload() -> dict[str, object]:
        if needs_local_filter:
            full = get_cached_documents_page(
                cache_key=_documents_list_cache_key(
                    page=0,
                    page_size=page_size,
                    ordering=ordering,
                    correspondent_id=correspondent__id,
                    tags_id=tags__id,
                    document_date_gte=document_date__gte,
                    document_date_lte=document_date__lte,
                    q=q,
                    include_derived=include_derived,
                    include_summary_preview=include_summary_preview,
                    review_status=normalized_review_status,
                    issue_date_is_import_date=issue_date_is_import_date,
                    analysis_status=analysis_status,
                    model=model_needle,
                ),
                build_payload=_build_review_full,
            )
            start = max(0, (max(1, page) - 1) * max(1, page_size))
            end = start + max(1, page_size)
            raw_count = full.get("count", 0)
            filtered_total = int(raw_count) if isinstance(raw_count, int | float) else 0
            results = full.get("results", [])
            results = results if isinstance(results, list) else []
            return {
                "count": filtered_total,
                "next": None if end >= filtered_total else "filtered",
                "previous": None if start <= 0 else "filtered",
                "results": results[start:end],
            }

        payload = list_documents_from_paperless(
            settings,
            db=db,
            page=page,
            page_size=page_size,
            ordering=ordering,
            correspondent__id=correspondent__id,
            tags__id=tags__id,
            document_date__gte=document_date__gte,
            document_date__lte=document_date__lte,
            q=q,
            review_status=normalized_review_status,
        )
        return apply_derived_fields_and_review_status(
            payload=payload,
            db=db,
            settings=settings,
            include_derived=include_derived,
            include_summary_preview=include_summary_preview,
            review_status=normalized_review_status,
            page=page,
            page_size=page_size,
        )

    if not include_derived and not needs_local_filter:
        return _build_payload()

    return get_cached_documents_page(
        cache_key=_documents_list_cache_key(
            page=page,
            page_size=page_size,
            ordering=ordering,
            correspondent_id=correspondent__id,
            tags_id=tags__id,
            document_date_gte=document_date__gte,
            document_date_lte=document_date__lte,
            q=q,
            include_derived=include_derived,
            include_summary_preview=include_summary_preview,
            review_status=normalized_review_status,
            issue_date_is_import_date=issue_date_is_import_date,
            analysis_status=analysis_status,
            model=model_needle,
        ),
        build_payload=_build_payload,
    )


@router.get("/stats", response_model=DocumentStatsResponse)
def get_document_stats(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Return aggregate processing counters for the local document cache."""
    return get_cached_document_stats(
        db, build_payload=lambda session: compute_document_stats(session, settings)
    )


@router.get("/dashboard", response_model=DocumentDashboardResponse)
def get_dashboard(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, object]:
    """Return the cached dashboard payload used by the operations views."""
    return get_cached_dashboard_payload(
        db, build_payload=lambda session: build_dashboard_payload(session, settings)
    )


@router.get("/review-summary", response_model=ReviewSummaryResponse)
def get_review_summary(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, object]:
    """Review progress (reviewed / unreviewed / needs review) in one walk of the library.

    Uses the same derivation as the document list, so the numbers match the list filters.
    Documents deleted in Paperless are not part of the Paperless listing and are not counted.
    """

    def _build() -> dict[str, object]:
        rows: list[dict[str, object]] = []
        current_page = 1
        while True:
            batch = paperless.list_documents_cached(
                settings, page=current_page, page_size=200, ordering=None
            )
            enriched = apply_derived_fields_and_review_status(
                payload={"results": batch.get("results", []) or []},
                db=db,
                settings=settings,
                include_derived=True,
                include_summary_preview=False,
                review_status="all",
                page=1,
                page_size=200,
            )
            results = enriched.get("results", [])
            if isinstance(results, list):
                rows.extend(row for row in results if isinstance(row, dict))
            if not batch.get("next"):
                break
            current_page += 1
        return dict(summarize_review_rows(rows))

    return get_cached_documents_page(
        cache_key=_documents_list_cache_key(
            page=-1,
            page_size=0,
            ordering="review-summary",
            correspondent_id=None,
            tags_id=None,
            document_date_gte=None,
            document_date_lte=None,
            q=None,
            include_derived=True,
            include_summary_preview=False,
            review_status="all",
        ),
        build_payload=_build,
    )


@router.get("/{doc_id}", response_model=PaperlessDocument)
def get_document(doc_id: int, settings: Settings = Depends(get_settings)) -> dict[str, Any]:
    return paperless.get_document_cached(settings, doc_id)


@router.get("/{doc_id}/local", response_model=DocumentLocalResponse)
def get_local_document(
    doc_id: int,
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    """Return the local document view with derived processing and review state."""
    return get_cached_local_document_payload(
        doc_id=doc_id,
        build_payload=lambda: build_local_document_payload(doc_id=doc_id, settings=settings, db=db),
    )


@router.post("/{doc_id}/review/mark", response_model=DocumentMarkReviewedResponse)
def mark_document_reviewed(
    doc_id: int,
    db: Session = Depends(get_db),
) -> dict[str, object]:
    doc = get_document_or_none(db, doc_id)
    if not doc:
        return {"status": "missing", "doc_id": int(doc_id), "reviewed_at": None}
    reviewed_at = datetime.now(UTC).isoformat()
    db.add(
        SuggestionAudit(
            doc_id=int(doc_id),
            action=REVIEW_ACTION_MANUAL,
            source="manual",
            created_at=reviewed_at,
        )
    )
    db.commit()
    invalidate_dashboard_cache()
    invalidate_document_stats_cache()
    invalidate_documents_list_cache()
    invalidate_local_document_cache(int(doc_id))
    return {"status": "ok", "doc_id": int(doc_id), "reviewed_at": reviewed_at}


@router.get("/{doc_id}/text-quality", response_model=DocumentTextQualityResponse)
def get_document_text_quality(
    doc_id: int,
    priority: bool = False,
    settings: Settings = Depends(get_settings),
) -> dict[str, object]:
    logger.info("Fetch text quality doc=%s", doc_id)
    if priority and require_queue_enabled(settings):
        enqueue_docs_front(settings, [doc_id])
    raw = paperless.get_document_cached(settings, doc_id)
    content = raw.get("content") or ""
    quality = score_text_quality(content, settings)
    logger.info(
        "Text quality doc=%s score=%s reasons=%s",
        doc_id,
        quality.score,
        quality.reasons,
    )
    return {
        "doc_id": doc_id,
        "quality": {
            "score": quality.score,
            "reasons": quality.reasons,
            "metrics": quality.metrics,
        },
    }


@router.get("/{doc_id}/ocr-scores", response_model=DocumentOcrScoresResponse)
def get_document_ocr_scores(
    doc_id: int,
    source: str | None = None,
    refresh: bool = False,
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    doc = get_document_or_none(db, doc_id)
    if not doc:
        return {"doc_id": doc_id, "scores": []}
    sources = [source] if source else ["paperless_ocr", "vision_ocr"]
    scores: list[dict[str, object]] = []
    for src in sources:
        row = ensure_document_ocr_score(settings, db, doc, src, force=refresh)
        if not row:
            continue
        components = parse_json_object(row.components_json)
        noise = parse_json_object(row.noise_json)
        ppl = parse_json_object(row.ppl_json)
        scores.append(
            {
                "source": row.source,
                "verdict": row.verdict,
                "quality_score": row.quality_score,
                "components": components,
                "noise": noise,
                "ppl": ppl,
                "model_name": row.model_name,
                "processed_at": row.processed_at,
            }
        )
    if source:
        return {"doc_id": doc_id, "scores": scores}
    vision_pages = (
        db.query(DocumentPageText.text)
        .filter(DocumentPageText.doc_id == doc_id, DocumentPageText.source == "vision_ocr")
        .order_by(DocumentPageText.page.asc())
        .all()
    )
    vision_text = "\n\n".join(str(row[0] or "") for row in vision_pages)
    agreement = token_agreement(doc.content, vision_text)
    recommendation = recommend_source(scores, agreement)
    return {
        "doc_id": doc_id,
        "scores": scores,
        "agreement": agreement,
        "recommended_source": recommendation["source"],
        "recommendation_reason": recommendation["reason"],
    }


@router.get("/{doc_id}/page-texts", response_model=PageTextsResponse)
def get_document_page_texts(
    doc_id: int,
    priority: bool = False,
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    logger.info("Fetch page texts doc=%s", doc_id)
    if priority and require_queue_enabled(settings):
        enqueue_docs_front(settings, [doc_id])
    return get_cached_page_texts_payload(
        doc_id=doc_id,
        build_payload=lambda: build_page_texts_payload(
            doc_id=doc_id,
            settings=settings,
            db=db,
            logger=logger,
        ),
    )


@router.get("/{doc_id}/pdf")
def get_document_pdf(
    doc_id: int,
    settings: Settings = Depends(get_settings),
) -> Response:
    pdf_bytes = fetch_pdf_bytes(settings, doc_id)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Cache-Control": "private, max-age=300"},
    )
