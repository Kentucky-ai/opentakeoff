"""The door model: Kentucky AI's door detector v2 (owner 2026-12-01: "run the app to the V2 door detector on Modal"; the old
open-source detector is no longer used, its weights are private), called through the Kentucky AI platform with the app's
sign-in like the window and wall models, and billed per sheet there. Nothing runs or is downloaded on this computer.

The doors takeoff (main.agent_doors_windows_takeoff, the Assistant's doors_windows_takeoff and the canvas AI-takeoff
launcher's doors procedure) and the canvas's Find more doors run this model whenever the company has it in My models, and
merge its finds with the door read of the sheet (model_doors below). Doors only the model found come in as pencil
suggestions labelled "check". Without the model the takeoff runs the door read alone and says, in one line, that the
door model in the Marketplace can catch untagged or scanned doors.

  discovery  GET  /api/ka/v1/tools                      the company's catalogue; the door detector must be in My models
  predict    POST /api/ka/v1/models/<slug>/predict       one rendered sheet in, the model's doors out

The slug is ``OTP_DOOR_DETECT_MODEL`` (default ``kai-door-detector``). The platform meters the call; the app holds no
model key and no price. A model the company has not added answers "Ask <owner> to add this" (or "Add it in My models"
for someone who may add paid features), never a silent nothing.

  request   {"inputs": {"image_png_b64": <the sheet rendered at px_per_ft>, "px_per_ft": 20}}
  response  {"doors": [{"subtype", "bbox_pt": [x0, y0, x1, y1], "conf", "cls_id", "width_ft", ...}], "openings": [...],
             "boxes": [[x0, y0, x1, y1, score, class], ...], "model": {"subtypes": [...], ...}} in render px
            (an ``outputs`` wrapper around the same keys is accepted too; with no doors / openings lists, the raw boxes)

The model's doors are fused with the door read of the sheet (the Plan Indexer's, else the open-source door reader's):
a find becomes a FOUND door only where the read has none (door_detect_core.fuse). Nothing is written; the person
reviews the finds.
"""
from __future__ import annotations

import threading
import base64
import logging
import math
import os
import time
from pathlib import Path

import door_detect_core as core

log = logging.getLogger("otp.door_detect")
DEFAULT_SLUG = "kai-door-detector"
SLUG_ALIASES = ("kai-door-detector", "door-detector", "kentucky-ai-door-detector")
_RESOLVED_SLUG: str | None = None
TIMEOUT_S = 290.0
MAX_PIXELS = 60_000_000          # a page this big at 20 px/ft is not a floor plan sheet; refuse instead of sending it
# what the person is shown for each detector class: a swing's doorway strip (fuse.ts adds the strip before the swing
# box on the same opening) is a swing door; the raw class rides along as detected_as
# the model's subtype as the person reads it
DOOR_KIND = {"single_swing": "swing", "double_swing": "pair", "cased_opening": "cased opening"}


class DoorDetectError(Exception):
    def __init__(self, status: int, message: str, detail: dict | None = None):
        super().__init__(message)
        self.status = status
        self.detail = detail


def slug() -> str:
    env = os.getenv("OTP_DOOR_DETECT_MODEL", "").strip()
    if env:
        return env
    return (_RESOLVED_SLUG or DEFAULT_SLUG).strip()


def _slug_aliases() -> tuple[str, ...]:
    env = os.getenv("OTP_DOOR_DETECT_MODEL", "").strip()
    return tuple(dict.fromkeys(x for x in (env, DEFAULT_SLUG, *SLUG_ALIASES) if x))


def tool_name() -> str:
    """The model's tool in the platform's dynamic catalogue (opentakeoff_door_detector_predict)."""
    return slug().replace("-", "_") + "_predict"


def _ka():
    """The platform client (backend/kentucky_ai.py), or None on a build without it."""
    try:
        import kentucky_ai
        return kentucky_ai
    except ImportError:
        return None


