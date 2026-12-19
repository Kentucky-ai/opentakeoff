"""Open-source sheet type & discipline classifier (Issue #630).

Runs locally on what the app already has for every sheet without extra work:
title-block number (`sheet_no`), drawing title (`title`), text layer or OCR
text (`text`), and optional thumbnail summary (`thumbnail`).

Outputs:
  - `sheet_types`: list of `{"type": str, "confidence": float}` (multi-label;
    a sheet that is both a floor plan and a schedule gets both labels).
    Low confidence shows as `[{"type": "unknown", "confidence": ...}]` and
    never hides a sheet.
  - `sheet_type`: primary type (highest-confidence active type, or `"unknown"`).
  - `sheet_type_confidence`: float in [0, 1].
  - `discipline`: predicted discipline (`architectural`, `structural`,
    `mechanical`, `electrical`, `plumbing`, `fire_protection`, `civil`, or
    `"unknown"` when confidence is below `disc_threshold`).
  - `discipline_confidence`: float in [0, 1].
  - `trades`: list of trade ids served by the predicted sheet types and
    discipline (e.g. `["roofing"]` for a roof plan, so "open the roofing suite"
    can go straight to the roof plan).
"""
from __future__ import annotations

import json
import math
import re
import zlib
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np

WEIGHTS_PATH = Path(__file__).with_name("sheet_classifier_weights.json")

SHEET_TYPES = (
    "floor_plan",
    "finish_plan",
    "reflected_ceiling_plan",
    "roof_plan",
    "exterior_elevation",
    "interior_elevation",
    "section",
    "detail_sheet",
    "schedule_sheet",
    "site_civil_plan",
)

DISCIPLINES = (
    "architectural",
    "structural",
    "mechanical",
    "electrical",
    "plumbing",
    "fire_protection",
    "civil",
)

# Mapping from (sheet_type, discipline) to the trade suites they serve.
TYPE_TRADES: dict[str, tuple[str, ...]] = {
    "roof_plan": ("roofing", "soffit_fascia"),
    "finish_plan": ("flooring", "paint", "finishes"),
    "reflected_ceiling_plan": ("acoustical_ceilings", "electrical", "lighting"),
    "floor_plan": ("doors_windows", "walls", "flooring", "framing"),
    "exterior_elevation": ("siding", "glazing", "doors_windows", "envelope"),
    "interior_elevation": ("finishes", "casework", "tile"),
    "section": ("framing", "insulation", "envelope"),
    "detail_sheet": ("waterproofing", "insulation"),
    "schedule_sheet": ("doors_windows", "finishes"),
    "site_civil_plan": ("sitework", "earthwork"),
}

DISCIPLINE_TRADES: dict[str, tuple[str, ...]] = {
    "architectural": (),
    "structural": ("structural", "concrete", "structural_steel", "framing"),
    "mechanical": ("hvac", "mechanical"),
    "electrical": ("electrical", "lighting"),
    "plumbing": ("plumbing",),
    "fire_protection": ("fire_protection",),
    "civil": ("sitework", "earthwork"),
}

_WORD_RE = re.compile(r"[a-z0-9]{2,24}")
_NO_RE = re.compile(r"^\s*(?:\d{1,4}[-. ])?([A-Z]{1,3})[-. ]?(\d)?")
_VIEW_TITLE_RE = re.compile(
    r"\b(?:FLOOR\s+PLANS?|FINISH\s+PLANS?|REFLECTED\s+CEILING\s+PLANS?|RCP|ROOF\s+PLANS?|"
    r"(?:EXTERIOR|INTERIOR|BUILDING)?\s*ELEVATIONS?|(?:BUILDING|WALL)?\s*SECTIONS?|"
    r"(?:TYPICAL|ROOF|WALL)?\s*DETAILS?|(?:DOOR|WINDOW|FINISH|EQUIPMENT|PANEL|FIXTURE)?\s*SCHEDULES?|"
    r"(?:ARCHITECTURAL\s+)?SITE\s+PLANS?|GRADING\s+PLANS?|UTILITY\s+PLANS?)\b",
    re.I,
)


