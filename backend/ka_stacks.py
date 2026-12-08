"""Featured stacks: a named bundle of Marketplace items (a hosted model plus extensions) the Marketplace tab's Stack Shelf offers
with one click ("Balanced": DeepSeek V4.1 Flash Fast + the Plan Indexer).

The catalogue is the platform's, so a new or changed stack appears with no app update. The platform's contract (Kentucky AI
``WEB_PLAN.md`` section 12) is ``GET /api/ka/app/stacks/`` ->

    {"job": {...}, "billing": {"card_on_file": bool, "problem": str|None, "href": str}, "nothing_added": bool,
     "stacks": [{"key", "name", "badge", "featured", "tagline", "best_for",
                 "items": [{"kind": "llm", "slug", "name", ...} | {"kind": "extension", "key", "name", ...,
                            "drawing_page_usd", "spec_page_usd", "min_job_usd"}, with "added", "price_label", "href"],
                 "missing": [...], "complete": bool, "all_added": bool, "also": [...],
                 "can_add"?: bool, "typical_job": {"usd", "estimate", "label", "parts": [{"kind", "name", "questions" |
                 "drawing_pages", "spec_pages", "usd"}]}, "landing": {"href", "label"}}], "can_add": bool}

and ``POST /api/ka/app/stacks/<key>/add/`` (idempotent) -> ``{added, stack, billing}``. ``can_add`` (top level; also read per stack if the platform sends it) is false for a person who may look but not add (a member): the
shelf disables Add. ``typical_job.parts`` is structured (the old ``what`` text is gone and is not read). Fields only ever get added,
never renamed. Fallback slugs: a model item's ``slug`` is whatever the platform resolved (it may be a listed fallback of the one
asked for), so the app matches items by what the platform sends, not by a fixed slug.
Until the platform answers, one built-in Balanced stack is offered (``source: "builtin"``). Everything from the platform is
cleaned here: bounded plain text, slugs for ids, links only to the platform. This module is pure (no network);
ka_account_api.py fetches and calls ``normalize``.
"""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from typing import Callable

_SLUG = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,95}")
MAX_STACKS = 6
MAX_ITEMS = 6

# The Indexer's own prices, used only when the platform's item does not carry them (cents).
INDEXER_DEFAULT = {"drawing_page_usd": "0.05", "spec_page_usd": "0.03", "min_job_usd": "2.00"}

# What an item turns on in the app, by id (the app words them; the platform does not send this).
UNLOCKS = {"plan-indexer": ["schedules", "find_doors", "search"], "teams": ["shared_projects"]}
MODEL_UNLOCKS = ["assistant"]

BUILTIN = {"stacks": [{
    "key": "balanced", "name": "Balanced", "badge": "Recommended", "featured": True,
    "tagline": "Fast answers at a fair price. The one most estimators start with.",
    "items": [{"kind": "llm", "slug": "deepseek-v4-1-flash-1017-fast", "name": "DeepSeek V4.1 Flash 1017 Fast", "added": False},
              {"kind": "extension", "key": "plan-indexer", "name": "Plan Indexer", "added": False, **INDEXER_DEFAULT}],
    "complete": True, "all_added": False,
}]}


def _text(value, limit: int) -> str:
    s = value if isinstance(value, str) else ""
    s = re.sub(r"<[^>]*>", "", s)          # no markup: the app renders these as plain text
    return re.sub(r"\s+", " ", s).strip()[:limit]


def _usd(value, default: str = "") -> str:
    """A dollar amount as the platform sends it ("0.05", "4.36"), re-written plainly; "" (or ``default``) when it is not one."""
    try:
        d = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return default
    if not d.is_finite() or d < 0 or d > Decimal("100000"):
        return default
    return f"{d.quantize(Decimal('0.01')) if d == d.quantize(Decimal('0.01')) else d.normalize():f}"


def _int(value) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 10_000_000 else None


def _parts(job: dict) -> list[dict]:
    """``typical_job.parts``: ``{kind, name, usd, questions | drawing_pages, spec_pages}``, the breakdown behind the job price."""
    out = []
    for raw in (job.get("parts") or [])[:MAX_ITEMS] if isinstance(job.get("parts"), list) else []:
        if not isinstance(raw, dict):
            continue
        part = {"kind": raw.get("kind") if raw.get("kind") in ("llm", "indexer") else "other", "name": _text(raw.get("name"), 80), "usd": _usd(raw.get("usd"))}
        for k in ("questions", "drawing_pages", "spec_pages"):
            if _int(raw.get(k)) is not None:
                part[k] = raw[k]
        if part["name"] and part["usd"]:
            out.append(part)
    return out


