"""floor_takeoff's coverage pass (2026-10-21): room tags with no floor shape are clicked into the floor model and kept
only when the room is that tag's alone; what will not settle is a numbered spot on one coverage view the chat looks at
once per spot (no looking loop).

Pinned here:
- a tag printed beside its room (outside the floor's extent), a second print of a covered tag, a view title and a
  no-floor space are never clicked;
- a clicked room is refused when it misses the tag, runs over proposed floor, or holds another room's tag;
- the coverage overlay fills floor shapes and numbers the spots;
- the same crop of the same sheet is one look per turn.
"""
import contextlib

import pdf_fixtures as fitz
from shapely.geometry import box

import main
import sheet_image


def _ann(*rings):
    return {"sheets": [{"sheet_id": "plan.pdf", "units_per_px": 0}],
            "shapes": [{"sheet_id": "plan.pdf", "measure_role": "floor_area", "verts_norm": r} for r in rings]}


def _tag(tag, x, y, name=""):
    return {"tag": tag, "x": x, "y": y, "name": name}


SQ = [[0.1, 0.1], [0.5, 0.1], [0.5, 0.5], [0.1, 0.5]]           # proposed floor
SQ2 = [[0.5, 0.1], [0.9, 0.1], [0.9, 0.5], [0.5, 0.5]]          # proposed floor beside it


def _missing(monkeypatch, ann, tags):
    monkeypatch.setattr(main, "_read_annotations", lambda pid: ann)
    monkeypatch.setattr(main, "project_write_lock", lambda pid: contextlib.nullcontext())
    out, fp = main._tags_without_floor("p1", "plan.pdf", tags)
    return [t["tag"] for t in out], fp


def test_only_an_uncovered_tag_inside_the_floor_extent_is_clicked(monkeypatch):
    tags = [_tag("101", 0.3, 0.3, "OFFICE"),        # inside a floor shape: covered
            _tag("101", 0.95, 0.3, "OFFICE"),       # the same room named again outside the wall: still covered
            _tag("102", 0.7, 0.45, "STORAGE"),      # inside the extent, no floor over it: missing
            _tag("103", 0.97, 0.9, "LOUNGE"),       # outside the floor's extent: a label beside its room
            _tag("15", 0.6, 0.2, "FINISH PLAN"),    # a view title
            _tag("104", 0.65, 0.3, "ELEVATOR")]     # no floor goes in it
    ann = _ann(SQ, [[0.5, 0.1], [0.9, 0.1], [0.9, 0.4], [0.5, 0.4]])
    got, fp = _missing(monkeypatch, ann, tags)
    assert got == ["102"] and fp is None


def test_a_tag_printed_twice_is_clicked_once(monkeypatch):
    got, _ = _missing(monkeypatch, _ann(SQ, SQ2), [_tag("110", 0.2, 0.55), _tag("110", 0.3, 0.55)])
    assert got == []                       # below the floor's extent: both prints are labels
    corner = [[0.1, 0.6], [0.2, 0.6], [0.2, 0.9], [0.1, 0.9]]      # stretches the floor's extent down to y 0.9
    got, _ = _missing(monkeypatch, _ann(SQ, SQ2, corner), [_tag("110", 0.4, 0.7), _tag("110", 0.45, 0.75)])
    assert got == ["110"]


def test_a_clicked_room_must_be_missed_floor():
    tag = _tag("102", 0.7, 0.7)
    floor = box(0.1, 0.1, 0.5, 0.5)
    check = lambda geo, tags, missing={"102"}: main._tag_room_problem(geo, tag, tags, floor, None, missing)
    assert check(box(0.6, 0.6, 0.8, 0.8), [tag]) == (None, [])
    assert "does not hold the tag" in check(box(0.6, 0.6, 0.65, 0.65), [tag])[0]
    assert "runs over rooms already proposed" in check(box(0.3, 0.3, 0.8, 0.8), [tag])[0]
    assert "does not hold the tag" in check(None, [tag])[0]
    other = _tag("103", 0.62, 0.62)
    # the other tag has floor already: the click leaked into its room
    assert "already has floor" in check(box(0.6, 0.6, 0.8, 0.8), [tag, other])[0]
    # the other tag is missed too: one open area of missed rooms (Delta's vestibule, lobby and lounge)
    assert check(box(0.6, 0.6, 0.8, 0.8), [tag, other], {"102", "103"}) == (None, ["103"])


def test_coverage_overlay_fills_floor_and_numbers_spots():
    doc = fitz.open()
    page = doc.new_page(width=200, height=200)
    sheet_image._draw_overlay(page, {"shapes": [
        {"sheet_id": "c.pdf", "measure_role": "floor_area", "verts_norm": SQ, "overlay_color": [0.05, 0.55, 0.15],
         "overlay_fill": True},
        {"sheet_id": "c.pdf", "verts_norm": [[0.7, 0.7]], "overlay_marker": "1"}]}, "c.pdf", 200)
    drawings = page.get_drawings()
    assert any(d.get("fill") and d.get("fill_opacity") and d["fill_opacity"] < 1 for d in drawings)
    assert "1" in page.get_text()
    doc.close()


def test_on_the_stream_floor_takeoff_gets_the_time_the_call_waits(monkeypatch):
    """The stream route waits FLOOR_STREAM_AFTER_S for floor_takeoff's own work; the route used to stop itself at 15 s,
    so Delta #5's tag clicks and gap checks all came back "out of time" with the caller still waiting."""
    from types import SimpleNamespace
    import agent_tools
    spec = agent_tools.BY_NAME["floor_takeoff"]
    monkeypatch.setattr(agent_tools, "current_budget", lambda: SimpleNamespace(streamed=True))
    _path, _params, body = agent_tools._build(spec, "p1", {"sheet_id": "plan.pdf"})
    assert body["work_s"] == agent_tools.FLOOR_STREAM_AFTER_S - agent_tools.FLOOR_WORK_MARGIN_S
    assert main.FloorTakeoffBody(**body).work_s == body["work_s"]
    monkeypatch.setattr(agent_tools, "current_budget", lambda: SimpleNamespace(streamed=False, remaining=lambda: 200.0))
    _path, _params, body = agent_tools._build(spec, "p1", {"sheet_id": "plan.pdf"})
    assert "work_s" not in body           # the blocking route keeps the proxy-safe allowance