def warm(slug_: str | None = None) -> None:
    """Start waking the door model's service before a run (kentucky_ai.warm_model). Never raises, never waits: a warm-up
    that cannot be sent leaves the run only as slow as a cold start."""
    try:
        fn = getattr(_ka(), "warm_model", None)
        if fn is not None:
            fn(slug_ or slug())
    except Exception:  # noqa: BLE001
        log.debug("door model warm-up not sent", exc_info=True)


def mode() -> str:
    """'platform' (the door model through the company's Kentucky AI sign-in) or 'off' (OTP_DOOR_DETECT=off, a build
    without the platform client, or signed out)."""
    if os.getenv("OTP_DOOR_DETECT", "").strip().lower() == "off":
        return "off"
    ka = _ka()
    if ka is None:
        return "off"
    try:
        return "platform" if ka.signed_in_now() else "off"
    except Exception:  # noqa: BLE001 - an unreadable account reads as signed out
        return "off"


def _owner() -> str:
    ka = _ka()
    try:
        p = ka._profile() if ka is not None else {}
    except Exception:  # noqa: BLE001
        p = {}
    return str(p.get("owner_name") or "your company's Kentucky AI owner")


def _not_added(ka) -> dict:
    add = ""
    try:
        if ka.can_add_paid():
            add = ka.add_url("hosted_models")
    except Exception:  # noqa: BLE001
        pass
    msg = ("The door detector is not in your company's My models. Add it in My models, then try again."
           if add else f"The door detector is not in your company's My models. Ask {_owner()} to add this.")
    return {"status": "not_added", "message": msg, "model": slug(), **({"add_url": add} if add else {})}


def catalogue_row() -> dict | None:
    """The door detector's row in GET /api/ka/v1/tools, or None when the company has not added it."""
    global _RESOLVED_SLUG
    ka = _ka()
    r = ka.call("hosted_models", "GET", "/v1/tools", timeout=30.0)
    if r.status_code == 404:
        return None
    try:
        js = r.json()
    except ValueError as e:
        raise DoorDetectError(502, "Kentucky AI returned an unreadable tool catalogue") from e
    rows = js.get("tools") if isinstance(js, dict) else js
    aliases = _slug_aliases()
    wanted = set(aliases) | {a.replace("-", "_") + "_predict" for a in aliases}
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        m = row.get("model") if isinstance(row.get("model"), dict) else {}
        if wanted & {row.get("slug"), row.get("id"), row.get("name"), m.get("slug")}:
            added = row.get("in_my_models", row.get("added", row.get("enabled", True)))
            if not added:
                return None
            matched = str(m.get("slug") or row.get("slug") or "").strip()
            if matched and matched in aliases:
                _RESOLVED_SLUG = matched
            return row
    return None


def status() -> dict:
    """Whether the door model can run: {available, reason?, message?}. Never raises."""
    if mode() == "off":
        return {"available": False, "reason": "signed_out",
                "message": "The door model runs on your company's Kentucky AI models; sign in to Kentucky AI to use it."}
    ka = _ka()
    try:
        if catalogue_row() is None:
            out = _not_added(ka)
            out.pop("status", None)
            return {"available": False, "reason": "not_added", **out}
    except Exception as e:  # noqa: BLE001 - locked, unreachable: say so, offer nothing
        locked = type(e).__name__ == "PaidFeatureLocked"
        return {"available": False, "reason": "locked" if locked else "unreachable",
                "message": str(e) or "Kentucky AI could not be reached; try again later."}
    return {"available": True, "model": slug()}


def priced() -> dict:
    """{title, price_usd} of the company's door detector for a quote; price None when the catalogue does not say."""
    try:
        row = catalogue_row() or {}
    except Exception:  # noqa: BLE001 - unreadable: an unknown price, never auto-approved
        row = {}
    m = row.get("model") if isinstance(row.get("model"), dict) else {}
    price = m.get("price_per_call_usd")
    try:
        price = float(price) if price not in (None, "") else None
    except (TypeError, ValueError):
        price = None
    return {"title": m.get("name") or "door detector", "price_usd": price, "model": slug()}


