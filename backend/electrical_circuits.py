"""A sheet's text lines (all_lines: extract_sheet_text's grouping, uncapped, built on the words the Plan Indexer
serves) and the panels the plan index read (panels_from_index), for the legend index and the electrical takeoff. The
panel-schedule and circuit readers that used to live here run in the Plan Indexer."""
from __future__ import annotations

import math
import re


def all_lines(source_dir, sheet_key: str, *, split_columns: bool = False) -> list[dict]:
    """Every text line on a sheet, cached per source file (electrical_cache). extract_sheet_text caps one reply at
    800 lines (PF E501 lost four of its five schedules to the cap) and re-reads the page per window (28 reads of PF
    E201, 7 s), so the page's words are read once here and grouped exactly as extract_sheet_text groups them."""
    import electrical_cache
    return electrical_cache.lines(source_dir, sheet_key, split_columns,
                                  lambda: _read_lines(source_dir, sheet_key, split_columns))


def _read_lines(source_dir, sheet_key: str, split_columns: bool) -> list[dict]:
    """extract_sheet_text's own grouping (block, line; split_columns cuts a gap wider than 0.3 of the text height),
    over the whole page, uncapped: built on the sheet's words as the Plan Indexer reads them (page-text
    sheet_words, the text layer and SHX labels in the visual frame)."""
    from pathlib import Path
    import pdfdoc
    import served_reading
    import sheet_image
    fname, page_no = sheet_image._parse_key(sheet_key)
    path = Path(source_dir) / Path(fname).name
    if not path.exists():
        raise FileNotFoundError(f"source sheet missing: {fname}")
    if page_no >= sheet_image.sheet_page_count(path):
        raise IndexError(f"page {page_no + 1} of {sheet_image.sheet_page_count(path)} in {fname}")
    words, W, H = served_reading.sheet_words(path, page_no)
    grouped: dict = {}
    for x0, y0, x1, y1, word, blk, ln in words:
        grouped.setdefault((blk, ln), []).append((pdfdoc.Rect(x0, y0, x1, y1), word))
    runs = []
    for key in sorted(grouped):
        run = []
        for item in sorted(grouped[key], key=lambda t: (t[0].x0, t[0].y0)):
            if split_columns and run and item[0].x0 - run[-1][0].x1 > .3 * min(item[0].height, run[-1][0].height):
                runs.append(run)
                run = []
            run.append(item)
        if run:
            runs.append(run)
    clamp = lambda v: max(0.0, min(1.0, v))  # noqa: E731
    out = []
    for ws in runs:
        bb = pdfdoc.Rect(ws[0][0])
        for r, _ in ws[1:]:
            bb |= r
        out.append({"text": " ".join(w for _, w in ws),
                    "bbox": [round(clamp(bb.x0 / W), 6), round(clamp(bb.y0 / H), 6),
                             round(clamp(bb.x1 / W), 6), round(clamp(bb.y1 / H), 6)]})
    return out


# ── panel schedules ──────────────────────────────────────────────────────────

SPARE = re.compile(r"^(SPARE|SPACE|UNUSABLE\s+SPACE|SPC|SP)\b", re.I)


# ── circuit tags ─────────────────────────────────────────────────────────────


# ── notes: wiring method, mounting heights, scale, voltage-drop rules ────────

SCALE = re.compile(r"(\d+(?:/\d+)?|\d+\s+\d+/\d+)\s*\"\s*=\s*1\s*'\s*-?\s*0\s*\"")


def scale_ft_per_pt(text: str) -> float | None:
    """'1/8" = 1'-0"' → feet per PDF point (1 paper inch = 72 pt)."""
    m = SCALE.search(text.replace("”", '"').replace("’", "'"))
    if not m:
        return None
    s = m.group(1).strip()
    if " " in s:
        whole, frac = s.split()
        a, b = frac.split("/")
        inches = int(whole) + int(a) / int(b)
    elif "/" in s:
        a, b = s.split("/")
        inches = int(a) / int(b)
    else:
        inches = float(s)
    return 1.0 / (inches * 72.0) if inches > 0 else None


