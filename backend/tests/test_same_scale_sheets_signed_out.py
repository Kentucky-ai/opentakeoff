"""Setting a scale signed out logs no traceback (concrete trade check 2026-11-21).

The "other sheets print the same scale" offer reads printed scales, which is the Plan Indexer. Signed out, every scale a
person set logged "same-scale sheets not read" with a PaidFeatureLocked traceback. Without the indexer there is nothing
to offer: the helper answers [] and logs nothing."""
import logging

import main
import plan_reading


def test_signed_out_same_scale_offer_is_empty_and_quiet(monkeypatch, caplog):
    monkeypatch.setattr(plan_reading, "allowed", lambda: False)
    called = []
    monkeypatch.setattr(main.plan_index, "summary", lambda *a, **k: called.append(1) or {"sheets": []})
    with caplog.at_level(logging.WARNING):
        assert main._same_scale_sheets("fictional-project", "set.pdf#2", '1/4" = 1\'-0"') == []
    assert not called and not [r for r in caplog.records if "same-scale" in r.getMessage()]
