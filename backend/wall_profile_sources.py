"""Where the documents NAME a wall-tile trim profile — the evidence the wall model cites.

Decision Q8-A (2026-09-27): a Schluter profile comes from the spec / legend / finish schedule when
the documents name it, otherwise it is a Decision. This module only FINDS and CITES the mentions;
which edge each one covers is decided once, in frontend/src/lib/wallProfiles.js (classifyMention),
so the canvas and the MCP tool read them the same way.

Two sources, one list:
  * PARSED — the parser's own rows in model.json: finish-schedule rows (tag-scoped by
    construction: "WT-03 … Schluter Jolly MBW Matte White 8mm A80MBW"), spec lines (section +
    page), products. These carry the meaning.
  * TEXT — the source PDFs' text layer: every block that names a profile family, with its
    normalized bbox, the words to highlight, and the other text on its legend ROW (so a tag in
    the row's first column scopes it). These carry the evidence box a Decisions click opens.
A parsed mention whose file/page has a matching text block inherits that block's box; a text
block no parsed row accounts for stays in the list on its own (a scanned-in note the parser
skipped, a legend row).

Our own output documents (the proposal, the bid sheet) are never evidence and are skipped.
Pure reads; nothing is written. The text scan is cached per (file, mtime).
"""
from __future__ import annotations

import functools
import re
from pathlib import Path

import pdfdoc as fitz  # PyMuPDF

FAMILY_RE = re.compile(
    r"SCHL[UÜ]TER|\bJOLLY\b|\bRONDEC\b|\bQUADEC\b|\bDILEX\b|\bSCHIENE\b|\bFINEC\b|\bDESIGNLINE\b|"
    r"\bRENO[-\s]|KERDI[-\s]?BOARD|DESIGN[-\s]?NICHE|\bBULL[\s-]?NOSE\b|METAL EDGE|"
    r"\bEDGE (?:TRIM|STRIP|PROTECTION)|TERMINATION STRIP|"
    # the shower / tub surround system (frontend/src/lib/showerParts.js classifies these): a named
    # KERDI part, a liquid-applied membrane, or a backer detail that names no membrane at all
    r"\bKERDI\b|AQUA[\s-]?DEFENSE|HYDRO[\s-]?BAN|RED[\s-]?GARD|MAPELASTIC|"
    r"(?:LIQUID|FLUID)[-\s]APPLIED (?:WATERPROOF|MEMBRANE)|CEMENTITIOUS BACKER", re.I)
# the words a Decisions click highlights inside the block
_HILITE = ["JOLLY", "RONDEC", "QUADEC", "DILEX", "SCHIENE", "FINEC", "DESIGNLINE", "RENO",
           "KERDI-BOARD", "DESIGN-NICHE", "BULLNOSE", "SCHLUTER", "METAL EDGE", "EDGE TRIM",
           "KERDI", "AQUADEFENSE", "HYDRO BAN", "REDGARD", "MAPELASTIC", "CEMENTITIOUS BACKER"]
_OWN_DOCS = re.compile(r"proposal|bid ?sheet|bidsheet|takeoff|estimate", re.I)
MAX_TEXT_CHARS = 600


def sheet_key(name: str, page_no: int, page_count: int) -> str:
    """Canvas sheet key: page 1 is the bare file name (canvas_export._parse_key)."""
    return name if page_no == 1 else f"{name}#{page_no}"


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


def _scan_file(path_str: str, mtime_ns: int) -> tuple:
    return _scan_file_cached(path_str, mtime_ns, fitz.engine_name())


@functools.lru_cache(maxsize=32)
def _scan_file_cached(path_str: str, mtime_ns: int, engine: str) -> tuple:
    """Every text block on every page of one PDF that names a profile family (cached)."""
    out = []
    path = Path(path_str)
    try:
        doc = fitz.open_pdf(path, engine=engine)
    except Exception:  # noqa: BLE001 — an unreadable file is simply not evidence
        return tuple()
    try:
        n = doc.page_count
        for i, page in enumerate(doc):
            if not FAMILY_RE.search(page.get_text() or ""):
                continue
            W, H = page.rect.width, page.rect.height
            rm = page.rotation_matrix if page.rotation else None
            blocks = []
            for x0, y0, x1, y1, text, *_ in page.get_text("blocks"):
                r = fitz.Rect(x0, y0, x1, y1)
                if rm:
                    r = (r * rm).normalize()
                blocks.append((r, _clean(text)))
            for bi, (r, text) in enumerate(blocks):
                if not text or not FAMILY_RE.search(text):
                    continue
                # the legend ROW: other blocks whose vertical span overlaps this one by half
                row = []
                for r2, t2 in blocks:
                    ov = min(r.y1, r2.y1) - max(r.y0, r2.y0)
                    if t2 and ov > 0.5 * min(r.height or 1, r2.height or 1):
                        row.append((r2.x0, t2))
                row_text = " | ".join(t for _, t in sorted(row))[:MAX_TEXT_CHARS * 2]
                hl = []
                # search_for works in unrotated page space; on a rotated sheet the block box is
                # the evidence and no word boxes are offered (never a shifted highlight)
                if not rm:
                    clip = fitz.Rect(r.x0 - 1, r.y0 - 1, r.x1 + 1, r.y1 + 1)
                    for word in _HILITE:
                        for q in page.search_for(word, clip=clip):
                            hl.append([round(max(0, q.x0 / W), 5), round(max(0, q.y0 / H), 5),
                                       round(min(1, q.x1 / W), 5), round(min(1, q.y1 / H), 5)])
                pad = 0.01
                out.append({
                    "id": f"txt:{path.name}#{i + 1}:{bi}",
                    "source": "text",
                    "file": path.name, "page": i + 1,
                    "sheet_id": sheet_key(path.name, i + 1, n),
                    "text": text[:MAX_TEXT_CHARS], "row_text": row_text,
                    "bbox_norm": [round(max(0, r.x0 / W - pad), 5), round(max(0, r.y0 / H - pad), 5),
                                  round(min(1, r.x1 / W + pad), 5), round(min(1, r.y1 / H + pad), 5)],
                    "highlights": hl[:12],
                    "ref": f"{path.name} p{i + 1}",
                })
    finally:
        doc.close()
    return tuple(out)


