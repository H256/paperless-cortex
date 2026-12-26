from __future__ import annotations

import atexit
import json
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from datetime import date, timedelta
from typing import TYPE_CHECKING, Any

import httpx

if TYPE_CHECKING:
    from collections.abc import Iterator

    from app.config import Settings

_CACHE_LOCK = threading.Lock()
_DOC_CACHE: dict[int, tuple[float, dict[str, Any]]] = {}
_LIST_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_CLIENT_LOCK = threading.Lock()
_CLIENTS: dict[tuple[str, str, bool], httpx.Client] = {}
_DOC_CACHE_TTL_SECONDS = 10
_LIST_CACHE_TTL_SECONDS = 10
_DOC_CACHE_MAXSIZE = 256
_LIST_CACHE_MAXSIZE = 256


def _cache_enabled(settings: Settings, ttl_seconds: int) -> bool:
    if int(ttl_seconds) <= 0:
        return False
    if not settings.paperless_base_url:
        return False
    return not os.getenv("PYTEST_CURRENT_TEST")


def _list_cache_key(kwargs: dict[str, Any]) -> str:
    """Build a stable cache key from list query kwargs.

    None values are dropped and the remaining mapping is serialized with sorted
    keys so equivalent filters produce an identical key.
    """
    normalized = {key: value for key, value in kwargs.items() if value is not None}
    return json.dumps(normalized, sort_keys=True, ensure_ascii=False)


def _evict_cache(
    cache: dict[Any, tuple[float, dict[str, Any]]],
    now: float,
    ttl: int,
    maxsize: int,
) -> None:
    """Prune expired entries, then evict oldest-inserted entries past maxsize.

    Must be called while holding ``_CACHE_LOCK``. The cache dict preserves
    insertion order, so ``next(iter(cache))`` yields the oldest entry.
    """
    expired = [key for key, (stamp, _payload) in cache.items() if (now - stamp) >= ttl]
    for key in expired:
        del cache[key]
    while len(cache) > maxsize:
        del cache[next(iter(cache))]


def base_url(settings: Settings) -> str | None:
    """Extract the base URL for Paperless-NGX from settings.

    Normalizes the base URL by removing trailing slashes and /api suffix.

    Args:
        settings: Application settings containing Paperless configuration

    Returns:
        Normalized base URL, or None if not configured.

    Example:
        >>> settings = Settings(paperless_base_url="http://localhost:8000/api/")
        >>> base_url(settings)
        'http://localhost:8000'
    """
    if not settings.paperless_base_url:
        return None
    base = settings.paperless_base_url.rstrip("/")
    if base.endswith("/api"):
        base = base[:-4]
    return base


def _api_base(settings: Settings) -> str:
    base = base_url(settings)
    if not base:
        return "/api"
    return f"{base}/api"


def clear_client_pool() -> None:
    with _CLIENT_LOCK:
        clients = list(_CLIENTS.values())
        _CLIENTS.clear()
    for pooled_client in clients:
        pooled_client.close()


@atexit.register
def _close_pooled_clients() -> None:
    clear_client_pool()


def _client_key(settings: Settings) -> tuple[str, str, bool]:
    return (
        _api_base(settings),
        str(settings.paperless_api_token or ""),
        bool(settings.httpx_verify_tls),
    )


def _shared_client(settings: Settings) -> httpx.Client:
    """Create an authenticated HTTPX client for Paperless-NGX API.

    The client is configured with the API token, base URL, and timeout.

    Args:
        settings: Application settings with Paperless credentials

    Returns:
        Configured HTTPX client ready for API calls

    Raises:
        RuntimeError: If PAPERLESS_BASE_URL or PAPERLESS_API_TOKEN not set

    Example:
        >>> with client(settings) as c:
        ...     response = c.get("/documents/")
    """
    if not settings.paperless_base_url or not settings.paperless_api_token:
        raise RuntimeError("PAPERLESS_BASE_URL/PAPERLESS_API_TOKEN not set")
    key = _client_key(settings)
    with _CLIENT_LOCK:
        pooled_client = _CLIENTS.get(key)
        if pooled_client is None or pooled_client.is_closed:
            pooled_client = httpx.Client(
                base_url=_api_base(settings),
                headers={"Authorization": f"Token {settings.paperless_api_token}"},
                timeout=15,
                verify=settings.httpx_verify_tls,
            )
            _CLIENTS[key] = pooled_client
        return pooled_client


