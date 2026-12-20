from hvac_model_api import _summary
from hvac_model import rows

def test_hvac_card_reports_unit_conflicts_and_unusable_lines():
    result = dict(frame=dict(width_px=1000, height_px=500), px_per_ft=10,
                  audit=dict(total_flex_lf=13, total_pipe_lf=10, total_duct_lf=7),
                  items=[dict(label="flex_duct", line=[[0, 0], [100, 0]]),
                         dict(label="pipe", line=[[0, 20], [100, 20]], attrs=dict(attached_size="CD")),
                         dict(label="supply_duct")])
    got = _summary(result)
    assert got["unsized_runs"] == 1 and got["skipped_items"] == 1
    assert rows(result)["runs"][1]["review"]
    assert got["length_differences"] == {"flex": {"model": 13, "drawing": 10},
                                          "duct": {"model": 7, "drawing": 0}}
    result["audit"] = dict(total_flex_lf=10.05, total_pipe_lf=10)
    assert "length_differences" not in _summary(result)


def _job():
    return dict(frame=dict(width_px=100, height_px=60), px_per_ft=10,
                items=[dict(label="grille", box=[10, 10, 12, 12]),
                       dict(label="flex_duct", line=[[0, 0], [30, 40]], length_ft=5)],
                audit=dict(total_flex_lf=7, flex_polylines_count=1,
                           hvac_bom_totals=dict(total_flex_duct_lf=0)),
                flex_polylines_v8=[dict(points_ft=[[0, 0], [3, 0], [3, 4]], lf=7)])


def test_flex_replaced_once_on_cache_and_all_quantities_follow_curve(tmp_path):
    import hvac_model
    got = hvac_model.keep(tmp_path, "hv_1", _job())
    assert got == hvac_model.cached(tmp_path, "hv_1")
    assert len(got["items"]) == 2
    assert got["items"][0]["label"] == "grille"
    assert rows(got)["runs"][0]["points_norm"][1] == [0.3, 0.0]
    status = _summary(got)
    assert status["flex_lf"] == 7 and status["flex_paths"] == 1
    assert status["estimate_check_count"] == 1
    assert status["flex_material_difference"] == {"model": 7, "bom": 0}
    assert "length_differences" not in status


def test_invalid_curve_batch_preserves_every_original_component(tmp_path):
    import hvac_model
    for bad in (None, {}, {"points_ft": [[0, 0], [0, 7]], "lf": 7},
                {"points_ft": [[0, 0], [3, 4]], "lf": 7},
                {"points_ft": [[0, 0], [float('nan'), 1]], "lf": 7}):
        job = _job()
        job["flex_polylines_v8"].append(bad)
        job["audit"].update(flex_polylines_count=2, total_flex_lf=14)
        result = hvac_model.keep(tmp_path, "hv_2", job)
        assert result["items"] == job["items"]
        status = _summary(result)
        assert status["flex_paths_invalid"] and status["length_differences"]["flex"]["drawing"] == 5


def _record(sheet="a.pdf"):
    return {"state": "ready", "entities": {
        "row:1": {"id": "row:1", "kind": "row", "facts": {
            "key": "D-1", "table_title": "Supply diffuser schedule", "sheet": "m6.pdf",
            "cells": {"MODEL": "Fictional", "FACE": "24x24", "OTHER": "not a spec"}}},
        "code:D1": {"id": "code:D1", "kind": "code", "key": "D1", "sources": [
            {"sheet_id": "m6.pdf", "via": "schedule_row", "bbox_norm": [.1, .1, .2, .2]},
            {"sheet_id": "legend.pdf", "via": "drawn_tag", "bbox_norm": [.1, .1, .2, .2]},
            {"sheet_id": sheet, "via": "drawn_tag", "bbox_norm": [.1, .1, .12, .12]},
            {"sheet_id": sheet, "via": "drawn_tag", "bbox_norm": [.6, .6, .62, .62]},
        ]},
    }}


def test_mark_evidence_is_scoped_non_destructive_and_does_not_expand_counts():
    from hvac_review import reconcile
    markers = [{"label": "SA", "condition": "grille", "tag": "SA", "center_norm": [.13, .11]},
               {"label": "Fan", "condition": "equipment", "center_norm": [.61, .61]}]
    got = reconcile(_record(), "a.pdf#1", markers, (100, 80))
    assert len(markers) == 2 and got["tags"] == 2 and got["paired"] == 1
    assert [r["reason"] for r in got["issues"]] == ["different_tag", "no_device"]
    assert markers[0]["tag"] == "SA" and markers[0]["review"]
    assert markers[0]["schedule"]["mark"] == "D-1"
    assert markers[0]["schedule"]["specs"] == {"MODEL": "Fictional", "FACE": "24x24"}
    assert "schedule" not in markers[1]
    assert reconcile(_record(), "a.pdf#2", markers, (100, 80))["tags"] == 0


