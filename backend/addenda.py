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


FREE_READ_BY = "open_source_reader"
FREE_UNREAD_REASON = ("no sheet number found in its title block on this computer — pair it by hand: pick the earlier "
                      "sheet it replaces, or mark it a new sheet")
FREE_MATCH_BY = "sheet_number (open-source reader)"


def free_pages(project_dir: Path, entry: dict) -> list[dict]:
    """A file's pages without the Plan Indexer: page number and size (file metadata) and the sheet number the free
    open-source reader reads off the title block (sheet_identity, AGENTS.md: sheet numbers are free; revisions plan 1.1,
    B02). A page whose number it could not read waits to be paired by hand, as before. Titles stay the Plan Indexer's."""
    import sheet_identity
    got = sheet_identity.file_numbers(Path(project_dir), entry, read=True)
    pages = _bare_pages(project_dir, entry, FREE_UNREAD_REASON)
    for p in pages:
        no = got.get(int(p["page"]))
        if no:
            p.update({"sheet_no": no, "read_by": FREE_READ_BY})
            p.pop("unread_reason", None)
    return pages


def file_pages(project_dir: Path, entry: dict) -> list[dict]:
    """The file's pages as match inputs: sheet id + the cached title-block read. With the Plan Indexer these carry the
    sheet number and title it read; without it (signed out, or the feature not added) they carry the sheet number the
    free open-source reader read (free_pages), so recording an addendum, pairing pages, Compare and the carry all work
    for free. The free path never asks the Plan Indexer (plan_reading.allowed only reads the account's grant)."""
    import plan_reading
    name = entry["name"]
    out = []
    if not plan_reading.allowed():
        return free_pages(project_dir, entry)
    try:
        pages = sheet_index.index_file(project_dir, name, entry.get("sha256", ""))
    except kentucky_ai.PaidFeatureLocked:
        return free_pages(project_dir, entry)
    except kentucky_ai.PaidServiceError:
        # the addendum's titles come with the Plan Indexer's answer: index the set now, then read them
        import plan_index
        try:
            plan_index.build(Path(project_dir).name, Path(project_dir))
            pages = sheet_index.index_file(project_dir, name, entry.get("sha256", ""))
        except kentucky_ai.PaidFeatureLocked:
            return free_pages(project_dir, entry)
    for p in pages:
        out.append({**p, "file": name, "sheet_id": sheet_index.sheet_key(name, int(p["page"]))})
    return out


def _linked_rows(recs: list[dict]):
    for a in recs:
        for r in a.get("pages") or []:
            if r.get("status") == LINKED and r.get("revises"):
                yield a, r


def _num_key(n) -> tuple:
    m = re.match(r"\s*(\d+)", str(n or ""))
    return (int(m.group(1)) if m else 10**9, str(n or ""))


def issue_key(a: dict) -> tuple:
    """Where a record sits in the issue sequence: its issue date (else received, else when it was recorded), then its
    number, then when it was recorded. A record deleted and recorded again goes back to its place (B09), not last."""
    when = str(a.get("date") or a.get("received") or str(a.get("created_at") or "")[:10])
    return (when, _num_key(a.get("number")), str(a.get("created_at") or ""))


def ordered(record: dict) -> list[dict]:
    """The records in issue order (issue_key); ties keep the order they were recorded in."""
    return sorted(records(record), key=issue_key)


def _staged(entry: dict) -> bool:
    return bool(entry.get("staged"))


def document_pages(record: dict) -> set[str]:
    """Pages a record classed as a document (its narrative, an ASI form, a spec section): never a sheet to replace (B47)."""
    return {r["sheet_id"] for a in records(record) for r in a.get("pages") or [] if r.get("status") == "document"}


def dependents(record: dict, sheet_ids) -> list[tuple[dict, dict]]:
    """(record, row) for every LINKED row of any record that replaces one of ``sheet_ids``: what a later issue built on."""
    want = set(sheet_ids)
    return [(a, r) for a, r in _linked_rows(records(record)) if r.get("revises") in want]


