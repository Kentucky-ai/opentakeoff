"""Addendum ITEMS: what one addendum says, item by item (revisions plan 1.6 and 4.1).

A real addendum is a list of items ("ITEM 1 - SHEET A2.1: REVISED", "Section 088000 - GLAZING: ADD Article 2.3(A)(7)",
"The bid date moves to 12/18", "Q: … A: …"). Two of the four public addenda read for the research had no drawings at
all, so a record is its items as much as its files. This module is the ONE definition of an item, shared by the
record (addenda.py, the identity package's 1.6) and the paid narrative reader (addendum_ai.py, 4.1):

    {"id": "i1", "kind": "drawing|spec_section|bid_form|qa|date_change|general",
     "sheets": ["A2.1"], "spec_sections": ["08 80 00"], "text": "…", "priced": false, "impacts_takeoff": false,
     "source": "person|regex|ai", "verb": "add|delete|revise|replace|clarify|"(optional), "page": "file.pdf#2"(optional)}

and the FREE extractor: a regex over the addendum's own page text (free page text: os_reading / the PDF's text
layer) that SUGGESTS the sheet numbers and six-digit MasterFormat sections it names. Suggestions are never facts:
the person ticks them (1.6's multi-selects), and the paid reader's items are checked against the same text
(``grounded``) so no item can name a sheet number or a section the addendum does not print.

Pure: no I/O, no network, no Plan Indexer. Tested by tests/test_addendum_items.py.
"""
from __future__ import annotations

import re
from typing import Iterable

KINDS = ("drawing", "spec_section", "bid_form", "qa", "date_change", "general")
SOURCES = ("person", "regex", "ai")
VERBS = ("add", "delete", "revise", "replace", "clarify", "")
MAX_TEXT = 4000
MAX_ITEMS = 200
MAX_LIST = 60

# Sheet numbers as title blocks print them: a discipline designator (one or two letters, the US National CAD Standard's
# list plus the common local ones), an optional dash/space/dot, then a number that may carry a dot ("A2.1", "A1.01",
# "A-111", "AE-201", "E1.1", "S101", "FP-2", "A2.01a"). The letters must stand alone (not the tail of a word) and the
# number must not run on into another number or a decimal.
_DISCIPLINES = ("A|AD|AE|AF|AS|AI|ID|I|S|SD|M|MD|MP|MH|E|ED|EP|EL|P|PD|FP|FA|F|C|CD|CS|L|LS|G|GI|T|TN|Q|R|H|D|X|O|V|W|Z")
_SHEET = re.compile(
    r"(?<![A-Za-z0-9.\-/])(?P<d>(?:" + _DISCIPLINES + r"))(?P<sep>[-\s.]?)(?P<n>\d{1,3}(?:\.\d{1,3})?)(?P<s>[A-Za-z]?)"
    r"(?![A-Za-z0-9]|\.\d|\(|/\d)")
# words that make a "letter + number" something other than a sheet: a gridline (column A-3), a room (ROOM A101 is
# usually a room tag), a note or detail callout (NOTE 3, DETAIL A1), an article (2.3(A)(7)), a time ("A 3")
_NOT_SHEET_BEFORE = re.compile(r"(?:GRID(?:LINE)?S?|COLUMN|COL\.?|ROOM|RM\.?|NOTE|KEYNOTE|DETAIL|DET\.?|ARTICLE|PARAGRAPH|"
                               r"PARA\.?|TYPE|DOOR|WINDOW|WALL|FIXTURE|ITEM|PANEL|CIRCUIT|UNIT|LEVEL|PHASE|ALTERNATE|ALT\.?)\s*$", re.I)
_SHEET_WORD = re.compile(r"\b(?:SHEETS?|DRAWINGS?|DWGS?\.?|PLANS?|ELEVATIONS?|SECTIONS?|DETAILS?|SCHEDULES?)\b[^.\n]{0,40}$", re.I)
# MasterFormat (2004+) sections: six digits, division 00-49, printed "08 80 00", "088000", "08 8000", "08-80-00", or with a
# Level-4 suffix "09 29 00.13". A bare six-digit number counts only beside the word SECTION / SPEC (it may be a job or zip
# number otherwise); the spaced form is distinctive enough on its own.
_SECTION_SPACED = re.compile(r"(?<![\d.\-/])(?P<a>[0-4]\d)[ \-](?P<b>\d{2})[ \-](?P<c>\d{2})(?P<x>\.\d{2})?(?![\d/]|\.\d)")
_SECTION_BARE = re.compile(r"(?<![\d.\-/])(?P<a>[0-4]\d)(?P<b>\d{2})\s?(?P<c>\d{2})(?P<x>\.\d{2})?(?![\d/]|\.\d)")
_SECTION_WORD = re.compile(r"\b(?:SECTIONS?|SPEC(?:IFICATION)?S?|§)\s*(?:NO\.?|NUMBER|#)?\s*$", re.I)

