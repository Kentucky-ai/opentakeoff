"""The Doors suite's reconciliation: plan, schedule and spec, and only the questions they leave open."""
from project_record import door_suite


def _record():
    ents = {"sheet:p#1": {"kind": "sheet", "facts": {"number": "A101"}}, "sheet:p#2": {"kind": "sheet", "facts": {"number": "M101"}}}
    links = []
    for mark, hw in (("101", "1"), ("102", "1"), ("103", "2")):
        ents[f"opening:{mark}"] = {"kind": "opening", "key": mark, "facts": {"mark": mark, "type": "door"}}
        ents[f"row:t:{mark}"] = {"kind": "row", "facts": {"sheet": "p#9", "cells": {"DOOR NO.": mark, "W": "3'-0\"", "HT": "7'-0\"", "HARDWARE SET NO.": hw}, "cell_bbox": {"W": [0.1, 0.2, 0.2, 0.3]}}}
        ents[f"hardware_set:{hw}"] = {"kind": "hardware_set", "facts": {"set": hw}}
        links += [{"from": f"opening:{mark}", "to": f"row:t:{mark}", "rel": "defined_by"}, {"from": f"opening:{mark}", "to": f"hardware_set:{hw}", "rel": "hardware"}]
    ents["opening:W1"] = {"kind": "opening", "key": "W1", "facts": {"mark": "W1", "type": "window"}}
    leaf = {"hinge_norm": [0.1, 0.1], "tip_norm": [0.1, 0.2], "ends_norm": [[0.1, 0.2], [0.2, 0.1]], "hand": "LH"}

    def door(key, sheet, mark):
        ents[f"door_placed:{key}"] = {"id": f"door_placed:{key}", "kind": "door_placed", "facts": {"sheet": sheet, "mark": mark, "kind": "single", "box_norm": [0.1, 0.1, 0.2, 0.2], "leaves": [leaf]}}
    door("a", "p#1", "101")
    door("b", "p#1", "102")
    door("c", "p#1", None)      # a swing on the architectural plan with no number
    door("d", "p#2", "103")     # the only drawing of 103 is an MEP background: it does not count as found
    door("e", "p#2", None)      # an untagged swing on an MEP sheet is not asked about
    return {"entities": ents, "links": links}


def test_no_doors_in_the_record_is_not_enabled(tmp_path):
    assert door_suite.build({"entities": {}, "links": []}, tmp_path, [])["enabled"] is False


def test_every_door_reconciled_and_only_open_questions_asked(tmp_path, monkeypatch):
    monkeypatch.setattr(door_suite, "spec_sets", lambda *_: {"1": {"set": "1", "label": "x", "doors": ["101"], "items": ["3 hinges"], "ref": "08 71 00"}})
    s = door_suite.build(_record(), tmp_path, [])
    assert [o["mark"] for o in s["openings"]] == ["101", "102", "103"]      # no windows
    assert s["found"] == 2 and s["agree"] == 1
    kinds = sorted((q["kind"], q.get("mark") or "") for q in s["questions"])
    assert kinds == [("hardware_set", "102"), ("plan_only", ""), ("schedule_only", "103")]
    assert s["openings"][0]["width"] == "3'-0\"" and s["openings"][0]["row_box"] == [0.1, 0.2, 0.2, 0.3]


def test_an_answer_survives_a_rebuild_and_a_left_out_door_is_marked(tmp_path):
    door_suite.save_answer(tmp_path, "door_placed:c", "Existing, leave out")
    s = door_suite.build(_record(), tmp_path, [])
    q = next(q for q in s["questions"] if q["kind"] == "plan_only")
    assert q["answer"] == "Existing, leave out"
    assert next(d for d in s["doors"] if d["id"] == "door_placed:c")["left_out"] is True
    door_suite.save_answer(tmp_path, "door_placed:c", "")
    assert "answer" not in next(q for q in door_suite.build(_record(), tmp_path, [])["questions"] if q["kind"] == "plan_only")


def test_the_spec_paragraphs_read_doors_and_items():
    m = door_suite.SET_PARAGRAPH.search("2.1 A. Set 2 (office and conference, 105, 106B): 3 hinges, office lockset. B. Set 3 (corridor, 101): 3 hinges.")
    assert m.group(1) == "2" and door_suite.DOOR_NO.findall(m.group(2)) == ["105", "106B"]