def _sheet_name(record: dict, sheet_id: str) -> str:
    for a in records(record):
        for r in a.get("pages") or []:
            if r.get("sheet_id") == sheet_id and r.get("sheet_no"):
                return str(r["sheet_no"])
            for c in r.get("candidates") or []:
                if isinstance(c, dict) and c.get("sheet_id") == sheet_id and c.get("sheet_no"):
                    return str(c["sheet_no"])
    file, _, page = sheet_id.partition("#")
    return f"{Path(file).stem} p.{page or 1}"


def dependent_message(record: dict, sheet_id: str, a: dict, row: dict) -> str:
    """"Addendum 2 replaces this A2.1 — undo that pairing first" (B51 wording: sheet numbers and the button's name)."""
    return (f"{a.get('label') or a.get('id')} replaces this {_sheet_name(record, sheet_id)} — "
            f"undo that pairing in {a.get('label') or a.get('id')} first")


def prior_pool(record: dict, project_dir: Path, addendum_id: str | None,
               files: list[str], probe: dict | None = None) -> list[dict]:
    """The LIVE prior pages an addendum's pages may supersede: pages of plan
    files that are neither this addendum's own nor delivered by a LATER record,
    minus pages an EARLIER record already superseded (their successor is the
    live page — Addendum 2's A131 revises Addendum 1's A131, not the bid set's),
    minus files the CO-1 same-name link already superseded. Earlier and later
    are the ISSUE order (issue_key), not the order the records were made in (B09).
    Document pages (a narrative, an ASI form) and files waiting to be recorded
    are never targets (B47, B25)."""
    recs = ordered(record)
    idx = next((i for i, a in enumerate(recs) if a["id"] == addendum_id), None)
    if idx is None:
        # a record being made: it sits where its issue date puts it (an Addendum 1 recorded again after Addendum 2)
        key = issue_key({"created_at": now(), **(probe or {})})
        idx = sum(1 for a in recs if issue_key(a) <= key) if probe else len(recs)
    earlier, later = recs[:idx], recs[idx + 1:]
    excluded = set(files)
    for a in later:
        excluded.update(a.get("files") or [])
    superseded = {r["revises"] for _, r in _linked_rows(earlier)}
    docs = document_pages(record)
    pool: list[dict] = []
    order = [e["name"] for e in _entries(record)]
    owners = owner_of(record)
    own = [order.index(f) for f in files if f in order]
    after = max(own) if own else None
    for e in _entries(record):
        if not is_sheet_file(e) or e.get("kind") == "spec" or e["name"] in excluded or e.get("superseded_by") or _staged(e):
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
        pool.extend(p for p in pages if p["sheet_id"] not in superseded and p["sheet_id"] not in docs and not _narrative(p))
    return pool


def _narrative(p: dict) -> bool:
    """A letter / legal page with no sheet number: a narrative or form, not a drawing (sheet_index's rule)."""
    pt = p.get("page_pt") or [0, 0]
    return not p.get("sheet_no") and 0 < max(pt) <= sheet_index._NARRATIVE_MAX_PT


def _decided(row: dict) -> bool:
    """A row a person (or an agent's explicit link) decided — rematching keeps it."""
    m = row.get("match") or {}
    return m.get("by") in ("manual", "agent") or bool(m.get("confirmed"))


def match_addendum(record: dict, project_dir: Path, addendum_id: str | None, files: list[str],
                   inked: set[str], prior_rows: list[dict] | None = None, probe: dict | None = None) -> list[dict]:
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
        pool = prior_pool(record, project_dir, addendum_id, files, probe)
        rows = sheet_index.match_pages(new_pages, pool, inked=inked)
    except kentucky_ai.PaidFeatureLocked:
        # Recording an addendum is free; reading its sheet numbers is the Plan Indexer. Without it every page is
        # recorded unread for the estimator to link by hand (owner decision 2026-11-21: a signed-out revision flow
        # answered 402 and nothing was recorded).
        rows = _unread_rows(project_dir, [by_name[f] for f in files if f in by_name])
    rows = [_free_suggestion(r) for r in rows]
    return [keep.get(r["sheet_id"], r) for r in rows]


