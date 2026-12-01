"""A floor-route finish-zone piece keeps the code its label names; the engine's room-tag rule would move it to the
schedule's first finish (live 2026-11-01, Office Building #10: the CPT-2 half of a split room went to LVT-1)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from procedures import assign as A
from procedures.trades import finishes


class _Run:
    def __init__(self):
        self.scope = {"c1": {"id": "c1", "label": "CPT-2"}, "c2": {"id": "c2", "label": "LVT-1"}}

    def scope_code_for(self, text):
        k = str(text).strip().upper().replace(" ", "")
        return next((c for c in self.scope.values() if c["label"].replace("-", "") == k.replace("-", "")), None)

    def in_scope(self, cid):
        return cid in self.scope


def test_a_zone_piece_keeps_the_code_its_label_names():
    got = A.r_label_code(_Run(), {"label": "A205/A204/A215/A200 CPT-2", "sheet_id": "s"})
    assert got and got["status"] == "booked" and got["code"] == "CPT-2" and got["method"] == "label_code"


def test_a_plain_room_label_books_nothing_here():
    run = _Run()
    assert A.r_label_code(run, {"label": "BOARDROOM A217", "sheet_id": "s"}) is None
    assert A.r_label_code(run, {"label": "A217", "sheet_id": "s"}) is None
    assert A.r_label_code(run, {"label": "", "sheet_id": "s"}) is None


def test_the_floors_spec_asks_the_label_before_the_room_tag():
    order = list(finishes.FLOORS.assign)
    assert order.index("label_code") < order.index("room_finish")