# ── wiring graph: devices joined by the drawn circuit arcs ───────────────────


# ── panel schedules the plan index already read ──────────────────────────────

_PANEL_TITLE = re.compile(r"\bPANEL(?:BOARD)?\b\s*(?:SCHEDULE)?\s*[:\-#]?\s*([A-Z0-9][A-Z0-9\-]{0,7})\b", re.I)
_TRIP = re.compile(r"^\s*(\d{1,4})\s*(?:A|AMP|AMPS)?\s*(?:/\s*(\d))?\s*$", re.I)


def _side_heads(headers: list[str], base: str) -> list[str]:
    """CKT, CKT 2 … in column order (the index suffixes a repeated header with its position)."""
    return [h for h in headers if re.fullmatch(rf"{base}(?: \d+)?", h.upper())]


_CKT_HEAD = re.compile(r"(CKT|CIRCUIT)(?: NO\.?| #)?", re.I)
_MAIN = re.compile(r"^\s*(\d{2,4})\s*A(?:MP)?S?\s*(MCB|MLO|MAIN(?:\s+BREAKER)?)\b", re.I)


def _head_text(text) -> str:
    """A header cell's words: letter-spaced lettering closed up ("C K T #" -> "CKT #", "A M P S" -> "AMPS")."""
    words = str(text or "").split()
    if len(words) > 2 and sum(len(w) == 1 for w in words) >= len(words) - 1:
        words = ["".join(w for w in words if w != "#")] + (["#"] if "#" in words else [])
    return " ".join(words)


def _promoted(table: dict) -> tuple[list[str], list[dict]]:
    """The table's headers and body. A schedule whose real header row was indexed as its first body row (placeholder
    COL headers; County E6.02 2026-10-25: "C K T # | ITEM | A M P S | P O L E" under COL1..COL22, so no panel
    was read) gets that row's words as its column names, numbered in column order when repeated."""
    headers = list(table.get("headers") or [])
    rows = list(table.get("rows") or [])
    if any(_CKT_HEAD.fullmatch(h.split(" ")[0] if h else "") for h in headers):
        return headers, rows
    for i, r in enumerate(rows[:3]):
        cells = r.get("cells") or {}
        names = {k: _head_text((v or {}).get("text")) for k, v in cells.items()}
        if not any(_CKT_HEAD.fullmatch(n.replace(" #", "")) or _CKT_HEAD.fullmatch(n) for n in names.values()):
            continue
        order = [h for h in headers if h in names] + [k for k in names if k not in headers]
        seen: dict[str, int] = {}
        rename = {}
        for k in order:
            base = re.sub(r"\s*(#|NO\.?)$", "", names[k].upper()).strip() or k
            seen[base] = seen.get(base, 0) + 1
            rename[k] = base if seen[base] == 1 else f"{base} {seen[base]}"
        body = [{**r2, "cells": {rename.get(k, k): v for k, v in (r2.get("cells") or {}).items()}} for r2 in rows[i + 1:]]
        return [rename.get(h, h) for h in order], body
    return headers, rows


