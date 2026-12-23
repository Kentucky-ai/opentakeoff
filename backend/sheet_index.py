"""Page-level sheet identity: which drawing is this page, read off its title block.

Revisions P0 (docs/design/REVISIONS_P0_ADDENDA.md). An addendum arrives under a
new file name — one became ``…-ADD1-DRAWINGS-2026-09-11.pdf`` against the
``…Div9.pdf`` it re-issues, another became three "Common Space" PDFs against a
permit set — so the CO-1 file-name link (main._link_revision) linked neither.
What survives a rename is the SHEET NUMBER printed in the title block. This
module reads it server-side, per page, and matches addendum pages to the pages
they supersede by that number.

Two halves, both deterministic, no model call:

* READ — the sheet numbers and titles come from the Plan Indexer's result
  (drawings.sheet_index, stored per content hash); nothing here reads a title
  block. A set that was not indexed raises NotIndexed.

* MATCH — ``match_pages`` pairs each addendum page with the live prior pages
  carrying the same normalized sheet number. A wrong link is worse than no
  link (a confident wrong delta later), so: exactly one candidate AND
  corroboration (same page size or overlapping sheet title) auto-links, every
  auto-link starts ``confirmed: False`` (the scale-gate pattern), a lone
  candidate without corroboration is only SUGGESTED, and duplicate numbers on
  either side are AMBIGUOUS — listed with their candidates, never linked.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

# Bump when the reader's output can change for the same bytes — old cache
# entries are then simply ignored (the file name carries the version).
READER_VERSION = 3  # 3: a north arrow label is never a title
PDFIUM_READER_VERSION = 6  # source spacing/advances/clips; 6: a north arrow label is never a title, titles stack

_STOP = {"THE", "AND", "OF", "FOR", "TO", "A", "AN", "IN", "ON", "AT", "WITH", "SHEET", "TITLE", "PLAN", "PLANS"}


def full_sheet_no(number, file: str) -> str:
    """The drawing number the file name carries, when what was read is only the project code that starts it ("ABC01" on
    ABC01-E-R-104-0, which made every drawing of a project a revision of the others). Else the number as read.
    frontend/src/lib/sheetNames.js fullSheetNumber is the canvas copy."""
    num = str(number or "").strip()
    if not num or re.search(r"[-_\s.]", num):
        return num
    m = re.match(rf"({re.escape(num)}(?:-[A-Z]{{1,3}}){{2,}}-\d{{2,4}}(?:-[A-Z0-9]{{1,2}})?)(?![A-Z0-9])", str(file or ""), re.I)
    return m.group(1).upper() if m else num


def norm_sheet_no(s: str | None) -> str:
    """Identity of a sheet number: case, spaces, dashes and underscores fold
    (A-101 == A101 == a 101); the DOT stays — A1.01 and A101 are different
    sheets on sets that use both styles."""
    return re.sub(r"[\s\-_]", "", (s or "").upper())


def sheet_key(name: str, page: int) -> str:
    """The canvas sheet key (frontend/src/lib/sheets.js): bare name for page 1,
    ``name#N`` for later pages. Shapes pin to this key."""
    return name if page <= 1 else f"{name}#{page}"


# ── READ ─────────────────────────────────────────────────────────────────────

def _cache_path(project_dir: Path, sha: str) -> Path:
    from pdfdoc import engine_name
    # Shadow serves legacy facts; each candidate engine gets separate persisted
    # reads so switching or rolling back never mixes derived text silently.
    engine = engine_name()
    suffix = '.pdfium' if engine == 'pdfium' else ''
    version = PDFIUM_READER_VERSION if engine == 'pdfium' else READER_VERSION
    return project_dir / "sheet_index" / f"{sha}.v{version}{suffix}.json"


def cached_index(project_dir: Path, sha: str) -> list[dict] | None:
    import plan_reading
    plan_reading.require()   # reading results are the Plan Indexer (plan_reading.py)
    if not sha or not re.fullmatch(r"[0-9a-f]{16,64}", sha):
        return None
    p = _cache_path(project_dir, sha)
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return None