_DATE_WORDS = re.compile(r"\b(?:BID\s+(?:DATE|DUE|OPENING|TIME)|DUE\s+DATE|PROPOSALS?\s+(?:ARE\s+)?DUE|(?:PRE-?BID|PRE-?PROPOSAL)\s+"
                         r"(?:MEETING|CONFERENCE)|QUESTIONS?\s+(?:ARE\s+)?DUE|RFI\s+DEADLINE|DEADLINE)\b", re.I)
_QA_WORDS = re.compile(r"(?:^|\n|\s)(?:Q(?:UESTION)?\s*(?:NO\.?\s*)?\d*\s*:|ANSWER\s*\d*\s*:|RESPONSE\s*:)|\bQUESTIONS?\s+AND\s+ANSWERS?\b|"
                       r"\bPRE-?BID\s+QUESTIONS?\b|\bRFI\s*(?:NO\.?|#)?\s*\d+", re.I)
_BID_FORM_WORDS = re.compile(r"\b(?:BID\s+FORM|PROPOSAL\s+FORM|FORM\s+OF\s+(?:BID|PROPOSAL)|BID\s+SCHEDULE|UNIT\s+PRICES?|"
                             r"ALTERNATES?|ALLOWANCES?|BID\s+BOND|ACKNOWLEDG(?:E|MENT)\s+OF\s+ADDEND)", re.I)
_VERBS = (("delete", re.compile(r"\b(?:DELETE[DS]?|REMOVE[DS]?|OMIT(?:TED)?|STRIKE)\b", re.I)),
          ("replace", re.compile(r"\b(?:REPLACE[DS]?|SUBSTITUTE[DS]?|IN\s+LIEU\s+OF|SUPERSEDE[DS]?)\b", re.I)),
          ("add", re.compile(r"\b(?:ADD(?:ED|S)?|INSERT(?:ED|S)?|NEW)\b", re.I)),
          ("revise", re.compile(r"\b(?:REVISE[DS]?|CHANGE[DS]?|MODIF(?:Y|IED|IES)|AMEND(?:ED|S)?|REISSUE[DS]?|RE-ISSUE[DS]?)\b", re.I)),
          ("clarify", re.compile(r"\b(?:CLARIF(?:Y|IED|IES|ICATION)|NOTE\s+THAT|CONFIRM(?:ED|S)?)\b", re.I)))
# where one item ends and the next starts: "ITEM 1", "ITEM NO. 2", "1.", "A.", "Item 3 -", a CHANGES TO … heading
_ITEM_HEAD = re.compile(r"(?m)^\s*(?:ITEM\s*(?:NO\.?\s*)?(?P<n>\d{1,3})\b|(?P<k>\d{1,3})\s*[.)]\s+(?=[A-Z])|"
                        r"SECTION\s+[0-4]\d[ \-]?\d{2}[ \-]?\d{2}\b|"
                        r"CHANGES?\s+TO\s+(?:THE\s+)?(?:DRAWINGS?|SPECIFICATIONS?|PROJECT\s+MANUAL|BIDDING\s+REQUIREMENTS)\b)", re.I)
_ITEMS_END = re.compile(r"(?m)^\s*(?:ATTACHED\s+DRAWINGS|ATTACHMENTS?|ENCLOSURES?|END\s+OF\s+ADDENDUM|ACKNOWLEDGE\s+RECEIPT)\b", re.I)
# a heading alone ("CHANGES TO THE PROJECT MANUAL" with nothing under it before the next item) is not an item
_BARE_HEADING = re.compile(r"^\s*CHANGES?\s+TO\s+(?:THE\s+)?[A-Z ]+:?\s*$", re.I)


class ItemError(ValueError):
    """An item the record cannot hold (unknown kind, text too long, …)."""


def norm_sheet(s: str) -> str:
    """One spelling per sheet number: upper case, the separator kept as printed only when it is a dot (A2.1 and A21 are
    different sheets; A-101, A 101 and A101 are one): the same identity as sheet_index.norm_sheet_no."""
    return re.sub(r"[\s\-_]", "", str(s or "").upper())


def norm_section(s: str) -> str:
    """'088000', '08 8000', '08-80-00' → '08 80 00' (and '09 29 00.13'); '' when it is not a MasterFormat section."""
    m = re.fullmatch(r"\s*([0-4]\d)[\s\-]?(\d{2})[\s\-]?(\d{2})(\.\d{2})?\s*", str(s or ""))
    return f"{m.group(1)} {m.group(2)} {m.group(3)}{m.group(4) or ''}" if m else ""