def test_many_untagged_swings_on_a_sheet_are_one_question(tmp_path):
    record = _record()
    leaf = record["entities"]["door_placed:a"]["facts"]["leaves"]
    for k in range(door_suite.MANY_UNTAGGED + 1):
        record["entities"][f"door_placed:u{k}"] = {"id": f"door_placed:u{k}", "kind": "door_placed", "facts": {"sheet": "p#1", "mark": None, "kind": "single", "box_norm": [0.1, 0.1, 0.2, 0.2], "leaves": leaf}}
    many = [q for q in door_suite.build(record, tmp_path, [])["questions"] if q["kind"].startswith("plan_only")]
    assert [q["kind"] for q in many] == ["plan_only_many"] and len(many[0]["doors"]) == door_suite.MANY_UNTAGGED + 2
    door_suite.save_answer(tmp_path, many[0]["id"], "Leave them out")
    assert all(d["left_out"] for d in door_suite.build(record, tmp_path, [])["doors"] if d["id"] in many[0]["doors"])


def test_a_door_drawn_on_two_sheets_is_asked_about_once_and_drawn_on_both(tmp_path):
    record = _record()
    ents = record["entities"]
    ents["sheet:p#3"] = {"kind": "sheet", "facts": {"number": "A102"}}
    ents["door_placed:c"]["facts"].update(counted=True, same_as=None, also_on=["p#3"])
    leaf = ents["door_placed:c"]["facts"]["leaves"]
    for k, mark in (("a2", "101"), ("b2", "102"), ("c2", None)):      # A102 repeats A101 (doors_placed.dedupe: by mark; c by position)
        ents[f"door_placed:{k}"] = {"id": f"door_placed:{k}", "kind": "door_placed", "facts": {"sheet": "p#3", "mark": mark, "kind": "single",
                                    "box_norm": [0.5, 0.5, 0.6, 0.6], "leaves": leaf, "counted": False, "same_as": f"door_placed:{k[0]}"}}
    s = door_suite.build(record, tmp_path, [])
    assert [q["door_id"] for q in s["questions"] if q["kind"] == "plan_only"] == ["door_placed:c"]
    assert {d["id"] for d in s["doors"]} >= {"door_placed:c", "door_placed:c2"}          # each sheet still draws its doors
    assert next(o for o in s["openings"] if o["mark"] == "101")["sheets"] == ["p#1", "p#3"]
    door_suite.save_answer(tmp_path, "door_placed:c2", "Existing, leave out")              # answered when A102's drawing was the one asked
    s = door_suite.build(record, tmp_path, [])
    assert next(q for q in s["questions"] if q["kind"] == "plan_only")["answer"] == "Existing, leave out"
    assert all(d["left_out"] for d in s["doors"] if d["id"] in ("door_placed:c", "door_placed:c2"))


def test_panel_never_reads_a_pdf_for_missing_spec_cache(tmp_path, monkeypatch):
    def forbidden(*a, **kw):
        raise AssertionError("a panel request opened a specification")
    monkeypatch.setattr(door_suite, "_read_sets", forbidden)
    files = [{"name": "manual.pdf", "sha256": "a" * 64}]
    result = door_suite.build(_record(), tmp_path, files)
    assert result["sets"] == {}
    assert result["spec_coverage"] == [{"file": "manual.pdf", "status": "pending"}]


def test_schedule_survives_when_no_swings_were_detected(tmp_path, monkeypatch):
    monkeypatch.setenv("OTP_RECORD_DOORS", "on")
    record = _record()
    record["entities"] = {k: v for k, v in record["entities"].items() if v["kind"] != "door_placed"}
    record["parts"] = {"plans": {"doors": {"waiting": 2, "unread": ["p#1"]}}}
    result = door_suite.build(record, tmp_path, [])
    assert result["enabled"] and result["found"] == 0
    assert len(result["openings"]) == 3
    assert result["coverage"] == {"waiting": 2, "unread": ["p#1"]}
    assert all(q["kind"] == "schedule_only" for q in result["questions"])


def test_background_spec_cache_and_superseded_source(tmp_path, monkeypatch):
    import time
    f = {"name": "manual.pdf", "sha256": "b" * 64}
    calls = []
    sets = [{"set": "1", "doors": ["101"], "items": ["3 hinges"]}]
    def read(path, deadline):
        calls.append(path)
        return {"sets": sets, "status": "read", "pages_read": 2, "pages_total": 2}
    monkeypatch.setattr(door_suite, "_read_sets", read)
    door_suite.prepare_spec(tmp_path, f, time.monotonic() + 10)
    door_suite.prepare_spec(tmp_path, f, time.monotonic() + 10)
    assert len(calls) == 1
    assert door_suite.spec_sets(tmp_path, [f]) == {"1": sets[0]}
    assert door_suite.spec_sets(tmp_path, [dict(f, superseded_by="new")]) == {}


