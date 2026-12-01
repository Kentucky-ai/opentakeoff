"""Wall types in the project record (2026-10-30, walls lane: owner "go" on walls for the framing / drywall estimator
through a tester's indexer, [[feedback-otp-index-once-agent-reads-record]]).

The framing takeoff used to re-read the whole set's text at chat time, every call (every indexed page at up to 50,000
lines), to find the WALL TYPES legend, the "interior walls are TYPE X unless noted" note and the wall height. Those are
facts of the set, read once here when the plan is indexed and recited by the tool:

  wall_type:<LABEL>   one per partition tag the set's wall legend (or wall type schedule) describes
                      facts: label, text (the build-up as printed), stud_in, spacing_in, board_sides, side (interior /
                      exterior / None), existing (an EXISTING / BY OTHERS / TO REMAIN assembly: reported, never framed),
                      legend_sheet, legend_title, default_for ("interior" when the set's note makes it the type of every
                      untagged interior wall, else None), default_note, height_ft, height_source, height_status
                      ("declared" from the set's own TOP OF STUD / ceiling heights, "carried" when none is printed)
                      links: shown_on the legend sheet; defined_by the legend entity (legend:<sheet>:<code>) when the
                      swatch legend reader read the same tag.

Everything here comes from framing_any's readers (legend_types, stud_schedule, note_default, wall_height), unchanged, over
the index's page text; nothing is asserted the sheets do not print. framing_inputs(record) hands the tool what takeoff()
needs ({legend, default, height_ft, height_source, height_decision, marks}); marks are the record's door / window
opening marks, which are never wall types (Yorktown A-1: door marks D19 / D27 beside the WALL LEGEND framed as types)."""
from __future__ import annotations

from .schema import link_source, source as make_source


def _lines(page: dict) -> list[dict]:
    """A plan_index page's text items as framing_any lines: [{text, bbox}] in page fractions."""
    out = []
    for it in (page or {}).get("items") or []:
        if not isinstance(it, (list, tuple)) or len(it) < 5 or not str(it[0]).strip():
            continue
        try:
            box = [float(it[1]), float(it[2]), float(it[3]), float(it[4])]
        except (TypeError, ValueError):
            continue
        out.append({"text": str(it[0]), "bbox": box})
    return out


def read(pages_by_sheet: dict) -> dict:
    """{legend, schedule, default, height} of the set, from framing_any over every page's text. Pure; no PDF read."""
    import framing_any as fa
    lines_by_sheet = {sheet: _lines(page) for sheet, page in (pages_by_sheet or {}).items()}
    lines_by_sheet = {k: v for k, v in lines_by_sheet.items() if v}
    legend = fa.legend_types(lines_by_sheet)
    sched = fa.stud_schedule(lines_by_sheet)
    labels = {t["label"] for t in (legend or {}).get("types", [])} | {t["label"] for t in (sched or {}).get("types", [])}
    printed = {tok for lines in lines_by_sheet.values() for ln in lines
               for tok in fa._tokens(ln.get("text")) if len(str(ln.get("text") or "")) <= 40}
    default = fa.note_default(lines_by_sheet, labels | printed) if lines_by_sheet else None
    h, h_src, h_dec = fa.wall_height(lines_by_sheet) if lines_by_sheet else (None, "", None)
    return {"legend": legend, "schedule": sched, "default": default,
            "height": {"height_ft": h, "height_source": h_src, "height_decision": h_dec,
                       "height_status": "carried" if h_dec else ("declared" if h else "")}}


_FACTS = ("stud_in", "spacing_in", "board_sides", "side", "existing", "stud_sizes", "rated", "layers")


def build(part, pages_by_sheet: dict, info: dict) -> dict:
    """wall_type entities into ``part`` from the set's wall legend / schedule, the default note and the height.
    Returns the block for the report: {types, default, height, legend_sheet}."""
    got = read(pages_by_sheet)
    legend, sched, default, height = got["legend"], got["schedule"], got["default"], got["height"]
    sources = []
    if sched:
        sources.append(("schedule", sched))
    if legend:
        sources.append(("legend", legend))
    n = 0
    for via, block in sources:
        sheet = str(block.get("sheet") or "")
        number = info.get("number", {}).get(sheet) or sheet
        lines = _lines((pages_by_sheet or {}).get(sheet) or {})
        for t in block.get("types") or []:
            label = str(t.get("label") or "").upper()
            if not label:
                continue
            if f"wall_type:{label}" in part.entities:
                continue            # the schedule's types win over a legend naming the same tags
            facts = {"label": label, "text": (t.get("text") or "")[:400], "legend_sheet": sheet,
                     "legend_title": str(block.get("title") or ""), "read_from": via,
                     "default_for": "interior" if default and default.get("label") == label else None,
                     "default_note": (default or {}).get("text") if default and default.get("label") == label else None,
                     **{k: t.get(k) for k in _FACTS if t.get(k) is not None}, **height}
            facts.pop("height_decision", None)
            own = next((ln for ln in lines if label in fa_tokens(ln.get("text"))), None)
            src = make_source(sheet, own["bbox"] if own else None, (own or {}).get("text") or f"{label} {facts['text']}"[:200], via)
            wt = part.entity("wall_type", label, f"{label} wall type ({number})", sheet_ids=[sheet], facts=facts, sources=[src])
            part.link(wt["id"], f"sheet:{sheet}", "shown_on", "same_sheet_position", 1.0,
                      link_source(sheet, own["bbox"] if own else None, label))
            lg = part.entities.get(f"legend:{sheet}:{label}")
            if lg is not None and lg["facts"].get("kind") == "walltype":
                part.link(wt["id"], lg["id"], "defined_by", "exact_key", 1.0, link_source(sheet, own["bbox"] if own else None, label))
            n += 1
    part.kept["wall_types"] += n
    return {"types": n, "default": (default or {}).get("label"), "legend_sheet": (legend or sched or {}).get("sheet"),
            "height_ft": height.get("height_ft"), "height_status": height.get("height_status")}


def fa_tokens(text) -> list[str]:
    import framing_any as fa
    return fa._tokens(text)


def framing_inputs(record: dict | None) -> dict | None:
    """What framing_any.takeoff(record=...) takes, from a loaded project record; None when it holds no wall types."""
    ents = ((record or {}).get("entities") or {})
    types = [e for e in ents.values() if e.get("kind") == "wall_type"]
    if not types:
        return None
    first = types[0]["facts"]
    legend = {"sheet": first.get("legend_sheet") or "", "title": first.get("legend_title") or "WALL TYPES",
              "types": [{"label": e["facts"]["label"], "text": e["facts"].get("text") or "",
                         **{k: e["facts"].get(k) for k in _FACTS if e["facts"].get(k) is not None}} for e in types]}
    default = next(({"label": e["facts"]["label"], "text": e["facts"].get("default_note") or "", "sheet": e["facts"].get("legend_sheet")}
                    for e in types if e["facts"].get("default_for") == "interior"), None)
    marks = {str(e["facts"].get("mark") or e.get("key") or "").upper() for e in ents.values() if e.get("kind") == "opening"}
    h = first.get("height_ft")
    dec = None
    if h and first.get("height_status") == "carried":
        dec = {"title": f"Wall height carried at {h:g} ft", "carried": h,
               "why": first.get("height_source") or "no top of stud / wall height printed in the set",
               "options": [f"A: carry {h:g} ft", "B: give the wall height from the sections and re-run framing"]}
    return {"legend": legend, "default": default, "height_ft": h, "height_source": first.get("height_source") or "",
            "height_decision": dec, "marks": frozenset(m for m in marks if m)}