def run_allowed(headers, sheets: int) -> bool:
    """Whether the Assistant's request may run the paid door model on ``sheets`` sheet(s): the person approved model
    costs this turn (X-OTP-Model-Ok: 1, set by agent_tools._loopback from the registry's approval) or the cost is under
    the company's auto-approve amount. A request without the header (no approval asked) never runs it (live
    2026-12-01: the doors takeoff ran the $1 door model inside a windows quote of $1)."""
    if (headers.get("x-otp-model-ok") or "") == "1":
        return True
    try:
        auto = float(headers.get("x-otp-model-auto-usd") or 0)
    except ValueError:
        auto = 0.0
    price = priced().get("price_usd")
    return price is not None and auto > 0 and price <= auto    # per sheet; the monthly spend limit caps the total


OPENING_HALF_FT = 0.5   # a door's box reaches this far either side of its opening line: the wall it sits in


PAIR_JAMB_FT = 0.35     # two leaves whose opening lines meet this close at the middle are one pair of doors
PAIR_OFFSET_FT = 0.35   # ... on one wall: their lines this close across it
PAIR_SIZE_RATIO = 0.6   # ... and about the same width (the narrower at least this share of the wider)


def pair_leaves(leaves: list, px_per_ft: float) -> list:
    """Two single leaves of one double door: their opening lines (p1-p2) collinear on one wall, about the same width, and
    meeting end to end where the leaves close on each other. Live 2026-12-03 (Find more doors on a restaurant plan): a
    pair's two leaves came back as one box; a pair is one opening box spanning both leaves (kind "pair"), never one
    leaf. ``leaves``: [((p1, p2), box)]. -> [(leaf a, leaf b)], each leaf in one pair at most."""
    def length(sg):
        return math.hypot(sg[1][0] - sg[0][0], sg[1][1] - sg[0][1])
    out, used = [], set()
    jamb, off = PAIR_JAMB_FT * px_per_ft, PAIR_OFFSET_FT * px_per_ft
    for i, (sa, ba) in enumerate(leaves):
        if i in used:
            continue
        la = length(sa)
        if la <= 0:
            continue
        ux, uy = (sa[1][0] - sa[0][0]) / la, (sa[1][1] - sa[0][1]) / la
        for j in range(i + 1, len(leaves)):
            if j in used:
                continue
            sb, bb = leaves[j]
            lb = length(sb)
            if lb <= 0 or min(la, lb) < PAIR_SIZE_RATIO * max(la, lb):
                continue
            vx, vy = (sb[1][0] - sb[0][0]) / lb, (sb[1][1] - sb[0][1]) / lb
            if abs(ux * vy - uy * vx) > 0.1:
                continue                    # not parallel
            if any(abs((q[0] - sa[0][0]) * uy - (q[1] - sa[0][1]) * ux) > off for q in sb):
                continue                    # not on the same wall line
            if min(math.hypot(p[0] - q[0], p[1] - q[1]) for p in sa for q in sb) > jamb:
                continue                    # their ends do not meet: two doors side by side, a pier between
            # end to end, not one on top of the other (the same leaf read twice)
            ta = sorted(((q[0] - sa[0][0]) * ux + (q[1] - sa[0][1]) * uy) for q in sa)
            tb = sorted(((q[0] - sa[0][0]) * ux + (q[1] - sa[0][1]) * uy) for q in sb)
            if min(ta[1], tb[1]) - max(ta[0], tb[0]) > jamb:
                continue
            out.append((leaves[i], leaves[j]))
            used.update((i, j))
            break
    return out


