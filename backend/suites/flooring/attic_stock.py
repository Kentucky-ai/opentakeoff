"""Attic stock — the maintenance material a spec makes the bidder furnish to the owner.

Almost every Division 9 spec section carries a MAINTENANCE MATERIAL SUBMITTALS
clause: "furnish extra materials … equal to N percent of the amount installed".
It is real product the bidder buys, cartons, labels and hands over at closeout, and it is
NOT waste — waste covers cuts that go in the dumpster, attic stock goes on a shelf.
Two consequences the engine has to honour:

  • it is figured on the INSTALLED amount, never on the wasted order quantity
    (3% attic on a 10%-waste job is 1.03 × installed, not 1.03 × 1.10), and
  • it gets its own line so it can be named in the proposal and picked up at
    closeout — buried inside a waste factor it becomes invisible.

This module is the READER: a deterministic scan of the project's own documents for
the clause and the percentage. It proposes; the estimator confirms, because a spec
book can carry several clauses and only some of them are Division 9.
"""
from __future__ import annotations

import re

from modules.estimator_guide.model import AtticStockReq

# "… equal to 3 percent of amount installed", "… 5% of the quantity installed".
# The percentage is anchored to "installed" ON PURPOSE — a spec is full of stray
# percentages (25 percent movement capability, 19 percent moisture content) and only
# the ones measured against what's installed are a furnish-extra quantity.
_PCT = re.compile(
    r"(\d{1,2}(?:\.\d+)?)\s*(?:percent|%)\s+of\s+(?:the\s+)?(?:total\s+)?"
    r"(?:amount|quantity|area|number)\s+(?:of\s+each\s+\w+\s+)?installed",
    re.I,
)
# The clause's own label — "Tile and Trim Units:", "Grout:", "Carpet Tile:" — which
# sits at the head of the sentence, not immediately before the percentage ("Grout:
# Furnish quantity of grout equal to 3 percent…"). So: the LAST "Label:" anywhere in
# the run-up. No '.' in the class, which is what stops it swallowing the sentence
# before it ("…size indicated.2.Grout:" yields "Grout").
_LABEL = re.compile(r"([A-Za-z][A-Za-z0-9 /,'&-]{2,60}):")
_SECTION = re.compile(r"\b(0?9\s?\d{2}\s?\d{2}|0?9\d{4})\b")

# label keyword -> (estimate-line roles it covers, item-label filter). A grout clause
# must land on the grout row and nothing else; a tile-and-trim clause covers the field
# material AND the tile base, which the takeoff books as a `base` role.
_ROUTES: tuple[tuple[tuple[str, ...], tuple[list[str], str]], ...] = (
    (("grout",), (["sundry"], "grout")),
    (("mortar", "thinset", "thin-set"), (["sundry"], "mortar")),
    (("base", "trim unit", "trim units"), (["finish", "base"], "")),
    (("tile", "stone", "terrazzo"), (["finish", "base"], "")),
    (("carpet", "resilient", "vinyl", "lvt", "plank", "rubber", "wood", "flooring", "material"),
     (["finish"], "")),
)


def _route(label: str) -> tuple[list[str], str]:
    low = label.lower()
    for words, route in _ROUTES:
        if any(w in low for w in words):
            return (list(route[0]), route[1])
    return (["finish"], "")


def detect_in_text(pages: list[str], filename: str = "") -> list[AtticStockReq]:
    """Every furnish-extra clause in this document, one AtticStockReq each.

    Deduped on (pct, roles, match): a spec book repeats the same clause across
    sections and the estimator should see one requirement, not nine."""
    out: list[AtticStockReq] = []
    seen: set = set()
    for i, raw in enumerate(pages):
        text = re.sub(r"[ \t]+", " ", raw or "")
        section = ""
        for m in _PCT.finditer(text):
            head = text[max(0, m.start() - 200):m.start()]
            hits = _LABEL.findall(head)
            label = (hits[-1].strip() if hits else "").strip(" .-")
            if not label or len(label) < 3:
                # unlabelled clause ("Furnish extra materials … 5 percent of amount
                # installed") — the section is the only name it has
                label = "extra materials"
            sec = _SECTION.search(text[max(0, m.start() - 3000):m.start()])
            section = (sec.group(1) if sec else section)
            roles, match = _route(label)
            key = (round(float(m.group(1)), 2), tuple(roles), match)
            if key in seen:
                continue
            seen.add(key)
            where = " · ".join(x for x in (filename, f"page {i + 1}", section and f"§{section}") if x)
            out.append(AtticStockReq(
                pct=float(m.group(1)), roles=roles, match=match, label=label,
                source=f"maintenance material submittal — {label} ({where})".strip(),
            ))
    return out


def detect(project_id: str, max_pages: int = 200) -> list[AtticStockReq]:
    """Scan the project's source PDFs. Text layer only — a scanned spec book gives
    nothing back and says so by returning [] (the estimator sets it by hand)."""
    import store

    from modules.estimator_guide import pdf_ops   # noqa: F401  (import parity w/ pipeline)

    found: list[AtticStockReq] = []
    seen: set = set()
    src = store.PROJECTS_DIR / project_id / "source"
    if not src.exists():
        return []
    budget = max_pages
    for fp in sorted(src.glob("*.pdf")):
        if budget <= 0:
            break
        try:
            import pdfdoc
            pages = pdfdoc.raw_text_pages(fp, budget)
        except Exception:  # noqa: BLE001 — an unreadable/encrypted PDF is not an error here
            continue
        budget -= len(pages)
        for req in detect_in_text(pages, fp.name):
            key = (round(req.pct, 2), tuple(req.roles), req.match)
            if key not in seen:
                seen.add(key)
                found.append(req)
    return found
