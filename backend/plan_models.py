"""Windows and walls from the company's Kentucky AI plan models (2026-12-01, windows & walls lane).

The door model is Kentucky AI's door detector v2 (door_detect.py). The window & storefront detector and the wall detector do not
ship with the app: they are Kentucky AI models the company adds in My models, and every call goes through the platform
with the app's sign-in token, exactly like the hosted door path (``kentucky_ai.call("hosted_models", ...)``):

  discovery  GET  /api/ka/v1/tools                      the company's catalogue; the model must be in My models
  predict    POST /api/ka/v1/models/<slug>/predict       one rendered sheet in, the model's finds out

The app holds no model key, no model host and no price: the platform meters the call (charged per sheet, on an answer
only) and forwards it to wherever the model runs. The slugs are OTP_WINDOW_DETECT_MODEL (default ``window-detector``)
and OTP_WALL_DETECT_MODEL (default ``wall-detector``).

The contract the app sends and reads (the platform's adapter turns the model server's own answer into this shape):

  request   {"inputs": {"image_png_b64": <the sheet rendered at px_per_ft>, "px_per_ft": <the model's scale>}}
  windows   {"boxes": [[x0, y0, x1, y1, score, class], ...]}          render px; class 0 window, 1 storefront
            (also read: {"windows": [{"box"|"bbox": [...], "score", "class"|"subtype"}]})
  walls     {"walls": [{"points": [[x, y], ...], "score", "class"|"subtype", "thickness_px"?}]}   render px centrelines
  floors    {"floors": [{"points": [[x, y], ...], "score", "class"|"label"|"finish"?}]}   render px outlines (also read:
            {"polygons": [...]} / {"rooms": [...]}); the request also carries "pdf_page_b64", the sheet as a one-page PDF
            (also read: {"segments": [[x0, y0, x1, y1, score, class(, thickness_px)], ...]} and
             {"polygons": [{"points": [...], "score", "class"}]}: a wall's outline, reduced to its centreline here)
  either may be wrapped in {"outputs": {...}}; ``charged_credits`` beside it is passed on.

What a sheet's read holds is kept beside the project (index/plan_models/<kind>.json), so opening the panel again costs
nothing; "Find again" is the only thing that calls the model again. Nothing is written to the takeoff: the person
reviews the finds (project_record/model_suites.py links them to the window schedule and the wall types).
"""
from __future__ import annotations

import base64
import json
import logging
import math
import os
import re
import threading
import time
from pathlib import Path

log = logging.getLogger("otp.plan_models")
BENT_RATIO = 1.15     # a centreline this much longer than the model's length: the wall turns a corner
TIMEOUT_S = 290.0     # the platform waits up to 240 s for a cold model; the web server allows 300 s
MAX_PIXELS = 60_000_000
STATUS_TTL_S = 60.0

MODELS: dict[str, dict] = {
    "windows": {"env": "OTP_WINDOW_DETECT_MODEL", "slug": "window-detector", "px_per_ft": 20.0, "shape": "boxes",
                "classes": ["window", "storefront"], "noun": "window detector",
                "trade": "doors_windows", "words": ("window", "windows", "storefront", "storefronts", "glazing")},
    # the wall model reads the vector page (its service: "pdf_b64 (recommended)"; 5 channels drawn from the linework, its walls
    # snapped to it): the sheet goes as a one-page PDF beside the picture and the platform sends the model the PDF (owner
    # 2026-12-01: "we are not doing something the right way for the wall model to work")
    "walls": {"env": "OTP_WALL_DETECT_MODEL", "slug": "wall-detector", "px_per_ft": 24.0, "shape": "lines",
              "classes": ["interior", "exterior", "existing_poche"], "noun": "wall detector", "pdf": True,
              "trade": "framing", "words": ("wall", "walls", "partition", "partitions", "framing", "drywall", "studs")},
}
# Ready for a floors model, not offered (owner 2026-12-01: there is no floors model yet). Adding one is moving this entry
# into MODELS: the takeoff tool, the plan-model routes (main.PLAN_MODEL_KINDS) and the procedures take it from there.
NOT_OFFERED = {
    # the floors model reads the vector page itself (its /v1/health: "input: vector PDF page only"): the sheet goes as a
    # one-page PDF beside the picture. Its areas' labels are the model's own (no fixed class list).
    "floors": {"env": "OTP_FLOOR_DETECT_MODEL", "slug": "floor-detector", "px_per_ft": 24.0, "shape": "areas",
               "classes": [], "noun": "floor detector", "pdf": True,
               "trade": "floors", "words": ("floor", "floors", "flooring", "floor area", "floor areas")}
}
# The door detector is its own service (door_detect: its reads tie to the door schedule and swing); listed here so the
# takeoff tool and the procedures find it the same way as the plan models.
DOOR_MODEL = {"slug": "kai-door-detector", "noun": "door detector", "trade": "doors_windows",
              "words": ("door", "doors", "door frames", "openings")}


# ── one registry for every takeoff model (owner 2026-12-03: "this should work whenever a new model is added") ──────────
# A model is one MODELS entry: its shape (boxes / lines / areas) decides how its finds are read, stored, shown and
# quantified (EA / LF / SF); its "trade" is the procedure its finds feed (conditions, schedule ties); its "words" are what
# a person calls the object. The takeoff tool, the plan-model routes and the procedures all read it from here.
def takeoff_objects(catalogue: bool = True) -> dict[str, dict]:
    """{object: {"kind", "slug", "trade", "words", "shape"}}: doors, every offered plan model and, with ``catalogue``,
    every other drawing model in the company's My models (catalogue_models: no code per model)."""
    out = {"doors": {"kind": "doors", "slug": DOOR_MODEL["slug"], "trade": DOOR_MODEL["trade"],
                     "words": DOOR_MODEL["words"], "shape": "boxes", "noun": DOOR_MODEL["noun"]}}
    for kind, m in MODELS.items():
        out[kind] = {"kind": kind, "slug": slug(kind), "trade": m.get("trade") or kind,
                     "words": tuple(m.get("words") or (kind,)), "shape": m["shape"], "noun": m["noun"]}
    if catalogue:
        for s_, m in catalogue_models().items():
            out[s_] = {"kind": s_, "slug": s_, "trade": "model:" + s_, "words": m["words"], "shape": "generic",
                       "noun": m["noun"], "generic": True}
    return out


def _norm_words(text: str) -> str:
    return " " + re.sub(r"[^a-z0-9]+", " ", str(text or "").lower()).strip() + " "


# a model's word that names something else here: "wall finishes" are painted / tiled faces, "curtain wall" is glazing,
# "door hardware" is a schedule of sets, "demo walls" come out (architecture review 2026-12-03)
_NOT_THE_OBJECT_AFTER = r"(finish|finishes|base|covering|coverings|tile|paint|painting|hardware|schedule|schedules|" \
                        r"treatment|treatments|protection|signage|blinds|film|frames? only)"
_NOT_THE_OBJECT_BEFORE = r"(curtain|demo|demolition|demolish|existing|remove|removed|removal|retaining|shear|party)"
# a finish trade's verb before the object ("paint the walls", "tile the walls"): the finish, not the object itself
_NOT_THE_OBJECT_VERB = r"\b(paint|painting|repaint|patch|skim|wallpaper|finish|finishing|tile|tiling|cover|covering)" \
                       r"(\s+(the|all|every|all the|of the|those|these))?\s*$"


