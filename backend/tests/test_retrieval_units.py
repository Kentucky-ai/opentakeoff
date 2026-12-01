"""The hand-off search's units (agent_v2/retrieval.py): printed rows read left to right, OCR words joined into lines,
marks without a digit searched as words. Fictional fixtures."""
import pytest

from agent_v2 import retrieval


def _u(text, box):
    return {"kind": "sheet text", "head": "", "text": text, "sheet_id": "x.pdf#2", "page": 2, "sheet": "A-500",
            "title": "", "place": "x.pdf#2", "bbox_norm": box, "_end": box}


def test_cells_on_one_baseline_are_one_printed_row():
    cells = [_u("WP-1", [0.10, 0.50, 0.13, 0.51]), _u("PAINT", [0.15, 0.50, 0.19, 0.51]),
             _u("SW7570", [0.21, 0.50, 0.25, 0.51]), _u("EGRETWHITE", [0.27, 0.50, 0.33, 0.51]),
             _u("KEYNOTES", [0.70, 0.50, 0.76, 0.51]),          # another table at the same height
             _u("WP-2", [0.10, 0.52, 0.13, 0.53])]              # the next row
    rows = retrieval._printed_rows(cells)
    assert [r["text"] for r in rows] == ["WP-1 | PAINT | SW7570 | EGRETWHITE"]
    assert rows[0]["sheet"] == "A-500" and rows[0]["bbox_norm"][2] == 0.33


def test_a_zero_height_cell_still_reads_its_row():
    cells = [_u("A", [0.1, 0.5, 0.12, 0.5]), _u("B", [0.13, 0.5, 0.15, 0.5])]
    assert retrieval._printed_rows(cells)       # never a StopIteration


def test_ocr_words_join_into_lines():
    words = [{"text": "GRAB", "bbox": [100, 200, 130, 210]}, {"text": "BARS:", "bbox": [134, 200, 170, 210]},
             {"text": "BOBRICK", "bbox": [175, 201, 230, 211]}, {"text": "MIRROR", "bbox": [100, 230, 150, 240]},
             {"text": "FAR", "bbox": [600, 200, 630, 210]}]
    lines = retrieval._ocr_lines(words, 1000, 1000)
    texts = [t for t, _b in lines]
    assert "GRAB BARS: BOBRICK" in texts and "MIRROR" in texts and "FAR" in texts
    assert dict(lines)["MIRROR"] == [0.1, 0.23, 0.15, 0.24]


def test_a_mark_without_a_digit_is_searched_as_a_word():
    q, _terms = retrieval.query({"text": "panel LR info", "marks": ["LR"], "words": [], "common": ["panel"],
                                 "refs": [], "aliases": {}, "mark_forms": {}})
    assert 'body:"lr"' in q and 'codes:"LR"' in q


def test_a_mark_is_one_code_in_any_spelling():
    assert retrieval.code("WC-01") == retrieval.code("WC1") == retrieval.code("wc 1") == "WC1"
    assert retrieval.code("5/A-501") == "5A501"


def test_a_sheet_number_is_never_a_mark():
    """Set E: T-1 matched sheets T0.01 / T1.01 once their decimal point was dropped and the zeros stripped."""
    assert retrieval.code("T0.01") != retrieval.code("T-1") and retrieval.code("T1.01") != retrieval.code("T-1")


def test_a_printed_row_is_read_under_its_column_headers():
    """A table the table reader missed: each value read under the header printed over it."""
    cells = [_u("USE", [0.10, 0.40, 0.14, 0.41]), _u("DESIGN SF", [0.20, 0.40, 0.26, 0.41]),
             _u("CODE OCCUPANCY", [0.30, 0.40, 0.38, 0.41]),
             _u("DIVERSION ROOM", [0.10, 0.43, 0.16, 0.44]), _u("433", [0.22, 0.43, 0.24, 0.44]),
             _u("28.87", [0.29, 0.43, 0.31, 0.44])]
    cells = [{**c, "_end": c["bbox_norm"]} for c in cells]
    rows = retrieval._printed_rows(cells)
    assert "USE: DIVERSION ROOM | DESIGN SF: 433 | CODE OCCUPANCY: 28.87" in [r["text"] for r in rows]
    assert "USE | DESIGN SF | CODE OCCUPANCY" in [r["text"] for r in rows]


def test_indexing_does_not_wait_for_embeddings(tmp_path, monkeypatch):
    """Embedding every unit took 7 min for a 20-page set and held the plan index at 'indexing' (live 2026-10-29); the
    term index is built at once and the embeddings follow in the background."""
    import threading
    import time
    started, release = threading.Event(), threading.Event()

    def slow_embed(texts, query=False):
        started.set()
        assert release.wait(5)
        import numpy as np
        return np.ones((len(texts), 4), dtype=np.float32)

    monkeypatch.setattr(retrieval, "EMBED_ON", True)
    monkeypatch.setattr(retrieval, "_embed", slow_embed)
    monkeypatch.setattr(retrieval, "_units", lambda d, rec: ([{"head": "A101", "text": "PROVIDE BLOCKING"}], [], []))
    monkeypatch.setattr(retrieval, "_stamp", lambda d, rec: ("t",))
    t = time.time()
    retrieval.warm(tmp_path, {"built_at": "t"})
    assert time.time() - t < 2 and started.wait(2)          # returned while the embedding runs
    release.set()
    for _ in range(50):
        if list((tmp_path / "retrieval").glob("vectors-*.npz")):
            break
        time.sleep(0.1)
    assert list((tmp_path / "retrieval").glob("vectors-*.npz"))


def test_the_app_runs_no_ocr_pass():
    """The OCR words of scanned sheets come with the Plan Indexer's answer (search_index.ocr); the app's retrieval reads
    nothing (Office Building, 52 sheets OCR'd one at a time held the index for over 7 min; live 2026-10-29)."""
    assert not hasattr(retrieval, "ocr_sheets") and not hasattr(retrieval, "OCR_ON")


