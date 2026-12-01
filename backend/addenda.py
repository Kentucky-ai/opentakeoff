"""Addenda as records, and page-level sheet lineage (revisions P0).

An addendum / ASI / bulletin is a RECORD on the project — number, label, kind,
dates, description, the files it delivered — and each of its pages is matched,
BY SHEET NUMBER, to the live prior page it supersedes (sheet_index.match_pages).
Design: docs/design/REVISIONS_P0_ADDENDA.md.

Storage is ``project.json``, under two keys this module owns:

* ``addendum_records`` — [{id, number, label, kind, date, received,
  description, files, pages: [row], baseline, created_at, created_by}].
  ``pages`` holds one row per addendum page (sheet_index.match_pages's shape
  plus the estimator's decisions). The rows ARE the lineage: there is no
  second copy to drift. ``lineage()`` derives the per-page view.
* ``addenda`` (existing, free text) — the proposal's "Addenda Acknowledged"
  list. Recording an addendum appends its label there when no line already
  names it; the estimator's own lines are never rewritten.

Why project.json and not the canvas annotations doc: nothing on the canvas
writes lineage in P0, and the annotations doc is the one written by every open
tab's whole-document PUT. Keeping lineage out of it means a stale tab cannot
drop it, an addendum landing never bumps the canvas rev (no 409 churn for the
estimator's open tab), and the 8 MB annotations cap is not spent on it.

NOTHING HERE MOVES A QUANTITY. Shapes stay on the page they were drawn on; a
superseded page's ink keeps counting exactly as before. Re-trace, retirement
and the priced delta are P1-P3.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path

import kentucky_ai
import sheet_index

KINDS = ("addendum", "asi", "bulletin", "sketch", "revision", "other")
_KIND_LABEL = {"addendum": "Addendum", "asi": "ASI", "bulletin": "Bulletin",
               "sketch": "Sketch", "revision": "Revision", "other": "Document"}
LINKED = "linked"


class AddendumError(ValueError):
    """A request the records cannot honor; ``status`` is the HTTP code."""

    def __init__(self, msg: str, status: int = 400):
        super().__init__(msg)
        self.status = status


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def records(record: dict) -> list[dict]:
    return [a for a in (record.get("addendum_records") or []) if isinstance(a, dict)]


def _entries(record: dict) -> list[dict]:
    return [s for s in (record.get("source_files") or []) if isinstance(s, dict)]


def is_sheet_file(entry: dict) -> bool:
    """Plan paper: a PDF source that is not an attachment. Spec books stay out
    of the prior-page pool (their pages carry no sheet numbers and a 500-page
    book would be read for nothing) but may still BE an addendum's file."""
    return (entry.get("kind") != "attachment" and str(entry.get("name", "")).lower().endswith(".pdf"))


def owner_of(record: dict) -> dict[str, str]:
    """file name → id of the addendum record that delivered it."""
    out: dict[str, str] = {}
    for a in records(record):
        for f in a.get("files") or []:
            out[f] = a["id"]
    return out


def _bare_pages(project_dir: Path, entry: dict, reason: str) -> list[dict]:
    """A file's pages with no reading at all: the page number and size (file metadata, free). Without the Plan Indexer
    nothing reads a sheet number or a title off the drawing (AGENTS.md: free vs paid), so every page is one the
    estimator pairs by hand — the whole addendum flow works on these."""
    import sheet_image
    from modules.estimator_guide import pipeline
    name = entry["name"]
    path = Path(project_dir) / "source" / Path(name).name
    n = int(entry.get("pages") or 0) or max(0, int(pipeline._pdf_page_count(path, entry.get("sha256", "")) or 0))
    out = []
    for i in range(1, n + 1):
        key = sheet_index.sheet_key(name, i)
        try:
            w, h, _ = sheet_image.sheet_page_pt(Path(project_dir) / "source", key)
            pt = [w, h]
        except (FileNotFoundError, IndexError, ValueError):
            pt = None
        out.append({"page": i, "sheet_no": None, "title": None, "page_pt": pt, "read_by": "not_read", "unread_reason": reason,
                    "file": name, "sheet_id": key})
    return out


FREE_REASON = ("pair it by hand: pick the earlier sheet it replaces, or mark it a new sheet "
               "(the Plan Indexer pre-fills this from the sheet numbers)")