def object_for(what: str, catalogue: bool = True) -> str | None:
    """The one takeoff object a person's words name ("doors", "a walls takeoff", "storefront", "HVAC equipment" when the
    company has such a model), or None. Whole words only; a word that names something else here ("wall finishes",
    "curtain wall", "door hardware") is not the object; two objects ("doors and windows") are a trade's takeoff, not one
    model's. The longest match wins; on a tie the company's own catalogue model does, and its slug said outright always
    does."""
    said = _norm_words(what)
    hits: dict[str, tuple] = {}
    for obj, o in takeoff_objects(catalogue).items():
        for w in (obj, o["slug"], *o["words"]):
            n = _norm_words(w)
            if not n.strip():
                continue
            for m in re.finditer(re.escape(n.strip()), said):
                if said[m.start() - 1:m.start()] != " " or said[m.end():m.end() + 1] != " ":
                    continue
                if re.match(r"\s*" + _NOT_THE_OBJECT_AFTER + r"\b", said[m.end():]) or \
                        re.search(r"\b" + _NOT_THE_OBJECT_BEFORE + r"\s*$", said[:m.start()]) or \
                        re.search(_NOT_THE_OBJECT_VERB, said[:m.start()]):
                    continue
                score = (len(n) + (1000 if w in (obj, o["slug"]) and "-" in w else 0), 1 if o.get("generic") else 0)
                if obj not in hits or score > hits[obj]:
                    hits[obj] = score
    if not hits:
        return None
    best = max(hits, key=hits.get)
    # a second object named on its own ("doors and windows"): not one model's takeoff. One object's words inside the
    # other's ("window" inside "window detector") is the same ask, so only objects whose words do not overlap count.
    others = [k for k in hits if k != best and not _overlap(best, k, said, catalogue)]
    return None if others else best


def _overlap(a: str, b: str, said: str, catalogue: bool) -> bool:
    """Whether every place b's words match in what was said lies inside a match of a's (the same words, not a second
    object)."""
    objs = takeoff_objects(catalogue)
    spans = lambda k: [(m.start(), m.end()) for w in (k, objs[k]["slug"], *objs[k]["words"])   # noqa: E731
                       if _norm_words(w).strip()
                       for m in re.finditer(r"(?<= )" + re.escape(_norm_words(w).strip()) + r"(?= )", said)]
    sa, sb = spans(a), spans(b)
    return bool(sb) and all(any(x0 <= y0 and y1 <= x1 for x0, x1 in sa) for y0, y1 in sb)


def kind_for_trade(trade: str) -> str | None:
    """The plan model whose finds a trade's procedure reads (framing -> walls, doors_windows -> windows, model:<slug> ->
    that catalogue model)."""
    t = str(trade or "").strip().lower()
    if t.startswith("model:"):
        return t[6:] or None
    return next((k for k, m in MODELS.items() if t in (k, m.get("trade"))), None)


# ── any drawing model in the company's My models (owner 2026-12-03: "if i add an HVAC equipment and duct model tomorrow
# that should just work on an m101 page that i call it on") ──────────────────────────────────────────────────────────
# The platform describes every model in /v1/tools: its name, what it finds (output.classes), whether an item is a box or
# an outline (output.shape) and whether it needs the image's scale (input_schema px_per_ft). Its answer is always the same
# shape (predictions: label, confidence, bbox, polygon in the image's pixels). So a model nobody wrote code for runs a
# takeoff: a box is 1 EA, a long thin outline its LF along its centreline, a large outline its SF, any other outline 1 EA.
CATALOGUE_TTL_S = 120.0
GENERIC_PX_PER_FT = 24.0          # the scale a model with no stated one is shown the sheet at
_STOP = set("""a an and the of for with on in to by from model models detector detectors detection finder segmenter
segmentation counter count kai kentucky ai plan plans drawing drawings sheet sheets takeoff v1 v2 v3 v4 beta pro lite
yolo detr rf onnx ready made""".split())
_cat = {"at": 0.0, "rows": {}}
_cat_lock = threading.Lock()


def _plural(w: str) -> str:
    return w[:-1] + "ies" if w.endswith("y") and w[-2:-1] not in "aeiou" else w + ("es" if w.endswith(("s", "x", "ch", "sh")) else "s")


def model_words(name: str, slug_: str, classes) -> tuple[str, ...]:
    """What a person calls a model's object: its name ("HVAC Equipment & Duct Detector" -> "hvac equipment duct", "hvac",
    "equipment", "duct", "ducts"), its slug, and each class it finds ("supply_diffuser" -> "supply diffuser")."""
    words = []
    toks = [t for t in re.findall(r"[a-z0-9]+", f"{name}".lower()) if t not in _STOP and not t.isdigit()]
    if toks:
        words.append(" ".join(toks))
    for t in toks + [c for c in (str(c).lower().replace("_", " ").strip() for c in classes or []) if c]:
        if len(t) >= 3:
            words += [t, _plural(t)]
    words.append(slug_.lower())
    return tuple(dict.fromkeys(w for w in words if w))


def _known_slugs() -> set[str]:
    return {DOOR_MODEL["slug"], *(slug(k) for k in MODELS), *(m["slug"] for m in NOT_OFFERED.values())}


def catalogue_models(fresh: bool = False) -> dict[str, dict]:
    """{slug: {slug, noun, title, classes, out_shape: box|outline, px_per_ft, price_usd, words, description}}: every
    drawing model in the company's My models that has no code of its own here. {} signed out, unreachable or on a
    build without the platform client. Never raises."""
    now = time.monotonic()
    with _cat_lock:
        if not fresh and now - _cat["at"] < CATALOGUE_TTL_S:
            return dict(_cat["rows"])
    ka = _ka()
    rows: dict[str, dict] = {}
    try:
        if ka is None or not ka.signed_in_now():
            return {}                     # nothing kept: the catalogue is read again once signed in
        r = ka.call("hosted_models", "GET", "/v1/tools", timeout=30.0)
        if r.status_code >= 400:
            return dict(_cat["rows"])     # a refused read keeps the last good one, and is tried again next time
        js = r.json()
        known = _known_slugs()
        for row in (js.get("tools") if isinstance(js, dict) else js) or []:
            if not isinstance(row, dict) or not isinstance(row.get("model"), dict):
                continue
            m, out = row["model"], row.get("output") if isinstance(row.get("output"), dict) else {}
            s_ = str(m.get("slug") or row.get("slug") or "").strip()
            if (not s_ or s_ in known or not str(row.get("name") or "").endswith("_predict")
                    or out.get("shape") not in ("box", "outline")
                    or not row.get("in_my_models", row.get("added", row.get("enabled", True)))):
                continue
            classes = [str(c) for c in out.get("classes") or [] if str(c).strip()]
            noun = str(m.get("name") or row.get("title") or s_).strip()
            props = (row.get("input_schema") or {}).get("properties") or {}
            rows[s_] = {"slug": s_, "noun": noun, "title": noun, "classes": classes, "out_shape": out["shape"],
                        "px_per_ft": GENERIC_PX_PER_FT, "needs_px_per_ft": "px_per_ft" in props,
                        "price_usd": m.get("price_per_call_usd"), "description": str(row.get("description") or ""),
                        "words": model_words(noun, s_, classes)}
    except Exception:  # noqa: BLE001 - a catalogue that cannot be read offers no extra models; the built-in ones stand
        log.warning("catalogue models not read", exc_info=True)
        with _cat_lock:
            return dict(_cat["rows"])
    with _cat_lock:
        _cat.update(at=now, rows=rows)
    return dict(rows)


def forget_catalogue() -> None:
    with _cat_lock:
        _cat.update(at=0.0)
CACHE_VERSION = 1
# a kind's saved reads move on only when that kind's read changes: walls 2 carry their whole network (branches_norm) and
# faces (faces_norm, faces_ft); a windows read stays good (bumping one shared number made every saved window read stale,
# and reading them again is billed)
CACHE_VERSIONS = {"walls": 2}


def cache_version(kind: str) -> int:
    return CACHE_VERSIONS.get(kind, CACHE_VERSION)


class ModelError(Exception):
    def __init__(self, status: int, message: str, detail: dict | None = None):
        super().__init__(message)
        self.status = status
        self.detail = detail


