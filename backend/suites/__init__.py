"""Project suite choices, with company-wide defaults for trade-specific features.

The core (area / linear / count takeoff, schedule reader, RFIs, estimate, exports) is trade-neutral.
A trade's features live in a suite that any editable project can open or close.
Company switches provide the default; explicit project choices take precedence.
Flooring remains on by default for existing company and package configurations.

Storage is one small file in the company's own workspace (``company_suites.json``), read at call time
like the other workspace files (tests patch ``config.WORKSPACE_DIR``). Nothing is stored until an
admin changes it, so "nothing stored" and "never configured" both mean the defaults.

    suites.enabled() -> set[str]      the suites that are on
    suites.is_on("flooring") -> bool
    suites.set_enabled({"flooring"})  admin write (thread-safe, atomic replace)
    Depends(suites.require_suite("flooring"))   route gate: 409 {"code": "suite_off", ...}
"""
from __future__ import annotations
import durable

import json
import os
import threading
from pathlib import Path

from fastapi import HTTPException, Request

import config

KNOWN: dict[str, dict[str, str]] = {
    "flooring": {
        "label": "Flooring",
        "description": "Flooring takeoff tools: rolls and seams, tile layout, stairs, base and transitions, finish-schedule conditions.",
    },
    "plumbing": {
        "label": "Plumbing",
        "description": "Plumbing fixture counts from the fixture schedule, checked against its QTY column, one pencil count marker per tag on the plans.",
    },
    "electrical": {
        "label": "Electrical",
        "description": "Legend devices counted on every electrical plan, panel schedules and circuits, branch wire and conduit LF, and tagged light fixtures from the light fixture schedule.",
    },
    "doors_windows": {
        "label": "Doors & Windows",
        "description": "Doors per type and size from the door schedule matched to the door tags on the plans, frames and hardware sets where scheduled, and windows per type from the window schedule.",
    },
    "drywall": {
        "label": "Drywall",
        "description": "Assisted estimator-authored walls, explicit openings, board and insulation quantities. Automatic extraction and framing counts are unavailable.",
    },
    "roofing": {
        "label": "Roofing",
        "description": "Roof accessories from the roof planes and typed edges: sloped area and squares, true rake/hip/valley LF, drip edge, starter, ridge cap, underlayment, ice & water.",
    },
    "siding": {
        "label": "Siding",
        "description": "Net wall area and squares from the elevations, J/trim around openings, starter, corners and lap pieces.",
    },
    "soffit_fascia": {
        "label": "Soffit & fascia",
        "description": "Soffit area from eave and rake LF times the stated depth, fascia and wall receiver LF, attic intake vent area.",
    },
    "insulation": {
        "label": "Insulation",
        "description": "Wall batts (LF x height), roof and deck board (sloped area), spray foam (area x thickness), each with R-value and thickness on the line, order quantities with waste.",
    },
    "glazing": {
        "label": "Glazing & storefront",
        "description": "Storefront and curtain wall frames: lites, daylight opening size, glass SF, mullion LF and perimeter sealant.",
    },
    "acoustical_ceilings": {
        "label": "Acoustical ceilings",
        "description": "Lay-in grid from the ACT areas: tiles from a 2x2 or 2x4 module, main runners, cross tees, hanger wires and wall angle.",
    },
}
# Plumbing, Electrical and Doors & Windows ship ON like Flooring (owner 2026-10-18: "we need those"): a suite adds tools
# and guidance only to a project that ticks its package (is_available), so a company switch that is on changes nothing
# for a project that never asks for the trade. Drywall stays off: its extraction is unsupported.
# The exterior and specialty suites (2026-11-20) ship ON for the same reason: each reaches only a project with its trade.
DEFAULT_ON: frozenset[str] = frozenset({"flooring", "plumbing", "electrical", "doors_windows", "roofing", "siding",
                                        "soffit_fascia", "glazing", "acoustical_ceilings", "insulation"})
# Plumbing and Electrical are part of General takeoff, not standalone suites (owner 2026-10-18: "merge electrical and
# plumbing into general takeoff suite so they arent standalone any more not until we have them super developed"). They
# are always on and never listed or switched as company suites. Since 2026-10-31 (owner: "we shouldn't show them
# anything they didn't select") they are available only to a project with their own package, or with General when the
# company bids that trade (general_reaches), like every suite; a picked Plumbing or Electrical trade gets its own
# package and label. A project's closed_suites still wins.
FOLDED_INTO_GENERAL: frozenset[str] = frozenset({"plumbing", "electrical"})

