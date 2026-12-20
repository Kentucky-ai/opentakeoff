"""What this workspace's setup looks like, in one call: ``GET /api/app/context``.

The company setup checklist and its progress, the company's trades (as catalog ids, primary first) and units, its name and whether it
has a logo, whether a card is on file with Kentucky AI and the Plan Indexer's free allowance and page price, the projects a first takeoff
can use, and whether the caller may change company setup. Read by the setup guide (compiled in, or the module the platform serves:
app_modules_api.py), which needs all of it at once to know where a person is. Nothing here is sent anywhere.
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Request

from config import VERSION
from deps import current_user, is_real_manager, require_auth

log = logging.getLogger(__name__)
router = APIRouter(dependencies=[Depends(require_auth)])



def _plan_pages(project: dict) -> int:
    """Drawing pages uploaded to a project, counted the way the takeoff canvas lists sheets (main.canvas_sheets): every named
    PDF source file but an attachment, legacy string entries included, its page count or one when not counted yet. A file named "...spec..."
    is still a sheet there, so it is here. Imported takeoff files are not canvas sheets and are not counted.
    The record keeps no sheet count of its own, so without this every project read as empty: the setup guide could not
    tell a job with plans from one made with none (it then walked people into scale and measure on an empty canvas)."""
    n = 0
    for f in project.get("source_files") or []:
        if isinstance(f, dict):
            if f.get("kind") == "attachment":
                continue
            name, pages = f.get("name"), f.get("pages")
        else:
            name, pages = f, None
        if not name or not str(name).lower().endswith(".pdf"):
            continue  # the canvas lists only named PDFs
        try:
            n += max(int(pages or 1), 1)
        except (TypeError, ValueError):
            n += 1
    return n

def _signed_in() -> bool:
    try:
        import ka_account

        return bool(ka_account.signed_in())
    except Exception:  # noqa: BLE001
        return False


def facts(request: Request) -> dict:
    user = current_user(request)
    import company_setup
    import settings as app_settings
    import trade_catalog

    admin = bool(is_real_manager(request))
    s = app_settings.get_settings() if hasattr(app_settings, "get_settings") else {}
    setup = company_setup.view()
    try:
        import ka_account

        card = ka_account.card_on_file()
        bill = ka_account.billing() or {}
    except Exception:  # noqa: BLE001
        card, bill = None, {}
    projects = []
    try:
        import store

        for p in store.list_projects()[:50]:
            pid = p.get("id")
            if not pid or pid == "demo-tour" or p.get("archived") or p.get("sample") or store.untouched_blank_start(p):
                continue
            projects.append({"id": pid, "name": p.get("name") or pid, "sheets": p.get("sheet_count") or p.get("sheets") or _plan_pages(p)})
    except Exception as e:  # noqa: BLE001
        log.info("app context: projects not listed: %s", e)
    # the company's trades as catalog ids ("Drywall & framing" -> "drywall"), primary first
    # (a primary trade no longer among the company's trades does not lead: trade_catalog.company_primary)
    primary = trade_catalog.company_primary(s.get("primary_trade"), s.get("trades_in_scope") or [])
    trade_ids = trade_catalog.company_trade_ids(([primary] if primary else []) + list(s.get("trades_in_scope") or []))
    indexer = bill.get("indexer") or {}
    free_pages = ka_account.free_pages_of(bill) if bill else None
    return {
        "app": VERSION, "admin": admin, "user": {"name": (user or {}).get("name") or ""},
        "signed_in": _signed_in(),
        "checklist": setup.get("checklist", []), "progress": setup.get("progress", {}), "open": setup.get("open", []),
        "trades": list(s.get("trades_in_scope") or []), "primary_trade": primary,
        "trade_ids": trade_ids, "trade_label": trade_catalog.label_for(trade_ids[0]) if trade_ids else "",
        "units": s.get("units_system") or "imperial", "company": s.get("company_name") or "", "logo": bool(s.get("company_logo")),
        "card_on_file": card, "free_pages": free_pages,
        "free_pages_left": free_pages,   # the platform's guide state, when it says, wins (setup_guide.guide_state)
        "page_price": indexer.get("drawing_page_usd") or "0.05", "projects": projects,
    }


@router.get("/api/app/context")
def app_context(request: Request) -> dict:
    return facts(request)
