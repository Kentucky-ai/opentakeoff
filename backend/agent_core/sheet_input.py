"""Any image model in the company's My models, run by the Assistant on the project's own sheets (owner 2026-12-01:
"whatever model is added to their models they should be able to call with their LLM").

A catalogue model that reads a picture (its input schema has ``image``) cannot be fed by the language model itself: it
names sheets ("A101", "A-101.pdf"), never a base64 picture. When ``run_model`` is asked to run such a model on sheets
(``sheet`` / ``sheets``, or a ``sheet_id`` that is not a platform sheet number), each sheet is drawn here at the
model's scale from the sheet's set scale and sent as ``image`` with ``px_per_ft``, one call per sheet (billed per sheet
by the platform). The answer's items, in the picture's pixels, come back as page fractions on that sheet, so
adapter.place puts them on the canvas as pending suggestions like any other model's.
"""
from __future__ import annotations

import base64
from pathlib import Path

DEFAULT_PX_PER_FT = 20.0
# the scale each Kentucky AI plan model was trained at (plan_models.MODELS); any other model reads at the default
KNOWN_PX_PER_FT = {"wall-detector": 24.0}
MAX_PIXELS = 60_000_000


import re

_SHEET_NAME = re.compile(r"^(?:[^\\/]{1,120}\.pdf(?:#\d+)?|[A-Za-z]{1,4}[-. ]?\d{1,4}(?:\.\d{1,3})?[A-Za-z]?)$", re.I)


class SheetInputError(ValueError):
    pass


def reads_pictures(entry) -> bool:
    props = (getattr(entry, "input_schema", None) or {}).get("properties") or {}
    return "image" in props


def _refs(inputs: dict) -> list[str] | None:
    """The sheets the language model named, or None when it sent the model's own input (a picture, a PDF, a platform
    sheet number)."""
    named = [inputs[k].strip() for k in ("image", "pdf") if isinstance(inputs.get(k), str) and inputs[k].strip()]
    names = [v for v in named if _SHEET_NAME.match(v)]
    if names:                                      # a sheet or file name where the picture goes ("A-101.pdf", "A101")
        return names
    if named:
        return None                                # the model's own picture or PDF, base64
    sid = inputs.get("sheet_id")
    if isinstance(sid, int) and not isinstance(sid, bool):
        return None
    refs = inputs.get("sheets") or inputs.get("sheet") or (sid if isinstance(sid, str) else None)
    if isinstance(refs, (str, int)):
        refs = [refs]
    return [str(r).strip() for r in refs or [] if str(r).strip()]


def _sheet_keys(project_id: str) -> dict:
    """alias (lower case) -> canvas sheet key: the plan index's aliases (adapter._project_sheets) plus every source PDF's
    pages by file name, with and without .pdf (A-101.pdf, A-101, A-101.pdf#2)."""
    import pdfdoc
    import store
    from . import adapter
    out = dict(adapter._project_sheets(project_id))
    src = store.PROJECTS_DIR / project_id / "source"
    for f in sorted(src.glob("*.pdf")) if src.is_dir() else []:
        try:
            with pdfdoc.open_pdf(f) as doc:
                n = doc.page_count
        except Exception:  # noqa: BLE001 - an unreadable file is simply not a sheet here
            continue
        for p in range(1, n + 1):
            key = f.name if p == 1 else f"{f.name}#{p}"
            for alias in ({f.name, f.stem, f"{f.name}#1"} if p == 1 else {key, f"{f.stem}#{p}"}):
                out.setdefault(alias.lower(), key)
    return out


def _resolve(project_id: str, ref: str, keys: dict) -> str:
    k = keys.get(ref.lower()) or keys.get(ref.lower().replace(" ", "")) or keys.get(ref.lower().replace("-", ""))
    if not k:
        squashed = {a.replace("-", "").replace(" ", ""): v for a, v in keys.items()}
        k = squashed.get(ref.lower().replace("-", "").replace(" ", ""))
    if not k:
        names = sorted({v for v in keys.values()})[:12]
        raise SheetInputError(f"no sheet {ref!r} in this project" + (f"; its sheets: {', '.join(names)}" if names else ""))
    return k


