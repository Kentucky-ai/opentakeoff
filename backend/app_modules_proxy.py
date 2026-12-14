"""The API of a module the Kentucky AI platform serves (app_modules_api.py), relayed to the platform: ``/api/<module>/<route>``.

A platform module runs in the page and calls this app's own server like the rest of the page does (``/api/...``, the app's sign-in), so
it never needs the platform's token or a Content-Security-Policy host of its own. For the routes in ``ROUTES`` this file forwards the
call, unread, to the platform's ``/api/ka/app/<module>/<route>/`` with the Kentucky AI sign-in the app already has
(``kentucky_ai.call``), and hands back the platform's answer: JSON as JSON, a file as the file. It knows nothing about any module but its
route names; what a module says and does is the platform's.

A build that compiles a module in (its own router for the same paths) does not register this one (main.py). Signed out of Kentucky AI,
or the platform unreachable: 401 / 503 with ``{"code", "message"}``, which the module handles.
"""
from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, Response

from deps import current_user, require_auth

ROUTES = {"guide": {"GET": ("flow", "state", "practice-set"), "POST": ("turn", "events")}}
FEATURE = "app_modules"                  # kentucky_ai.FREE_SERVICES: free to every signed-in account, never metered
MAX_BODY = 256 * 1024
_QUERY = re.compile(r"^[A-Za-z0-9_\-.=&%]{0,200}$")
_PASS_TYPES = ("application/json", "application/pdf")


def _forward(module: str, route: str, method: str, request: Request, body: bytes | None):
    import kentucky_ai

    query = request.url.query
    if not _QUERY.match(query or ""):
        raise HTTPException(status_code=400, detail={"code": "bad_query", "message": "Bad query."})
    path = f"/app/{module}/{route}/" + (f"?{query}" if query else "")
    try:
        r = kentucky_ai.call(FEATURE, method, path, content=body, gate=False, timeout=60.0,
                             headers={"Content-Type": "application/json"} if body is not None else None,
                             passthrough=tuple(range(400, 500)))
    except kentucky_ai.PaidFeatureLocked as e:
        raise HTTPException(status_code=401, detail={"code": "signed_out" if not getattr(e, "signed_in", True) else "refused",
                                                     "message": "Sign in to Kentucky AI first."}) from None
    except Exception:  # noqa: BLE001 - offline, a platform error
        raise HTTPException(status_code=503, detail={"code": "offline", "message": "Kentucky AI can't be reached right now."}) from None
    kind = (r.headers.get("content-type") or "").split(";", 1)[0].strip().lower()
    if kind not in _PASS_TYPES:
        raise HTTPException(status_code=502, detail={"code": "unusable", "message": "Kentucky AI sent an answer this app can't use."})
    if kind == "application/json":
        try:
            body = r.json()
        except Exception:  # noqa: BLE001
            raise HTTPException(status_code=502, detail={"code": "unusable", "message": "Kentucky AI sent an answer this app can't use."}) from None
        if r.status_code >= 400:
            # the platform's error envelope {"error": {code, message}} in this app's ({"detail": {code, message}}, what api.js reads)
            err = body.get("error") if isinstance(body, dict) and isinstance(body.get("error"), dict) else {}
            body = {"detail": {"code": str(err.get("code") or "refused")[:64], "message": str(err.get("message") or "")[:500]}}
        return JSONResponse(body, status_code=r.status_code, headers={"Cache-Control": "no-store"})
    headers = {"Cache-Control": "no-store"}
    if r.headers.get("content-disposition"):
        headers["Content-Disposition"] = r.headers["content-disposition"]
    return Response(r.content, status_code=r.status_code, media_type=kind, headers=headers)


def router_for(module: str) -> APIRouter:
    """The relay for one module's routes (``ROUTES[module]``)."""
    routes = ROUTES[module]
    router = APIRouter(dependencies=[Depends(require_auth)])

    @router.get(f"/api/{module}/{{route}}")
    def relay_get(route: str, request: Request):
        current_user(request)
        if route not in routes.get("GET", ()):
            raise HTTPException(status_code=404, detail="Not found.")
        return _forward(module, route, "GET", request, None)

    @router.post(f"/api/{module}/{{route}}")
    async def relay_post(route: str, request: Request):
        current_user(request)
        if route not in routes.get("POST", ()):
            raise HTTPException(status_code=404, detail="Not found.")
        body = await request.body()
        if len(body) > MAX_BODY:
            raise HTTPException(status_code=413, detail={"code": "too_large", "message": "Too large."})
        from starlette.concurrency import run_in_threadpool
        return await run_in_threadpool(_forward, module, route, "POST", request, body or b"{}")

    return router