@lru_cache(maxsize=1)
def _load() -> dict[str, Any] | None:
    if not WEIGHTS_PATH.exists():
        return None
    raw = json.loads(WEIGHTS_PATH.read_text(encoding="utf-8"))
    meta = raw.get("meta") or {}
    return {
        "dim": int(meta.get("dim", 2048)),
        "type_threshold": float(meta.get("type_threshold", 0.45)),
        "disc_threshold": float(meta.get("disc_threshold", 0.42)),
        "sheet_types": tuple(meta.get("sheet_types") or SHEET_TYPES),
        "disciplines": tuple(meta.get("disciplines") or DISCIPLINES),
        "W_type": np.array(raw["W_type"], dtype=np.float32),
        "b_type": np.array(raw["b_type"], dtype=np.float32),
        "W_disc": np.array(raw["W_disc"], dtype=np.float32),
        "b_disc": np.array(raw["b_disc"], dtype=np.float32),
    }


def available() -> bool:
    return _load() is not None


def _hash(tok: str, dim: int) -> int:
    return zlib.crc32(tok.encode("utf-8")) & (dim - 1)


def featurize(
    sheet_no: str = "",
    title: str = "",
    text: str = "",
    thumbnail: dict | None = None,
    dim: int = 2048,
) -> np.ndarray:
    x_no = np.zeros(dim, dtype=np.float32)
    x_title = np.zeros(dim, dtype=np.float32)
    x_body = np.zeros(dim, dtype=np.float32)

    def add(buf: np.ndarray, tok: str, weight: float = 1.0) -> None:
        buf[_hash(tok, dim)] += weight

    no = re.sub(r"\s+", "", str(sheet_no or "")[:128].upper())
    if no:
        m = _NO_RE.match(no)
        if m:
            letters, digit = m.group(1), m.group(2)
            add(x_no, f"no_p:{letters}", 1.8)
            add(x_no, f"no_1:{letters[0]}", 1.4)
            if digit is not None:
                add(x_no, f"no_d:{digit}", 1.1)
                add(x_no, f"no_pd:{letters[0]}{digit}", 1.2)
            add(x_no, "no:has_prefix", 0.5)
        else:
            add(x_no, "no:bare", 0.8)
        for i in range(max(0, len(no) - 1)):
            add(x_no, f"no_bg:{no[i:i+2]}", 0.6)

    raw_title = str(title or "")[:512]
    if not raw_title.strip() and text:
        # When no title block title was read (e.g. free mode), promote view-title phrases from the text layer.
        hits = _VIEW_TITLE_RE.findall(str(text)[:12000])
        if hits:
            raw_title = " ".join(dict.fromkeys(h.strip() for h in hits[:6]))
    t_words = _WORD_RE.findall(raw_title.lower())
    for w in t_words:
        add(x_title, f"t:{w}", 1.0)
    for a, b in zip(t_words, t_words[1:]):
        add(x_title, f"t2:{a}_{b}", 1.3)
    for a, b, c in zip(t_words, t_words[1:], t_words[2:]):
        add(x_title, f"t3:{a}_{b}_{c}", 1.4)

    raw_text = str(text or "")
    if len(raw_text) > 6000:
        raw_text = raw_text[:3000] + " " + raw_text[-3000:]
    body_words = [w for w in _WORD_RE.findall(raw_text.lower()) if not w.isdigit()]
    tf: dict[str, int] = {}
    for w in body_words:
        tf[w] = tf.get(w, 0) + 1
    for w, cnt in tf.items():
        add(x_body, f"b:{w}", 1.0 + math.log(min(cnt, 8)))
    seen_bg: set[str] = set()
    for a, b in zip(body_words, body_words[1:]):
        bg = f"{a}_{b}"
        if bg not in seen_bg:
            seen_bg.add(bg)
            add(x_body, f"b2:{bg}", 1.4)

    if isinstance(thumbnail, dict):
        w = float(thumbnail.get("width") or 0)
        h = float(thumbnail.get("height") or 0)
        if w > 0 and h > 0:
            add(x_body, "th:landscape" if w >= h else "th:portrait", 0.4)
        ink = thumbnail.get("ink_ratio")
        if ink is not None:
            add(x_body, "th:dense" if float(ink) > 0.18 else "th:sparse", 0.5)
        hb = thumbnail.get("horiz_edge_ratio")
        vb = thumbnail.get("vert_edge_ratio")
        if hb is not None and vb is not None:
            if float(hb) > float(vb) * 1.25:
                add(x_body, "th:horiz_heavy", 0.5)
            elif float(vb) > float(hb) * 1.25:
                add(x_body, "th:vert_heavy", 0.5)

    for buf in (x_no, x_title, x_body):
        n = float(np.linalg.norm(buf))
        if n > 0:
            buf /= n
    x = 0.25 * x_no + 0.60 * x_title + 0.45 * x_body
    norm = float(np.linalg.norm(x))
    if norm > 0:
        x /= norm
    return x