def predict(png: bytes, px_per_ft: float) -> dict:
    """POST /api/ka/v1/models/<slug>/predict -> {"boxes": [[x0, y0, x1, y1, score, class index]], "classes": [...], ...}
    (the model's doors and openings when it lists them, else its raw boxes). Raises DoorDetectError."""
    ka = _ka()
    if ka is None:
        raise DoorDetectError(503, "this build has no Kentucky AI platform client")
    body = {"inputs": {"image_png_b64": base64.b64encode(png).decode(), "px_per_ft": px_per_ft}}
    try:
        r = ka.call("hosted_models", "POST", f"/v1/models/{slug()}/predict", json_body=body, timeout=TIMEOUT_S)
    except Exception as e:  # noqa: BLE001
        if type(e).__name__ == "PaidFeatureLocked":
            detail = e.detail() if callable(getattr(e, "detail", None)) else None
            raise DoorDetectError(402, str(e), detail) from None
        raise DoorDetectError(502, str(e) or "Kentucky AI could not be reached") from None
    if r.status_code == 404:
        na = _not_added(ka)
        raise DoorDetectError(409, na["message"], na)
    if r.status_code >= 400:
        raise DoorDetectError(r.status_code, f"the door detector answered {r.status_code}")
    try:
        js = r.json()
    except ValueError as e:
        raise DoorDetectError(502, "the door detector returned an unreadable answer") from e
    out = (js.get("outputs") or js) if isinstance(js, dict) else {}
    if not isinstance(out, dict):
        raise DoorDetectError(502, "the door detector returned an invalid answer")
    import app_events
    app_events.first_paid_result("model")   # the first answer a company gets from a paid model (the feature name only)
    # the model's own description: "model" in its raw answer; the platform's answer puts its slug there and the model's
    # dict under endpoint.model (live 2026-12-02, A100: subtypes unread, v2's single swings fused as v1 doorway strips)
    ep = out.get("endpoint") if isinstance(out.get("endpoint"), dict) else {}
    model = out.get("model") if isinstance(out.get("model"), dict) else ep.get("model") if isinstance(ep.get("model"), dict) else {}
    classes = [str(c) for c in model.get("subtypes") or [] if isinstance(c, str)] or list(core.SETTINGS["model"]["classes"])
    items = [d for k in ("doors", "openings") for d in (out.get(k) or []) if isinstance(d, dict)]
    if isinstance(out.get("doors"), list):            # v2: the model's own doors and cased openings, stall false finds removed
        boxes = []
        half = OPENING_HALF_FT * float(px_per_ft)       # image px: the answer's coordinates are the render's pixels
        leaves = []                                     # single leaves on their opening line, for pairing
        for d in items:
            b = d.get("bbox_pt") or d.get("box") or d.get("xyxy")
            # the door is its opening, jamb to jamb on the wall (p1-p2), not the detector's box, which covers the swing arc
            # beside it (Michael 2026-12-03, Porterville A3-101: every door's box sat off its opening, in the room it swings into)
            p1, p2 = d.get("p1"), d.get("p2")
            seg = None
            if all(isinstance(q, list) and len(q) == 2 for q in (p1, p2)):
                seg = ((float(p1[0]), float(p1[1])), (float(p2[0]), float(p2[1])))
                b = [min(p1[0], p2[0]) - half, min(p1[1], p2[1]) - half, max(p1[0], p2[0]) + half, max(p1[1], p2[1]) + half]
            if not (isinstance(b, list) and len(b) == 4):
                continue
            name = str(d.get("subtype") or "")
            cls = classes.index(name) if name in classes else int(d.get("cls_id", -1)) if isinstance(d.get("cls_id"), int) else -1
            box = [float(v) for v in b] + [float(d.get("conf") or d.get("score") or 0), cls]
            if seg is not None and name == "single_swing":
                leaves.append((seg, box))
            boxes.append(box)
        pair_cls = classes.index("double_swing") if "double_swing" in classes else None
        for (s1, b1), (s2, b2) in pair_leaves(leaves, float(px_per_ft)):
            pts = [*s1, *s2]
            boxes = [b for b in boxes if b is not b1 and b is not b2]
            boxes.append([min(q[0] for q in pts) - half, min(q[1] for q in pts) - half, max(q[0] for q in pts) + half,
                          max(q[1] for q in pts) + half, max(b1[4], b2[4]), pair_cls if pair_cls is not None else b1[5]])
    else:
        boxes = out.get("boxes")
    if not isinstance(boxes, list) or not all(isinstance(b, list) and len(b) == 6 for b in boxes):
        raise DoorDetectError(502, "the door detector returned an invalid answer")
    return {**out, "boxes": boxes, "classes": classes, **{k: js[k] for k in ("charged_credits",) if k in js}}