def plan(entry, inputs: dict, project_id: str, screen_sheet: str = "") -> list[dict] | None:
    """The per-sheet calls for a picture model run on named sheets -> [{"sheet", "inputs", "size"}], or None to call the
    model with the inputs as given. Raises SheetInputError (no such sheet, no scale, too big)."""
    if not project_id or not reads_pictures(entry):
        return None
    refs = _refs(inputs)
    if refs is None:
        return None
    if not refs and screen_sheet:
        refs = [screen_sheet]                      # "run it on this sheet": the one on the person's screen
    if not refs:
        raise SheetInputError("name the sheet to run it on (its number as printed, e.g. A101, or its file name)")
    import door_detect
    import main
    import page_tools
    import pdfdoc
    import store
    keys = _sheet_keys(project_id)
    ann = main._read_annotations(project_id)
    slug = str((getattr(entry, "model", None) or {}).get("slug") or getattr(entry, "slug", "") or "")
    pxf = float(inputs.get("px_per_ft") or KNOWN_PX_PER_FT.get(slug, DEFAULT_PX_PER_FT))
    props = (getattr(entry, "input_schema", None) or {}).get("properties") or {}
    rest = {k: v for k, v in inputs.items()      # the model's own options only (score_threshold, ...): no stray keys
            if k in props and k not in ("sheet", "sheets", "sheet_id", "image", "pdf", "page", "px_per_ft", "auto_scale")}
    calls = []
    for ref in refs:
        key = _resolve(project_id, ref, keys)
        upp = door_detect._sheet_upp(ann, key)
        if not upp:
            raise SheetInputError(f"set the scale of {ref} first: the model reads the sheet at a known size")
        file, page = page_tools.parse_key(key)
        source = store.PROJECTS_DIR / project_id / "source" / Path(file).name
        z = pxf * 2.0 * upp                          # render px per PDF point (canvas px = 2 pt; upp = feet per canvas px)
        with pdfdoc.open_pdf(source) as doc:
            W, H = doc[page - 1].rect.width, doc[page - 1].rect.height
        if W * z * H * z > MAX_PIXELS:
            raise SheetInputError(f"{ref} is too large at its scale for this model; check the sheet's scale")
        png = pdfdoc.render_png(source, page, scale=z)
        calls.append({"sheet": key, "size": {"width": W * z, "height": H * z},
                      "inputs": {**rest, "image": base64.b64encode(png).decode(), "px_per_ft": pxf}})
    return calls


def _norm(pts, w, h):
    return [[round(min(1.0, max(0.0, float(p[0]) / w)), 6), round(min(1.0, max(0.0, float(p[1]) / h)), 6)] for p in pts]


def items(answer: dict, call: dict, project_id: str = "") -> list[dict]:
    """The model's items on one sheet as adapter items in page fractions: a box -> its box (a count), an outline with a
    length (a wall) -> its centreline (a run), any other outline -> an area. Items in the sheet's existing (E) area are
    left out (existing_zone)."""
    out = _items(answer, call)
    if not project_id or not out:
        return out
    import existing_zone
    pts = [existing_zone.centre(r.get("polyline") or r.get("polygon") or [r["box"][:2], r["box"][2:]]) for r in out]
    return [r for r, f in zip(out, existing_zone.flags(project_id, call["sheet"], pts)) if not f]


def _items(answer: dict, call: dict) -> list[dict]:
    size = answer.get("image_size") if isinstance(answer.get("image_size"), list) else None
    w, h = (float(size[0]), float(size[1])) if size else (call["size"]["width"], call["size"]["height"])
    from . import adapter
    out = []
    for it in adapter._items(answer):
        cls = it.get("label") or it.get("class") or it.get("name") or "item"
        row = {"class": cls, "confidence": it.get("confidence", it.get("score")), "sheet": call["sheet"]}
        poly = it.get("polygon") if isinstance(it.get("polygon"), list) and len(it.get("polygon") or []) >= 3 else None
        shape = it.get("shape") or answer.get("shape")
        if poly and it.get("length_ft"):
            length = float(it["length_ft"])
            try:
                import plan_models
                line = plan_models.centreline(poly)
                px_per_ft = float(call["inputs"].get("px_per_ft") or 0)
                along = plan_models.polyline_length(line) / px_per_ft if line and px_per_ft else 0.0
                if along > length * plan_models.BENT_RATIO:
                    length = along          # a wall that turns a corner: measured along it (the model gives its long side)
            except Exception:  # noqa: BLE001 - no centreline: the outline's long side stands in
                line = None
            row.update(polyline=_norm(line or poly[:2], w, h), length_lf=round(length, 2))
        elif poly and shape not in ("box",):
            row.update(polygon=_norm(poly, w, h), **({"area_sf": it["area_sf"]} if it.get("area_sf") else {}))
        else:
            b = it.get("bbox") or it.get("box")
            if poly:
                xs, ys = [p[0] for p in poly], [p[1] for p in poly]
                b = [min(xs), min(ys), max(xs), max(ys)]
            elif isinstance(b, list) and len(b) == 4 and it.get("bbox") is not None and answer.get("image_size"):
                b = [b[0], b[1], b[0] + b[2], b[1] + b[3]]   # the platform's bbox is [left, top, width, height]
            if not (isinstance(b, list) and len(b) == 4):
                continue
            n = _norm([[b[0], b[1]], [b[2], b[3]]], w, h)
            row["box"] = [n[0][0], n[0][1], n[1][0], n[1][1]]
        out.append(row)
    return out