def _with_indexed_numbers(project_dir: Path, sha: str, pages: list[dict]) -> list[dict]:
    """The plan-set index (plan_index.py) reads sheet numbers with the canvas's
    reader — building-prefixed numbers (607-M-402), labelled ones (SHEET NO.,
    DWG #), title blocks turned a quarter — where this reader returns nothing or
    an equipment tag. Where the index has read a page, its number wins; the
    title and revision notes stay this reader's."""
    try:
        import plan_index
        nums = plan_index.sheet_numbers(project_dir, sha)
    except Exception:   # noqa: BLE001 — the index is an improvement, never a dependency
        return pages
    if not nums:
        return pages
    out = []
    for p in pages:
        n = nums.get(int(p.get("page") or 0))
        if n and norm_sheet_no(n) != norm_sheet_no(p.get("sheet_no")):
            p = {**p, "sheet_no": n, "read_by": "plan_index"}
        out.append(p)
    return out


def index_file(project_dir: Path, name: str, sha: str, workers: int | None = None, nice: int = 0) -> list[dict]:
    """The per-page identity of one source file (sheet number, title, page size, revision notes), as the Plan
    Indexer's result stored it (drawings.sheet_index) or an earlier project kept it for the same bytes. Sheet numbers
    the plan-set index read take precedence (_with_indexed_numbers). Raises NotIndexed when the set was not indexed:
    nothing reads the title blocks here."""
    import plan_reading
    plan_reading.require()   # reading results are the Plan Indexer (plan_reading.py)
    import index_cache
    hit = cached_index(project_dir, sha)
    if hit is None and sha and re.fullmatch(r"[0-9a-f]{16,64}", sha) \
            and index_cache.recall(sha, name, _cache_path(project_dir, sha)):   # an earlier project's read of these bytes
        hit = cached_index(project_dir, sha)
    if hit is not None:
        return _with_indexed_numbers(project_dir, sha, hit)
    import served_reading
    raise served_reading.NotIndexed(f"The sheet titles of {Path(name).name} are not indexed yet: index the set with "
                                    "the Plan Indexer.")


# ── MATCH ────────────────────────────────────────────────────────────────────

AUTO_LINK_ABOVE = 0.9
# 11 × 17 in, the largest page a narrative / spec section comes on
_DOCUMENT_MAX_PT = 17 * 72 + 1
_NARRATIVE_MAX_PT = 14 * 72 + 1      # legal and smaller: a page nothing read is the narrative only up to this size


def _title_tokens(t: str | None) -> set[str]:
    return {w for w in re.findall(r"[A-Z]{2,}", (t or "").upper()) if w not in _STOP}


def _size_relation(a, b) -> str:
    """'same' within 1 %, 'different' past 10 % (or orientation swapped), else 'close'."""
    if not a or not b:
        return "unknown"
    (aw, ah), (bw, bh) = a, b
    if min(aw, ah, bw, bh) <= 0:
        return "unknown"
    dw, dh = abs(aw - bw) / max(aw, bw), abs(ah - bh) / max(ah, bh)
    if dw <= 0.01 and dh <= 0.01:
        return "same"
    if dw > 0.10 or dh > 0.10:
        return "different"
    return "close"


def score_pair(new: dict, old: dict) -> tuple[float, list[str]]:
    """Confidence that ``new`` re-issues ``old`` GIVEN their sheet numbers
    already agree. Starts at the auto-link bar (0.90 text/text, 0.80 when
    either number came from a file name) and needs corroboration to clear it."""
    why: list[str] = [f"sheet number {new.get('sheet_no')} = {old.get('sheet_no')}"]
    conf = 0.90
    if "filename" in (new.get("read_by"), old.get("read_by")):
        conf = 0.80
        why.append("number read from a file name, not the title block")
    rel = _size_relation(new.get("page_pt"), old.get("page_pt"))
    if rel == "same":
        conf += 0.05
        why.append("same page size")
    elif rel == "different":
        conf -= 0.10
        why.append("page size differs")
    ta, tb = _title_tokens(new.get("title")), _title_tokens(old.get("title"))
    if ta and tb:
        j = len(ta & tb) / len(ta | tb)
        if j >= 0.5:
            conf += 0.04
            why.append("sheet titles agree")
        elif j == 0:
            conf -= 0.10
            why.append("sheet titles share no words")
    return round(max(0.0, min(0.99, conf)), 2), why


