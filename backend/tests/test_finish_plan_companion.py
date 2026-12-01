"""Floor work on a picked plan sheet goes to the floor FINISH plan of the same floor (finish_plan.companion).

owner 2026-10-21, open-model eval Restaurant: the furniture & equipment plan was picked, the floors are defined on the
floor finish plan, the model went there and the turn's floor lock refused it four times: "model should go to A601 for
sure". Fictional sheets and rooms only."""
import agent_tokens
import finish_plan
import main
from test_floor_model import env, ws, SHEET  # noqa: F401  (fixtures)

ROOMS = ["100", "101", "102", "103", "104", "105", "107", "109", "110"]


def _row(sid, no, *titles, superseded=False):
    return {"sheet_id": sid, "sheet_no": no, "title": "Fictional Cafe", "titles": list(titles),
            **({"superseded_by": "x"} if superseded else {})}


def _set(*rows):
    return list(rows)


def test_a_furniture_plan_goes_to_the_finish_plan_that_carries_its_rooms():
    sheets = _set(_row("s#14", "A120", "FURNITURE & EQUIPMENT PLAN"),
                  _row("s#13", "A110", "FLOOR PLAN (EAST)", "FLOOR PLAN"),
                  _row("s#27", "A601", "FLOOR FINISH PLAN (BUILDING B)", "FLOOR FINISH PLAN"),
                  _row("s#28", "A610", "WALL FINISH PLAN"),
                  _row("s#30", "P100", "PLUMBING PLAN"))
    tags = {"s#14": ROOMS, "s#13": ROOMS, "s#27": ROOMS, "s#28": ROOMS, "s#30": ROOMS}
    got = finish_plan.companion(sheets, tags, "s#14")
    assert got["sheet_id"] == "s#27" and got["sheet_no"] == "A601" and "FLOOR FINISH PLAN" in got["title"]
    assert got["why"] == "all 9 room tags on A120 are on it"
    assert finish_plan.companion(sheets, tags, "s#13")["sheet_id"] == "s#27"
    assert finish_plan.companion(sheets, tags, "s#27") is None          # already the finish plan
    assert finish_plan.companion(sheets, tags, "s#30") is None          # plumbing is not a floor plan of the building
    assert not finish_plan.is_finish_plan("WALL FINISH PLAN") and not finish_plan.is_finish_plan("BASE (PER FLOOR FINISH PLAN)")


def test_no_companion_without_evidence_or_with_two_equal_choices():
    one = _row("s#1", "A101", "FLOOR PLAN")
    fin_a, fin_b = _row("s#5", "A601", "FLOOR FINISH PLAN"), _row("s#6", "A602", "FINISH PLAN")
    # two finish plans carrying the same rooms: not ours to pick
    assert finish_plan.companion([one, fin_a, fin_b], {"s#1": ROOMS, "s#5": ROOMS, "s#6": ROOMS}, "s#1") is None
    # a finish plan sharing none of the rooms is another floor
    assert finish_plan.companion([one, fin_a], {"s#1": ROOMS, "s#5": ["201", "202", "203"]}, "s#1") is None
    # a finish plan missing one of the picked sheet's rooms would drop that room's floor (Office A100 -> A801 lacks 110)
    assert finish_plan.companion([one, fin_a], {"s#1": ROOMS, "s#5": [r for r in ROOMS if r != "110"]}, "s#1") is None
    # extra rooms on the finish plan are fine: it may show more of the floor than the picked view
    assert finish_plan.companion([one, fin_a], {"s#1": ROOMS, "s#5": [*ROOMS, "111"]}, "s#1")["sheet_id"] == "s#5"
    # too few room tags on the picked sheet to compare: never assumed, even with one finish plan in the set
    assert finish_plan.companion([one, fin_a], {"s#1": ["100", "101"], "s#5": ROOMS}, "s#1") is None
    # a superseded finish plan is not a companion
    old = _row("s#7", "A601", "FLOOR FINISH PLAN", superseded=True)
    assert finish_plan.companion([one, old], {"s#1": ROOMS, "s#7": ROOMS}, "s#1") is None