@contextmanager
def client(settings: Settings) -> Iterator[httpx.Client]:
    yield _shared_client(settings)


def parse_document_id_query(q: str | None) -> int | None:
    """Return the id of a ``#123`` search. A bare number stays a text search (years, amounts)."""
    match = re.fullmatch(r"#(\d{1,18})", (q or "").strip())
    return int(match.group(1)) if match else None


def _paperless_ordering(ordering: str) -> str:
    """Paperless calls the issue date ``created`` and ignores unknown ordering fields."""
    prefix = "-" if ordering.startswith("-") else ""
    field = ordering.removeprefix("-")
    return f"{prefix}created" if field in {"date", "document_date"} else ordering


def _shift_iso_date(value: str, *, days: int) -> str:
    """Move an ISO date so that inclusive bounds can use Paperless' exclusive filters.

    ``created__date__gte/lte`` only exist in newer versions, ``gt/lt`` in all of them.
    An unreadable value is passed on so that Paperless rejects it.
    """
    try:
        return (date.fromisoformat(value) + timedelta(days=days)).isoformat()
    except (ValueError, OverflowError):
        return value


def list_documents(
    settings: Settings,
    page: int = 1,
    page_size: int = 20,
    ordering: str | None = None,
    correspondent__id: int | None = None,
    tags__id: int | None = None,
    document_date__gte: str | None = None,
    document_date__lte: str | None = None,
    modified__gte: str | None = None,
    q: str | None = None,
) -> dict[str, Any]:
    params: dict[str, Any] = {"page": page, "page_size": page_size}
    if ordering:
        params["ordering"] = _paperless_ordering(ordering)
    if correspondent__id is not None:
        params["correspondent__id"] = correspondent__id
    if tags__id is not None:
        params["tags__id"] = tags__id
    if document_date__gte:
        params["created__date__gt"] = _shift_iso_date(document_date__gte, days=-1)
    if document_date__lte:
        params["created__date__lt"] = _shift_iso_date(document_date__lte, days=1)
    if modified__gte:
        params["modified__gte"] = modified__gte
    needle = (q or "").strip()
    doc_id = parse_document_id_query(needle)
    if doc_id is not None:
        params["id"] = doc_id
    elif needle:
        params["title_content"] = needle
    with client(settings) as http:
        response = http.get("/documents/", params=params)
        response.raise_for_status()
        return response.json()


def get_document(settings: Settings, doc_id: int) -> dict[str, Any]:
    with client(settings) as http:
        response = http.get(f"/documents/{doc_id}/")
        response.raise_for_status()
        return response.json()


def get_document_cached(
    settings: Settings, doc_id: int, *, ttl_seconds: int = _DOC_CACHE_TTL_SECONDS
) -> dict[str, Any]:
    if not _cache_enabled(settings, ttl_seconds):
        return get_document(settings, doc_id)
    now = time.time()
    ttl = max(0, int(ttl_seconds))
    with _CACHE_LOCK:
        _evict_cache(_DOC_CACHE, now, ttl, _DOC_CACHE_MAXSIZE)
        cached = _DOC_CACHE.get(int(doc_id))
        if cached and (now - cached[0]) < ttl:
            return dict(cached[1])
    payload = get_document(settings, doc_id)
    with _CACHE_LOCK:
        stamp = time.time()
        _DOC_CACHE[int(doc_id)] = (stamp, payload)
        _evict_cache(_DOC_CACHE, stamp, ttl, _DOC_CACHE_MAXSIZE)
    return dict(payload)


def invalidate_document_cache(doc_id: int, *, clear_list_cache: bool = True) -> None:
    normalized = int(doc_id)
    with _CACHE_LOCK:
        _DOC_CACHE.pop(normalized, None)
        if clear_list_cache:
            _LIST_CACHE.clear()