def _item(raw, page_path: Callable[[dict], str | None]) -> dict | None:
    if not isinstance(raw, dict):
        return None
    ident = raw.get("slug") if raw.get("kind") in ("llm", "chat", "model") else raw.get("key")
    ident = ident if isinstance(ident, str) else raw.get("id") if isinstance(raw.get("id"), str) else ""
    if not _SLUG.fullmatch(ident or ""):
        return None
    kind = "model" if raw.get("kind") in ("llm", "chat", "model") else "extension"
    out = {"id": ident, "kind": kind, "name": _text(raw.get("name"), 80) or ident, "provider": _text(raw.get("provider_name"), 60),
           "origin": _text(raw.get("origin"), 40), "price_label": _text(raw.get("price_label"), 120), "added": raw.get("added") is True}
    if kind == "extension" and ident == "plan-indexer":
        for k, v in INDEXER_DEFAULT.items():
            out[k] = _usd(raw.get(k), v)
    page = page_path({"page_url": raw.get("href")})
    if page:
        out["path"] = page
    return out


def unlocks_of(items: list[dict]) -> list[str]:
    """What turning the stack on gives the person, as ids the app words (assistant, schedules, find_doors, search, ...)."""
    out: list[str] = []
    for i in items:
        for u in (MODEL_UNLOCKS if i["kind"] == "model" else UNLOCKS.get(i["id"], [])):
            if u not in out:
                out.append(u)
    return out


def normalize(payload, page_path: Callable[[dict], str | None]) -> dict:
    """The platform's answer as what the shelf shows: ``{stacks, billing, job}``. Stacks keep the platform's order (ops-edited),
    the recommended one first if the platform did not already put it there. A malformed row is dropped, never fatal; a stack the
    platform marks not ``complete`` (an item not on sale) is dropped, since it must not be offered."""
    rows = payload.get("stacks") if isinstance(payload, dict) else None
    out: list[dict] = []
    seen: set[str] = set()
    for raw in rows if isinstance(rows, list) else []:
        if not isinstance(raw, dict) or not isinstance(raw.get("key"), str) or not _SLUG.fullmatch(raw["key"]) or raw["key"] in seen:
            continue
        if raw.get("complete") is False:
            continue
        items = [i for i in (_item(x, page_path) for x in (raw.get("items") or [])[:MAX_ITEMS]) if i]
        if not items:
            continue
        seen.add(raw["key"])
        job = raw.get("typical_job") if isinstance(raw.get("typical_job"), dict) else {}
        landing = raw.get("landing") if isinstance(raw.get("landing"), dict) else {}
        out.append({"key": raw["key"], "name": _text(raw.get("name"), 60) or raw["key"], "tagline": _text(raw.get("tagline"), 200),
                    "best_for": _text(raw.get("best_for"), 200), "badge": _text(raw.get("badge"), 24),
                    "featured": raw.get("featured") is True, "also": [t for t in (_text(x, 30) for x in (raw.get("also") or [])[:4]) if t],
                    "items": items, "unlocks": unlocks_of(items),
                    "job_usd": _usd(job.get("usd")), "job_label": _text(job.get("label"), 60), "job_estimate": job.get("estimate") is not False, "job_parts": _parts(job),
                    "can_add": raw["can_add"] if isinstance(raw.get("can_add"), bool) else None,
                    "landing_label": _text(landing.get("label"), 60),
                    "all_added": raw.get("all_added") is True or all(i["added"] for i in items)})
        if len(out) >= MAX_STACKS:
            break
    out.sort(key=lambda s: not s["featured"])      # stable: the recommended one first, the rest in the platform's order
    can_add = payload.get("can_add") if isinstance(payload, dict) and isinstance(payload.get("can_add"), bool) else None
    return {"stacks": out, "billing": billing_of(payload), "job": job_of(payload), "can_add": can_add}


# Marketplace items offered only in a hosted workspace (hosted_workspace.py): Teams is kept for hosted workspaces, not
# sold to the app on someone's own computer (owner 2026-12-04).
HOSTED_ONLY = frozenset({"teams"})


def offered(stacks: list[dict], hosted: bool) -> list[dict]:
    """The stacks this app may offer: outside a hosted workspace a stack that carries a hosted-only item (Teams) is left
    out whole, so one Add never buys something the app does not show."""
    if hosted:
        return stacks
    return [s for s in stacks if not any(i.get("id") in HOSTED_ONLY for i in s.get("items") or [])]