def _context(text: str, a: int, b: int, pad: int = 50) -> str:
    return re.sub(r"\s+", " ", text[max(0, a - pad):min(len(text), b + pad)]).strip()


def sheet_numbers(text: str, known: Iterable[str] | None = None) -> list[dict]:
    """Every sheet number the text names, in order of first mention: [{number, norm, known, context, count}].

    ``known`` (the project's sheet numbers, from the free reader or the record) marks which exist. Without it a match
    needs a "sheet/drawing/plan" word within the sentence before it, or the dot/dash form (A2.1, A-111) that room and
    grid tags rarely use; with it a known number always counts."""
    text = str(text or "")
    known_set = {norm_sheet(k) for k in (known or []) if k}
    out: dict[str, dict] = {}
    for m in _SHEET.finditer(text):
        raw = m.group(0).strip()
        before = text[max(0, m.start() - 24):m.start()]
        if _NOT_SHEET_BEFORE.search(before):
            continue
        n = norm_sheet(raw)
        is_known = n in known_set
        dotted = "." in m.group("n") or m.group("sep") in ("-", ".")
        worded = bool(_SHEET_WORD.search(text[max(0, m.start() - 60):m.start()]))
        if not (is_known or dotted or worded):
            continue
        if m.group("sep") == " " and not (is_known or worded):
            continue          # "A 3" is a time or a grid far more often than a sheet
        if n in out:
            out[n]["count"] += 1
            continue
        pretty = raw if m.group("sep") != " " else raw.replace(" ", "")
        out[n] = {"number": pretty.upper(), "norm": n, "known": is_known if known_set else None,
                  "context": _context(text, m.start(), m.end()), "count": 1}
    return list(out.values())


def spec_sections(text: str) -> list[dict]:
    """Every six-digit MasterFormat section the text names: [{section ('08 80 00'), context, count}], first mention first."""
    text = str(text or "")
    out: dict[str, dict] = {}
    spans: list[tuple[int, int]] = []

    def add(m, sec):
        spans.append((m.start(), m.end()))
        if sec in out:
            out[sec]["count"] += 1
        else:
            out[sec] = {"section": sec, "context": _context(text, m.start(), m.end()), "count": 1, "_at": m.start()}

    for m in _SECTION_SPACED.finditer(text):
        add(m, f"{m.group('a')} {m.group('b')} {m.group('c')}{m.group('x') or ''}")
    for m in _SECTION_BARE.finditer(text):
        if any(a <= m.start() < b for a, b in spans):
            continue
        if not _SECTION_WORD.search(text[max(0, m.start() - 24):m.start()]):
            continue
        add(m, f"{m.group('a')} {m.group('b')} {m.group('c')}{m.group('x') or ''}")
    return [{k: v for k, v in s.items() if k != "_at"} for s in sorted(out.values(), key=lambda s: s["_at"])]


def suggest(text: str, known_sheets: Iterable[str] | None = None) -> dict:
    """The free suggestions for one addendum's text: {sheets: [...], spec_sections: [...]} (sheet_numbers, spec_sections)."""
    return {"sheets": sheet_numbers(text, known_sheets), "spec_sections": spec_sections(text)}


def guess_kind(text: str, sheets: list, sections: list) -> str:
    """A deterministic first guess at an item's kind (the person or the paid reader decides)."""
    t = str(text or "")
    if _QA_WORDS.search(t):
        return "qa"
    if _DATE_WORDS.search(t) and not sheets and not sections:
        return "date_change"
    if sections and not sheets:
        return "spec_section"
    if sheets:
        return "drawing"
    if _BID_FORM_WORDS.search(t):
        return "bid_form"
    return "general"


def guess_verb(text: str) -> str:
    for verb, rx in _VERBS:
        if rx.search(str(text or "")):
            return verb
    return ""


def split_items(text: str, known_sheets: Iterable[str] | None = None, page: str = "") -> list[dict]:
    """The text cut at its item headings ("ITEM 1", "1.", "CHANGES TO THE DRAWINGS"), each piece a SUGGESTED item
    (source "regex") with the sheets and sections it names. A text with no headings is one item. Header lines before
    the first heading (the addendum's title block) are not an item."""
    text = str(text or "").replace("\r\n", "\n")
    end = _ITEMS_END.search(text)            # the attachments list and the receipt line close the items
    if end:
        text = text[:end.start()]
    known = list(known_sheets or [])
    heads = [m.start() for m in _ITEM_HEAD.finditer(text)]
    pieces = [text[a:b] for a, b in zip(heads, heads[1:] + [len(text)])] if heads else [text]
    items = []
    for piece in pieces:
        body = re.sub(r"[ \t]+", " ", piece).strip()
        if not body or _BARE_HEADING.match(body):
            continue
        sh = [s["number"] for s in sheet_numbers(body, known)]
        sec = [s["section"] for s in spec_sections(body)]
        items.append(clean_item({"id": f"i{len(items) + 1}", "kind": guess_kind(body, sh, sec), "sheets": sh,
                                 "spec_sections": sec, "text": body[:MAX_TEXT], "priced": False,
                                 "impacts_takeoff": bool(sh), "source": "regex", "verb": guess_verb(body),
                                 **({"page": page} if page else {})}))
        if len(items) >= MAX_ITEMS:
            break
    return items


