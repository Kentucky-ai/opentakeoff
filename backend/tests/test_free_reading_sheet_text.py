"""With no Plan Indexer read, a sheet's own text layer is read in the indexed page's shape (field test 2026-12-04: the
symbol counter crashed with KeyError 'file_pages' in the browser with no account; every indexed_sheet_text caller did).
Fictional sheets only."""
import pytest

import free_reading
from reading.tools import indexed_sheet_text
from test_os_free_readers import _account, client  # noqa: F401 - the shared fixture: a fictional two-sheet set


@pytest.mark.plan_reading_locked
def test_the_free_context_reads_a_sheets_text_without_a_key_error(client, monkeypatch):  # noqa: F811
    _account(monkeypatch, False)
    ctx = free_reading.project_context(client.pid)
    got = indexed_sheet_text(ctx, "plan.pdf", max_lines=800)
    assert got and got["pages"] == 1 and got["page_pt"] == [1224.0, 792.0]
    texts = {line["text"] for line in got["lines"]}
    assert "OFFICE" in texts and "LOBBY" in texts and "A-101" in texts
    office = next(line for line in got["lines"] if line["text"] == "OFFICE")
    assert 0.15 < office["bbox"][0] < 0.18 and office["bbox"][3] < 0.4        # page fractions, like the indexed read

