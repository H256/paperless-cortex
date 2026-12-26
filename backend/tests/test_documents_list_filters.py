"""List filters must use parameters Paperless knows; unknown ones are ignored silently."""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from app.config import load_settings
from app.models import Document, Tag
from app.services.documents.read_models import list_documents_from_paperless
from app.services.integrations import paperless


@pytest.fixture()
def sent_params(monkeypatch: Any) -> dict[str, str]:
    captured: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.clear()
        captured.update(dict(request.url.params))
        return httpx.Response(200, json={"count": 0, "results": []})

    http = httpx.Client(transport=httpx.MockTransport(handler), base_url="http://paperless.local/api")
    monkeypatch.setenv("PAPERLESS_BASE_URL", "http://paperless.local")
    monkeypatch.setenv("PAPERLESS_API_TOKEN", "token-123")
    monkeypatch.setattr(paperless, "_shared_client", lambda _settings: http)
    return captured


def test_search_and_dates_use_paperless_parameters(sent_params: dict[str, str]) -> None:
    paperless.list_documents(
        load_settings(),
        ordering="-date",
        document_date__gte="2024-03-01",
        document_date__lte="2024-12-31",
        q=" rechnung ",
    )
    assert sent_params == {
        "page": "1",
        "page_size": "20",
        "ordering": "-created",
        "created__date__gt": "2024-02-29",
        "created__date__lt": "2025-01-01",
        "title_content": "rechnung",
    }


@pytest.mark.parametrize(
    ("q", "expected"),
    [("#123", ("id", "123")), ("2024", ("title_content", "2024")), ("#abc", ("title_content", "#abc"))],
)
def test_hash_number_searches_by_id(sent_params: dict[str, str], q: str, expected: tuple[str, str]) -> None:
    paperless.list_documents(load_settings(), ordering="title", q=q)
    assert sent_params[expected[0]] == expected[1]
    assert sent_params["ordering"] == "title"


def _ids(session_factory: Any, **filters: Any) -> list[int]:
    params: dict[str, Any] = {
        "ordering": "-date",
        "tags__id": None,
        "document_date__gte": None,
        "document_date__lte": None,
        "q": None,
    } | filters
    with session_factory() as db:
        payload = list_documents_from_paperless(
            load_settings(),
            db=db,
            page=1,
            page_size=20,
            correspondent__id=-1,
            review_status="all",
            **params,
        )
    results = payload["results"]
    assert isinstance(results, list)
    assert payload["count"] == len(results)
    return [row["id"] for row in results]


def test_no_correspondent_list_applies_every_filter(session_factory: Any) -> None:
    with session_factory() as db:
        tag = Tag(id=7, name="Steuer")
        db.add_all(
            [
                Document(id=1, title="Rechnung", content="Strom", document_date="2024-05-01", tags=[tag]),
                # No local date: Paperless' created date counts, like in the list display.
                Document(id=2, title="Brief", content="100% Rabatt", created="2023-02-01T00:00:00Z"),
                Document(id=3, title="Vertrag", content="Miete", document_date="2025-01-01"),
            ]
        )
        db.commit()

    assert _ids(session_factory) == [3, 1, 2]
    assert _ids(session_factory, ordering="date") == [2, 1, 3]
    assert _ids(session_factory, tags__id=7) == [1]
    assert _ids(session_factory, document_date__gte="2024-05-01", document_date__lte="2024-05-01") == [1]
    assert _ids(session_factory, document_date__lte="2023-02-01") == [2]
    assert _ids(session_factory, q="strom") == [1]
    assert _ids(session_factory, q="0% r") == [2]
    assert _ids(session_factory, q="%") == [2]
    assert _ids(session_factory, q="#3") == [3]
