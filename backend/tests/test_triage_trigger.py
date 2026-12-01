"""Division-9 page-triage trigger — fires on page count, not just bytes.

Regression guard for the leak found on 2026-07-21: a 425-page / 5.7 MB spec book
slipped under the byte-only gate and was fully parsed. No tokens (page count is a
free out-of-process pypdf read)."""
import base64
import io

from modules.estimator_guide.pipeline import _should_triage, _total_pages


def _pdf_b64(n_pages: int) -> str:
    from pypdf import PdfWriter
    w = PdfWriter()
    for _ in range(n_pages):
        w.add_blank_page(width=612, height=792)
    buf = io.BytesIO()
    w.write(buf)
    return base64.b64encode(buf.getvalue()).decode()


def test_total_pages_counts_b64():
    assert _total_pages([{"b64": _pdf_b64(7)}]) == 7
    assert _total_pages([{"b64": _pdf_b64(4)}, {"b64": _pdf_b64(9)}]) == 13


def test_page_heavy_small_mb_triggers_triage():
    # A 40-page set is tiny in bytes (blank pages) but page-heavy → must triage.
    big = [{"b64": _pdf_b64(40)}]
    assert sum(len(p["b64"]) for p in big) < 1_000_000   # well under the byte gate
    assert _should_triage(big) is True


def test_small_set_does_not_trigger():
    assert _should_triage([{"b64": _pdf_b64(3)}]) is False


def test_page_trigger_sums_across_files():
    # Neither file alone exceeds 30 pages, but together they do.
    assert _should_triage([{"b64": _pdf_b64(20)}, {"b64": _pdf_b64(20)}]) is True


def test_threshold_env_override(monkeypatch):
    monkeypatch.setenv("SPLINE_TRIAGE_MIN_PAGES", "100")
    assert _should_triage([{"b64": _pdf_b64(40)}]) is False   # 40 < 100 now
    monkeypatch.setenv("SPLINE_TRIAGE_MIN_PAGES", "5")
    assert _should_triage([{"b64": _pdf_b64(40)}]) is True


# ── scan-triage lane (API vision page-picker; no local binary) ────────────────

def test_op_subset_builds_page_subset():
    from modules.estimator_guide import pdf_ops
    b64 = _pdf_b64(5)
    res = pdf_ops.run_op("subset", {"b64": b64, "pages": [0, 2, 9]},  # 9 is out of range → dropped
                         timeout_s=pdf_ops.OP_TIMEOUT_S)
    assert res["selected"] == 2 and res["total"] == 5
    assert _total_pages([{"b64": res["pdf_b64"]}]) == 2
    empty = pdf_ops.run_op("subset", {"b64": b64, "pages": []}, timeout_s=pdf_ops.OP_TIMEOUT_S)
    assert empty["pdf_b64"] is None and empty["selected"] == 0


def test_curate_scanned_flag_off_keeps_whole(monkeypatch):
    from modules.estimator_guide import pipeline
    monkeypatch.delenv("SPLINE_SCAN_TRIAGE", raising=False)
    assert pipeline._curate_scanned({"b64": _pdf_b64(6)}, 6) is None   # flag off → caller keeps all


def test_curate_scanned_selects_classified_pages(monkeypatch):
    from modules.estimator_guide import pipeline
    monkeypatch.setenv("SPLINE_SCAN_TRIAGE", "1")
    monkeypatch.setattr(pipeline, "_classify_scanned_pages",
                        lambda b64, project_id="": [1, 4])   # 1-indexed keep list
    out = pipeline._curate_scanned({"b64": _pdf_b64(6), "name": "scan"}, 6)
    assert out is not None
    cur, total, selected = out
    assert total == 6 and selected == 2
    assert _total_pages([{"b64": cur["b64"]}]) == 2


def test_curate_scanned_empty_classification_keeps_whole(monkeypatch):
    from modules.estimator_guide import pipeline
    monkeypatch.setenv("SPLINE_SCAN_TRIAGE", "1")
    monkeypatch.setattr(pipeline, "_classify_scanned_pages", lambda b64, project_id="": [])
    assert pipeline._curate_scanned({"b64": _pdf_b64(6)}, 6) is None   # nothing kept → fall back