def get_documents_cached(
    settings: Settings,
    doc_ids: list[int],
    *,
    ttl_seconds: int = _DOC_CACHE_TTL_SECONDS,
    max_workers: int = 8,
    skip_not_found: bool = False,
) -> dict[int, dict[str, Any]]:
    unique_ids: list[int] = []
    seen: set[int] = set()
    for raw_id in doc_ids:
        doc_id = int(raw_id)
        if doc_id <= 0 or doc_id in seen:
            continue
        seen.add(doc_id)
        unique_ids.append(doc_id)
    if not unique_ids:
        return {}

    if not _cache_enabled(settings, ttl_seconds):
        results: dict[int, dict[str, Any]] = {}
        for doc_id in unique_ids:
            try:
                results[doc_id] = get_document(settings, doc_id)
            except httpx.HTTPStatusError as exc:
                if skip_not_found and _http_status_code(exc) == 404:
                    continue
                raise
        return results

    now = time.time()
    ttl = max(0, int(ttl_seconds))
    cached_results: dict[int, dict[str, Any]] = {}
    missing_ids: list[int] = []
    with _CACHE_LOCK:
        _evict_cache(_DOC_CACHE, now, ttl, _DOC_CACHE_MAXSIZE)
        for doc_id in unique_ids:
            cached = _DOC_CACHE.get(doc_id)
            if cached and (now - cached[0]) < ttl:
                cached_results[doc_id] = dict(cached[1])
            else:
                missing_ids.append(doc_id)

    if not missing_ids:
        return cached_results

    worker_count = max(1, min(int(max_workers), len(missing_ids)))
    fetched_results: dict[int, dict[str, Any]] = {}
    with ThreadPoolExecutor(max_workers=worker_count) as executor:
        future_by_doc = {
            executor.submit(get_document, settings, doc_id): doc_id for doc_id in missing_ids
        }
        for future in as_completed(future_by_doc):
            doc_id = future_by_doc[future]
            try:
                payload = future.result()
            except httpx.HTTPStatusError as exc:
                if skip_not_found and _http_status_code(exc) == 404:
                    continue
                raise
            fetched_results[doc_id] = payload

    with _CACHE_LOCK:
        stamp = time.time()
        for doc_id, payload in fetched_results.items():
            _DOC_CACHE[doc_id] = (stamp, payload)
        _evict_cache(_DOC_CACHE, stamp, ttl, _DOC_CACHE_MAXSIZE)

    return {
        **cached_results,
        **{doc_id: dict(payload) for doc_id, payload in fetched_results.items()},
    }


def _http_status_code(exc: httpx.HTTPStatusError) -> int | None:
    response = exc.response
    return int(response.status_code) if response is not None else None


def list_documents_cached(
    settings: Settings,
    *,
    ttl_seconds: int = _LIST_CACHE_TTL_SECONDS,
    **kwargs: Any,
) -> dict[str, Any]:
    if not _cache_enabled(settings, ttl_seconds):
        return list_documents(settings, **kwargs)
    cache_key = _list_cache_key(kwargs)
    now = time.time()
    ttl = max(0, int(ttl_seconds))
    with _CACHE_LOCK:
        _evict_cache(_LIST_CACHE, now, ttl, _LIST_CACHE_MAXSIZE)
        cached = _LIST_CACHE.get(cache_key)
        if cached and (now - cached[0]) < ttl:
            return dict(cached[1])
    payload = list_documents(settings, **kwargs)
    with _CACHE_LOCK:
        stamp = time.time()
        _LIST_CACHE[cache_key] = (stamp, payload)
        _evict_cache(_LIST_CACHE, stamp, ttl, _LIST_CACHE_MAXSIZE)
    return dict(payload)


def get_document_pdf(settings: Settings, doc_id: int) -> bytes:
    with client(settings) as http:
        response = http.get(f"/documents/{doc_id}/download/")
        response.raise_for_status()
        return response.content


def list_tags(settings: Settings, page: int = 1, page_size: int = 50) -> dict[str, Any]:
    with client(settings) as http:
        response = http.get("/tags/", params={"page": page, "page_size": page_size})
        response.raise_for_status()
        return response.json()