def file_pages(project_dir: Path, entry: dict) -> list[dict]:
    """The file's pages as match inputs: sheet id + the cached title-block read. With the Plan Indexer these carry the
    sheet number and title it read; without it (signed out, or the feature not added) they are bare pages, so recording
    an addendum, linking pages by hand, Compare and the carry all work for free."""
    name = entry["name"]
    out = []
    try:
        pages = sheet_index.index_file(project_dir, name, entry.get("sha256", ""))
    except kentucky_ai.PaidFeatureLocked:
        return _bare_pages(project_dir, entry, FREE_REASON)
    except kentucky_ai.PaidServiceError:
        # the addendum's titles come with the Plan Indexer's answer: index the set now, then read them
        import plan_index
        try:
            plan_index.build(Path(project_dir).name, Path(project_dir))
            pages = sheet_index.index_file(project_dir, name, entry.get("sha256", ""))
        except kentucky_ai.PaidFeatureLocked:
            return _bare_pages(project_dir, entry, FREE_REASON)
    for p in pages:
        out.append({**p, "file": name, "sheet_id": sheet_index.sheet_key(name, int(p["page"]))})
    return out


def _linked_rows(recs: list[dict]):
    for a in recs:
        for r in a.get("pages") or []:
            if r.get("status") == LINKED and r.get("revises"):
                yield a, r


def prior_pool(record: dict, project_dir: Path, addendum_id: str | None,
               files: list[str]) -> list[dict]:
    """The LIVE prior pages an addendum's pages may supersede: pages of plan
    files that are neither this addendum's own nor delivered by a LATER record,
    minus pages an EARLIER record already superseded (their successor is the
    live page — Addendum 2's A131 revises Addendum 1's A131, not the bid set's),
    minus files the CO-1 same-name link already superseded."""
    recs = records(record)
    idx = next((i for i, a in enumerate(recs) if a["id"] == addendum_id), len(recs))
    earlier, later = recs[:idx], recs[idx + 1:]
    excluded = set(files)
    for a in later:
        excluded.update(a.get("files") or [])
    superseded = {r["revises"] for _, r in _linked_rows(earlier)}
    pool: list[dict] = []
    order = [e["name"] for e in _entries(record)]
    owners = owner_of(record)
    own = [order.index(f) for f in files if f in order]
    after = max(own) if own else None
    for e in _entries(record):
        if not is_sheet_file(e) or e.get("kind") == "spec" or e["name"] in excluded or e.get("superseded_by"):
            continue
        # A plan file uploaded AFTER this addendum's own and not recorded yet is the NEXT addendum arriving, not a sheet
        # of the set this one revises: Addendum 2's A-102 would make Addendum 1's A-102 "ambiguous" (two prior pages)
        # and could be paired over by mistake. It joins the pool once it is recorded, in its own turn.
        if after is not None and owners.get(e["name"]) is None and order.index(e["name"]) > after:
            continue
        if not (project_dir / "source" / Path(e["name"]).name).exists():
            continue
        try:
            pages = file_pages(project_dir, e)
        except kentucky_ai.PaidFeatureLocked:
            pages = [{k: r[k] for k in ("sheet_id", "file", "page")} for r in _unread_rows(project_dir, [e])]   # link by hand
        pool.extend(p for p in pages if p["sheet_id"] not in superseded)
    return pool


def _decided(row: dict) -> bool:
    """A row a person (or an agent's explicit link) decided — rematching keeps it."""
    m = row.get("match") or {}
    return m.get("by") in ("manual", "agent") or bool(m.get("confirmed"))


def match_addendum(record: dict, project_dir: Path, addendum_id: str | None, files: list[str],
                   inked: set[str], prior_rows: list[dict] | None = None) -> list[dict]:
    """Rows for every page of ``files`` against the live pool. Rows that were
    DECIDED before (manual / agent / confirmed) survive a rematch verbatim."""
    by_name = {e["name"]: e for e in _entries(record)}
    keep = {r["sheet_id"]: r for r in (prior_rows or []) if _decided(r)}
    try:
        new_pages: list[dict] = []
        for f in files:
            e = by_name.get(f)
            if e is None or not (project_dir / "source" / Path(f).name).exists():
                continue
            new_pages.extend(file_pages(project_dir, e))
        pool = prior_pool(record, project_dir, addendum_id, files)
        rows = sheet_index.match_pages(new_pages, pool, inked=inked)
    except kentucky_ai.PaidFeatureLocked:
        # Recording an addendum is free; reading its sheet numbers is the Plan Indexer. Without it every page is
        # recorded unread for the estimator to link by hand (owner decision 2026-11-21: a signed-out revision flow
        # answered 402 and nothing was recorded).
        rows = _unread_rows(project_dir, [by_name[f] for f in files if f in by_name])
    return [keep.get(r["sheet_id"], r) for r in rows]


