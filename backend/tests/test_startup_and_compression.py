from __future__ import annotations

import threading
from typing import Any

from fastapi import FastAPI
from fastapi.responses import Response, StreamingResponse
from fastapi.testclient import TestClient


def test_api_answers_while_the_startup_sync_is_still_running(monkeypatch: Any) -> None:
    import app.main as main

    started, release = threading.Event(), threading.Event()

    def slow_sync() -> None:
        started.set()
        release.wait(10)

    monkeypatch.setattr(main, "_run_startup_sync", slow_sync)
    try:
        with TestClient(main.app) as client:
            assert started.wait(5)
            assert client.get("/api/health").json() == {"status": "ok"}
            assert not release.is_set()
    finally:
        release.set()


def test_json_is_compressed_but_streams_and_pdfs_are_not() -> None:
    from app.main import TextGZipMiddleware, app

    assert TextGZipMiddleware in [middleware.cls for middleware in app.user_middleware]

    sample = FastAPI()
    sample.add_middleware(TextGZipMiddleware, minimum_size=1024)

    @sample.get("/json")
    def json_route() -> dict[str, str]:
        return {"text": "x" * 5000}

    @sample.get("/small")
    def small_route() -> dict[str, str]:
        return {"text": "x"}

    @sample.get("/documents/1/pdf")
    def pdf_route() -> Response:
        return Response(b"x" * 5000, media_type="application/pdf")

    @sample.get("/stream")
    def stream_route() -> StreamingResponse:
        return StreamingResponse(iter([b"data: x\n\n"] * 500), media_type="text/event-stream")

    client = TestClient(sample)
    assert client.get("/json").headers["content-encoding"] == "gzip"
    assert client.get("/json").json() == {"text": "x" * 5000}
    for path in ("/small", "/documents/1/pdf", "/stream"):
        assert "content-encoding" not in client.get(path).headers, path