def _sheet_upp(ann: dict, key: str) -> float | None:
    import page_tools
    canon = page_tools.sheet_key(*page_tools.parse_key(key))
    for s in ann.get("sheets") or []:
        if isinstance(s, dict) and isinstance(s.get("sheet_id"), str) and page_tools.sheet_key(*page_tools.parse_key(s["sheet_id"])) == canon:
            v = s.get("units_per_px")
            return float(v) if isinstance(v, (int, float)) and v > 0 else None
    return None


def indexed_doors(project_dir: Path, sheet_key: str, fpp: float | None = None) -> list[dict] | None:
    """The Plan Indexer's doors on the sheet ({at_norm, width_in, ...}), or None when the indexer has not read it.
    Served like every placed read (served_reading.placed: the stored result, the stand-in in tests, the recordings in
    the public build); ``fpp`` is the sheet's scale, which only the tests' stand-in uses."""
    import page_tools
    import served_reading
    file, page = page_tools.parse_key(sheet_key)
    try:
        read = served_reading.placed(Path(project_dir) / "source" / Path(file).name, page - 1, "doors", fpp)
    except served_reading.NotIndexed:
        return None
    except Exception as e:  # noqa: BLE001
        if type(e).__name__ == "PaidFeatureLocked":     # no Plan Indexer on this account: the free model runs alone
            return None
        raise
    if not read or "doors" not in read:
        return None
    try:
        from project_record.door_suite import reviewed_read
        read = reviewed_read(project_dir, sheet_key, read)
    except Exception:  # noqa: BLE001 - the unreviewed read still says where the doors are
        pass
    from project_record import doors_placed
    return doors_placed.plan_door_rows(read)


# V2's doors come already filtered (its own cutoff and stall-partition filter): any door or cased opening at or above this
# score is added where the read has no door; the open-source detector's per-class cutoffs and swing-box pass do not apply.
V2_MIN_SCORE = 0.5


def v2_settings(classes) -> dict:
    """door_detect_core.fuse's settings for the model's classes (v2: every class at V2_MIN_SCORE, no swing-box pass)."""
    if not classes or list(classes) == list(core.SETTINGS["model"]["classes"]):
        return core.SETTINGS
    fusion = {**core.SETTINGS["fusion"], "class_minimums": {str(i): V2_MIN_SCORE for i in range(len(classes))},
              "agree_classes": tuple(range(len(classes))), "swing_box": {**core.SETTINGS["fusion"]["swing_box"], "off": True}}
    return {**core.SETTINGS, "fusion": fusion}


_RUNS: dict = {}
_RUNS_LOCK = threading.Lock()
RECENT_S = 600.0     # a sheet's door read is shared this long: the takeoff starts it at once and collects it later


def model_doors(project_id: str, sheet_key: str, fuse_drawn: bool = False) -> dict:
    """The door model on one sheet, one paid call shared by every caller in RECENT_S (owner 2026-12-03: "How would doors
    not just work man there is a fucking model for it": the doors takeoff starts the model on the sheet the moment it is
    asked, beside the tag read, and the takeoff collects the same read instead of calling again)."""
    import copy
    from concurrent.futures import Future
    import store
    key = (str(store.PROJECTS_DIR / project_id), sheet_key, bool(fuse_drawn))
    with _RUNS_LOCK:
        hit = _RUNS.get(key)
        if hit and time.monotonic() - hit[0] < RECENT_S:
            fut, mine = hit[1], False
        else:
            fut, mine = Future(), True
            _RUNS[key] = (time.monotonic(), fut)
    if not mine:
        return copy.deepcopy(fut.result())
    try:
        res = _model_doors(project_id, sheet_key, fuse_drawn)
    except BaseException as e:
        with _RUNS_LOCK:
            _RUNS.pop(key, None)
        fut.set_exception(e)
        raise
    if not isinstance(res, dict) or res.get("status") not in (None, "ok"):
        with _RUNS_LOCK:          # a refusal (no scale, not added) is asked again next time, never kept
            _RUNS.pop(key, None)
    fut.set_result(res)
    return copy.deepcopy(res)


