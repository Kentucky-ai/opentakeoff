"""A sheet with no indexed room tags takes its room numbers from the page text, so a proposal holding two of them is
"merged" and gets split along the walls (Kamai AEC bench 2026-11-01: 115 of 196 lost rooms were two rooms in one shape)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import floor_model_check as F
from shapely.geometry import box


def test_room_numbers_in_the_text_layer_become_tags_off_tables_and_not_repeated(monkeypatch):
    words = [{"text": "101", "bbox": [0.10, 0.10, 0.12, 0.11]}, {"text": "102A", "bbox": [0.30, 0.10, 0.33, 0.11]},
             {"text": "A217", "bbox": [0.50, 0.50, 0.53, 0.51]},
             {"text": "7", "bbox": [0.20, 0.20, 0.21, 0.21]},                 # a keynote, not a room
             {"text": "OFFICE", "bbox": [0.10, 0.12, 0.14, 0.13]},
             {"text": "301", "bbox": [0.80, 0.80, 0.82, 0.81]},               # on the schedule table
             {"text": "12", "bbox": [0.10, 0.90, 0.11, 0.91]}, {"text": "12", "bbox": [0.60, 0.20, 0.61, 0.21]}]   # a door-tag series
    monkeypatch.setattr(F, "native_words", lambda src, sid: words)
    tags = F.text_room_tags(Path("/nowhere"), "a.pdf", [("ROOM FINISH SCHEDULE", box(0.75, 0.75, 0.95, 0.95))])
    assert sorted(t["tag"] for t in tags) == ["101", "102A", "A217"]
    t = next(t for t in tags if t["tag"] == "101")
    assert abs(t["x"] - 0.11) < 1e-6 and abs(t["y"] - 0.105) < 1e-6 and t["name"] == ""


def test_no_text_layer_means_no_tags(monkeypatch):
    monkeypatch.setattr(F, "native_words", lambda src, sid: (_ for _ in ()).throw(OSError("no page")))
    assert F.text_room_tags(Path("/nowhere"), "a.pdf", []) == []