def test_the_companion_covers_every_zone_or_level_the_picked_sheet_shows():
    picked = _row("s#1", "A224", "PARTIAL FIRST FLOOR PLAN - ZONE 5", "PARTIAL FIRST FLOOR PLAN - ZONE 6")
    zone5 = _row("s#2", "A714", "FIRST FLOOR FINISHES PLAN - ZONE 5")
    tags = {"s#1": ROOMS, "s#2": ROOMS}
    assert finish_plan.companion([picked, zone5], tags, "s#1") is None          # zone 6 would be dropped
    area_d = _row("s#3", "I-414", "FIRST FLOOR FURNITURE PLAN - AREA D")
    fin_d, fin_e = _row("s#4", "I-214", "FIRST FLOOR FINISH PLAN - AREA D"), _row("s#5", "I-215", "FIRST FLOOR FINISH PLAN - AREA E")
    assert finish_plan.companion([area_d, fin_d, fin_e], {"s#3": ROOMS, "s#4": ROOMS, "s#5": ROOMS}, "s#3")["sheet_id"] == "s#4"


def test_view_titles_are_the_drawing_names_not_notes_lists_or_north_arrows():
    lines = [["1 FLOOR FINISH PLAN (BUILDING B)", [], -1], ["FLOOR FINISH PLAN", [], -1],
             ["FINISH PLAN CODED NOTES", [], -1], ["SEE FINISH PLANS FOR LIMITS OF FLOOR & WALL FINISH MATERIALS.", [], -1],
             ["NOT THE KEY PLAN.", [], -1], ["TRUE PLAN", [], -1], ["EXCEPT AS INDICATED OTHERWISE ON PLAN.", [], -1]]
    assert finish_plan.view_titles(lines) == ["FLOOR FINISH PLAN (BUILDING B)", "FLOOR FINISH PLAN"]
    cover = [[f"A{i}.1 FINISH FLOOR PLAN", [], -1] for i in range(3)] + [[f"{t} PLAN", [], -1] for t in
                                                                         ("FLOOR", "ROOF", "SITE", "CEILING", "FURNITURE", "DEMOLITION", "POWER")]
    assert finish_plan.view_titles(cover) == []      # a drawing list on a cover sheet names other sheets, not this one


def test_floor_takeoff_on_the_picked_plan_runs_on_its_finish_plan_and_says_so(env, monkeypatch):
    client, root, calls = env
    comp = {"sheet_id": "plan.pdf#3", "sheet_no": "A601", "title": "FLOOR FINISH PLAN", "why": "100% of the 9 room tags on A120 are on it"}
    monkeypatch.setattr(finish_plan, "for_project", lambda pid, sid: comp if sid == SHEET else None)
    ran = []

    async def on(project_id, body, request):
        ran.append(body.sheet_id)
        return {"status": "done", "sheet_id": body.sheet_id, "proposed_count": 9, "next": "Check the rooms."}
    monkeypatch.setattr(main, "_floor_takeoff_on", on)
    out = client.post("/api/projects/p1/canvas/floor-takeoff", json={"sheet_id": SHEET},
                      headers={"X-Spline-Agent-Token": "x"}).json()
    assert ran == ["plan.pdf#3"]
    assert out["sheet_id"] == "plan.pdf#3" and out["asked_sheet_id"] == SHEET and out["finish_plan"]["sheet_no"] == "A601"
    assert out["next"].startswith("The floors are defined on A601 FLOOR FINISH PLAN") and "Check the rooms." in out["next"]
    # a sheet with no companion runs where it was asked
    ran.clear()
    client.post("/api/projects/p1/canvas/floor-takeoff", json={"sheet_id": "plan.pdf#5"}, headers={"X-Spline-Agent-Token": "x"})
    assert ran == ["plan.pdf#5"]