def _unread_rows(project_dir: Path, entries: list[dict]) -> list[dict]:
    """Every page of the files as an unread row (page count only: opening a PDF needs no reading)."""
    import pdfdoc
    rows = []
    for e in entries:
        path = project_dir / "source" / Path(e["name"]).name
        if not path.exists():
            continue
        with pdfdoc.open_pdf(str(path)) as doc:
            n = pdfdoc.page_count(doc)
        for page in range(1, n + 1):
            rows.append({"sheet_id": sheet_index.sheet_key(e["name"], page), "file": e["name"], "page": page,
                         "sheet_no": None, "title": None, "read_by": None, "rev_notes": [], "revises": None,
                         "confidence": None, "candidates": [], "match": None, "status": "unread",
                         "reason": "sheet numbers are read by the Plan Indexer — link this page to the sheet it revises by hand"})
    return rows


def summarize(rows: list[dict]) -> dict:
    out = {"pages": len(rows), "linked": 0, "confirmed": 0, "suggested": 0, "ambiguous": 0,
           "new": 0, "unread": 0, "document": 0, "unlinked": 0}
    for r in rows:
        st = r.get("status") or "unread"
        out[st] = out.get(st, 0) + 1
        if st == LINKED and (r.get("match") or {}).get("confirmed"):
            out["confirmed"] += 1
    return out


def default_label(record: dict, kind: str, number: str) -> str:
    return f"{_KIND_LABEL.get(kind, 'Addendum')} {number}".strip()


def next_number(record: dict, kind: str) -> str:
    n = sum(1 for a in records(record) if a.get("kind") == kind)
    return str(n + 1)


def new_id(record: dict, kind: str, number: str) -> str:
    base = f"{kind}-{re.sub(r'[^a-z0-9]+', '-', str(number).lower()).strip('-') or 'x'}"
    taken = {a["id"] for a in records(record)}
    rid, i = base, 2
    while rid in taken:
        rid, i = f"{base}-{i}", i + 1
    return rid


def acknowledge(record: dict, label: str) -> None:
    """Add the label to the proposal's "Addenda Acknowledged" lines unless a
    line already names it (case/spacing-insensitive). Never rewrites a line."""
    lines = [str(x) for x in (record.get("addenda") or []) if str(x).strip()]
    key = re.sub(r"\s+", " ", label).strip().lower()
    if key and not any(key in re.sub(r"\s+", " ", ln).strip().lower() for ln in lines):
        lines.append(label)
    record["addenda"] = lines


def validate_files(record: dict, files: list[str], addendum_id: str | None = None) -> list[str]:
    names = {e["name"]: e for e in _entries(record)}
    owners = owner_of(record)
    clean: list[str] = []
    for f in files:
        f = Path(str(f)).name
        e = names.get(f)
        if e is None:
            raise AddendumError(f"{f}: not a document on this project — upload it first", 404)
        if not is_sheet_file(e):
            raise AddendumError(f"{f}: attachments and non-PDF files cannot be addendum pages")
        if owners.get(f) and owners[f] != addendum_id:
            raise AddendumError(f"{f}: already recorded under {owners[f]}", 409)
        if f not in clean:
            clean.append(f)
    if not clean:
        raise AddendumError("name at least one uploaded plan file the addendum delivered")
    return clean


def lineage(record: dict) -> dict[str, dict]:
    """Per-page lineage, derived from the rows: every addendum page (with its
    status) and every prior page an addendum LINKED over (``superseded_by``).
    ``rev`` counts along the chain: bid set 1, first re-issue 2, …
    ``logical`` is the chain ROOT's sheet id — the key a quantity compare
    groups by so "A601 changed" never reads as "A601 removed, A601 added"."""
    out: dict[str, dict] = {}
    for a in records(record):
        for r in a.get("pages") or []:
            sid = r["sheet_id"]
            node = out.setdefault(sid, {})
            node.update({"sheet_no": r.get("sheet_no"), "title": r.get("title"),
                         "addendum_id": a["id"], "addendum_label": a.get("label"),
                         "status": r.get("status")})
            prev = r.get("revises") if r.get("status") == LINKED else None
            if prev:
                pnode = out.setdefault(prev, {})
                pnode.setdefault("rev", 1)
                pnode.setdefault("logical", prev)
                if not pnode.get("sheet_no"):
                    cand = next((c for c in r.get("candidates") or [] if c.get("sheet_id") == prev), {})
                    pnode["sheet_no"] = cand.get("sheet_no") or r.get("sheet_no")
                    pnode["title"] = cand.get("title")
                pnode["superseded_by"] = sid
                pnode["superseded_in"] = a["id"]
                m = r.get("match") or {}
                node.update({"revises": prev, "rev": int(pnode.get("rev") or 1) + 1,
                             "logical": pnode.get("logical") or prev,
                             "match_by": m.get("by"), "confidence": m.get("confidence"),
                             "confirmed": bool(m.get("confirmed"))})
            else:
                node.setdefault("rev", 1)
                node.setdefault("logical", sid)
    return out