def start_model_doors(project_id: str, sheet_key: str) -> None:
    """Start the door model on the sheet in the background (model_doors shares the read); never raises, never waits."""
    def go():
        try:
            model_doors(project_id, sheet_key)
        except Exception:  # noqa: BLE001 - the takeoff's own call says what went wrong
            log.info("door model prestart on %s/%s failed", project_id, sheet_key, exc_info=True)
    threading.Thread(target=go, name="door-model-prestart", daemon=True).start()


def _model_doors(project_id: str, sheet_key: str, fuse_drawn: bool = False) -> dict:
    """The doors the detector finds on one sheet that the Plan Indexer's door read does not have. Writes nothing.
    ``fuse_drawn``: with no Plan Indexer read of the sheet, fuse with the doors the open-source door reader finds drawn
    on it instead (the canvas's Find more doors, as the open-source Doors suite does: only the doors the reader missed).
    -> {"status": "off" | "not_added" | "no_scale" | "not_indexed" | "ok", ...}"""
    import main
    import page_tools
    import pdfdoc
    import store
    st = status()
    if not st["available"]:
        return {"status": "not_added" if st.get("reason") == "not_added" else "off",
                **{k: v for k, v in st.items() if k != "available"}}
    file, page = page_tools.parse_key(sheet_key)
    project_dir = store.PROJECTS_DIR / project_id
    source = project_dir / "source" / Path(file).name
    if not source.exists():   # a sheet named as printed or as its file without .pdf ("A-101"): the canvas key it means
        from agent_core import sheet_input
        try:
            sheet_key = sheet_input._resolve(project_id, sheet_key, sheet_input._sheet_keys(project_id))
        except sheet_input.SheetInputError as e:
            raise DoorDetectError(404, str(e)) from None
        file, page = page_tools.parse_key(sheet_key)
        source = project_dir / "source" / Path(file).name
    upp = _sheet_upp(main._read_annotations(project_id), sheet_key)
    if not upp:
        return {"status": "no_scale", "message": "Set this sheet's scale first: the detector reads doors at a known size."}
    reader = indexed_doors(project_dir, sheet_key, 2.0 * upp)
    drawn = _drawn_door_boxes(project_id, sheet_key, 2.0 * upp) if reader is None and fuse_drawn else None
    alone = reader is None and drawn is None      # no door read of this sheet: the model's finds stand alone (fused with none)
    reader = reader or []
    fpp = 2.0 * upp                                     # feet per PDF point (canvas px = 2 pt)
    ppf = 1.0 / fpp                                     # points per foot
    pxf = float(core.SETTINGS["detect"]["px_per_ft"])
    z = pxf * fpp                                       # render px per point
    with pdfdoc.open_pdf(source) as doc:
        if not 1 <= page <= doc.page_count:
            raise DoorDetectError(404, f"{sheet_key}: the file has {doc.page_count} page(s)")
        pg = doc[page - 1]
        W, H = pg.rect.width, pg.rect.height
        rotation = int(getattr(pg, "rotation", 0) or 0) % 360
    if W * z * H * z > MAX_PIXELS:
        raise DoorDetectError(422, "This sheet is too large at its scale for the door detector; check the scale.")
    reader_boxes = [core.reader_box((d["at_norm"][0] * W, d["at_norm"][1] * H), d.get("width_in") or 36, ppf) for d in reader]
    # the open-source reader's boxes are fractions of the UNROTATED page; the render (and the detector's boxes) is the page
    # as drawn: turned onto it first, else on a /Rotate 90 sheet (an EOC plan A100) no reader door met its own find
    reader_boxes += [[c[0] * W, c[1] * H, c[2] * W, c[3] * H] for c in (turn_box_norm(b, rotation) for b in drawn or [])]
    png = pdfdoc.render_png(source, page, scale=z)
    t0 = time.monotonic()
    js = predict(png, pxf)
    det = [[b[0] / z, b[1] / z, b[2] / z, b[3] / z, float(b[4]), int(b[5])] for b in js["boxes"]]
    det, off_plan = _on_main_plan(source, sheet_key, det, W, H)
    fused = core.fuse(reader_boxes, det, ppf, v2_settings(js.get("classes")))
    classes = js.get("classes") or core.SETTINGS["model"]["classes"]
    name = lambda i: classes[i] if 0 <= i < len(classes) else str(i)  # noqa: E731
    def _row(b):
        return {"at_norm": [round((b[0] + b[2]) / 2 / W, 6), round((b[1] + b[3]) / 2 / H, 6)],
                "box_norm": [round(b[0] / W, 6), round(b[1] / H, 6), round(b[2] / W, 6), round(b[3] / H, 6)],
                "kind": DOOR_KIND.get(name(b[5]), name(b[5]).replace("_", " ")),
                "detected_as": name(b[5]), "score": round(b[4], 3)}
    doors = [_row(b) for b in fused["added"]]
    # Every detected door box (including those that agreed with the Plan Indexer / reader): used by doors-windows-takeoff
    # to place real door opening bounding boxes on scheduled doors instead of falling back to circles on text tags.
    all_doors = [_row(b) for b in det if float(b[4]) >= V2_MIN_SCORE]
    import existing_zone   # doors in the sheet's existing (E) area are not new work (live 2026-12-01)
    gone = existing_zone.flags(project_id, sheet_key, [d["at_norm"] for d in doors])
    existing = sum(gone)
    doors = [d for d, f in zip(doors, gone) if not f]
    # a walk-in cooler / freezer box door is the box vendor's, not a building door (live 2026-12-03, as the drawn doors)
    import doors_windows_takeoff as dwt
    spots = dwt._walkin_words(project_dir, sheet_key) if doors else []
    page_ft = [W * fpp, H * fpp]
    walkin = [d for d in doors if spots and dwt._near_walkin({"at": d["at_norm"], "page_ft": page_ft}, spots)]
    doors = [d for d in doors if d not in walkin]
    log.info("door detect %s/%s: %d boxes, %d indexed doors, %d found in %.1fs", project_id, sheet_key, len(det),
             len(reader), len(doors), time.monotonic() - t0)
    return {"status": "ok", "sheet_id": sheet_key, "doors": doors, "all_doors": all_doors, "reader_doors": len(reader_boxes), "agreed": len(fused["agreed"]),
            "fused_with": "plan_indexer" if reader else ("open_source_reader" if drawn is not None else "none"),
            "detector_boxes": len(det), "already_found": len(det) - len(fused["added"]), "model": slug(), **({"left_out_existing": existing} if existing else {}),
            **off_plan,
            **({"left_out_walkin": len(walkin), "walkin_note": "walk-in box door(s) (usually by the equipment vendor): not counted"}
               if walkin else {}),
            **({"charged_credits": js["charged_credits"]} if "charged_credits" in js else {}),
            "note": ("Doors from the door model (no Plan Indexer read of this sheet to compare with): each is a suggestion to check."
                     if alone else "Doors the door reader did not find drawn on this sheet, from the door model: each is a suggestion to check."
                     if drawn is not None else "Doors the Plan Indexer's door read does not have, from the door model: each is a suggestion to check.")}


