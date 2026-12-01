"""The prices, purchase packs and waste a person states in one chat message, read deterministically (no model call).

Live 2026-11-05: a message with seven prices (per SF, per piece, per LF), four carton sizes, two pieces-per-LF and
"use 10% waste on tile" became ONE card for the first price and the rest were lost. The turn now checks the
assistant's price request against every number stated here before any card is raised (assistant.py), so each one is
carried or the assistant says why not.
"""
from __future__ import annotations

import re

_NUM = r"(\d[\d,]*(?:\.\d+)?|\.\d+)"
_PRICE_UNIT = (r"(square\s+yards?|square\s+f(?:ee|oo)t|linear\s+f(?:ee|oo)t|sq\.?\s*yds?|sq\.?\s*ft|sy|sf|lf|pcs?|pieces?|"
               r"ea|each|ctn|cartons?|box(?:es)?)")
MONEY = re.compile(r"\$\s?" + _NUM + r"\s*(?:(?:/|per\b|a\b|an\b)\s*" + _PRICE_UNIT + r"\b)?", re.I)
PACK = re.compile(_NUM + r"\s*(sf|lf|pcs?|pieces?)?\s*(?:/|per\b|a\b|in\s+a\b)\s*(?:ctn|cartons?|box(?:es)?|cases?|cs)\b", re.I)
PIECES_PER_LF = re.compile(_NUM + r"\s*(?:pcs?|pieces?)\s*(?:/|per\b|a\b)\s*(?:lf|linear\s+f(?:ee|oo)t)\b", re.I)
WASTE = re.compile(_NUM + r"\s*%\s*(?:of\s+)?waste\b|\bwaste\b[^.;\n]{0,20}?" + _NUM + r"\s*%", re.I)


# A waste said by material ("10% waste on all tile", "tile waste 10%"): it is for every finish of that material, base and
# trim included (live 2026-11-06, run D: the card named FT-1, FT-2, WT-1 and WT-2 and left the tile cove bases out).
_KIND_WORD = r"(tile|tiles|ceramic|porcelain|quarry|stone|carpet|vinyl|lvt|resilient|wood|hardwood)"
_KIND_AFTER = re.compile(r"\s*(?:on|for|to)\s+(?:all\s+)?(?:of\s+)?(?:the\s+)?" + _KIND_WORD + r"\b(?!\s*-?\s*\d)", re.I)
_KIND_BEFORE = re.compile(r"\b" + _KIND_WORD + r"\s+$", re.I)
_KINDS = {"tiles": "tile", "ceramic": "tile", "porcelain": "tile", "vinyl": "resilient", "lvt": "resilient",
          "hardwood": "wood"}


def _waste_kind(text: str, m) -> str:
    word = _KIND_AFTER.match(text, m.end()) or (_KIND_BEFORE.search(text[max(0, m.start() - 20):m.start()])
                                                 if m.group(2) else None)
    if not word and m.group(2):
        word = re.search(r"\b(?:on|for)\s+(?:all\s+)?(?:the\s+)?" + _KIND_WORD + r"\b", m.group(0), re.I)
    if not word:
        return ""
    w = word.group(1).lower()
    return _KINDS.get(w, w)


def _f(text: str) -> float:
    return float(text.replace(",", ""))


def read(message: str) -> list[dict]:
    """[{kind: price|container|pieces_per_lf|waste, value, text}] in the order stated. A question ("what is $2/SF in
    SY?") states nothing."""
    text = message or ""
    if not text.strip() or text.rstrip().endswith("?"):
        return []
    out = []
    for m in MONEY.finditer(text):
        out.append({"kind": "price", "value": _f(m.group(1)), "at": m.start(), "text": m.group(0).strip()})
    for m in PACK.finditer(text):
        if text[max(0, m.start() - 1):m.start()] == "$":
            continue
        out.append({"kind": "container", "value": _f(m.group(1)), "at": m.start(), "text": m.group(0).strip()})
    for m in PIECES_PER_LF.finditer(text):
        out.append({"kind": "pieces_per_lf", "value": _f(m.group(1)), "at": m.start(), "text": m.group(0).strip()})
    for m in WASTE.finditer(text):
        kind = _waste_kind(text, m)
        out.append({"kind": "waste", "value": _f(m.group(1) or m.group(2)), "at": m.start(), "text": m.group(0).strip(),
                    **({"material_kind": kind} if kind else {})})
    out.sort(key=lambda x: x["at"])
    for x in out:
        x.pop("at")
    return out


def _numbers(args) -> list[float]:
    found = []

    def walk(v):
        if isinstance(v, bool):
            return
        if isinstance(v, (int, float)):
            found.append(float(v))
        elif isinstance(v, dict):
            for x in v.values():
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)
    walk(args)
    return found


def missing(stated: list[dict], args) -> list[dict]:
    """The stated items no number of the assistant's request carries (a waste of 10 is carried as 10 or 0.10)."""
    have = _numbers(args)

    def carried(x):
        want = [x["value"]] + ([x["value"] / 100] if x["kind"] == "waste" else [])
        return any(abs(h - w) <= 1e-6 * max(1.0, abs(w)) for h in have for w in want)
    return [x for x in stated if not carried(x)]


def describe(items: list[dict]) -> str:
    return "; ".join(f"{x['text']} ({x['kind'].replace('_', ' ')})" for x in items)


def by_kind(stated: list[dict], args) -> list[str]:
    """A waste the person said by material reaches every finish of it: a request's waste change of the same figure that
    lists finish tags only gets the material too (estimate_changes then adds the base / trim of that material). Changes
    args in place; returns what it added, for the card."""
    added = []
    for x in stated:
        if x["kind"] != "waste" or not x.get("material_kind"):
            continue
        for ch in (args or {}).get("changes") or []:
            if not isinstance(ch, dict) or ch.get("kind") != "waste" or ch.get("material_kind"):
                continue
            try:
                pct = float(ch.get("waste_pct"))
            except (TypeError, ValueError):
                continue
            if any(abs(pct - w) <= 1e-6 * max(1.0, w) for w in (x["value"], x["value"] / 100)):
                ch["material_kind"] = x["material_kind"]
                added.append(f"{x['text']}: every {x['material_kind']} finish")
    return added
