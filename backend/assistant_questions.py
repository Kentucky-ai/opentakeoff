"""Questions the panel shows as answer cards: uncertainties a tool result itself reports, never the model's guesses.

A ``question`` event carries {id, text, detail: [str], choices: [{label, reply, action?}], rfi, spots?}. A choice with an
``action`` the panel runs itself, with no chat message and no model turn (UI rewrite 2026-10-30, audit #22):

  show_rooms   step through ``spots`` on the canvas (each {sheet_id, bbox_norm, label}) — the decision walk
  skip         record the answer and leave the items out; nothing to ask the model
  ask          a request only the assistant can carry out (drawing the rooms): ``reply`` goes as the person's message,
               shown in their bubble as the choice's label

A choice without one sends its reply as the person's next message. ``rfi`` offers drafting an RFI from it. Bounded
like every saved turn field."""
from __future__ import annotations

MAX_DETAIL = 8
MAX_CHOICES = 3
MAX_SPOTS = 20
ACTIONS = ("show_rooms", "skip", "ask")


def _text(value, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def _box(b):
    if isinstance(b, (list, tuple)) and len(b) == 4:
        try:
            x0, y0, x1, y1 = (min(1.0, max(0.0, float(v))) for v in b)
        except (TypeError, ValueError):
            return None
        return [round(x0, 4), round(y0, 4), round(x1, 4), round(y1, 4)] if x1 > x0 and y1 > y0 else None
    return None


def _spot(s) -> dict | None:
    if not isinstance(s, dict) or not _text(s.get("sheet_id"), 300):
        return None
    box = _box(s.get("bbox_norm"))
    return {"sheet_id": _text(s["sheet_id"], 300), "bbox_norm": box, "label": _text(s.get("label"), 60)} if box else None


def _choice(c) -> dict | None:
    if not isinstance(c, dict) or not _text(c.get("label"), 60) or not _text(c.get("reply"), 400):
        return None
    out = {"label": _text(c.get("label"), 60), "reply": _text(c.get("reply"), 400)}
    if c.get("action") in ACTIONS:
        out["action"] = c["action"]
    return out


def clean(question) -> dict | None:
    if not isinstance(question, dict) or not _text(question.get("id"), 120) or not _text(question.get("text"), 400):
        return None
    choices = [ch for ch in (_choice(c) for c in (question.get("choices") or [])[:MAX_CHOICES]) if ch]
    out = {"id": _text(question["id"], 120), "text": _text(question["text"], 400),
           "detail": [_text(d, 160) for d in (question.get("detail") or [])[:MAX_DETAIL] if _text(d, 160)],
           "choices": choices, "rfi": bool(question.get("rfi"))}
    spots = [sp for sp in (_spot(s) for s in (question.get("spots") or [])[:MAX_SPOTS]) if sp]
    if spots:
        out["spots"] = spots
    if _text(question.get("sheet_id"), 300):
        out["sheet_id"] = _text(question["sheet_id"], 300)
    return out


def _room_name(room: dict) -> str:
    label = room.get("room") or room.get("label") or room.get("tag")
    if isinstance(label, dict):
        label = label.get("number") or label.get("name")
    return _text(label, 40)


def _room_box(room: dict):
    """Where a held-back room is on the sheet (page fractions), from its outline or its box; None when unknown."""
    box = _box(room.get("bbox_norm"))
    if box:
        return box
    pts = [p for p in room.get("verts_norm") or [] if isinstance(p, (list, tuple)) and len(p) >= 2]
    try:
        xs, ys = [float(p[0]) for p in pts], [float(p[1]) for p in pts]
    except (TypeError, ValueError):
        return None
    return _box([min(xs), min(ys), max(xs), max(ys)]) if len(pts) >= 3 else None


# Tool reasons are written for engineers ("geometry has islands/holes unsupported by this proposal contract"). The card
# says why in a contractor's words, in the sentence and room by room.
_PLAIN = (   # (keywords, one room, several rooms)
    (("merged", "corridor", "adjacent", "neighbo"), "its outline runs into the next space, so I can't measure it on its own",
     "their outlines run into the next space, so I can't measure them on their own"),
    (("island", "hole", "cut-out", "cutout"), "its outline has a cut-out I can't measure yet", "their outlines have cut-outs I can't measure yet"),
    (("dependenc", "outside this analysis", "sheet_ids"), "it needs another sheet I wasn't given", "they need another sheet I wasn't given"),
    (("no room tag", "untagged", "no tag"), "I couldn't find its room tag on the drawing", "I couldn't find their room tags on the drawing"),
)
_FALLBACK = ("I couldn't trace a clean outline", "I couldn't trace clean outlines for them")


def _plain_reason(raw, many: bool = False) -> str:
    low = str(raw or "").lower()
    pair = next((p[1:] for p in _PLAIN if any(k in low for k in p[0])), _FALLBACK)
    return pair[1 if many else 0]


def from_result(name: str, args: dict, payload) -> dict | None:
    """A question the tool's own result raises. Today: rooms a floor takeoff could not add (named, with the reason in
    plain words), so the person decides about them instead of reading it in prose. The card sits on the suggestions
    for the same sheet (components/assistant/ReviewCards.jsx). Showing them and skipping them run in the app; only
    adding them anyway needs the assistant (it draws them)."""
    if not isinstance(payload, dict):
        return None
    rooms = [r for r in payload.get("rooms") or [] if isinstance(r, dict) and r.get("withheld_reason")]
    if not rooms:
        return None
    sheet = _text(args.get("sheet_id") if isinstance(args, dict) else "", 200)
    n = len(rooms)
    names = [_room_name(r) for r in rooms]
    plain = {_plain_reason(r["withheld_reason"], n > 1) for r in rooms}
    why = next(iter(plain)) if len(plain) == 1 else "I couldn't measure them cleanly"
    if n == 1:
        text = f"{'Room ' + names[0] if names[0] else 'One room'} wasn't added. {why[0].upper()}{why[1:]}."
    else:
        named = [x for x in names if x]
        listed = f" ({', '.join(named[:6])}{', …' if len(named) > 6 else ''})" if named else ""
        text = f"{n} rooms weren't added{listed}. {why[0].upper()}{why[1:]}."
    it, them = ("it", "it") if n == 1 else ("them", "them")
    spots = [{"sheet_id": r.get("sheet_id") or sheet, "bbox_norm": _room_box(r), "label": f"Room {x}" if x else "Unnamed room"}
             for x, r in zip(names, rooms)]
    return clean({
        "id": f"withheld:{name}:{sheet}",
        "text": text,
        "detail": [f"{'Room ' + x if x else 'Unnamed room'}: {_plain_reason(r['withheld_reason'])}" for x, r in zip(names, rooms)],
        "choices": [
            {"label": f"Show {it} on the plan", "action": "show_rooms",
             "reply": "Show me each room you couldn't add on the plan, one at a time, with why."},
            {"label": f"Add {it} for review anyway", "action": "ask",
             "reply": "Add the rooms you couldn't measure as suggestions for my review, each labelled with why it was "
                      "held back. Don't keep any of them."},
            {"label": f"Skip {them}", "action": "skip",
             "reply": "Leave the rooms you couldn't add out of the takeoff and list them in your summary as not taken off."},
        ],
        "spots": spots,
        "sheet_id": sheet,
        "rfi": False,   # our tracing limit, not a question for the architect
    })