def _trades_for(sheet_types: list[dict], discipline: str) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for st in sheet_types:
        t = st["type"]
        for tr in TYPE_TRADES.get(t, ()):
            # Only attribute mechanical/electrical/plumbing to floor plans when discipline matches
            if t == "floor_plan" and discipline in ("mechanical", "electrical", "plumbing", "fire_protection", "structural"):
                continue
            if tr not in seen:
                seen.add(tr)
                out.append(tr)
    for tr in DISCIPLINE_TRADES.get(discipline, ()):
        if tr not in seen:
            seen.add(tr)
            out.append(tr)
    return out


def classify_sheet(
    sheet_no: str = "",
    title: str = "",
    text: str = "",
    thumbnail: dict | None = None,
) -> dict[str, Any]:
    """Classify one sheet into multi-label sheet types, discipline, confidence, and trades."""
    model = _load()
    if model is None:
        return {
            "sheet_type": "unknown",
            "sheet_type_confidence": 0.0,
            "sheet_types": [{"type": "unknown", "confidence": 0.0}],
            "discipline": "unknown",
            "discipline_confidence": 0.0,
            "trades": [],
        }

    x = featurize(sheet_no, title, text, thumbnail, dim=model["dim"])
    if float(np.linalg.norm(x)) == 0.0:
        return {
            "sheet_type": "unknown",
            "sheet_type_confidence": 0.0,
            "sheet_types": [{"type": "unknown", "confidence": 0.0}],
            "discipline": "unknown",
            "discipline_confidence": 0.0,
            "trades": [],
        }

    # Multi-label sheet types
    zt = np.clip(x @ model["W_type"] + model["b_type"], -30.0, 30.0)
    pt = 1.0 / (1.0 + np.exp(-zt))
    t_thr = model["type_threshold"]
    active_types = [
        {"type": model["sheet_types"][i], "confidence": round(float(pt[i]), 3)}
        for i in range(len(model["sheet_types"]))
        if float(pt[i]) >= t_thr
    ]
    active_types.sort(key=lambda r: r["confidence"], reverse=True)
    if not active_types:
        best_p = round(float(pt.max()), 3)
        active_types = [{"type": "unknown", "confidence": best_p}]
        primary_type = "unknown"
        primary_conf = best_p
    else:
        primary_type = active_types[0]["type"]
        primary_conf = active_types[0]["confidence"]

    # Discipline
    zd = x @ model["W_disc"] + model["b_disc"]
    zd = zd - zd.max()
    ed = np.exp(zd)
    pd = ed / ed.sum()
    best_di = int(np.argmax(pd))
    best_dp = round(float(pd[best_di]), 3)
    discipline = model["disciplines"][best_di] if best_dp >= model["disc_threshold"] else "unknown"

    return {
        "sheet_type": primary_type,
        "sheet_type_confidence": primary_conf,
        "sheet_types": active_types,
        "discipline": discipline,
        "discipline_confidence": best_dp,
        "trades": _trades_for(active_types, discipline),
    }


def route_sheets_for_trade(sheets: list[dict], trade: str, top_k: int = 5) -> list[dict]:
    """Rank sheets for a given trade suite (e.g. 'roofing' -> roof_plan first)."""
    t = str(trade or "").strip().lower()
    if not t:
        return sheets[:top_k]
    scored = []
    for s in sheets:
        cls = s if "sheet_types" in s else classify_sheet(s.get("sheet_no") or s.get("number") or "", s.get("title") or "", s.get("text") or "")
        score = 0.0
        if t in (cls.get("trades") or []):
            score += 1.0
        for st in cls.get("sheet_types") or []:
            if t in TYPE_TRADES.get(st["type"], ()):
                score = max(score, 1.0 + float(st["confidence"]))
        if t in DISCIPLINE_TRADES.get(cls.get("discipline") or "", ()):
            score = max(score, 0.8 + float(cls.get("discipline_confidence") or 0.0))
        if score > 0:
            scored.append((score, s))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [s for _, s in scored[:top_k]]