def spec(kind: str) -> dict:
    if kind in MODELS:
        return MODELS[kind]
    c = catalogue_models().get(kind) or _generic_seen.get(kind)
    if c is None:
        raise ModelError(404, f"no plan model for {kind!r}")
    _generic_seen[kind] = c
    return {"slug": c["slug"], "px_per_ft": c["px_per_ft"], "shape": "generic", "out_shape": c["out_shape"],
            "classes": c["classes"], "noun": c["noun"], "generic": True, "trade": "model:" + c["slug"], "words": c["words"]}


_generic_seen: dict[str, dict] = {}     # a catalogue model once seen keeps its spec (its saved reads stay readable)


def slug(kind: str) -> str:
    m = spec(kind)
    return ((os.getenv(m["env"], "") if m.get("env") else "") or m["slug"]).strip()


def tool_name(kind: str) -> str:
    return slug(kind).replace("-", "_") + "_predict"


def _ka():
    try:
        import kentucky_ai
        return kentucky_ai
    except ImportError:
        return None


# ── whether the model can run ───────────────────────────────────────────────────────────────────────────────────────
_status_cache: dict = {}
_status_lock = threading.Lock()


def _catalogue_row(ka, kind: str) -> dict | None:
    r = ka.call("hosted_models", "GET", "/v1/tools", timeout=30.0)
    if r.status_code == 404:
        return None
    try:
        js = r.json()
    except ValueError as e:
        raise ModelError(502, "Kentucky AI returned an unreadable tool catalogue") from e
    rows = js.get("tools") if isinstance(js, dict) else js
    for row in rows or []:
        if isinstance(row, dict) and {slug(kind), tool_name(kind)} & {row.get("slug"), row.get("id"), row.get("name")}:
            return row if row.get("in_my_models", row.get("added", row.get("enabled", True))) else None
    return None


def _not_added(ka, kind: str) -> dict:
    add = ""
    try:
        if ka.can_add_paid():
            add = ka.add_url("hosted_models")
    except Exception:  # noqa: BLE001
        pass
    noun = spec(kind)["noun"]
    if add:
        msg = f"The {noun} is not in your company's My models. Add it in My models, then try again."
    else:
        import door_detect
        msg = f"The {noun} is not in your company's My models. Ask {door_detect._owner()} to add this."
    return {"reason": "not_added", "message": msg, "model": slug(kind), **({"add_url": add} if add else {})}


def status(kind: str, fresh: bool = False) -> dict:
    """{available, reason?, message?, model}. Never raises. Signed out, or a company without Kentucky AI models, reads
    as ``signed_out`` / ``locked``: the panel then stays out of the way (no upsell on a free account)."""
    ka = _ka()
    if ka is None:
        return {"available": False, "reason": "off", "model": slug(kind), "message": "This build has no Kentucky AI client."}
    now = time.monotonic()
    with _status_lock:
        hit = _status_cache.get(kind)
        if hit and not fresh and now - hit[0] < STATUS_TTL_S:
            return hit[1]
    try:
        if not ka.signed_in_now():
            out = {"available": False, "reason": "signed_out", "model": slug(kind),
                   "message": f"The {spec(kind)['noun']} runs on your company's Kentucky AI models; sign in to use it."}
        else:
            row = _catalogue_row(ka, kind)
            if row is None:
                out = {"available": False, **_not_added(ka, kind)}
            else:
                m = row.get("model") if isinstance(row.get("model"), dict) else {}
                out = {"available": True, "model": slug(kind), "title": m.get("name") or row.get("title") or spec(kind)["noun"],
                       **({"price_usd": m["price_per_call_usd"]} if m.get("price_per_call_usd") not in (None, "") else {})}
    except Exception as e:  # noqa: BLE001 - locked or unreachable: say so, offer nothing
        locked = type(e).__name__ == "PaidFeatureLocked"
        out = {"available": False, "reason": "locked" if locked else "unreachable", "model": slug(kind),
               "message": str(e) or "Kentucky AI could not be reached; try again later."}
    with _status_lock:
        _status_cache[kind] = (now, out)
    return out


def warm(slug_: str) -> None:
    """Start waking a plan model's service before a run (kentucky_ai.warm_model). Never raises, never waits."""
    try:
        fn = getattr(_ka(), "warm_model", None)
        if fn is not None:
            fn(slug_)
    except Exception:  # noqa: BLE001 - a warm-up that cannot be sent leaves the run only as slow as a cold start
        log.debug("plan model warm-up not sent", exc_info=True)


def forget_status() -> None:
    with _status_lock:
        _status_cache.clear()


# ── the model's answer, read into one shape ─────────────────────────────────────────────────────────────────────────
def _num(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _class_index(v, classes: list[str]) -> int | None:
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)) and float(v).is_integer():
        i = int(v)
        return i if 0 <= i < len(classes) else None
    s = str(v or "").strip().lower().replace(" ", "_").replace("-", "_")
    if s in classes:
        return classes.index(s)
    aliases = {"existing": "existing_poche", "poche": "existing_poche", "ext": "exterior", "int": "interior",
               "curtain_wall": "storefront", "curtainwall": "storefront"}
    return classes.index(aliases[s]) if aliases.get(s) in classes else None


def read_boxes(js, classes: list[str]) -> list[list]:
    """[[x0, y0, x1, y1, score, class], ...] from a detector answer; raises ModelError when it is not one."""
    out = (js.get("outputs") or js) if isinstance(js, dict) else {}
    rows = out.get("boxes") if isinstance(out, dict) else None
    if rows is None and isinstance(out, dict) and isinstance(out.get("windows"), list):
        rows = []
        for w in out["windows"]:
            if not isinstance(w, dict):
                raise ModelError(502, "the window detector returned an invalid answer")
            b = w.get("box") or w.get("bbox")
            rows.append([*(b or [])[:4], w.get("score", w.get("confidence")), w.get("class", w.get("subtype", w.get("label")))])
    if not isinstance(rows, list):
        raise ModelError(502, "the detector returned an invalid answer")
    boxes = []
    for b in rows:
        if not isinstance(b, (list, tuple)) or len(b) < 6:
            raise ModelError(502, "the detector returned an invalid answer")
        xy = [_num(v) for v in b[:4]]
        score, cls = _num(b[4]), _class_index(b[5], classes)
        if None in xy or score is None or cls is None:
            raise ModelError(502, "the detector returned an invalid answer")
        x0, y0, x1, y1 = min(xy[0], xy[2]), min(xy[1], xy[3]), max(xy[0], xy[2]), max(xy[1], xy[3])
        boxes.append([x0, y0, x1, y1, max(0.0, min(1.0, score)), cls])
    return boxes


def _centreline(points: list[list[float]]) -> tuple[list[list[float]], float]:
    """A wall outline's centreline (its long axis, end to end) and its thickness, both in the outline's units."""
    n = len(points)
    cx, cy = sum(p[0] for p in points) / n, sum(p[1] for p in points) / n
    sxx = sum((p[0] - cx) ** 2 for p in points)
    syy = sum((p[1] - cy) ** 2 for p in points)
    sxy = sum((p[0] - cx) * (p[1] - cy) for p in points)
    ang = 0.5 * math.atan2(2 * sxy, sxx - syy)
    ux, uy = math.cos(ang), math.sin(ang)
    along = [(p[0] - cx) * ux + (p[1] - cy) * uy for p in points]
    across = [-(p[0] - cx) * uy + (p[1] - cy) * ux for p in points]
    a0, a1 = min(along), max(along)
    return [[cx + a0 * ux, cy + a0 * uy], [cx + a1 * ux, cy + a1 * uy]], max(across) - min(across)