def test_conflicts_duplicates_and_neighbour_ties_never_auto_assign():
    from hvac_review import reconcile
    markers = [{"label": "A", "condition": "grille", "center_norm": [x, .11]} for x in (.1, .12)]
    assert reconcile(_record(), "a.pdf", markers, (100, 100))["issues"][0]["reason"] == "ambiguous_location"
    record = _record()
    record["entities"]["row:2"] = dict(record["entities"]["row:1"], id="row:2")
    got = reconcile(record, "a.pdf", markers[:1], (100, 100))
    assert got["paired"] == 0 and got["issues"][0]["reason"] == "ambiguous_schedule"
    assert all("schedule" not in m for m in markers)


def test_hvac_check_fingerprint_changes_with_the_quantity():
    from hvac_review import estimate_review
    s = dict(id="s1", computed={"perimeter_lf": 20}, origin={"reviewed": True, "hvac": {"estimate_checks": ["missing_size"]}})
    first = estimate_review([s], {})
    s["computed"]["perimeter_lf"] = 22
    assert estimate_review([s], {})["fingerprint"] != first["fingerprint"]
    s["origin"]["reviewed"] = False
    assert estimate_review([s], {}) is None


def test_unique_legend_code_is_only_evidence_never_a_diameter():
    from hvac_review import _legend_evidence
    job = _job()
    job["items"] = [dict(label="pipe", line=[[0, 0], [40, 0]], attrs={"attached_size": "CD"})]
    legacy = rows(job)
    legend = dict(kind="legend", id="legend:cd", sheet_ids=["m0.pdf"],
                  facts=dict(code="CD", description="Condensate drain"))
    assert _legend_evidence({"entities": {"legend:cd": legend}}, legacy) == 1
    assert legacy["runs"][0]["legend"]["sheet"] == "m0.pdf"
    assert legacy["runs"][0]["estimate_checks"] == ["missing_size"]
    assert "size" not in legacy["runs"][0]
    assert not _legend_evidence({"entities": {"1": legend, "2": legend}}, rows(job))


def test_hvac_review_is_discoverable_and_read_only():
    import agent_tools
    from agent_core.registry import Registry, Context
    from agent_core import catalogue
    reg = Registry(Context(project_id="test", catalogue_source=lambda: catalogue.parse({"tools": []})))
    assert "review_hvac_schedule" in reg.preselect("check the HVAC plan")
    spec = agent_tools.BY_NAME["review_hvac_schedule"]
    assert spec["kind"] == "read" and spec["method"] == "GET"
    assert spec["path"].endswith("/hvac-model/review")


def test_review_areas_prioritize_footage_without_double_counting():
    from hvac_review import review_areas
    built = {"runs": [
        dict(points_norm=[[.8, .8], [1, 1]], line_ft=3, condition="pipe", estimate_checks=["missing_size"]),
        dict(points_norm=[[.1, .1], [.2, .2]], line_ft=43, condition="duct",
             estimate_checks=["missing_size", "length_mismatch"])],
        "markers": [dict(condition="equipment", center_norm=[1, 1]),
                    dict(condition="grille", center_norm=[.1, .1], schedule={"basis": "nearby_tag"})]}
    review = dict(issues=[{"box": [.91, .91, .92, .92]}], state="ready")
    got = review_areas(built, {"n_grd": 1, "n_equip": 2}, {}, review)
    assert got["count_differences"] == {"equipment": {"reported": 2, "located": 1}}
    assert got["unsized"] == {"duct": 1, "pipe": 1} and got["unpaired"] == {"equipment": 1}
    assert [area["known_lf"] for area in got["areas"]] == [43, 3]
    assert got["areas"][0]["runs"] == 1
    assert got["areas"][1]["area"] == "F4" and got["areas"][1]["marks"] == got["areas"][1]["devices"] == 1
    assert got["coverage_verified"] is False and got["status"] == "review"


def test_empty_checks_cannot_certify_complete_coverage():
    from hvac_review import review_areas
    for state in ("ready", "stale", "no_index", "indexer_required"):
        got = review_areas({"runs": [], "markers": []}, {}, {}, {"state": state, "issues": []})
        assert got["status"] == "unverified" and not got["coverage_verified"] and not got["areas"]


def test_saved_text_exposes_omitted_marks_without_adding_devices():
    from hvac_review import _display_notes, reconcile
    rec = _record()
    del rec["entities"]["code:D1"]
    block = [10, 80, 20, 90, "D-1\n"]
    notes = _display_notes([block, block, [40, 80, 50, 90, "D-1 TYP"]], {
        "dims": {"w": 200, "h": 400}, "rotation": 90})
    assert len(notes) == 2 and notes[0][1] == [.1, .05, .2, .1]
    result = reconcile(rec, "a.pdf", [], (100, 200), notes)
    assert result["tags"] == 1 and result["paired"] == 0
    assert result["issues"][0]["reason"] == "text_only"
    assert result["issues"][0]["row_id"] == "row:1"
    assert not reconcile(rec, "m6.pdf", [], (100, 200), notes)["issues"]
    assert reconcile(_record(), "a.pdf", [], (100, 200), notes)["tags"] == 2