_lock = threading.Lock()


def _path() -> Path:
    return Path(config.WORKSPACE_DIR) / "company_suites.json"


def enabled() -> set[str]:
    """Suites that are on. Unreadable or absent file = the defaults; unknown names are ignored."""
    try:
        d = json.loads(_path().read_text())
        on = d.get("on")
        if isinstance(on, list):
            return {n for n in on if n in KNOWN} | FOLDED_INTO_GENERAL
    except (OSError, ValueError, AttributeError):
        pass
    return set(DEFAULT_ON)


def is_on(name: str) -> bool:
    return name in enabled()


def is_available(name: str, project_id: str | None = None) -> bool:
    """Project choices override company defaults; saved work remains readable.

    A suite is available when the company has it on and ANY of the project's enabled work packages uses it, whichever
    package is active (live 2026-10-18, Multi-Trade: General active, Flooring enabled, derive_base refused and left out
    of the tool list). What a condition or candidate is booked to is still decided per condition, not here."""
    if name not in KNOWN:
        return False
    if project_id:
        import store
        from project_scope import suite_packages
        record = store.get_project(project_id)
        if record is not None:
            if name in record.get("closed_suites", []):
                return False
            if name in record.get("opened_suites", []):
                return True
            general = any(p.get("id") == "general" or p.get("trade") == "general" for p in suite_packages(record, None))
            return bool(is_on(name) and (suite_packages(record, name) or catch_all(record)
                                         or (general and general_reaches(name))))
    return is_on(name)


CATCH_ALL_TRADES = frozenset({"everything", "all trades", "all"})


def catch_all(record) -> bool:
    """The project picked a catch-all trade ("Everything"): it reaches every suite the company has on (live 2026-11-07,
    team workspace: an Everything project never got derive_base, so the base had to be asked for three times)."""
    from project_scope import projection
    return any(str(p.get("trade") or "").strip().lower() in CATCH_ALL_TRADES for p in projection(record)["work_packages"])


def company_bids(name: str) -> bool:
    """The company picked a trade this suite carries in company setup / Settings ("Trades you bid")."""
    from project_scope import company_trades
    import trade_catalog
    return name in trade_catalog.suites_for(company_trades() or [])


def general_reaches(name: str) -> bool:
    """General takeoff reaches a suite's tools only for a trade the company bids. Owner 2026-10-21: "the general suite
    should have access to all the tools and models" — of the company's own trades; owner 2026-10-31: "we shouldn't show
    them anything they didn't select. Why do we show them flooring at all if they didn't select flooring? This is for
    all trades". So a roofer's General project has no flooring, plumbing or electrical tools, and a company that never
    picked its trades has general measurement only. A trade's own package (or an opened suite) still turns it on."""
    return is_on(name) and company_bids(name)


def require_available(name: str, project_id: str | None = None):
    if not is_available(name, project_id):
        if not is_on(name):
            raise off_error(name)
        raise HTTPException(409, {"code": "suite_not_selected", "suite": name,
            "message": f"Add a {KNOWN.get(name, {}).get('label', name)} work package to this project for this workflow."})


def set_enabled(names) -> set[str]:
    """Replace the enabled set. Unknown suite names raise ValueError (the route answers 400)."""
    names = set(names)
    bad = sorted(names - set(KNOWN))
    if bad:
        raise ValueError(f"unknown suite: {', '.join(bad)}")
    p = _path()
    with _lock:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(f"{p.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps({"on": sorted(names)}, indent=2))
        durable.replace(tmp, p)
    return names


def listing() -> list[dict]:
    on = enabled()
    return [{"name": n, "label": m["label"], "description": m["description"], "on": n in on} for n, m in KNOWN.items()
            if n not in FOLDED_INTO_GENERAL]


def off_error(name: str) -> HTTPException:
    label = KNOWN.get(name, {}).get("label", name)
    return HTTPException(status_code=409, detail={
        "code": "suite_off", "suite": name,
        "message": f"The {label} suite is off for this company."})


def require_suite(name: str):
    """FastAPI dependency factory: ``Depends(require_suite("flooring"))`` on a suite-only route."""
    def _gate(request: Request = None) -> None:
        require_available(name, request.path_params.get("project_id") if request else None)
    return _gate
