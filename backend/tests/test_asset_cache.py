"""Walkthrough #2 (2026-10-16): a new customer's first open showed a blank page until a hard reload, because a failed
response for the hashed app bundle could stay cached. Only a real 200 asset is cacheable forever; a missing or failed
asset never is, and a missing hashed bundle is a 404, not the SPA page served as script."""
import pytest
from fastapi import Response
from fastapi.testclient import TestClient

import main


@pytest.fixture
def client(tmp_path, monkeypatch):
    static = tmp_path / "static"
    (static / "assets").mkdir(parents=True)
    (static / "index.html").write_text("<html>app</html>")
    (static / "assets" / "index-abc123.js").write_text("console.log('app')")
    monkeypatch.setattr(main, "STATIC_DIR", static)
    # With a built frontend at import time (production, a dev tree after `npm run build`) /assets is a StaticFiles mount
    # of the REAL assets dir, which STATIC_DIR no longer reaches: put the test bundle where /assets is served from.
    mounted = next((r for r in main.app.routes if getattr(r, "name", "") == "assets" and hasattr(r, "app")), None)
    extra = None
    if mounted is not None:
        from pathlib import Path
        extra = Path(mounted.app.directory) / "index-abc123.js"
        extra.write_text("console.log('app')")
    yield TestClient(main.app)
    if extra is not None:
        extra.unlink(missing_ok=True)


@pytest.mark.anonymous
def test_a_real_hashed_asset_is_cached_forever(client):
    r = client.get("/assets/index-abc123.js")
    assert r.status_code == 200 and r.headers["cache-control"] == "public, max-age=31536000, immutable"


@pytest.mark.anonymous
def test_a_missing_hashed_asset_is_a_404_that_is_never_cached(client):
    r = client.get("/assets/index-oldhash.js")
    assert r.status_code == 404 and r.headers["cache-control"] == "no-store"
    assert "<html>" not in r.text                                   # never the SPA page served as script


@pytest.mark.anonymous
def test_index_html_always_revalidates(client):
    for path in ("/", "/projects/p1/canvas"):
        r = client.get(path)
        assert r.status_code == 200 and r.headers["cache-control"] == "no-cache"


@pytest.mark.anonymous
def test_a_failed_asset_response_is_never_cached(monkeypatch):
    """A 503 (or any non-200) under /assets keeps no-store, whatever produced it."""
    import asyncio
    from starlette.requests import Request

    scope = {"type": "http", "method": "GET", "path": "/assets/index-abc123.js", "headers": [], "query_string": b""}

    async def failing(request):
        return Response("starting", status_code=503)
    out = asyncio.run(main._asset_cache_headers(Request(scope), failing))
    assert out.headers["cache-control"] == "no-store"