def read_walls(js, classes: list[str]) -> list[dict]:
    """[{points: [[x, y], ...], score, cls, thickness_px}] in render px from a wall answer; raises ModelError."""
    out = (js.get("outputs") or js) if isinstance(js, dict) else {}
    if not isinstance(out, dict):
        raise ModelError(502, "the wall detector returned an invalid answer")
    walls = []

    def pts(v):
        if not isinstance(v, list) or len(v) < 2:
            return None
        got = [[_num(p[0]), _num(p[1])] for p in v if isinstance(p, (list, tuple)) and len(p) >= 2]
        return got if len(got) == len(v) and all(None not in p for p in got) else None

    if isinstance(out.get("walls"), list):
        for w in out["walls"]:
            if not isinstance(w, dict):
                raise ModelError(502, "the wall detector returned an invalid answer")
            if w.get("poly_pt") is not None:
                # the wall model's own answer (verified live 2026-12-01): each wall's outline "poly_pt" -- in the INPUT
                # IMAGE's pixels despite the name -- with "conf", "subtype" and its own length_ft / thickness_in / area_sf
                outline = pts(w.get("poly_pt"))
                score = _num(w.get("conf", w.get("score", w.get("confidence"))))
                cls = _class_index(w.get("subtype", w.get("class")), classes)
                if outline is None or len(outline) < 3 or score is None or cls is None:
                    raise ModelError(502, "the wall detector returned an invalid answer")
                line, thick = _centreline(outline)
                holes = [h for h in (pts(r) for r in (w.get("holes_pt") or []) if isinstance(r, list)) if h and len(h) >= 3]
                walls.append({"points": line, "outline": outline, "holes": holes, "score": score, "cls": cls, "thickness_px": thick,
                              "length_ft": _num(w.get("length_ft")), "thickness_in": _num(w.get("thickness_in")),
                              "area_sf": _num(w.get("area_sf"))})
                continue
            p = pts(w.get("points") or w.get("polyline") or w.get("line") or w.get("centerline"))
            score = _num(w.get("score", w.get("confidence")))
            cls = _class_index(w.get("class", w.get("subtype", w.get("label"))), classes)
            if p is None or score is None or cls is None:
                raise ModelError(502, "the wall detector returned an invalid answer")
            walls.append({"points": p, "score": score, "cls": cls, "thickness_px": _num(w.get("thickness_px"))})
    elif isinstance(out.get("segments"), list):
        for s in out["segments"]:
            if not isinstance(s, (list, tuple)) or len(s) < 6:
                raise ModelError(502, "the wall detector returned an invalid answer")
            xy = [_num(v) for v in s[:4]]
            score, cls = _num(s[4]), _class_index(s[5], classes)
            if None in xy or score is None or cls is None:
                raise ModelError(502, "the wall detector returned an invalid answer")
            walls.append({"points": [xy[:2], xy[2:]], "score": score, "cls": cls,
                          "thickness_px": _num(s[6]) if len(s) > 6 else None})
    elif isinstance(out.get("polygons"), list):
        for g in out["polygons"]:
            p = pts(g.get("points") if isinstance(g, dict) else g)
            score = _num(g.get("score", g.get("confidence"))) if isinstance(g, dict) else None
            cls = _class_index(g.get("class", g.get("subtype")), classes) if isinstance(g, dict) else None
            if p is None or len(p) < 3 or score is None or cls is None:
                raise ModelError(502, "the wall detector returned an invalid answer")
            line, thick = _centreline(p)
            walls.append({"points": line, "score": score, "cls": cls, "thickness_px": thick})
    else:
        raise ModelError(502, "the wall detector returned an invalid answer")
    for w in walls:
        w["score"] = max(0.0, min(1.0, w["score"]))
    return walls


# ── a wall's centreline from its outline ────────────────────────────────────────────────────────────────────────────
MATCH_TOL = 0.02          # a drawn line within 2 % of the model's length_ft is that length
MAX_SKELETON_CELLS = 600_000


def _thin(mask):
    """Zhang-Suen thinning of a boolean mask (numpy): one-cell-wide skeleton, connectivity kept."""
    import numpy as np
    img = mask.astype(np.uint8).copy()
    while True:
        changed = False
        for step in (0, 1):
            p = np.pad(img, 1)
            n = [p[:-2, 1:-1], p[:-2, 2:], p[1:-1, 2:], p[2:, 2:], p[2:, 1:-1], p[2:, :-2], p[1:-1, :-2], p[:-2, :-2]]   # P2..P9
            b = sum(x.astype(np.int16) for x in n)
            a = sum(((n[i] == 0) & (n[(i + 1) % 8] == 1)).astype(np.int16) for i in range(8))
            if step == 0:
                c1, c2 = n[0] * n[2] * n[4], n[2] * n[4] * n[6]
            else:
                c1, c2 = n[0] * n[2] * n[6], n[0] * n[4] * n[6]
            kill = (img == 1) & (b >= 2) & (b <= 6) & (a == 1) & (c1 == 0) & (c2 == 0)
            if kill.any():
                img[kill] = 0
                changed = True
        if not changed:
            return img.astype(bool)


def _longest_path(skel) -> list[tuple[int, int]]:
    """The longest path through a skeleton's cells (two breadth-first sweeps: a tree's diameter), as (row, col)."""
    from collections import deque
    import numpy as np
    cells = set(map(tuple, np.argwhere(skel)))
    if not cells:
        return []
    nbrs = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)]

    def sweep(start):
        prev, far, q = {start: None}, start, deque([start])
        while q:
            c = q.popleft()
            far = c
            for dr, dc in nbrs:
                n = (c[0] + dr, c[1] + dc)
                if n in cells and n not in prev:
                    prev[n] = c
                    q.append(n)
        return far, prev
    a, _ = sweep(next(iter(cells)))
    b, prev = sweep(a)
    path, c = [], b
    while c is not None:
        path.append(c)
        c = prev[c]
    return path


def _simplify(pts, tol):
    """Douglas-Peucker."""
    if len(pts) < 3:
        return pts
    (x0, y0), (x1, y1) = pts[0], pts[-1]
    dx, dy = x1 - x0, y1 - y0
    L = math.hypot(dx, dy) or 1e-12
    dists = [abs(dy * (x - x0) - dx * (y - y0)) / L for x, y in pts[1:-1]]
    i = max(range(len(dists)), key=dists.__getitem__)
    if dists[i] <= tol:
        return [pts[0], pts[-1]]
    return _simplify(pts[:i + 2], tol)[:-1] + _simplify(pts[i + 1:], tol)


def centreline(outline) -> list[list[float]]:
    """A wall's centreline from its outline (image px): the outline rasterised, thinned to its skeleton (medial axis),
    the skeleton's longest path, simplified. An L-shaped wall's line turns its corner. Falls back to the outline's long
    axis when the outline is too small to thin."""
    import numpy as np
    from PIL import Image, ImageDraw
    xs, ys = [p[0] for p in outline], [p[1] for p in outline]
    area = polygon_area(outline)
    perim = polyline_length(list(outline) + [outline[0]])
    thick = 2 * area / perim if perim else 0
    if thick <= 0:
        return _centreline(outline)[0]
    w, h = max(xs) - min(xs), max(ys) - min(ys)
    cell = max(thick / 6.0, 0.5, math.sqrt(max(w * h, 1) / MAX_SKELETON_CELLS))
    W, H = int(w / cell) + 3, int(h / cell) + 3
    img = Image.new("1", (W, H), 0)
    ImageDraw.Draw(img).polygon([((x - min(xs)) / cell + 1, (y - min(ys)) / cell + 1) for x, y in outline], fill=1)
    path = _longest_path(_thin(np.array(img, dtype=bool)))
    if len(path) < 2:
        return _centreline(outline)[0]
    pts = [((c + 0.5 - 1) * cell + min(xs), (r + 0.5 - 1) * cell + min(ys)) for r, c in path]
    return [[float(p[0]), float(p[1])] for p in _simplify(pts, max(cell * 1.5, thick * 0.25))]


