"""Anti-hallucination pass: sanity.check_finish_schedule grounds each row's
mfr/product/color in the source text and flags (or clears) values that are absent —
the invented-in-blank-cell case the eval measures (mfr ~0.48 / product_color ~0.56),
now higher-stakes because #128 seeds these straight into the condition finish-row."""
from modules.estimator_guide.engines import sanity
from modules.estimator_guide.model import WorksheetModel, FinishScheduleRow

_HAY = ("Finish schedule for guestrooms and corridors. Shaw Industries Scene Shift "
        "carpet in room 101 102 103, base and transitions per plan.")


def _model(rows):
    m = WorksheetModel(project_id="p", project_name="n")
    m.finish_schedule = rows
    return m


def test_flags_absent_fields_spares_present(monkeypatch):
    monkeypatch.setattr(sanity, "_haystack", lambda pdfs: sanity._norm(_HAY))
    m = _model([
        FinishScheduleRow(id="1", tag="C1", manufacturer="Shaw Industries", product="Scene Shift"),
        FinishScheduleRow(id="2", tag="C2", manufacturer="Interface", product="Scene Shift", color="Twilight"),
    ])
    assert sanity.check_finish_schedule(m, [{"b64": "x"}]) == 1
    assert not m.finish_schedule[0].needs_review                       # all present → ok
    r = m.finish_schedule[1]
    assert r.needs_review
    assert "unverified:manufacturer" in r.review_reasons              # Interface absent → flag
    assert "unverified:color" in r.review_reasons                     # Twilight absent → flag
    assert "unverified:product" not in r.review_reasons               # Scene Shift present → spared


def test_clear_blanks_unverified(monkeypatch):
    monkeypatch.setattr(sanity, "_haystack", lambda pdfs: sanity._norm(_HAY))
    m = _model([FinishScheduleRow(id="3", tag="X", manufacturer="Interface", product="Scene Shift")])
    sanity.check_finish_schedule(m, [{"b64": "x"}], clear=True)
    assert m.finish_schedule[0].manufacturer == ""                    # absent → blanked
    assert m.finish_schedule[0].product == "Scene Shift"              # present → kept


def test_scanned_no_textlayer_skips(monkeypatch):
    monkeypatch.setattr(sanity, "_haystack", lambda pdfs: "")         # scanned → empty
    m = _model([FinishScheduleRow(id="4", tag="Y", manufacturer="Anything")])
    assert sanity.check_finish_schedule(m, [{"b64": "x"}]) == 0
    assert not m.finish_schedule[0].needs_review                      # can't verify → no false flag
