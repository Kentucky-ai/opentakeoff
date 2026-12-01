"""Response serialization without the per-value Python walk.

An endpoint with no response model hands its return value to FastAPI's ``jsonable_encoder``, which rebuilds every
dict and list in Python on the event loop before ``json.dumps`` runs. For the plan index's schedule tables (tens of MB
of cells, each with a cited box) that took seconds, and with one worker every other request waited behind it. A value
made only of str-keyed dicts, lists and JSON scalars encodes to itself, so it is passed through unchanged; anything
else (models, datetimes, sets, enums, non-str or "_sa…" keys …) still goes through ``jsonable_encoder``.
"""
from typing import Any

import fastapi.routing
from fastapi.encoders import jsonable_encoder


def _plain(value: Any) -> bool:
    kind = type(value)
    if kind is dict:
        for key, item in value.items():
            if type(key) is not str or key.startswith("_sa"):   # the encoder drops "_sa…" keys
                return False
            t = type(item)
            if t is str or t is int or t is float or t is bool or item is None:
                continue
            if not _plain(item):
                return False
        return True
    if kind is list:
        for item in value:
            t = type(item)
            if t is str or t is int or t is float or t is bool or item is None:
                continue
            if not _plain(item):
                return False
        return True
    return kind is str or kind is int or kind is float or kind is bool or value is None


def encode(obj: Any, *args: Any, **kwargs: Any) -> Any:
    if not args and not kwargs:
        try:
            if _plain(obj):
                return obj
        except RecursionError:   # a very deep value: the encoder decides, as before
            pass
    return jsonable_encoder(obj, *args, **kwargs)


def install() -> None:
    """Route FastAPI's response encoding through ``encode`` (idempotent)."""
    fastapi.routing.jsonable_encoder = encode


class BrowserGZip:
    """Starlette's GZipMiddleware for browser requests only. Agents, the MCP server and server-to-server callers get
    the uncompressed bytes they always did (some relay a response's headers onto its decoded body)."""

    def __init__(self, app, **options):
        from starlette.middleware.gzip import GZipMiddleware
        self.app = app
        self.gzip = GZipMiddleware(app, **options)

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            agent = next((v for k, v in scope.get("headers", ()) if k == b"user-agent"), b"")
            if b"mozilla/" in agent.lower():
                return await self.gzip(scope, receive, send)
        return await self.app(scope, receive, send)