_N8 = ((-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1))


def _trace_all(skel) -> list[list[tuple[int, int]]]:
    """Every branch of a skeleton, as (row, col) cell paths between its ends and junctions (each edge once); a closed
    loop with no junction (a wall ring around a room) walked once (approach from the wall-geometry demo, 2026-12-01)."""
    import numpy as np
    on = set(map(tuple, np.argwhere(skel)))
    nb = lambda q: [(q[0] + a, q[1] + b) for a, b in _N8 if (q[0] + a, q[1] + b) in on]  # noqa: E731
    nodes = {q for q in on if len(nb(q)) != 2}
    seen, paths = set(), []
    for n in nodes:
        for first in nb(n):
            if (n, first) in seen:
                continue
            path, prev, cur = [n], n, first
            seen.add((n, first))
            while True:
                path.append(cur)
                if cur in nodes:
                    seen.add((cur, prev))
                    break
                nxt = [q for q in nb(cur) if q != prev and q not in path[-3:]]
                if not nxt:
                    break
                prev, cur = cur, nxt[0]
            paths.append(path)
    left = on - {q for pth in paths for q in pth}
    while left:
        start = left.pop()
        path, prev, cur = [start], None, start
        while True:
            nxt = [q for q in nb(cur) if q != prev and q in left]
            if not nxt:
                break
            prev, cur = cur, nxt[0]
            left.discard(cur)
            path.append(cur)
        if len(path) > 2:
            paths.append(path + [start])
    return paths


def wall_network(outline, holes=None) -> tuple[list[list[list[float]]], float]:
    """Every centreline branch of a wall outline (image px) and the network's length in px (owner 2026-12-01, a review on
    a clinic plan (A1.0): a connected run of walls, a T or a row of offices, kept ONE skeleton path and dropped every other
    branch: ~280 ft of wall drawn as a 119 ft line, the sheet 706 LF against ~1,190 real). The outline minus its holes
    (a wall ring around a room) is rasterised and thinned; every branch is traced; spurs shorter than about a wall's
    thickness at a free end (thinning's artefacts at corners and jambs) are pruned; each free end is carried on half a
    thickness (a skeleton stops short of a wall's end). -> ([branch polylines], network length px)."""
    import numpy as np
    from PIL import Image, ImageDraw
    if not outline or len(outline) < 3:
        return [], 0.0
    xs, ys = [p[0] for p in outline], [p[1] for p in outline]
    area = polygon_area(outline) - sum(polygon_area(h) for h in (holes or []) if len(h) >= 3)
    perim = polyline_length(list(outline) + [outline[0]]) + sum(polyline_length(list(h) + [h[0]]) for h in (holes or []) if len(h) >= 3)
    thick = 2 * area / perim if perim and area > 0 else 0
    if thick <= 0:
        line = _centreline(outline)[0]
        return [line], polyline_length(line)
    w, h = max(xs) - min(xs), max(ys) - min(ys)
    cell = max(thick / 6.0, 0.5, math.sqrt(max(w * h, 1) / MAX_SKELETON_CELLS))
    W, H = int(w / cell) + 3, int(h / cell) + 3
    to = lambda ring: [((x - min(xs)) / cell + 1, (y - min(ys)) / cell + 1) for x, y in ring]  # noqa: E731
    img = Image.new("1", (W, H), 0)
    d = ImageDraw.Draw(img)
    d.polygon(to(outline), fill=1)
    for hole in holes or []:
        if len(hole) >= 3:
            d.polygon(to(hole), fill=0)
    paths = _trace_all(_thin(np.array(img, dtype=bool)))

    def junctions(paths_):
        """Each path end -> its junction: ends on touching cells (a junction thinning leaves a few cells wide) are one."""
        cells = {q for pth in paths_ for q in (pth[0], pth[-1])}
        root = {}
        for q in cells:
            if q in root:
                continue
            stack, root[q] = [q], q
            while stack:
                c = stack.pop()
                for a, b in _N8:
                    n = (c[0] + a, c[1] + b)
                    if n in cells and n not in root:
                        root[n] = q
                        stack.append(n)
        return root
    spur = max(2.0, 1.25 * thick / cell)      # a free branch shorter than ~a wall's thickness: a thinning artefact
    for _ in range(3):
        J = junctions(paths)
        # a tiny loop at a junction (both ends on it, a few cells long): thinning's knot at a corner, not a wall
        paths = [pth for pth in paths if not (J[pth[0]] == J[pth[-1]] and len(pth) < spur)]
        J = junctions(paths)
        ends = {}
        for pth in paths:
            for q in (pth[0], pth[-1]):
                ends[J[q]] = ends.get(J[q], 0) + 1
        keep = [pth for pth in paths
                if not ((ends[J[pth[0]]] == 1) != (ends[J[pth[-1]]] == 1) and len(pth) < spur)]
        if len(keep) == len(paths):
            break
        paths = keep
    # a junction left with exactly two branches once its spurs are gone (an L's corner) is no junction: the two are one run
    merged = True
    while merged:
        merged = False
        J = junctions(paths)
        at = {}
        for i, pth in enumerate(paths):
            for q in (pth[0], pth[-1]):
                at.setdefault(J[q], []).append(i)
        for j, idx in at.items():
            if len(idx) == 2 and idx[0] != idx[1]:
                a, b = paths[idx[0]], paths[idx[1]]
                a = a if J[a[-1]] == j else a[::-1]
                b = b if J[b[0]] == j else b[::-1]
                paths = [p_ for k_, p_ in enumerate(paths) if k_ not in idx] + [a + b]
                merged = True
                break
    J = junctions(paths)
    ends = {}
    for pth in paths:
        for q in (pth[0], pth[-1]):
            ends[J[q]] = ends.get(J[q], 0) + 1
    ends = {q: ends[J[q]] for q in J}
    out, total = [], 0.0
    for pth in paths:
        pts = [((c + 0.5 - 1) * cell + min(xs), (r + 0.5 - 1) * cell + min(ys)) for r, c in pth]
        line = [[float(x), float(y)] for x, y in _simplify(pts, max(cell * 1.5, thick * 0.25))]
        if len(line) < 2:
            continue
        for end, nxt in ((0, 1), (len(line) - 1, len(line) - 2)):   # a free end: on half a thickness, to the wall's end
            q = pth[0] if end == 0 else pth[-1]
            if ends.get(q) == 1 and len(paths) >= 1:
                ex, ey = line[end][0] - line[nxt][0], line[end][1] - line[nxt][1]
                seg = math.hypot(ex, ey)
                if seg > 0:
                    k = (thick / 2) / seg
                    line[end] = [line[end][0] + ex * k, line[end][1] + ey * k]
        L = polyline_length(line)
        if L >= max(thick * 0.5, 2 * cell):
            out.append(line)
            total += L
    if not out:
        line = _centreline(outline)[0]
        return [line], polyline_length(line)
    return out, total


def wall_faces(outline, holes=None) -> list[list[list[float]]]:
    """A wall's drawn faces as closed rings: its outline and each inner ring (the room side of a wall loop)."""
    rings = []
    for ring in [outline] + list(holes or []):
        if ring and len(ring) >= 3:
            rings.append([[float(p[0]), float(p[1])] for p in ring] + [[float(ring[0][0]), float(ring[0][1])]])
    return rings