def test_repeated_group_is_a_single_question_never_an_automatic_quantity():
    from hvac_review import reconcile
    markers = [dict(condition="grille", center_norm=[.11, .11], label="Air device")]
    box = [.13, .101, .17, .115]
    result = reconcile(_record(), "a.pdf", markers, (100, 100), [("TYP (8)", box)])
    assert len(markers) == 1 and "schedule" not in markers[0]
    assert result["paired"] == 0 and result["tags"] == 2
    assert result["issues"][0]["reason"] == "repeat_note" and result["issues"][0]["typ"] == 8
    assert result["issues"][1]["reason"] == "no_device"
    assert reconcile(_record(), "a.pdf", markers, (100, 100), [("TYP (8)", [.3, .1, .4, .12])])["paired"] == 1


def test_cached_pipe_sizes_separate_services_and_keep_positive_fractions():
    from hvac_outputs import bid_csv

    def job(size):
        return dict(frame=dict(width_px=80, height_px=40), px_per_ft=10,
                    items=[dict(label="pipe", line=[[0, 10], [60, 10]], length_ft=6,
                                confidence=.99, attrs={"attached_size": size})])

    for raw in ['0"', '0.00" HWR', '0″', '-1"', '0/2"', '1/0"', '0', 'DN 0', 'UNSIZED', '0x12']:
        result = job(raw)
        row, = rows(result)["runs"]
        assert "size" not in row and row["estimate_checks"] == ["missing_size"]
        assert row["condition_name"] == "Piping — Needs size"
        assert row["line_ft"] == 6 and row["review"]
        assert "Piping — Needs size" in bid_csv(result).decode("utf-8-sig")
    for raw in ["HWR", "NG", "HWS", "CD"]:
        row, = rows(job(raw))["runs"]
        assert row["service"] == raw and "size" not in row
        assert _summary(job(raw))["unsized_runs"] == 1
    for raw in ['1-1/4" HWS', '1 1/2" HWR', '1/2" HWR', '0.5"', '6″', '3/4"', 'DN 25', '20 mm']:
        row, = rows(job(raw))["runs"]
        assert row["size"] == raw and not row.get("estimate_checks")


def test_size_conflict_and_service_survive_the_transport():
    result = dict(frame=dict(width_px=80, height_px=40), px_per_ft=10, items=[
        dict(label="supply_duct", confidence=.99, line=[[0, 0], [60, 0]], sheet_metal_sf=12,
             attrs=dict(attached_size="10x8", review_reason='size_conflict=10x8|12"x8";old')),
        dict(label="pipe", confidence=.99, line=[[0, 20], [60, 20]],
             attrs=dict(review_reason="pipe_service_only=HWR;old"))])
    duct, pipe = rows(result)["runs"]
    assert duct["estimate_checks"] == ["missing_size"] and "sheet_metal_sf" not in duct
    assert "10x8" in duct["review_note"] and '12"x8"' in duct["review_note"]
    assert pipe["service"] == "HWR" and "size" not in pipe
    assert _summary(result)["unsized_runs"] == 2


def test_duct_size_suggestions_are_review_notes_only():
    from hvac_outputs import bid_csv

    def job(reason, label="supply_duct", size=None):
        return dict(frame=dict(width_px=80, height_px=40), px_per_ft=10, items=[
            dict(label=label, line=[[0, 10], [60, 10]], length_ft=6, confidence=.99,
                 attrs=dict(review_reason=reason, attached_size=size))])

    for source in ("ocr", "leader", "branch", "repeat", "inline"):
        data = job(f"size_conflict=10x6|14x14;suggest_size=14x14|{source}")
        row, = rows(data)["runs"]
        assert "10x6" in row["review_note"] and "Possible 14x14" in row["review_note"]
        assert row["estimate_checks"] == ["missing_size"] and "size" not in row
        assert row["condition_name"].endswith("Needs size")
        assert "Possible" not in bid_csv(data).decode("utf-8-sig")
    good = 'unlabeled_size_verify;suggest_size=8"Ø|leader'
    assert "traced leader" in rows(job(good))["runs"][0]["review_note"]
    for text in (good + ";" + good, "suggest_size=0x0|inline", "suggest_size=12x8|unknown"):
        assert "Possible" not in rows(job(text))["runs"][0]["review_note"]
    assert "Possible" not in rows(job(good, label="pipe"))["runs"][0]["review_note"]
    assert rows(job(good, size="10x8"))["runs"][0]["size"] == "10x8"
