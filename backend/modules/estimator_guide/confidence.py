"""Per-row review flagging for the finish schedule — the human-confirm lane.

Turns the signals the eval empirically validated into a per-row confidence band +
ranked review reasons, so the estimator's attention goes to the rows most likely to be
wrong — and those corrections feed the learning flywheel (corrections.py). Signals:

  * single_model   — only one extraction backend emitted this tag. One-model-only rows
                     score 84.5% precision vs 97.8% for rows both models agree on.
  * no_spec        — tag present but manufacturer/product/color/size ALL blank; ~58% of
                     such rows are spurious.
  * near_duplicate — a one-model-only tag that is a one-LETTER deletion of a tag BOTH
                     models agreed on, same trailing number (single-model M1 vs agreed
                     MT1; AT3 vs ACT3): the OCR-garble signature on poor scans — one
                     model mis-read a real tag. Gated on single_model + an agreed
                     neighbor so legit distinct pairs (T-1 vs MT-1, CT1 vs CT10, both
                     real) are NOT flagged.

Flag-only — never drops a row (dropping was measured to cost recall). A row with no
reasons is 'high' confidence and can be auto-accepted; anything flagged is 'review'.
"""
from __future__ import annotations

import re
from typing import Iterable, Optional

_SPEC = ("manufacturer", "product", "color", "size")

# Generic construction TYPES that belong in `description`, not `product`. When one of these
# is the whole product value AND there's no model/style number, the parser almost certainly
# put the finish TYPE where the orderable style/Material-ID belongs — a *populated, plausible,
# all-models-agree* value that scores 0 on product_color yet reads as high-confidence, so
# nothing else flags it. This is the one review signal that can see the ~0.45 product_color
# failure. Prompt discipline is the real fix; this makes the residue visible for the flywheel.
_GENERIC_TYPE_RE = re.compile(
    r"^(tufted|cut\s*(and|&)?\s*loop|loop pile|glue[- ]?down|broadloom|sheet vinyl|"
    r"vinyl composition( tile)?|porcelain( tile| plank)?|ceramic tile|luxury vinyl( tile| plank)?|"
    r"carpet( tile| base)?|walk[- ]?off( mat| logo)?|rubber( base| tile)?|cove base|quarry tile|"
    r"lvt|lvp|vct|terrazzo|epoxy|sealed concrete|resilient( base| sheet)?)\b", re.I)


def _looks_like_type(product: str) -> bool:
    """True when `product` is a bare generic finish-type phrase with no model/style number
    (e.g. 'Tufted Cut and Loop') — the type-in-product error. A real style/ID carries a
    number ('700 Series', 'Material ID #271607') or a non-type name ('Scene Shift') → not flagged."""
    p = str(product or "").strip()
    return bool(p) and _GENERIC_TYPE_RE.search(p) is not None and re.search(r"\d", p) is None


def _norm(tag) -> str:
    return re.sub(r"[\s\-._]+", "", str(tag or "").upper())


def _stem_num(ntag: str):
    """Split a normalized tag into (alpha_stem, numeric_suffix); (None, None) if it
    isn't a plain letters+digits mark (so option-suffixed tags are never near-dup'd)."""
    m = re.match(r"^([A-Z]+)(\d+)$", ntag)
    return (m.group(1), m.group(2)) if m else (None, None)


def _subseq_minus_one(short: str, long: str) -> bool:
    """True if `short` is `long` with exactly one character deleted (order preserved)."""
    if len(long) != len(short) + 1:
        return False
    i = 0
    for c in long:
        if i < len(short) and short[i] == c:
            i += 1
    return i == len(short)


def _near_dup(a: str, b: str) -> bool:
    """Same trailing number, alpha stems one insertion/deletion apart (the garble shape)."""
    sa, na = _stem_num(a)
    sb, nb = _stem_num(b)
    if sa is None or sb is None or na != nb or sa == sb:
        return False
    return _subseq_minus_one(sa, sb) or _subseq_minus_one(sb, sa)


def agreement_tags(primary: Iterable[dict], secondary: Iterable[dict]) -> set:
    """Normalized tags emitted by BOTH backends — the high-confidence set. Compute this
    at merge time (while both models' outputs exist) and thread it to annotate_review."""
    pa = {_norm(r.get("tag")) for r in (primary or []) if r.get("tag")}
    pb = {_norm(r.get("tag")) for r in (secondary or []) if r.get("tag")}
    pa.discard(""); pb.discard("")
    return pa & pb


def annotate_review(rows: list[dict], *, both_tags: Optional[set] = None) -> list[dict]:
    """Annotate each row dict IN PLACE with needs_review / review_reasons / confidence.

    ``both_tags`` is the set of tags both backends produced (from agreement_tags); pass
    None in single-model mode — the single_model signal is then skipped. no_spec and
    near_duplicate need only the rows themselves, so they always apply."""
    for r in rows:
        nt = _norm(r.get("tag"))
        reasons: list[str] = [reason for reason in r.get('review_reasons', [])
                              if isinstance(reason, str) and reason.startswith('unverified:source_')]
        is_single = both_tags is not None and bool(nt) and nt not in both_tags
        if is_single:
            reasons.append("single_model")
        if not any(str(r.get(f) or "").strip() for f in _SPEC):
            reasons.append("no_spec")
        # A garble is a one-model-only tag that mis-reads a tag BOTH models agreed on.
        # Gating on single_model + an agreed neighbor avoids flagging legit distinct pairs.
        if is_single and any(_near_dup(nt, o) for o in both_tags):
            reasons.append("near_duplicate")
        # product looks like a finish TYPE, not the orderable style/Material-ID (the ~0.45
        # product_color error) — flag so a reviewer can correct it (and seed the flywheel).
        if _looks_like_type(r.get("product")):
            reasons.append("product_looks_like_type")
        r["needs_review"] = bool(reasons)
        r["review_reasons"] = reasons
        r["confidence"] = "review" if reasons else "high"
    return rows
