"""E2E 2026-12-03: a walls or doors turn on an unscaled sheet ended "set the scale" with no card. A takeoff or a drawing
model that refuses for want of a scale notes the sheet, and the chat turn offers its printed scale as one click."""
import time

import main


def test_a_refused_sheet_gets_its_printed_scale_offered(monkeypatch):
    import floor_auto
    import scale_offers
    pid = "fictional-scale-turn"
    t0 = time.time()
    main.note_scale_needed(pid, "plan.pdf#2")
    monkeypatch.setattr(floor_auto, "scale_missing", lambda p, s: True)
    monkeypatch.setattr(scale_offers, "scale_offer", lambda p, s, cached_only=False: {
        "sheet_id": s, "sheet": "A101", "label": '1/8" = 1\'-0"', "why": "printed", "source": "title block"})
    offers = main.turn_scale_offers(pid, t0)
    assert [o["sheet_id"] for o in offers] == ["plan.pdf#2"] and offers[0]["label"] == '1/8" = 1\'-0"'
    assert main.turn_scale_offers(pid, time.time() + 1) == []          # an earlier turn's refusal is not this turn's


def test_a_sheet_scaled_since_is_not_offered(monkeypatch):
    import floor_auto
    pid = "fictional-scale-turn-2"
    t0 = time.time()
    main.note_scale_needed(pid, "plan.pdf")
    monkeypatch.setattr(floor_auto, "scale_missing", lambda p, s: False)
    assert main.turn_scale_offers(pid, t0) == []
