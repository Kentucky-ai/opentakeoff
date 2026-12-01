"""Estimator profile (.otprofile) routes (otprofile.py): export the company library as a profile, preview what a profile
would add, and import it (merge only).

    GET  /api/library/otprofile                 the company library as an opentakeoff.profile.v1 file (any signed-in seat)
    POST /api/library/otprofile/preview         {profile, trade?}  what an import would create / update / skip
    POST /api/library/otprofile/import          {profile, trade?, materials?}  write it: conditions by an estimator or
                                                                   manager; assemblies and new cost items by a company admin.
                                                                   materials: {row key: {item_id} | {create: {...}} | {skip}};
                                                                   409 names the material rows still to decide
"""
from __future__ import annotations

import json
import re

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response

import company_library as lib
import otprofile
from condition_library_api import _writer
from deps import require_auth
from library_api import _can_edit

router = APIRouter()


def _plan(body: dict) -> dict:
    try:
        profile = otprofile.parse_profile((body or {}).get("profile"))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return otprofile.plan_import(profile, str((body or {}).get("trade") or "flooring"))


def _summary(plan: dict) -> dict:
    return {"name": plan["name"],
            "conditions": [{"tag": r["entry"]["tag"], "trade": r["entry"]["trade"], "measure_kind": r["entry"]["measure_kind"],
                            "action": r["action"], "materials": r["materials"]} for r in plan["conditions"]],
            "materials": plan["materials"],
            "assemblies": [{"name": r["body"]["name"], "components": len(r["body"]["components"]), "action": r["action"],
                            "items_dropped": r["items_dropped"]} for r in plan["assemblies"]],
            "skipped": plan["skipped"], "not_mapped": plan["not_mapped"]}


@router.get("/api/library/otprofile")
def export_profile(request: Request, name: str = "", _: None = Depends(require_auth)) -> Response:
    profile = otprofile.build_profile(name.strip()[:120])
    stem = re.sub(r"[^A-Za-z0-9._-]+", "-", name.strip() or "company-library").strip("-")[:80] or "company-library"
    return Response(json.dumps(profile, indent=1), media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="{stem}.otprofile"'})


@router.post("/api/library/otprofile/preview")
def preview_profile(body: dict, request: Request, _: None = Depends(require_auth)) -> dict:
    out = _summary(_plan(body))
    out["can_import_assemblies"] = out["can_create_items"] = _can_edit(request)
    return out


@router.post("/api/library/otprofile/import")
def import_profile(body: dict, request: Request) -> dict:
    user = _writer(request)
    plan = _plan(body)
    try:
        counts = otprofile.apply_import(plan, by=user.get("name", ""), assemblies_allowed=_can_edit(request),
                                        materials=(body or {}).get("materials"), can_create_items=_can_edit(request))
    except lib.LibraryError as exc:
        raise HTTPException(exc.status, exc.message) from exc
    return {**_summary(plan), "applied": counts}
