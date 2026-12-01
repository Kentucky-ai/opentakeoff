"""A storefront / window type's sill height, read off its type elevation, so base runs on under glass set on a knee wall.

Live 2026-11-06 (restaurant set, A110 / A500): the dining room's SF1 and SF 2 are tagged as storefront on the plan, so
derive_base cut base under them (glazing.py: only glass that reaches the floor carries no base), but the type elevations
on A500 dimension both frames 1'-7" and 1'-8" above LEVEL 01: a knee wall runs under the glass and the tile cove base runs
along it. The plan cannot show that; the type elevation does.

Read, without any model call, from every page of the project's PDFs:
  titles     a type's drawing title: the tag ("SF 2", "SF1", "CW-1") with the drawing's SCALE note just under it;
  region     the elevation drawn above that title, between it and the next title on its row;
  datum      the floor line's LEVEL label in that region;
  sill       the lowest vertical dimension of the chain standing on that datum (a rotated feet-inch string right above it).
A type with no title, no datum or no dimension there is unknown, and stays as the plan reads it (storefront: no base).
"""
from __future__ import annotations

import functools
import re
from pathlib import Path

TAG = re.compile(r"^(SF|S\.F\.|CW|C\.W\.|W|WIN)-?(\d+[A-Z]?)$")
_TAG_WORD = re.compile(r"^(SF|S\.F\.|CW|C\.W\.)-?(\d+[A-Z]?)?$")
FTIN = re.compile(r"^(\d+)'\s*-?\s*(\d+(?:\s+\d+/\d+)?)?\"?$")
SILL_MIN_FT = 0.5           # glazing this far above the floor stands on a wall: base runs on under it
TITLE_SCALE_PT = 45.0       # the SCALE note sits this close under a drawing title
REGION_UP_PT = 900.0        # an elevation is drawn above its title, within this
REGION_LEFT_PT = 80.0
DATUM_REACH_PT = 140.0      # the sill dimension stands this close above the floor datum


def key(text: str) -> str:
    """The type's key: "SF 2", "SF-2", "S.F.2" -> "SF2"; "" when the text is not a storefront / window type tag."""
    t = re.sub(r"\s+", "", str(text or "")).upper().replace(".", "")
    m = TAG.match(t)
    return (m.group(1).replace(".", "") + m.group(2)) if m else ""


def feet(text: str) -> float | None:
    m = FTIN.match(str(text or "").strip())
    if not m:
        return None
    inches = 0.0
    for part in (m.group(2) or "0").split():
        if "/" in part:
            a, b = part.split("/")
            inches += float(a) / float(b)
        else:
            inches += float(part)
    return int(m.group(1)) + inches / 12.0


def tags_in_words(words) -> list[tuple[str, tuple]]:
    """[(key, bbox)] of the type tags printed in a page's words [(x0, y0, x1, y1, text)], joining a tag printed as two words
    ("SF" "2")."""
    out = []
    ws = sorted(words, key=lambda w: (round(w[1]), w[0]))
    for i, w in enumerate(ws):
        t = str(w[4]).strip().upper()
        m = _TAG_WORD.match(t)
        if not m:
            continue
        if m.group(2):
            out.append((key(t), tuple(w[:4])))
            continue
        nxt = next((v for v in ws[i + 1:i + 4] if abs(v[1] - w[1]) <= 2.0 and 0 <= v[0] - w[2] <= 6.0), None)
        if nxt is not None and re.fullmatch(r"\d+[A-Z]?", str(nxt[4]).strip().upper()):
            out.append((key(t + str(nxt[4])), (w[0], min(w[1], nxt[1]), nxt[2], max(w[3], nxt[3]))))
    return [(k, b) for k, b in out if k]


def page_sills(words) -> dict:
    """{type key: sill ft} for the type elevations drawn on one page (words [(x0, y0, x1, y1, text), ...])."""
    tags = tags_in_words(words)
    scales = [w for w in words if str(w[4]).upper().startswith("SCALE")]
    titles = [(k, b) for k, b in tags
              if any(0 <= s[1] - b[3] <= TITLE_SCALE_PT and b[0] - REGION_LEFT_PT <= s[0] <= b[2] + 250 for s in scales)]
    out: dict = {}
    for k, b in titles:
        row = sorted(x[1][0] for x in titles if abs(x[1][1] - b[1]) <= 20 and x[1][0] > b[0] + 5)
        x0, x1 = b[0] - REGION_LEFT_PT, (row[0] - REGION_LEFT_PT) if row else b[0] + 700
        y0, y1 = b[1] - REGION_UP_PT, b[1]
        inside = [w for w in words if x0 <= w[0] <= x1 and y0 <= w[1] <= y1]
        levels = [w for w in inside if str(w[4]).upper().startswith("LEVEL")]
        if not levels:
            continue
        datum = max(w[3] for w in levels)
        dims = [(w, feet(w[4])) for w in inside if feet(w[4]) is not None and (w[3] - w[1]) > (w[2] - w[0])]
        dims = [(w, f) for w, f in dims if (w[1] + w[3]) / 2 < datum and datum - (w[1] + w[3]) / 2 <= DATUM_REACH_PT]
        if not dims:
            continue
        w, f = max(dims, key=lambda d: (d[0][1] + d[0][3]) / 2)
        out.setdefault(k, round(f, 3))
    return out


def sills(source_dir) -> dict:
    """{type key: sill ft} over every page of the project's source PDFs (cached per file version)."""
    d = Path(source_dir)
    try:
        files = tuple(sorted((str(p), p.stat().st_mtime_ns) for p in d.glob("*.pdf")))
    except OSError:
        return {}
    return dict(_sills(files))


@functools.lru_cache(maxsize=8)
def _sills(files: tuple) -> tuple:
    import pdfdoc
    out: dict = {}
    for path, _mtime in files:
        try:
            doc = pdfdoc.open_pdf(path)
        except Exception:   # noqa: BLE001 - an unreadable file names no type
            continue
        try:
            for page in doc:
                try:
                    text = page.get_text("text")
                except Exception:   # noqa: BLE001
                    continue
                if "LEVEL" not in text.upper() or "SCALE" not in text.upper():
                    continue
                words = [tuple(w[:5]) for w in page.get_text("words")]
                for k, v in page_sills(words).items():
                    out.setdefault(k, v)
        finally:
            try:
                doc.close()
            except Exception:   # noqa: BLE001
                pass
    return tuple(sorted(out.items()))


def above_floor(source_dir, tag_key: str) -> bool:
    """The type's glazing stands on a wall (its elevation dimensions a sill at least SILL_MIN_FT above the floor)."""
    s = sills(source_dir).get(tag_key)
    return s is not None and s >= SILL_MIN_FT