def match_length(points, target, thick) -> tuple[list[list[float]], bool]:
    """The centreline made the model's length: a skeleton stops short of a wall's free ends (by about half its
    thickness each), so both ends are carried on along their own direction until the line is `target` long. Done only
    when the change is small (a thickness or 15 % of the length); otherwise the line stays as drawn and says so."""
    drawn = polyline_length(points)
    if not target or target <= 0 or drawn <= 0:
        return points, False
    diff = target - drawn
    if abs(diff) <= 0.001 * target:
        return points, True
    if abs(diff) > max(2 * thick, 0.15 * target):
        return points, False
    pts = [[float(p[0]), float(p[1])] for p in points]
    for end, nxt in ((0, 1), (len(pts) - 1, len(pts) - 2)):
        ex, ey = pts[end][0] - pts[nxt][0], pts[end][1] - pts[nxt][1]
        seg = math.hypot(ex, ey)
        if seg <= 0 or (diff < 0 and seg <= abs(diff) / 2):
            return points, False
        k = (diff / 2) / seg
        pts[end] = [pts[end][0] + ex * k, pts[end][1] + ey * k]
    return pts, abs(polyline_length(pts) - target) <= MATCH_TOL * target


def read_areas(js) -> list[dict]:
    """[{points: [[x, y], ...], score, label}] in render px from a floors answer; raises ModelError."""
    out = (js.get("outputs") or js) if isinstance(js, dict) else {}
    rows = next((out.get(k) for k in ("floors", "polygons", "rooms") if isinstance(out, dict) and isinstance(out.get(k), list)), None)
    if rows is None:
        raise ModelError(502, "the floor detector returned an invalid answer")
    areas = []
    for g in rows:
        if not isinstance(g, dict):
            raise ModelError(502, "the floor detector returned an invalid answer")
        raw = g.get("points") or g.get("polygon") or g.get("ring") or []
        pts = [[_num(p[0]), _num(p[1])] for p in raw if isinstance(p, (list, tuple)) and len(p) >= 2]
        score = _num(g.get("score", g.get("confidence")))
        if len(pts) < 3 or len(pts) != len(raw) or any(None in p for p in pts) or score is None:
            raise ModelError(502, "the floor detector returned an invalid answer")
        label = g.get("finish", g.get("label", g.get("class", g.get("subtype"))))
        areas.append({"points": pts, "score": max(0.0, min(1.0, score)), "label": str(label) if label not in (None, "") else None})
    return areas


LINEAR_RATIO = 4.0      # an outline at least this many times longer than it is wide is measured along its length
AREA_MIN_SF = 80.0      # a compact outline this large is an area (a room, a zone); smaller, one thing (a unit, a fixture)


def read_predictions(js, classes: list[str]) -> list[dict]:
    """[{points, label, score}] in image px from the platform's standard answer ({"predictions": [{label, confidence,
    bbox [l, t, w, h], polygon}]}); a box detector's own {"boxes": [...]} is read too. Raises ModelError."""
    out = (js.get("outputs") or js) if isinstance(js, dict) else {}
    rows = out.get("predictions") if isinstance(out, dict) else None
    if rows is None and isinstance(out, dict) and ("boxes" in out or "windows" in out):
        names = classes or []
        return [{"points": [[b[0], b[1]], [b[2], b[1]], [b[2], b[3]], [b[0], b[3]]], "score": b[4],
                 "label": names[b[5]] if b[5] < len(names) else str(b[5])} for b in read_boxes(js, names or [str(i) for i in range(99)])]
    if not isinstance(rows, list):
        raise ModelError(502, "the model returned an answer with no predictions")
    items = []
    for p in rows:
        if not isinstance(p, dict):
            raise ModelError(502, "the model returned an invalid prediction")
        raw = p.get("polygon") or []
        if raw and not isinstance(raw[0], (list, tuple)):          # a flat [x, y, x, y, ...] ring
            raw = [raw[i:i + 2] for i in range(0, len(raw) - 1, 2)]
        pts = [[_num(q[0]), _num(q[1])] for q in raw if isinstance(q, (list, tuple)) and len(q) >= 2]
        if len(pts) < 3 or any(None in q for q in pts):
            b = [_num(v) for v in (p.get("bbox") or [])[:4]]
            if len(b) < 4 or None in b:
                raise ModelError(502, "the model returned a prediction with no outline or box")
            pts = [[b[0], b[1]], [b[0] + b[2], b[1]], [b[0] + b[2], b[1] + b[3]], [b[0], b[1] + b[3]]]
        score = _num(p.get("confidence", p.get("score")))
        label = p.get("label", p.get("class"))
        items.append({"points": pts, "score": max(0.0, min(1.0, score if score is not None else 1.0)),
                      "label": str(label) if label not in (None, "") else None})
    return items


def measure_outline(points, out_shape: str, pxf: float) -> dict:
    """How one find is quantified: a box is 1 EA; an outline long and thin is LF along its centreline (a duct, a pipe, a
    run of wall), a large compact one SF (a room, a zone), any other 1 EA (a unit, a fixture). Lengths in ft, areas SF."""
    area = polygon_area(points) / (pxf * pxf)
    if out_shape == "box":
        return {"measure": "ea", "area_sf": round(area, 2)}
    perim = polyline_length(list(points) + [points[0]]) / pxf
    q = (perim / 4.0) ** 2 - area                     # the rectangle of this perimeter and area: L, t roots of x^2 - P/2 x + A
    length = perim / 4.0 + math.sqrt(q) if q > 0 else perim / 4.0
    width = area / length if length > 0 else 0.0
    dims = {"length_ft": round(length, 2), "width_in": round(width * 12, 1), "area_sf": round(area, 2)}
    if width > 0 and length / width >= LINEAR_RATIO:
        return {"measure": "lf", **dims}
    return {"measure": "sf" if area >= AREA_MIN_SF else "ea", **dims}


def polygon_area(points) -> float:
    return abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(points, points[1:] + points[:1]))) / 2.0


def polyline_length(points) -> float:
    return sum(math.dist(a, b) for a, b in zip(points, points[1:]))


# ── the call ────────────────────────────────────────────────────────────────────────────────────────────────────────
def page_pdf(source, page: int) -> bytes:
    """One page of a PDF as a PDF of its own (the wall and floors models read the vector page), stored the way it looks:
    a page kept sideways with a /Rotate flag (common in architects' sets) has the rotation baked into its drawing and the
    flag cleared, so a model that ignores the flag reads it in the same frame as the picture sent beside it and as the
    canvas (the 12-01 wall hookup read rotated sheets sideways). The project's own file is never changed."""
    import io
    import pypdf
    reader = pypdf.PdfReader(str(source))
    w = pypdf.PdfWriter()
    pg = w.add_page(reader.pages[page - 1])
    if (pg.rotation or 0) % 360:
        pg.transfer_rotation_to_content()
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


def predict(kind: str, png: bytes, px_per_ft: float, pdf: bytes | None = None) -> dict:
    """POST /api/ka/v1/models/<slug>/predict -> the platform's JSON answer. Raises ModelError (402 when locked)."""
    ka = _ka()
    if ka is None:
        raise ModelError(503, "this build has no Kentucky AI platform client")
    if spec(kind).get("generic"):
        # any catalogue model: the platform's own predict body (an image, and the image's scale for a model that reads it)
        body = {"image": base64.b64encode(png).decode(), "px_per_ft": px_per_ft}
    else:
        body = {"inputs": {"image_png_b64": base64.b64encode(png).decode(), "px_per_ft": px_per_ft,
                           **({"pdf_page_b64": base64.b64encode(pdf).decode()} if pdf else {})}}
    try:
        r = ka.call("hosted_models", "POST", f"/v1/models/{slug(kind)}/predict", json_body=body, timeout=TIMEOUT_S)
    except Exception as e:  # noqa: BLE001
        if type(e).__name__ == "PaidFeatureLocked":
            detail = e.detail() if callable(getattr(e, "detail", None)) else None
            raise ModelError(402, str(e), detail) from None
        raise ModelError(502, str(e) or "Kentucky AI could not be reached") from None
    if r.status_code == 404:
        na = _not_added(ka, kind)
        forget_status()
        raise ModelError(409, na["message"], {"status": "not_added", **na})
    if r.status_code >= 400:
        raise ModelError(r.status_code if r.status_code < 500 else 502, f"the {spec(kind)['noun']} answered {r.status_code}")
    try:
        js = r.json()
    except ValueError as e:
        raise ModelError(502, f"the {spec(kind)['noun']} returned an unreadable answer") from e
    if not isinstance(js, dict):
        raise ModelError(502, f"the {spec(kind)['noun']} returned an invalid answer")
    return js