def billing_of(payload) -> dict | None:
    b = payload.get("billing") if isinstance(payload, dict) else None
    if not isinstance(b, dict) or not isinstance(b.get("card_on_file"), bool):
        return None                                  # unknown: the add is tried and the platform answers
    out = {"card_on_file": b["card_on_file"], "problem": _text(b.get("problem"), 200)}
    # the company's free pages (None once used; owner 2026-12-03: "first 50 pages should be free"), and whether this person adds
    # the card or asks the owner. ``pages`` is the count a newer platform sends; an older one sends only usd / drawing_pages.
    free = b.get("first_set_free")
    count = lambda v: v if isinstance(v, int) and not isinstance(v, bool) and v > 0 else None  # noqa: E731
    if isinstance(free, dict) and (_usd(free.get("usd")) or count(free.get("pages"))):
        out["first_set_free"] = {"usd": _usd(free.get("usd")), "drawing_pages": count(free.get("drawing_pages"))}
        if count(free.get("pages")):
            out["first_set_free"]["pages"] = count(free.get("pages"))
    # the company's free drawing-model sheets ({granted, used, left}, one time per company; absent on an older platform)
    models = b.get("first_model_sheets")
    if isinstance(models, dict):
        nonneg = lambda v: v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None  # noqa: E731
        granted, used, left = nonneg(models.get("granted")), nonneg(models.get("used")), nonneg(models.get("left"))
        if granted is not None and left is not None:
            out["first_model_sheets"] = {"granted": granted, "used": used if used is not None else max(0, granted - left), "left": left}
    if isinstance(b.get("can_add"), bool):
        out["can_add"] = b["can_add"]
        out["owner_name"] = _text(b.get("owner_name"), 80)
    return out


def indexer_prices(payload) -> dict:
    """The Plan Indexer's prices out of the platform's catalogue (its item, in any stack), else its built-in prices
    (INDEXER_DEFAULT): ``{drawing_page_usd, spec_page_usd, min_job_usd}`` as plain dollar strings."""
    for raw in (payload.get("stacks") if isinstance(payload, dict) and isinstance(payload.get("stacks"), list) else [])[:MAX_STACKS]:
        for item in (raw.get("items") if isinstance(raw, dict) and isinstance(raw.get("items"), list) else [])[:MAX_ITEMS]:
            if isinstance(item, dict) and item.get("kind") not in ("llm", "chat", "model") and item.get("key") == "plan-indexer":
                return {k: _usd(item.get(k), v) for k, v in INDEXER_DEFAULT.items()}
    return dict(INDEXER_DEFAULT)


def indexer_quote(pages: int, prices: dict | None = None) -> dict:
    """What indexing ``pages`` drawing pages costs: pages x the drawing-page price, never under the minimum per upload.
    ``{pages, usd, drawing_page_usd, min_job_usd, minimum}`` (``minimum``: the minimum is what is charged)."""
    p = {**INDEXER_DEFAULT, **(prices or {})}
    pages = max(0, int(pages or 0))
    try:
        per, low = Decimal(p["drawing_page_usd"]), Decimal(p["min_job_usd"])
    except (InvalidOperation, ValueError):
        per, low = Decimal(INDEXER_DEFAULT["drawing_page_usd"]), Decimal(INDEXER_DEFAULT["min_job_usd"])
    raw = per * pages
    usd = max(raw, low)
    return {"pages": pages, "usd": f"{usd.quantize(Decimal('0.01')):f}", "drawing_page_usd": p["drawing_page_usd"],
            "spec_page_usd": p["spec_page_usd"], "min_job_usd": p["min_job_usd"], "minimum": raw < low}


def job_of(payload) -> dict | None:
    j = payload.get("job") if isinstance(payload, dict) else None
    if not isinstance(j, dict):
        return None
    out = {k: j[k] for k in ("drawing_pages", "spec_pages") if isinstance(j.get(k), int) and not isinstance(j.get(k), bool)}
    out["label"] = _text(j.get("label"), 60)
    return out


def mark_active(stacks: list[dict], have: set[str]) -> list[dict]:
    """``active``: every item of the stack is on the company's account. The platform's own ``added`` flags are the answer when it
    sent them; the app's view of the company's rows (models and extensions it can use) covers the built-in fallback."""
    return [{**s, "active": s["all_added"] or all(i["id"] in have for i in s["items"])} for s in stacks]
