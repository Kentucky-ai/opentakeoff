"""Post-extraction sanity check — defends against prompt-injection-style
hallucinations by verifying every extracted product's name OR manufacturer
appears somewhere in the source PDFs' text layer.

Flag-only: never drops a product. Estimators see the flagged items so they can
verify against the docs. A flag means *I, OpenTakeoff, cannot find this product's
name or manufacturer anywhere in the text layer of your uploaded PDFs — please
verify it's real before pricing.*
"""
from __future__ import annotations

import re
from typing import Iterable

from modules.estimator_guide.model import Flag, WorksheetModel


_WS = re.compile(r"\s+")


def _norm(s: str) -> str:
    """Lowercase + collapse whitespace + strip dashes/spaces. Aggressive
    normalization to match 'CPT-1' to 'cpt1' and 'shaw industries' to 'shawindustries'."""
    return _WS.sub("", (s or "").lower()).replace("-", "").replace(".", "")


def _haystack(pdfs: list[dict]) -> str:
    """Build one big normalized text blob from every uploaded PDF's text layer.
    Best-effort: PDFs without a text layer (scanned) contribute nothing — those
    projects effectively skip the check (we don't have a way to verify scanned
    text against extracted names without an OCR pass).

    Out-of-process (pdf_ops): whole-document extract_text is pypdf's heaviest
    path, and this runs inside the parse thread — a grinder here starves the
    server (2026-07-09 wedge). A file that times out or crashes the worker
    contributes nothing, same as a scanned file."""
    from modules.estimator_guide import pdf_ops

    parts: list[str] = []
    from specifications.extraction import CURRENT
    binding=CURRENT.get()
    if binding:
        parts.extend(span['quote'] for item in (binding.get('requirements') or {}).get('bindings',[])
                     for span in item['spans'])
    for p in pdfs:
        b64 = p.get("b64")
        if not b64:
            continue
        try:
            parts.append(pdf_ops.run_op("text_blob", {"b64": b64},
                                        timeout_s=pdf_ops.OP_TIMEOUT_S)["text"])
        except Exception:  # noqa: BLE001
            continue
    return _norm(" ".join(parts))


def check_products(model: WorksheetModel, pdfs: list[dict]) -> int:
    """Append a Flag for every product whose name AND manufacturer are absent
    from the source PDF text. Returns the number of flags added."""
    if not model.products:
        return 0
    hay = _haystack(pdfs)
    if not hay or len(hay) < 40:
        return 0  # no text layer at all — can't verify, don't flag noise
    added = 0
    for i, p in enumerate(model.products):
        if not p.name and not p.manufacturer:
            continue
        name_n = _norm(p.name)
        mfr_n = _norm(p.manufacturer)
        # Hit if either appears as a substring; for very short names (< 4 chars)
        # require a longer leading slug match to avoid false-positives like "F-1".
        if len(name_n) >= 4 and name_n in hay:
            continue
        if len(mfr_n) >= 4 and mfr_n in hay:
            continue
        model.flags.append(Flag(
            id=f"sanity-{i:03d}",
            condition=f"sanity:unverified_product · {p.name}" + (f" ({p.manufacturer})" if p.manufacturer else ""),
            why_out_of_bounds=(
                "This product's name and manufacturer were not found in the "
                "text layer of the uploaded PDFs. It may be a hallucination or "
                "may live on an image-only page; verify against the source before pricing."
            ),
            refs=[p.source_sheet] if p.source_sheet else [],
            status="needs_review",
        ))
        added += 1
    return added


# Fields grounded against the source text. size is EXCLUDED — its dimension formatting
# ('12" x 24"') fragments in the text layer and would false-flag; and its hallucination
# rate is low. mfr/product/color are the invented-in-blank-cell offenders (mfr ~0.48,
# product_color ~0.56) — and #128 now seeds these straight into the condition finish-row.
_GROUNDED_FS_FIELDS = ("manufacturer", "product", "color")


def check_finish_schedule(model: WorksheetModel, pdfs: list[dict], *, clear: bool = False) -> int:
    """Anti-hallucination pass on the finish schedule: a mfr/product/color the model filled
    that is ABSENT from the source PDF text layer is a likely invention (the blank-cell
    hallucination the eval measures). Flags the row for review (review_reasons
    'unverified:<field>', confidence→review); with clear=True also blanks the unverified
    field ('blank beats guessed', the prompt's own rule). SKIPS scanned docs with no text
    layer — can't verify a vision read against an empty text layer, so we don't false-flag.
    Returns the number of rows flagged."""
    rows = model.finish_schedule
    if not rows:
        return 0
    hay = _haystack(pdfs)
    if not hay or len(hay) < 40:
        return 0  # no text layer (scanned) — can't ground; don't flag noise
    flagged = 0
    for r in rows:
        unverified = []
        for f in _GROUNDED_FS_FIELDS:
            vn = _norm(getattr(r, f, "") or "")
            if len(vn) >= 4 and vn not in hay:      # short values (< 4 chars) skipped — noise
                unverified.append(f)
        if not unverified:
            continue
        for f in unverified:
            reason = f"unverified:{f}"
            if reason not in r.review_reasons:
                r.review_reasons.append(reason)
            if clear:
                setattr(r, f, "")
        r.needs_review = True
        if r.confidence == "high":
            r.confidence = "review"
        flagged += 1
    return flagged
