"""An HVAC answer with outlines and page fractions: runs placed from the fractions, each carrying its outline; markers carrying their box."""
import hvac_model
import hvac_model_api


def _result(**item):
    base = {"label": "supply_duct", "confidence": 0.95, "box": [100, 200, 120, 400], "line": [[110, 200], [110, 400]],
            "length_ft": 10.4, "attrs": {"attached_size": '8"Ø'}}
    base.update(item)
    return {"frame": {"width_px": 1000, "height_px": 800}, "items": [base]}


def test_a_run_is_placed_from_the_models_page_fractions_and_keeps_its_outline():
    out = hvac_model.rows(_result(line_norm=[[0.5, 0.1], [0.5, 0.3]],
                                  polygon_norm=[[0.49, 0.1], [0.51, 0.1], [0.51, 0.3], [0.49, 0.3]]))
    [run] = out["runs"]
    assert run["points_norm"] == [[0.5, 0.1], [0.5, 0.3]]          # not the pixel line over the frame (0.11, 0.25 ...)
    assert run["outline_norm"] == [[0.49, 0.1], [0.51, 0.1], [0.51, 0.3], [0.49, 0.3]]


def test_without_fractions_the_pixel_outline_is_read_over_the_frame():
    out = hvac_model.rows(_result(polygon=[[100, 200], [120, 200], [120, 400], [100, 400]]))
    [run] = out["runs"]
    assert run["points_norm"] == [[0.11, 0.25], [0.11, 0.5]]
    assert run["outline_norm"][1] == [0.12, 0.25]


def test_a_fitting_carries_its_box_and_its_centre():
    out = hvac_model.rows(_result(label="fitting", box_norm=[0.2, 0.3, 0.24, 0.35]))
    [m] = out["markers"]
    assert m["box_norm"] == [0.2, 0.3, 0.24, 0.35]
    assert m["center_norm"] == [0.22, 0.325]


def test_origin_extra_carries_the_outline_and_the_box():
    run = {"confidence": 0.9, "size": '8"Ø', "outline_norm": [[0, 0], [1, 0], [1, 1]]}
    assert hvac_model_api._origin_extra(run)["hvac"]["outline_norm"] == [[0, 0], [1, 0], [1, 1]]
    marker = {"confidence": 0.9, "box_norm": [0.1, 0.1, 0.2, 0.2]}
    assert hvac_model_api._origin_extra(marker)["sweep"] == {"method": "hvac_model", "box_norm": [0.1, 0.1, 0.2, 0.2]}