# ── one sheet ───────────────────────────────────────────────────────────────────────────────────────────────────────
_cache_lock = threading.Lock()


def cache_path(project_dir, kind: str) -> Path:
    return Path(project_dir) / "index" / "plan_models" / f"{kind}.json"


# ── existing walls only where the sheet says so ──────────────────────────────────────────────────────────────────────
# Review 2026-12-03 (a multifamily A101C): the wall model calls a grey-filled (poched) wall "existing_poche", and a new
# building's interior partitions are often drawn grey-filled: 352 LF came back "existing" on a new building and fell out
# of the takeoff. A poched wall is existing only on a sheet whose text says the plan shows existing or demolished work
# (a legend or keynote: EXISTING WALL, EXISTING TO REMAIN, TO BE REMOVED, DEMO/DEMOLITION, (E) WALL); everywhere else it
# is an interior wall. A general note such as "verify existing conditions" is not such a legend.
_EXISTING_LEGEND = re.compile(
    r"\bEXISTING\s+(?:[A-Z0-9-]+\s+){0,3}?(?:WALLS?|PARTITIONS?|CONSTRUCTION|TO\s+REMAIN)\b"
    r"|\b(?:TO\s+BE|BE)\s+(?:REMOVED|DEMOLISHED)\b"
    r"|\bDEMO(?:LITION|LISH|LISHED)?\b"
    r"|\(E\)\s*(?:WALLS?|PARTITIONS?)\b", re.I)


def has_existing_legend(text: str) -> bool:
    """True when a sheet's text marks existing or demolished work (see _EXISTING_LEGEND)."""
    return bool(_EXISTING_LEGEND.search(" ".join(str(text or "").split())))


def _sheet_text(source: Path, page: int) -> str:
    import pdfdoc
    with pdfdoc.open_pdf(source) as doc:
        return doc[page - 1].get_text("text") if 1 <= page <= doc.page_count else ""


def existing_walls_by_legend(walls: list[dict], legend: bool) -> int:
    """Without an existing/demo legend on the sheet, every "existing_poche" wall is an interior wall (model_kind keeps
    what the model said). Changes ``walls`` in place; -> how many were moved."""
    if legend:
        return 0
    n = 0
    for w in walls:
        if w.get("kind") == "existing_poche":
            w["kind"], w["model_kind"] = "interior", "existing_poche"
            n += 1
    return n


def apply_existing_rule(project_dir, sheet_key: str, read: dict) -> dict:
    """A wall read stored before the rule (no ``existing_legend``): the rule applied to a copy, from the sheet's text."""
    if "existing_legend" in read or not any(w.get("kind") == "existing_poche" for w in read.get("walls") or []):
        return read
    import page_tools
    try:
        file, page = page_tools.parse_key(sheet_key)
        legend = has_existing_legend(_sheet_text(Path(project_dir) / "source" / Path(file).name, page))
    except Exception:  # noqa: BLE001 - a sheet whose text cannot be read keeps what the model said
        return read
    out = {**read, "walls": [dict(w) for w in read["walls"]], "existing_legend": legend}
    existing_walls_by_legend(out["walls"], legend)
    return out


def cached(project_dir, kind: str) -> dict:
    """{sheet key: read} of every sheet the model has read for this project; {} before any."""
    try:
        got = json.loads(cache_path(project_dir, kind).read_text())
    except (OSError, ValueError):
        return {}
    if not isinstance(got, dict) or got.get("version") != cache_version(kind):
        return {}
    return got.get("sheets") if isinstance(got.get("sheets"), dict) else {}


def _store(project_dir, kind: str, sheet_key: str, read: dict | None) -> None:
    from project_record import doors_placed
    with _cache_lock:
        sheets = cached(project_dir, kind)
        if read is None:
            sheets.pop(sheet_key, None)
        else:
            sheets[sheet_key] = read
        doors_placed._atomic_json(cache_path(project_dir, kind), {"version": cache_version(kind), "sheets": sheets})