def test_spec_read_failure_is_not_reported_as_an_empty_complete_book(tmp_path):
    state = door_suite._read_sets(tmp_path / "missing.pdf")
    assert state["status"] == "failed" and state["pages_read"] == 0


def test_scope_answers_invalidate_takeoff_cache_and_reopening_restores_key(tmp_path, monkeypatch):
    import doors_windows_takeoff as takeoff
    monkeypatch.setenv("OTP_RECORD_DOORS", "off")
    original = takeoff.result_key(tmp_path, {}, "", {})
    door_suite.save_answer(tmp_path, "schedule:103", "Not in this phase, leave out")
    assert door_suite.excluded_marks(tmp_path) == {"103"}
    assert takeoff.result_key(tmp_path, {}, "", {}) != original
    s = door_suite.build(_record(), tmp_path, [])
    assert next(o for o in s["openings"] if o["mark"] == "103")["left_out"]
    door_suite.save_answer(tmp_path, "schedule:103", "")
    assert takeoff.result_key(tmp_path, {}, "", {}) == original


def test_scope_exclusion_applies_to_repeated_drawings_without_changing_raw_geometry(tmp_path, monkeypatch):
    from project_record import storage
    record = {"entities": {
        "door_placed:p:0": {"kind": "door_placed", "facts": {"sheet": "p", "mark": None}},
        "door_placed:q:0": {"kind": "door_placed", "facts": {"sheet": "q", "mark": None, "same_as": "door_placed:p:0"}},
        "door_placed:q:1": {"kind": "door_placed", "facts": {"sheet": "q", "mark": "101"}},
    }}
    monkeypatch.setattr(storage, "load", lambda _: record)
    raw = {"doors": [{"kind": "single"}, {"kind": "pair"}]}
    door_suite.save_answer(tmp_path, "door_placed:q:0", "Existing, leave out")
    assert door_suite.reviewed_read(tmp_path, "q", raw)["doors"] == [{"kind": "pair"}]
    assert len(raw["doors"]) == 2
    assert door_suite.reviewed_read(tmp_path, "p", raw)["doors"] == [{"kind": "pair"}]


def test_deferred_confirmation_is_not_a_resolved_question(tmp_path, monkeypatch):
    monkeypatch.setattr(door_suite, "spec_sets", lambda *_: {"1": {"set": "1", "doors": ["101"], "items": []}})
    door_suite.save_answer(tmp_path, "hardware:102", "Ask the architect")
    door_suite.save_answer(tmp_path, "schedule:103", "It is there, I'll mark it")
    questions = {q["id"]: q for q in door_suite.build(_record(), tmp_path, [])["questions"]}
    assert questions["hardware:102"]["pending"]
    assert questions["schedule:103"]["pending"]
    door_suite.save_answer(tmp_path, "hardware:102", "Carry set 1, as scheduled")
    questions = {q["id"]: q for q in door_suite.build(_record(), tmp_path, [])["questions"]}
    assert not questions["hardware:102"]["pending"]


def test_schedule_corrections_refresh_links_and_stale_reviews_do_not_apply(tmp_path):
    import json
    from schedule_review import key
    record = _record()
    row = record['entities']['row:t:101']['facts']
    row.update(table_title='DOOR SCHEDULE', key='101')
    row['cells'].update({'FRAME TYPE': 'X', 'DOOR TYPE': 'F'})
    record['entities']['opening:101']['facts']['door_type'] = 'F'
    record['parts'] = {'plans': {'door_elevations': {'FG': [{'type': 'FG', 'sheet': 'p#9'}]}}}
    reviews = {key('p#9', 'DOOR SCHEDULE', '101', col): {'value': value, 'fingerprint': original}
               for col, value, original in [('HARDWARE SET NO.', '2', '1'), ('DOOR TYPE', 'FG', 'F')]}
    path = tmp_path / 'schedule_review.json'
    path.write_text(json.dumps({'version': 1, 'cells': reviews}))
    opening = door_suite.build(record, tmp_path, [])['openings'][0]
    assert opening['hardware_set'] == '2'
    assert opening['door_type'] == 'FG' and opening['elevations'][0]['type'] == 'FG'
    # A refreshed record may carry the previous correction. Clearing it restores printed values immediately.
    row['cells_printed'] = {'DOOR TYPE': 'F'}
    row['cells']['DOOR TYPE'] = 'FG'
    reviews[key('p#9', 'DOOR SCHEDULE', '101', 'DOOR TYPE')]['fingerprint'] = 'OLD'
    path.write_text(json.dumps({'version': 1, 'cells': reviews}))
    opening = door_suite.build(record, tmp_path, [])['openings'][0]
    assert opening['door_type'] == 'F' and opening['elevations'] == []
