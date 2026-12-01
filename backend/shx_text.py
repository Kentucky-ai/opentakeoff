"""Text AutoCAD drew as linework — the backend half of frontend/src/lib/shxText.js.

A drawing lettered in an SHX font prints its words as STROKES, so the page's
text layer has no text where its labels are. AutoCAD keeps each such text
object's words as a hidden comment over it: a borderless "Square" annotation
titled "AutoCAD SHX Text" (its PDFSHX export setting, on by default). These
helpers read those comments back as placed words, so search_sheet_text,
extract_sheet_text and the set-wide plan search see the labels the drawing
shows — the same rule the canvas applies to pdf.js text:

- one comment over one line of text is one label; a comment over a PARAGRAPH
  (its box several lines tall for its run of characters) is left out —
  AutoCAD repeats fragments of its words there;
- a label the page's own text already carries at that place counts once.

Rects are in UNROTATED page space, the frame page.get_text("words") uses, so
every caller's existing rotation handling applies unchanged.
"""
from __future__ import annotations

import pdfdoc as fitz

SHX_TITLE = "AutoCAD SHX Text"
# one drawn line advances at least this share of its height per character
# (SHX simplex runs ~0.6-1.0 with its spaces); a paragraph's box falls far below
ONE_LINE_ADVANCE = 0.3


def _norm(s: str) -> str:
    return " ".join(str(s or "").split()).upper()


def shx_labels(page) -> list[tuple[fitz.Rect, str]]:
    """The page's SHX labels as (rect, text), unrotated page space."""
    out: list[tuple[fitz.Rect, str]] = []
    try:
        annots = list(page.annots() or [])
    except Exception:   # noqa: BLE001 — a page whose annotations can't be read reads as its own text
        return out
    for a in annots:
        info = a.info or {}
        if info.get("title") != SHX_TITLE:
            continue
        text = " ".join(str(info.get("content") or "").split())
        r = fitz.Rect(a.rect)
        if not text or r.is_empty or r.width <= 0 or r.height <= 0:
            continue
        chars = len(text)
        across = r.width >= r.height or chars == 1
        run, size = (r.width, r.height) if across else (r.height, r.width)
        if run / chars < ONE_LINE_ADVANCE * size:
            continue                      # a paragraph's comment: not placeable line by line
        try:
            if _norm(page.get_textbox(r)) == _norm(text):
                continue                  # the page's own text already carries it here
        except Exception:   # noqa: BLE001
            pass
        out.append((r, text))
    return out


def shx_words(page, start_block: int = 1_000_000) -> list[tuple]:
    """SHX labels as page.get_text("words") tuples — one (block, line) per
    label (blocks numbered from ``start_block`` so they never merge with the
    page's own lines), the label's words spread across its box by character
    count. A turned label stays one word over its whole box."""
    out: list[tuple] = []
    for k, (r, text) in enumerate(shx_labels(page)):
        blk = start_block + k
        across = r.width >= r.height or len(text) == 1
        words = text.split(" ")
        if not across or len(words) == 1:
            out.append((r.x0, r.y0, r.x1, r.y1, text, blk, 0, 0))
            continue
        total = len(text)
        x = r.x0
        for wn, w in enumerate(words):
            span = r.width * len(w) / total
            out.append((x, r.y0, x + span, r.y1, w, blk, 0, wn))
            x += span + r.width / total          # the space after it
    return out


def page_words(page) -> list[tuple]:
    """page.get_text("words") plus the page's SHX labels."""
    return list(page.get_text("words")) + shx_words(page)


def search_shx(page, needle: str) -> list[fitz.Rect]:
    """Case-insensitive substring hits among the page's SHX labels — the whole
    label's box (its words are not individually placed)."""
    n = (needle or "").strip().lower()
    if not n:
        return []
    return [r for r, text in shx_labels(page) if n in text.lower()]