def clean_item(d: dict, *, index: int = 0) -> dict:
    """One item in the record's shape, or ItemError. Unknown keys are dropped; lists are de-duplicated and normalized."""
    if not isinstance(d, dict):
        raise ItemError("an item is an object")
    kind = str(d.get("kind") or "general").strip().lower()
    if kind not in KINDS:
        raise ItemError(f"item kind {kind!r}: use one of {', '.join(KINDS)}")
    text = str(d.get("text") or "").strip()
    if len(text) > MAX_TEXT:
        raise ItemError(f"item text is longer than {MAX_TEXT} characters")
    sheets, seen = [], set()
    for s in d.get("sheets") or []:
        n = norm_sheet(s)
        if not n or len(n) > 16 or not re.fullmatch(r"[A-Z0-9.]+", n):
            raise ItemError(f"{s!r} is not a sheet number")
        if n not in seen:
            seen.add(n)
            sheets.append(str(s).strip().upper())
    sections = []
    for s in d.get("spec_sections") or []:
        n = norm_section(s)
        if not n:
            raise ItemError(f"{s!r} is not a six-digit MasterFormat section (08 80 00)")
        if n not in sections:
            sections.append(n)
    if len(sheets) > MAX_LIST or len(sections) > MAX_LIST:
        raise ItemError(f"an item names at most {MAX_LIST} sheets and {MAX_LIST} sections")
    source = str(d.get("source") or "person")
    verb = str(d.get("verb") or "").lower()
    out = {"id": str(d.get("id") or f"i{index + 1}")[:40], "kind": kind, "sheets": sheets, "spec_sections": sections,
           "text": text, "priced": bool(d.get("priced")), "impacts_takeoff": bool(d.get("impacts_takeoff")),
           "source": source if source in SOURCES else "person", "verb": verb if verb in VERBS else ""}
    if d.get("page"):
        out["page"] = str(d["page"])[:300]
    return out


def clean_items(rows: Iterable[dict]) -> list[dict]:
    """A whole list (ids made unique), or ItemError naming the first bad item."""
    out, ids = [], set()
    for i, row in enumerate(rows or []):
        try:
            item = clean_item(row, index=i)
        except ItemError as e:
            raise ItemError(f"item {i + 1}: {e}") from None
        while item["id"] in ids:
            item["id"] = f"{item['id']}-{i + 1}"
        ids.add(item["id"])
        out.append(item)
        if len(out) > MAX_ITEMS:
            raise ItemError(f"an addendum holds at most {MAX_ITEMS} items")
    return out


def grounded(item: dict, text: str, known_sheets: Iterable[str] | None = None) -> tuple[dict, list[str]]:
    """An item (from the paid reader) cut down to what the text supports: a sheet number survives only if the text
    prints it (and, when the project's numbers are known, the project has it); a section only if the text prints it.
    Returns (item, [what was dropped and why]). This is the deterministic check behind "zero invented sheet numbers"."""
    printed_sheets = {s["norm"] for s in sheet_numbers(text, known_sheets)}
    # a number the reader saw in a form the strict pattern skips ("SHEET A 2.1") still counts when its letters and digits
    # are in the text together
    flat = re.sub(r"[\s\-_]", "", str(text or "").upper())
    printed_sections = {s["section"].split(".")[0] for s in spec_sections(text)}
    digits = re.sub(r"\D", "", str(text or ""))
    dropped, sheets, sections = [], [], []
    for s in item.get("sheets") or []:
        n = norm_sheet(s)
        if n not in printed_sheets and n not in flat:
            dropped.append(f"sheet {s}: not in the addendum's text")
        else:
            sheets.append(s)      # a NEW sheet an addendum adds is not in the project yet: kept, the record shows it as new
    for s in item.get("spec_sections") or []:
        n = norm_section(s)
        if not n:
            dropped.append(f"section {s}: not a MasterFormat number")
        elif n.split(".")[0] not in printed_sections and n.replace(" ", "")[:6] not in digits:
            dropped.append(f"section {n}: not in the addendum's text")
        else:
            sections.append(n)
    return {**item, "sheets": sheets, "spec_sections": sections}, dropped