def run(project_id: str, sheet_key: str, kind: str) -> dict:
    """Run the model on one sheet, keep its read, and answer it. -> {"status": "ok" | "not_added" | "off" | "no_scale", ...}"""
    import door_detect
    import main
    import page_tools
    import pdfdoc
    import store
    m = spec(kind)
    st = status(kind, fresh=True)
    if not st["available"]:
        if st.get("reason") == "locked":
            ka = _ka()
            raise ka.PaidFeatureLocked("hosted_models", st.get("message") or "")
        return {"status": "not_added" if st.get("reason") == "not_added" else "off", **{k: v for k, v in st.items() if k != "available"}}
    file, page = page_tools.parse_key(sheet_key)
    canon = page_tools.sheet_key(file, page)
    project_dir = store.PROJECTS_DIR / project_id
    source = project_dir / "source" / Path(file).name
    if not source.exists():
        raise ModelError(404, f"{sheet_key}: no such sheet")
    upp = door_detect._sheet_upp(main._read_annotations(project_id), sheet_key)
    if not upp and main.ensure_verified_scale(project_id, sheet_key):    # the drawing's dimensions confirm its printed scale
        upp = door_detect._sheet_upp(main._read_annotations(project_id), sheet_key)
    if not upp:
        main.note_scale_needed(project_id, sheet_key)     # the chat turn offers the printed scale as one click
        return {"status": "no_scale", "message": f"Set this sheet's scale first: the {m['noun']} reads the plan at a known size."}
    fpp = 2.0 * upp                       # feet per PDF point (canvas px = 2 pt)
    pxf = float(m["px_per_ft"])
    z = pxf * fpp                         # render px per point
    with pdfdoc.open_pdf(source) as doc:
        if not 1 <= page <= doc.page_count:
            raise ModelError(404, f"{sheet_key}: the file has {doc.page_count} page(s)")
        W, H = doc[page - 1].rect.width, doc[page - 1].rect.height
    downscaled = None
    if W * z * H * z > MAX_PIXELS:
        # a small-scale sheet (1/16", 1/32": warehouses, plants, site plans) is read at the largest render the cap allows, not
        # refused (review 2026-12-03: 2 of 22 graded sheets were 422'd). The same pxf goes to the model and to every length,
        # area and thickness below, so feet stay right
        z = (MAX_PIXELS / max(W * H, 1.0)) ** 0.5
        downscaled = {"px_per_ft": round(z / fpp, 2), "model_px_per_ft": pxf}
        pxf = z / fpp
    png = pdfdoc.render_png(source, page, scale=z)
    t0 = time.monotonic()
    js = predict(kind, png, pxf, page_pdf(source, page) if m.get("pdf") else None)
    out = (js.get("outputs") or js) if isinstance(js.get("outputs"), dict) else js
    model = out.get("model") if isinstance(out.get("model"), dict) else {}
    read = {"sheet": canon, "at": time.time(), "model": slug(kind), "model_version": str(model.get("version") or ""),
            "page_pt": [round(W, 3), round(H, 3)], "fpp": fpp, **({"downscaled": downscaled} if downscaled else {}),
            **({"charged_credits": js["charged_credits"]} if "charged_credits" in js else {})}
    if m["shape"] == "generic":
        norm = lambda pts_: [[round(q[0] / z / W, 6), round(q[1] / z / H, 6)] for q in pts_]  # noqa: E731
        finds = []
        for it in read_predictions(js, m["classes"]):
            pts = it["points"]
            q = measure_outline(pts, m["out_shape"], pxf)
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            f = {"box_norm": [round(min(xs) / z / W, 6), round(min(ys) / z / H, 6), round(max(xs) / z / W, 6), round(max(ys) / z / H, 6)],
                 "kind": it["label"] or m["noun"], "score": round(it["score"], 3), **q}
            if m["out_shape"] != "box":
                f["points_norm"] = norm(pts)
            if q["measure"] == "lf":
                try:
                    f["line_norm"] = norm(centreline(pts))
                except Exception:  # noqa: BLE001 - a centreline that cannot be traced: the outline's long axis
                    f["line_norm"] = norm(_centreline(pts)[0])
            finds.append(f)
        read[kind] = finds
        n = len(finds)
    elif m["shape"] == "boxes":
        read[kind] = [{"box_norm": [round(b[0] / z / W, 6), round(b[1] / z / H, 6), round(b[2] / z / W, 6), round(b[3] / z / H, 6)],
                            "kind": m["classes"][b[5]], "score": round(b[4], 3),
                            "width_ft": round(max(b[2] - b[0], b[3] - b[1]) / pxf, 2)}
                           for b in read_boxes(js, m["classes"])]
        n = len(read[kind])
    elif m["shape"] == "areas":
        read[kind] = [{"points_norm": [[round(p[0] / z / W, 6), round(p[1] / z / H, 6)] for p in a["points"]],
                           "kind": a["label"] or "floor", "label": a["label"], "score": round(a["score"], 3),
                           "area_sf": round(polygon_area(a["points"]) / (pxf * pxf), 1)} for a in read_areas(js)]
        read[kind] = [a for a in read[kind] if a["area_sf"] > 0]
        n = len(read[kind])
    else:
        frac = lambda pts_: [[round(q[0] / z / W, 6), round(q[1] / z / H, 6)] for q in pts_]  # noqa: E731
        walls = []
        for w in read_walls(js, m["classes"]):
            # an outlined wall is measured along its whole centreline network; its faces (outline and inner rings) kept for a
            # faces takeoff; a thickness past 4 ft is not a wall's (an envelope's width) and is left out
            model_ft = w.get("length_ft") if w.get("length_ft") and w["length_ft"] > 0 else None
            branches, faces = [w["points"]], []
            if w.get("outline"):
                # every branch of the wall's centreline network (a T, a row of offices), measured whole: the model's own
                # length_ft counts one run and undercounts a connected network (review 2026-12-01, a clinic plan (A1.0))
                branches, net_px = wall_network(w["outline"], w.get("holes"))
                faces = wall_faces(w["outline"], w.get("holes"))
                length = net_px / pxf
                w["points"] = max(branches, key=polyline_length)
            else:
                length = model_ft or polyline_length(w["points"]) / pxf
            thick = w.get("thickness_in") if w.get("thickness_in") is not None else (w["thickness_px"] / pxf * 12 if w.get("thickness_px") else None)
            faces_ft = sum(polyline_length(f) for f in faces) / pxf if faces else 0.0
            walls.append({"points_norm": frac(w["points"]), "kind": m["classes"][w["cls"]], "score": round(w["score"], 3),
                          "length_ft": round(length, 2), "length_from": "network" if w.get("outline") else "model",
                          **({"model_length_ft": round(model_ft, 2)} if model_ft else {}),
                          **({"branches_norm": [frac(b) for b in branches]} if len(branches) > 1 or w.get("outline") else {}),
                          **({"faces_norm": [frac(f) for f in faces], "faces_ft": round(faces_ft, 2)} if faces else {}),
                          **({"outline_norm": frac(w["outline"])} if w.get("outline") else {}),
                          **({"thickness_in": round(thick, 1)} if thick and 0 < thick <= 48 else {})})
        read[kind] = [w for w in walls if w["length_ft"] > 0]
        if any(w["kind"] == "existing_poche" for w in read[kind]):
            try:
                read["existing_legend"] = has_existing_legend(_sheet_text(source, page))
            except Exception:  # noqa: BLE001 - the sheet's text could not be read: the model's own labels stand
                read["existing_legend"] = None
            if read["existing_legend"] is False:
                read["existing_as_interior"] = existing_walls_by_legend(read[kind], False)
        else:
            read["existing_legend"] = None
        n = len(read[kind])
    left = _keep_main_plan(project_dir, canon, kind, m, read)
    n = len(read[kind])
    _store(project_dir, kind, canon, read)
    log.info("%s %s/%s: %d finds in %.1fs", kind, project_id, canon, n, time.monotonic() - t0)
    return {"status": "ok", "sheet_id": canon, "found": n, "model": slug(kind), **left,
            **({"existing_as_interior": read["existing_as_interior"],
                "existing_note": "The model's grey-filled (existing) walls are counted as interior: the sheet has no "
                                 "existing/demolition legend."} if read.get("existing_as_interior") else {}),
            **({"charged_credits": read["charged_credits"]} if "charged_credits" in read else {})}


# models whose own drawing is the sheet's other plan: a ceiling model reads the reflected ceiling plan, a roof model the roof
NOT_FLOOR_PLAN_MODELS = re.compile(r"ceiling|rcp|roof|site|landscap|paving", re.I)


def _find_point(f: dict):
    if f.get("box_norm"):
        b = f["box_norm"]
        return ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
    pts = f.get("line_norm") or f.get("points_norm") or []
    if not pts:
        return None
    if f.get("line_norm") and len(pts) >= 2:
        return ((pts[0][0] + pts[-1][0]) / 2, (pts[0][1] + pts[-1][1]) / 2)
    return (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))


def _keep_main_plan(project_dir, sheet_key: str, kind: str, m: dict, read: dict) -> dict:
    """Keep only the finds on the sheet's main floor plan when the sheet also draws a finish plan, a ceiling plan or
    details of the same floor (Porterville ADU A1-101, 2026-12-03: one floor taken off three times, 298 LF). The sheet's
    drawings come from their title strips (plan_views); a sheet with no titled main plan, or a read the box would empty,
    keeps every find. -> {"plan_drawing", "left_out_of_plan", "other_drawings"} for the receipt, or {}."""
    import plan_views
    import sheet_image
    finds = read.get(kind) or []
    if not finds or NOT_FLOOR_PLAN_MODELS.search(f"{kind} {m.get('noun', '')} {slug(kind)}"):
        return {}
    try:
        views = sheet_image.find_tags(Path(project_dir) / "source", sheet_key, [], linework=False).get("views") or []
    except Exception:  # noqa: BLE001 - no title strips read (set not indexed yet): every find is kept
        return {}
    boxes = plan_views.main_plan_boxes(views)
    if not boxes:
        return {}
    keep, drop = [], []
    for f in finds:
        pt = _find_point(f)
        (keep if pt is None or plan_views.in_boxes(pt, boxes) else drop).append(f)
    if not drop or not keep:
        return {}
    others = []
    for f in drop:
        i = plan_views.view_of(_find_point(f), views)
        t = views[i]["title"] if i is not None else None
        if t and t not in others:
            others.append(t)
    read[kind] = keep
    read["left_out_of_plan"] = {"plan": [b["title"] for b in boxes], "count": len(drop), "drawings": others}
    return {"plan_drawing": " / ".join(b["title"] for b in boxes), "left_out_of_plan": len(drop),
            "other_drawings": others,
            "note": (f"Kept the {len(keep)} find(s) on {' / '.join(b['title'] for b in boxes)}; left out {len(drop)} on the "
                     f"sheet's other drawings ({', '.join(others) or 'details and schedules'}), which draw the same floor again.")}


def clear(project_id: str, sheet_key: str, kind: str) -> None:
    import page_tools
    import store
    spec(kind)
    file, page = page_tools.parse_key(sheet_key)
    _store(store.PROJECTS_DIR / project_id, kind, page_tools.sheet_key(file, page), None)