def scan_sources(source_dir: Path) -> list[dict]:
    """Text-layer mentions across every source PDF (our own proposals / bid sheets skipped)."""
    out: list[dict] = []
    if not source_dir.is_dir():
        return out
    for p in sorted(source_dir.glob("*.pdf")):
        if _OWN_DOCS.search(p.name):
            continue
        out.extend(dict(m) for m in _scan_file(str(p), p.stat().st_mtime_ns))
    return out


def _file_of(v: str) -> str:
    """'Coffee Shop-Elizabethton-Div9-diet.pdf (p1-14)' → the file name."""
    return re.sub(r"\s*\(.*\)\s*$", "", str(v or "")).strip()


def parsed_mentions(model: dict) -> list[dict]:
    """The parser's own rows that name a profile family (finish schedule, spec lines, products)."""
    out: list[dict] = []
    for r in model.get("finish_schedule") or []:
        text = _clean(" ; ".join(str(r.get(k) or "") for k in ("description", "product", "size", "remarks", "location")))
        if FAMILY_RE.search(text):
            out.append({"id": f"fs:{r.get('id', '')}", "source": "finish_schedule", "tag": r.get("tag") or "",
                        "text": text[:MAX_TEXT_CHARS], "file": _file_of(r.get("source_file")), "page": r.get("source_page"),
                        "ref": f"{r.get('source_sheet') or ''} finish schedule {r.get('tag') or ''}".strip()})
    for s in model.get("spec_lines") or []:
        text = _clean(s.get("text"))
        if FAMILY_RE.search(text):
            out.append({"id": f"sl:{s.get('id', '')}", "source": "spec", "text": text[:MAX_TEXT_CHARS],
                        "file": _file_of(s.get("source_path")), "page": s.get("page"),
                        "ref": " ".join(x for x in (s.get("section") or "", f"p{s['page']}" if s.get("page") else "") if x)})
    for p in model.get("products") or []:
        if p.get("dismissed"):
            continue
        text = _clean(" ".join(str(p.get(k) or "") for k in ("name", "manufacturer")))
        if FAMILY_RE.search(text):
            out.append({"id": f"pr:{p.get('id', '')}", "source": "product", "tag": p.get("finish_tag") or "",
                        "text": text[:MAX_TEXT_CHARS], "file": "", "page": None,
                        "ref": f"product ({p.get('source_sheet') or 'parsed'})"})
    return out


_TOK = re.compile(r"[A-Z0-9]{2,}")


def _tokens(s: str) -> set:
    return set(_TOK.findall(str(s or "").upper()))


def gather(source_dir: Path, model: dict | None) -> dict:
    """PARSED mentions with the best matching TEXT block's box attached, plus the text blocks no
    parsed row accounts for."""
    text = scan_sources(source_dir)
    parsed = parsed_mentions(model or {})
    used: set = set()
    for m in parsed:
        cands = [t for t in text if (not m.get("file") or t["file"] == m["file"]) and (m.get("page") in (None, t["page"]))]
        mt = _tokens(m["text"]) | _tokens(m.get("tag"))
        best, score = None, 0.0
        for t in cands:
            tt = _tokens(t["text"]) | _tokens(t["row_text"])
            if not tt:
                continue
            s = len(mt & tt) / max(1, len(mt))
            if s > score:
                best, score = t, s
        if best is not None and score >= 0.35:
            m.update({"sheet_id": best["sheet_id"], "bbox_norm": best["bbox_norm"], "highlights": best["highlights"],
                      "page": m.get("page") or best["page"]})
            used.add(best["id"])
    rest = [t for t in text if t["id"] not in used]
    return {"mentions": parsed + rest,
            "counts": {"parsed": len(parsed), "text": len(text), "text_unmatched": len(rest)}}
