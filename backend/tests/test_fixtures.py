"""Regression invariants over saved project models (no Claude calls).

Asserts that whatever is currently saved in the workspace obeys the scope rules —
catches extraction drift (e.g. a panel/paint sneaking back into scope) without
re-running the pipeline.
"""
import glob

import pytest

from config import PROJECTS_DIR
from modules.estimator_guide import pipeline as P
from modules.estimator_guide.model import WorksheetModel

_MODELS = sorted(glob.glob(str(PROJECTS_DIR / "*" / "model.json")))


@pytest.mark.skipif(not _MODELS, reason="no saved project models in workspace")
@pytest.mark.parametrize("path", _MODELS, ids=lambda p: p.split("/")[-2])
def test_fixture_invariants(path):
    m = WorksheetModel.model_validate_json(open(path).read())

    # No excluded trade (panel / paint / FRP / ceiling) leaked into products.
    for p in m.products:
        assert not P._is_excluded(p.finish_tag, p.name, p.manufacturer), f"excluded product leaked: {p.name}"

    # Every scope item is typed and links to real rooms.
    room_ids = {r.id for r in m.rooms}
    for s in m.scope_items:
        assert s.flooring_type is not None, f"untyped scope item {s.id}"
        for rid in s.room_ids:
            assert rid in room_ids, f"{s.id} references missing room {rid}"

    # A parsed model with products should have produced scope.
    if m.products:
        assert m.scope_items, "products extracted but no scope items derived"