def _cand(p: dict, score: float | None = None) -> dict:
    c = {"sheet_id": p["sheet_id"], "sheet_no": p.get("sheet_no"), "title": p.get("title")}
    if score is not None:
        c["confidence"] = score
    return c


def _renumber_twin(p: dict, pool: list[dict], new_count: dict) -> dict | None:
    def words(t) -> list[str]:   # digits count: LEVEL 1 FLOOR PLAN and LEVEL 2 FLOOR PLAN are two sheets
        return re.findall(r"[A-Z0-9]+", (t or "").upper())
    ta = words(p.get("title"))
    if len([w for w in ta if w.isalpha() and w not in _STOP]) < 2:
        return None
    twins = [c for c in pool if words(c.get("title")) == ta and _size_relation(p.get("page_pt"), c.get("page_pt")) == "same"
             and norm_sheet_no(c.get("sheet_no")) and not new_count.get(norm_sheet_no(c.get("sheet_no")))]
    return twins[0] if len(twins) == 1 else None


def match_pages(new_pages: list[dict], pool: list[dict], *, inked: set[str] | frozenset = frozenset()) -> list[dict]:
    """Pair addendum pages with the live prior pages they supersede.

    ``new_pages`` / ``pool``: [{sheet_id, file, page, sheet_no, title, page_pt,
    read_by}]. ``inked``: prior sheet ids carrying shapes/markups (they sort
    first among equal candidates — that is the page an estimator means).
    Returns one row per new page, in order, with ``status``:

    * ``linked``    — one candidate, corroborated (confidence > 0.90); starts
                      ``confirmed: False``.
    * ``suggested`` — one candidate, not corroborated; offered, not linked.
    * ``ambiguous`` — several prior pages carry the number, or several
                      addendum pages do; candidates listed, nothing linked.
    * ``new``       — no prior page carries the number.
    * ``unread``    — no sheet number could be read off a drawing-size page.
    * ``document``  — an 11×17-or-smaller page with no sheet number: the
                      addendum's narrative or a spec section, not a sheet.
    """
    by_no: dict[str, list[dict]] = {}
    for p in pool:
        n = norm_sheet_no(p.get("sheet_no"))
        if n:
            by_no.setdefault(n, []).append(p)
    # earlier drawing pages nobody read a number off (a scanned bid sheet): a page whose number no earlier page carries
    # may still replace one of them, so it is not "new" by itself (verify-a, H03 replay: a scanned bid A1.1 revised by
    # the vector Addendum 2 had A2.1, E1.1 and A2.2 marked new with no question)
    unnumbered = [c for c in pool if not norm_sheet_no(c.get("sheet_no"))
                  and not (0 < max(c.get("page_pt") or [0, 0]) <= _DOCUMENT_MAX_PT)]
    new_count: dict[str, int] = {}
    for p in new_pages:
        n = norm_sheet_no(p.get("sheet_no"))
        if n:
            new_count[n] = new_count.get(n, 0) + 1

    rows: list[dict] = []
    for p in new_pages:
        row = {"sheet_id": p["sheet_id"], "file": p.get("file"), "page": p.get("page"),
               "sheet_no": p.get("sheet_no"), "title": p.get("title"), "read_by": p.get("read_by"),
               "rev_notes": p.get("rev_notes") or [], "revises": None, "confidence": None,
               "candidates": [], "match": None}
        n = norm_sheet_no(p.get("sheet_no"))
        # nothing read this page (no Plan Indexer): the person pairs it. A letter / legal page is still the narrative
        # (its size is file metadata, read free; electrical trade check); an 11x17 page may be a drawing printed small
        # and waits for its link (painting trade check: a revised finish plan was hidden as a "document page")
        small = 0 < max(p.get("page_pt") or [0, 0]) <= _NARRATIVE_MAX_PT
        if not n and p.get("unread_reason") and not small:
            row["status"] = "unread"
            row["reason"] = p["unread_reason"]
            rows.append(row)
            continue
        if not n:
            pt = p.get("page_pt") or [0, 0]
            if p.get("read_by") == "not_read" and not small:
                # nothing read the title block (no Plan Indexer): its size says nothing about what it is, and an
                # 11×17 drawing hidden as "document" could not be linked by hand (trade check 2026-11-21)
                row["status"] = "unread"
                row["reason"] = "sheet numbers are read by the Plan Indexer — link this page by hand"
            elif pt and 0 < max(pt) <= _DOCUMENT_MAX_PT:
                # a letter / ledger page with no sheet number is the addendum's
                # NARRATIVE (or a spec section), not a drawing — nothing to supersede
                row["status"] = "document"
                row["reason"] = "document page (11×17 or smaller) with no sheet number — narrative or spec text"
            else:
                row["status"] = "unread"
                row["reason"] = ("scanned page — no text layer to read a sheet number from; link it by hand"
                                 if (p.get("image_frac") or 0) >= 0.5 or not p.get("has_text", True)
                                 else "no sheet number readable in the title block (drawn as linework?) — link it by hand")
            rows.append(row)
            continue
        cands = by_no.get(n, [])
        scored = sorted(((score_pair(p, c), c) for c in cands),
                        key=lambda t: (-t[0][0], 0 if t[1]["sheet_id"] in inked else 1, t[1]["sheet_id"]))
        row["candidates"] = [_cand(c, s[0]) for s, c in scored]
        if new_count.get(n, 0) > 1:
            row["status"] = "ambiguous"
            row["reason"] = f"{new_count[n]} pages of this addendum carry sheet number {p.get('sheet_no')}"
        elif not cands:
            row["status"] = "new"
            row["reason"] = f"no prior sheet numbered {p.get('sheet_no')}"
            # A renumbered sheet (A-201 re-issued as A-201A) has no prior page of its number, and "new" would leave the
            # old sheet's takeoff on a page nobody re-issued. When exactly one prior page of the same size has the
            # same title, and no page of this addendum carries THAT page's number (it was not re-issued under its own),
            # OFFER it: a suggestion, never a link — the estimator says yes or marks the page new.
            twin = _renumber_twin(p, pool, new_count)
            if twin is not None:
                row["status"] = "suggested"
                row["candidates"] = [_cand(twin, None)]
                row["reason"] = (f"no prior sheet numbered {p.get('sheet_no')}, but {twin.get('sheet_no')} has the same title "
                                 f"and size — if it was renumbered, accept it; otherwise mark this a new sheet")
            elif unnumbered:
                row["status"] = "unread"
                row["reason"] = (f"no earlier sheet numbered {p.get('sheet_no')}, but {len(unnumbered)} earlier "
                                 f"page{'s have' if len(unnumbered) != 1 else ' has'} no number read (a scan?) — pick the one "
                                 f"it replaces, or mark it a new sheet")
        elif len(cands) > 1:
            row["status"] = "ambiguous"
            row["reason"] = f"{len(cands)} prior pages carry sheet number {p.get('sheet_no')} — pick one"
        else:
            (conf, why), c = scored[0]
            row["confidence"] = conf
            row["reason"] = "; ".join(why)
            if conf > AUTO_LINK_ABOVE:
                row["status"] = "linked"
                row["revises"] = c["sheet_id"]
                row["match"] = {"by": "sheet_no", "confidence": conf, "confirmed": False}
            else:
                row["status"] = "suggested"
        rows.append(row)
    return rows