def _on_main_plan(source: Path, sheet_key: str, det: list, W: float, H: float) -> tuple[list, dict]:
    """The detector's boxes on the sheet's main floor plan, when the sheet also draws a finish plan, a ceiling plan or
    details of the same floor (plan_views.main_plan_boxes), and what was left out: {"left_out_of_plan", "plan_drawing",
    "other_drawings"} or {}. Live 2026-12-03, Porterville ADU A3-101: the model's doors on the GROUND FLOOR FINISH PLAN
    and the three porch details were placed beside the GROUND FLOOR PLAN's, one floor counted four times. A sheet with no
    titled main plan, or none of whose boxes falls in it, keeps every box. ``det``: [x0, y0, x1, y1, ...] PDF points of
    the page as drawn (W x H)."""
    import plan_views
    if not det:
        return det, {}
    try:
        views = plan_views.sheet_views(Path(source).parent, sheet_key)
    except Exception:  # noqa: BLE001 - no drawings read: every box counts
        return det, {}
    boxes = plan_views.main_plan_boxes(views)
    if not boxes:
        return det, {}
    centre = lambda b: ((b[0] + b[2]) / 2 / W, (b[1] + b[3]) / 2 / H)  # noqa: E731
    keep = [b for b in det if plan_views.in_boxes(centre(b), boxes)]
    if not keep or len(keep) == len(det):
        return det, {}
    others = []
    for b in det:
        if not plan_views.in_boxes(centre(b), boxes):
            i = plan_views.view_of(centre(b), views)
            if i is not None and views[i]["title"] not in others:
                others.append(views[i]["title"])
    return keep, {"left_out_of_plan": len(det) - len(keep), "plan_drawing": " / ".join(b["title"] for b in boxes),
                  "other_drawings": others}


