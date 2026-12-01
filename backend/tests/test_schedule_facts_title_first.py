"""Of several schedules of the kind asked, the one titled with the ask's words comes first (platform e2e 2026-11-24, X2534
ME-4: "fan schedule" listed the AIR HANDLING UNIT SCHEDULE first and the FAN SCHEDULE fifth)."""
from project_record import answers


def _sched(i, title):
    return {"id": f"schedule:t{i}", "kind": "schedule", "label": title, "sheet_ids": ["P.pdf#30"],
            "facts": {"title": title, "kind": "mechanical_equipment", "sheet": "P.pdf#30"}, "sources": [], "links": []}


def test_the_titled_schedule_leads_its_kind():
    rec = {"entities": {s["id"]: s for s in (_sched(1, "AIR HANDLING UNIT SCHEDULE"), _sched(2, "LOUVER SCHEDULE"),
                                             _sched(3, "FAN SCHEDULE"))}, "links": {}, "state": "ready"}
    v = answers._View(rec)
    scheds = answers._kind(v, "schedule")
    found, how = answers._schedules_for_in(v, "fan schedule", ("mechanical_equipment",), scheds)
    assert how == "kind" and [s["facts"]["title"] for s in found][0] == "FAN SCHEDULE"
    assert len(found) == 3          # the others of the kind stay, after it
