"""Platform e2e 2026-11-24 (O1): the first doors takeoff on X2534 ran about 20 minutes because the hardware-set reader
(hardware_sets._spec_book_sets) asked the Plan Indexer for every page of the 597-page spec book, one query after another
(about 1.7 s each), to find the door hardware section. Now only the pages that can hold the section are read (the book's
published spec generation says which), several at a time; without a generation the scan asks several pages at once."""
import threading
import time
from pathlib import Path

import pdf_fixtures as fitz

import hardware_sets
import served_reading

PAGES = 60
SECTION = (40, 41)          # 0-based pages of 08 71 00 in the fictional book


def _book(tmp_path) -> Path:
    doc = fitz.open()
    for _ in range(PAGES):
        doc.new_page(width=612, height=792).insert_text((72, 72), "SPECIFICATIONS")
    path = tmp_path / "book.pdf"
    doc.save(path)
    return path


def _text(p):
    if p == SECTION[0]:
        return "SECTION 08 71 00 DOOR HARDWARE\nHARDWARE SET NO. 1\n3 HINGES 5BB1 4.5 X 4.5"
    if p == SECTION[1]:
        return "SECTION 08 71 00 DOOR HARDWARE\nHARDWARE SET NO. 2\n1 CLOSER 4040XP"
    return "SECTION 09 65 13 RESILIENT BASE\nPART 1 GENERAL"


def _served(monkeypatch, asked, delay=0.0):
    live, peak = [0], [0]
    lock = threading.Lock()

    def lines_text(path, p):
        with lock:
            asked.append(p)
            live[0] += 1
            peak[0] = max(peak[0], live[0])
        time.sleep(delay)
        with lock:
            live[0] -= 1
        return _text(p)
    monkeypatch.setattr(served_reading, "lines_text", lines_text)
    monkeypatch.setattr(served_reading, "native_words", lambda path, p: [])
    return peak


def test_a_book_with_a_published_generation_reads_only_its_hardware_pages(tmp_path, monkeypatch):
    asked = []
    _served(monkeypatch, asked)
    monkeypatch.setattr(hardware_sets, "_book_pages_with_hardware", lambda path: list(SECTION))
    hardware_sets._spec_book_sets(_book(tmp_path))
    assert set(asked) <= set(range(SECTION[0] - 1, SECTION[1] + 3)) and len(asked) <= 6, asked


def test_a_book_whose_generation_names_no_door_hardware_reads_nothing(tmp_path, monkeypatch):
    asked = []
    _served(monkeypatch, asked)
    monkeypatch.setattr(hardware_sets, "_book_pages_with_hardware", lambda path: [])
    assert hardware_sets._spec_book_sets(_book(tmp_path)) == [] and asked == []


def test_without_a_generation_the_scan_asks_several_pages_at_once_and_stops_past_the_section(tmp_path, monkeypatch):
    asked = []
    peak = _served(monkeypatch, asked, delay=0.02)
    monkeypatch.setattr(hardware_sets, "_book_pages_with_hardware", lambda path: None)
    hardware_sets._spec_book_sets(_book(tmp_path))
    # several reads in flight at once is what makes it fast; a wall-clock bound only measured the CI machine
    assert peak[0] > 1, "the pages are asked for one at a time"
    assert max(asked) <= SECTION[1] + 1 + hardware_sets.SPEC_FETCH_WORKERS, "it read on long past the section"