def find_row(record: dict, sheet_id: str) -> tuple[dict, dict]:
    for a in records(record):
        for r in a.get("pages") or []:
            if r.get("sheet_id") == sheet_id:
                return a, r
    raise AddendumError(f"{sheet_id}: not a page of any recorded addendum", 404)


def apply_link(record: dict, project_dir: Path, sheet_id: str, *, revises: str | None,
               unlink: bool, confirm: bool, actor: str, is_agent: bool, mark_new: bool = False, void: bool = False) -> dict:
    """The estimator's (or an agent's) decision on one addendum page.

    * ``revises`` set — link this page over that prior page (manual). The target
      must be a LIVE prior page for this addendum (same pool the matcher used)
      and must not already be superseded by another page.
    * ``unlink`` — this page supersedes nothing (kept on rematch).
    * ``mark_new`` — this page is a sheet the earlier set did not have (kept on rematch).
    * ``confirm`` alone — confirm the existing link.

    Humans' links and confirmations land ``confirmed: True``. An agent's link
    lands ``confirmed: False`` and an agent cannot confirm — the scale-gate
    pattern: the agent proposes, a person says yes."""
    a, row = find_row(record, sheet_id)
    stamp = {"actor": actor, "ts": now()}
    if mark_new:
        row.update({"status": "new", "revises": None, "confidence": None,
                    "match": {"by": "agent" if is_agent else "manual", "confirmed": not is_agent, **stamp},
                    "reason": f"marked a new sheet by {actor}"})
        return row
    if unlink:
        row.update({"status": "unlinked", "revises": None, "confidence": None,
                    "match": {"by": "agent" if is_agent else "manual", "confirmed": not is_agent, **stamp},
                    "reason": f"unlinked by {actor}"})
        return row
    if revises:
        pool = {p["sheet_id"]: p for p in prior_pool(record, project_dir, a["id"], a.get("files") or [])}
        target = pool.get(revises)
        if target is None:
            raise AddendumError(f"{revises}: not a live prior page this addendum can supersede", 404)
        for other_a, other in _linked_rows(records(record)):
            if other.get("revises") == revises and other is not row:
                raise AddendumError(f"{revises} is already superseded by {other['sheet_id']} "
                                    f"({other_a.get('label')}) — unlink that page first", 409)
        if void and is_agent:
            raise AddendumError("an agent cannot void a sheet — a person decides that", 403)
        row["voided"] = bool(void)      # this page is a VOID / DELETED notice: the sheet it replaces stops counting
        row.update({"status": LINKED, "revises": revises, "confidence": 1.0,
                    "match": {"by": "agent" if is_agent else "manual", "confidence": 1.0,
                              "confirmed": not is_agent, **stamp},
                    "reason": f"linked by {actor}" + (" — voids the earlier sheet" if void else "")})
        if not any(c.get("sheet_id") == revises for c in row.get("candidates") or []):
            row.setdefault("candidates", []).insert(0, {"sheet_id": revises, "sheet_no": target.get("sheet_no"),
                                                         "title": target.get("title")})
        return row
    if confirm:
        if is_agent:
            raise AddendumError("an agent cannot confirm a sheet link — a person confirms it in the canvas", 403)
        if row.get("status") == "suggested" and row.get("candidates"):
            # one-click accept of the lone suggestion
            return apply_link(record, project_dir, sheet_id, revises=row["candidates"][0]["sheet_id"],
                              unlink=False, confirm=False, actor=actor, is_agent=False)
        if row.get("status") != LINKED:
            raise AddendumError(f"{sheet_id} has no link to confirm (status {row.get('status')})", 409)
        m = row.setdefault("match", {})
        m.update({"confirmed": True, "confirmed_by": actor, "confirmed_at": stamp["ts"]})
        return row
    raise AddendumError("say what to do: revises=<sheet id>, unlink, or confirm")