def _free_suggestion(row: dict) -> dict:
    """A pair the free reader's numbers make is OFFERED, never linked: equal printed numbers are a strong hint, but the
    free read has no title or revision table to corroborate it, so a person confirms (plan 1.1). One click accepts it
    (confirm on a suggested row, or "Confirm N suggested pairs")."""
    if row.get("read_by") != FREE_READ_BY:
        return row
    if row.get("status") == LINKED and (row.get("match") or {}).get("by") == "sheet_no":
        conf = (row.get("match") or {}).get("confidence")
        row = {**row, "status": "suggested", "revises": None,
               "match": {"by": FREE_MATCH_BY, "confidence": conf, "confirmed": False},
               "reason": f"{row.get('reason') or ''} — read by the free open-source reader: confirm the pair".lstrip(" —")}
    elif row.get("status") == "suggested":
        row = {**row, "match": {"by": FREE_MATCH_BY, "confidence": row.get("confidence"), "confirmed": False}}
    return row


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


def base_files(record: dict) -> set[str]:
    """The project's base set: the plan files it was started with (stamped ``set: "base"`` when they were uploaded into
    a project with no plan yet). A project from before the stamp: its first plan file. Never an addendum's file (B25)."""
    plans = [e for e in _entries(record) if is_sheet_file(e) and e.get("kind") != "spec"]
    stamped = {e["name"] for e in plans if e.get("set") == "base"}
    if stamped or any("set" in e for e in plans):
        return stamped
    owners = owner_of(record)
    first = next((e["name"] for e in plans if not owners.get(e["name"]) and not _staged(e)), None)
    return {first} if first else set()


def validate_files(record: dict, files: list[str], addendum_id: str | None = None, *, allow_none: bool = False) -> list[str]:
    names = {e["name"]: e for e in _entries(record)}
    owners = owner_of(record)
    base = base_files(record)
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
        if f in base and not (addendum_id and owners.get(f) == addendum_id):
            raise AddendumError(f"{f} is the project's bid set, not a file an addendum delivered", 422)
        if f not in clean:
            clean.append(f)
    if not clean and not allow_none:
        raise AddendumError("name at least one uploaded plan file the addendum delivered")
    return clean


def lineage(record: dict) -> dict[str, dict]:
    """Per-page lineage, derived from the rows: every addendum page (with its
    status) and every prior page an addendum LINKED over (``superseded_by``).
    ``rev`` counts along the chain: bid set 1, first re-issue 2, …
    ``logical`` is the chain ROOT's sheet id — the key a quantity compare
    groups by so "A601 changed" never reads as "A601 removed, A601 added"."""
    out: dict[str, dict] = {}
    for a in ordered(record):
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
    if (mark_new or unlink or revises) and row.get("status") == LINKED:
        # a later record pairs over this page: undoing (or moving) this pairing would leave two current sheets and the
        # later issue's chain broken — refused, as Delete record is (B10)
        for other_a, other in dependents(record, [sheet_id]):
            if other is not row:
                raise AddendumError(dependent_message(record, sheet_id, other_a, other), 409)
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
            # one-click accept of the lone suggestion: a person's confirmed pair that keeps how it was found ("suggested
            # by sheet number, confirmed", not "paired by hand"; verify-a H01 replay)
            found_by = (row.get("match") or {}).get("by")
            out = apply_link(record, project_dir, sheet_id, revises=row["candidates"][0]["sheet_id"],
                             unlink=False, confirm=False, actor=actor, is_agent=False)
            if found_by and found_by not in ("manual", "agent"):
                out["match"]["by"] = found_by
                out["reason"] = f"suggested by sheet number, confirmed by {actor}"
            return out
        if row.get("status") != LINKED:
            raise AddendumError(f"{sheet_id} has no link to confirm (status {row.get('status')})", 409)
        m = row.setdefault("match", {})
        m.update({"confirmed": True, "confirmed_by": actor, "confirmed_at": stamp["ts"]})
        return row
    raise AddendumError("say what to do: revises=<sheet id>, unlink, or confirm")