def list_all_tags(settings: Settings, page_size: int = 200) -> list[dict[str, Any]]:
    page = 1
    items: list[dict[str, Any]] = []
    while True:
        payload = list_tags(settings, page=page, page_size=page_size)
        rows = payload.get("results") or []
        items.extend([row for row in rows if isinstance(row, dict)])
        if not payload.get("next"):
            break
        page += 1
    return items


def create_tag(settings: Settings, name: str) -> dict[str, Any]:
    payload = {"name": str(name or "").strip(), "owner": None}
    with client(settings) as http:
        response = http.post("/tags/", json=payload)
        response.raise_for_status()
        return response.json()


def update_tag(
    settings: Settings,
    tag_id: int,
    payload: dict[str, Any],
) -> dict[str, Any]:
    with client(settings) as http:
        response = http.patch(f"/tags/{int(tag_id)}/", json=payload)
        response.raise_for_status()
        return response.json()


def list_correspondents(settings: Settings, page: int = 1, page_size: int = 50) -> dict[str, Any]:
    with client(settings) as http:
        response = http.get(
            "/correspondents/",
            params={"page": page, "page_size": page_size},
        )
        response.raise_for_status()
        return response.json()


def list_all_correspondents(settings: Settings, page_size: int = 200) -> list[dict[str, Any]]:
    page = 1
    items: list[dict[str, Any]] = []
    while True:
        payload = list_correspondents(settings, page=page, page_size=page_size)
        rows = payload.get("results") or []
        items.extend([row for row in rows if isinstance(row, dict)])
        if not payload.get("next"):
            break
        page += 1
    return items


def create_correspondent(settings: Settings, name: str) -> dict[str, Any]:
    payload = {"name": str(name or "").strip(), "owner": None}
    with client(settings) as http:
        response = http.post("/correspondents/", json=payload)
        response.raise_for_status()
        return response.json()


def update_correspondent(
    settings: Settings,
    correspondent_id: int,
    payload: dict[str, Any],
) -> dict[str, Any]:
    with client(settings) as http:
        response = http.patch(f"/correspondents/{int(correspondent_id)}/", json=payload)
        response.raise_for_status()
        return response.json()


def list_document_types(settings: Settings, page: int = 1, page_size: int = 50) -> dict[str, Any]:
    with client(settings) as http:
        response = http.get(
            "/document_types/",
            params={"page": page, "page_size": page_size},
        )
        response.raise_for_status()
        return response.json()


def get_document_type(settings: Settings, doc_type_id: int) -> dict[str, Any]:
    with client(settings) as http:
        response = http.get(f"/document_types/{doc_type_id}/")
        response.raise_for_status()
        return response.json()


def get_correspondent(settings: Settings, correspondent_id: int) -> dict[str, Any]:
    with client(settings) as http:
        response = http.get(f"/correspondents/{correspondent_id}/")
        response.raise_for_status()
        return response.json()


def get_tag(settings: Settings, tag_id: int) -> dict[str, Any]:
    with client(settings) as http:
        response = http.get(f"/tags/{tag_id}/")
        response.raise_for_status()
        return response.json()


def update_document(settings: Settings, doc_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    with client(settings) as http:
        response = http.patch(f"/documents/{doc_id}/", json=payload)
        response.raise_for_status()
        body = response.json()
    invalidate_document_cache(int(doc_id))
    return body


def add_document_note(settings: Settings, doc_id: int, note: str) -> dict[str, Any]:
    with client(settings) as http:
        response = http.post(f"/documents/{doc_id}/notes/", json={"note": note})
        response.raise_for_status()
        body = response.json()
    invalidate_document_cache(int(doc_id))
    return body


def delete_document_note(settings: Settings, doc_id: int, note_id: int) -> None:
    with client(settings) as http:
        response = http.delete(f"/documents/{doc_id}/notes/", params={"id": note_id})
        try:
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            # A 404 means the note is already gone (e.g. a replayed writeback job
            # after a partial failure where the DELETE applied but a later call
            # failed). Treat it as success so the re-run stays idempotent and can
            # complete instead of failing permanently on the stale DELETE.
            if _http_status_code(exc) != 404:
                raise
    invalidate_document_cache(int(doc_id))