def turn_point_norm(pt, rotation: int) -> list:
    """A point [u, v] in fractions of the unrotated page -> visual fractions of the page as drawn (/Rotate applied)."""
    u, v = float(pt[0]), float(pt[1])
    r = int(rotation or 0) % 360
    if r == 90:
        return [round(1 - v, 6), round(u, 6)]
    if r == 180:
        return [round(1 - u, 6), round(1 - v, 6)]
    if r == 270:
        return [round(v, 6), round(1 - u, 6)]
    return [round(u, 6), round(v, 6)]


def turn_box_norm(box, rotation: int) -> list:
    """A box in fractions of the unrotated page -> the same box in fractions of the page as drawn (its /Rotate applied,
    pdfdoc._rotation_about: 90 maps (u, v) to (1 - v, u), 180 to (1 - u, 1 - v), 270 to (v, 1 - u))."""
    x0, y0, x1, y1 = (float(v) for v in box)
    r = int(rotation or 0) % 360
    if r == 90:
        return [round(1 - y1, 6), round(x0, 6), round(1 - y0, 6), round(x1, 6)]
    if r == 180:
        return [round(1 - x1, 6), round(1 - y1, 6), round(1 - x0, 6), round(1 - y0, 6)]
    if r == 270:
        return [round(y0, 6), round(1 - x1, 6), round(y1, 6), round(1 - x0, 6)]
    return [round(x0, 6), round(y0, 6), round(x1, 6), round(y1, 6)]


def sheet_rotation(project_id: str, sheet_key: str) -> int:
    """The PDF /Rotate angle (0, 90, 180, 270) of one sheet, or 0 when unreadable."""
    import page_tools
    import pdfdoc
    import store
    try:
        file, page = page_tools.parse_key(sheet_key)
        source = store.PROJECTS_DIR / project_id / "source" / Path(file).name
        if not source.exists():
            return 0
        with pdfdoc.open_pdf(source) as doc:
            if not 1 <= page <= doc.page_count:
                return 0
            return int(getattr(doc[page - 1], "rotation", 0) or 0) % 360
    except Exception:  # noqa: BLE001
        return 0


def visual_drawn_door_boxes(project_id: str, sheet_key: str, fpp: float | None = None) -> list[list[float]]:
    """Open-source drawn-door boxes in visual (rotated) page fractions for one sheet."""
    raw = _drawn_door_boxes(project_id, sheet_key, fpp) or []
    if not raw:
        return []
    rot = sheet_rotation(project_id, sheet_key)
    return [turn_box_norm(b, rot) for b in raw] if rot else raw


def _drawn_door_boxes(project_id: str, sheet_key: str, fpp: float) -> list | None:
    """The boxes (page fractions) of the doors the open-source door reader finds drawn on the sheet (the same free read
    as GET canvas/drawn-doors), or None when it cannot read the sheet."""
    import os_reading
    try:
        got = os_reading.doors(project_id, sheet_key, fpp)
    except (FileNotFoundError, os_reading.Unavailable):
        return None
    return [d["bbox_norm"] for d in got.get("doors") or [] if isinstance(d.get("bbox_norm"), list) and len(d["bbox_norm"]) == 4]