def panels_from_index(tables: list[dict], sheet_ids=None) -> list[dict]:
    """Panel schedules from the plan index (its tables are read from the drawn grid; live mo004 E-601/E-602: the
    index held MDP, KP, L1, L2 and L3 while the text reader found none). Same shape as read_panel_schedules: circuits
    keyed by number with description, breaker, poles and multi-pole positions. Two-column schedules (odd circuits
    left, even right) read both sides: the index names the repeated columns CKT / CKT 2, TRIP / TRIP 2, and the
    right side's description is the last CIRCUIT DESCRIPTION column."""
    out, seen = [], set()
    for t in tables or []:
        if sheet_ids is not None and t.get("sheet") not in sheet_ids:
            continue
        title = (t.get("title") or {}).get("text") if isinstance(t.get("title"), dict) else str(t.get("title") or "")
        main = next((m for m in (_MAIN.match(h) for h in t.get("headers") or []) if m), None)
        headers, body = _promoted(t)
        t = {**t, "rows": body}
        for r in body:
            headers += [h for h in (r.get("cells") or {}) if h not in headers]
        ckts = _side_heads(headers, "CKT") or _side_heads(headers, "CIRCUIT(?: NO\\.?| #)?")
        m = _PANEL_TITLE.search(title or "")
        if not m or not ckts:
            continue
        name = m.group(1).upper()
        if name in seen:
            continue
        descs = [h for h in headers if re.match(r"(CIRCUIT )?DESCRIPTION|LOAD|ITEM\b", h, re.I)]
        trips = _side_heads(headers, "TRIP") or _side_heads(headers, "BKR|BREAKER") or _side_heads(headers, "AMPS?")
        poles = _side_heads(headers, "POLES?")
        sides = [(ckts[0], descs[:1], trips[:1], poles[:1])]
        if len(ckts) > 1:
            sides.append((ckts[-1], descs[-1:] if len(descs) > 1 else [], trips[-1:] if len(trips) > 1 else [],
                          poles[-1:] if len(poles) > 1 else []))
        circuits: dict[int, dict] = {}
        for ckt_h, desc_h, trip_h, pole_h in sides:
            recs = []
            for r in t.get("rows") or []:
                cells = r.get("cells") or {}
                text = lambda hs: next((str((cells.get(h) or {}).get("text") or "").strip() for h in hs  # noqa: E731
                                        if str((cells.get(h) or {}).get("text") or "").strip()), "")
                num = str((cells.get(ckt_h) or {}).get("text") or "").strip()
                if not re.fullmatch(r"\d{1,3}", num):
                    continue
                rec = {"circuit": int(num), "sheet_id": t.get("sheet") or ""}
                if (cells.get(ckt_h) or {}).get("bbox"):
                    rec["cell_bbox"] = [round(v, 5) for v in cells[ckt_h]["bbox"]]
                desc = text(desc_h)
                if desc and not re.fullmatch(r"[-–—_.\s]+", desc):     # "--" marks a multi-pole breaker's other poles
                    rec["description"] = " ".join(desc.split())
                    rec["spare"] = bool(SPARE.match(rec["description"]))
                tm = _TRIP.match(text(trip_h))
                if tm:
                    rec["breaker_a"] = int(tm.group(1))
                    if tm.group(2):
                        rec["poles"] = int(tm.group(2))
                pm = re.fullmatch(r"[123]", text(pole_h))
                if pm:
                    rec.setdefault("poles", int(pm.group(0)))
                if "breaker_a" in rec:
                    rec.setdefault("poles", 1)
                recs.append(rec)
            recs.sort(key=lambda x: x["circuit"])
            # a p-pole breaker owns the next p-1 positions on its side that carry no breaker of their own
            for i, rec in enumerate(recs):
                p = rec.get("poles", 1) if "breaker_a" in rec else 1
                for j in range(i + 1, min(len(recs), i + p)):
                    if "breaker_a" not in recs[j] and not recs[j].get("part_of"):
                        recs[j].update(part_of=rec["circuit"], poles=p)
            for rec in recs:
                circuits.setdefault(rec["circuit"], rec)
        if circuits:
            seen.add(name)
            out.append({"panel": name, "sheet_id": t.get("sheet") or "", "read_from": "plan_index",
                        **({"main": f"{main.group(1)} A {main.group(2).upper()}"} if main else {}),
                        "title_bbox": [round(v, 5) for v in ((t.get("title") if isinstance(t.get("title"), dict) else {}).get("bbox")
                                                           or t.get("region") or [0, 0, 0, 0])][:4],
                        "circuits": dict(sorted(circuits.items()))})
    return out
