"""A kept door/window result answers again when only a sheet it did not measure on gained a scale."""
import doors_windows_takeoff as dwt


def test_a_scale_on_an_unmeasured_sheet_keeps_the_result(tmp_path):
    (tmp_path / "source").mkdir()
    (tmp_path / "source" / "set.pdf").write_bytes(b"%PDF-1.4 fixture")
    result = {"status": "done", "_located": {"doors": {"101": ["set.pdf#13", [[0.4, 0.6]]]}, "windows": {}}}
    scales = {"set.pdf#13": 0.05}
    key = dwt.result_key(tmp_path, {}, "", scales)
    dwt.store_result(tmp_path, key, result)
    dwt.note_scales(tmp_path, {}, "", key, result, scales)
    assert dwt.stored_for_scales(tmp_path, {}, "", {"set.pdf#13": 0.05, "set.pdf#15": 0.1}) == result
    assert dwt.stored_for_scales(tmp_path, {}, "", {"set.pdf#13": 0.07}) is None   # its own sheet's scale changed


def test_a_kept_result_without_a_scale_note_is_reused_when_only_unmeasured_sheets_changed(tmp_path):
    import json
    import doors_windows_takeoff as dwt
    (tmp_path / "source").mkdir()
    (tmp_path / "source" / "plans.pdf").write_bytes(b"%PDF-1.4 x")
    numbers = {"plans.pdf#13": "A101"}
    old_scales = {"plans.pdf#12": 0.05, "plans.pdf#13": 0.05}
    key = dwt.result_key(tmp_path, numbers, "", old_scales)
    kept = {"status": "ok", "_located": {"doors": {"100A": ["plans.pdf#13", [[0.1, 0.1]]]}}}
    dwt.store_result(tmp_path, key, kept)                        # kept before scale notes existed: no base note
    now = {**old_scales, "plans.pdf#22": 0.0046, "plans.pdf#26": None}   # a scale on an unmeasured sheet, a sheet opened
    assert dwt.stored_for_scales(tmp_path, numbers, "", now) == kept
    assert list((tmp_path / "index" / "doors_windows").glob("base-*.json"))   # noted: the next call is a direct hit
    for note in (tmp_path / "index" / "doors_windows").glob("base-*.json"):
        note.unlink()
    assert dwt.stored_for_scales(tmp_path, numbers, "", {**now, "plans.pdf#13": 0.1}) is None   # a measured sheet changed
