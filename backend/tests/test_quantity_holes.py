import copy

import pytest
import main
from test_quantity_evidence import project, files, check

HOLE = [[.1,.1],[.2,.1],[.2,.2],[.1,.2]]


def test_holes_net_area_add_boundary_and_apply_multiplier_once(project):
    pid, ann = project
    ann["shapes"][0].update(verts_norm_holes=[HOLE], computed={"area_sf":1100,"perimeter_lf":180})
    main._write_annotations(pid, ann, server_state=True)
    before = copy.deepcopy(main._read_annotations(pid))
    result = check(pid)
    assert result["status"] == "passed"
    assert result["shape_checks"][0]["quantities"] == {"area_sf":1100,"perimeter_lf":180}
    assert result["condition_totals"][0]["area_sf"] == 2200
    assert result["condition_totals"][0]["volume_cy"] == 2200/27
    assert main._read_annotations(pid) == before and not result["completion_allowed"]


@pytest.mark.parametrize("holes", [
    [[[.8,.8],[.9,.8],[.9,.9],[.8,.9]]], [HOLE,HOLE],
    [[[.1,.1],[.2,.2],[.1,.2],[.2,.1]]], [[['bad',.1],[.2,.1],[.2,.2]]],
    [[[True,.1],[.2,.1],[.2,.2]]], {"ring":HOLE},
])
def test_invalid_holes_cannot_pass_or_change_geometry(project, holes):
    pid, ann = project
    ann["shapes"][0]["verts_norm_holes"] = holes
    main._write_annotations(pid, ann, server_state=True)
    before = copy.deepcopy(main._read_annotations(pid))
    result = check(pid)
    assert result["status"] == "failed" and result["condition_totals"] == []
    assert main._read_annotations(pid) == before
