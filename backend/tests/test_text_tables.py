"""find_schedule and query_table answer from the sheet's own text layer when there is no Plan Indexer read
(owner 2026-11-21: anything the agent could do itself is free)."""
import pytest
from fastapi.testclient import TestClient

import main
import store
import pdf_fixtures

pytestmark = pytest.mark.plan_reading_locked


def _schedule(path):
    doc = pdf_fixtures.open()
    p = doc.new_page(width=1224, height=792)
    p.insert_text((700, 100), "DOOR SCHEDULE", fontsize=10)
    for x, h in ((700, "MARK"), (760, "WIDTH"), (820, "HEIGHT"), (890, "TYPE")):
        p.insert_text((x, 120), h, fontsize=7)
    for i, (m, w, ht, t) in enumerate((("101", "36", "84", "A"), ("102", "36", "84", "B"), ("103A", "72", "84", "F"))):
        y = 134 + i * 12
        for x, v in ((700, m), (760, w), (820, ht), (890, t)):
            p.insert_text((x, y), v, fontsize=7)
    p.insert_text((100, 400), "OFFICE 101", fontsize=8)
    doc.save(path)
    return path


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setenv("OTP_MARKETPLACE_OPEN", "0")
    c = TestClient(main.app)
    c.pid = store.create_project("Text tables", "", "", "")["id"]
    with open(_schedule(tmp_path / "up.pdf"), "rb") as fh:
        c.post(f"/api/projects/{c.pid}/upload", files={"files": ("set.pdf", fh, "application/pdf")})
    return c


def test_tables_on_a_page_read_title_header_and_rows(tmp_path):
    import pdfdoc
    from reading.text_tables import tables_on_page
    with pdfdoc.open_pdf(_schedule(tmp_path / "s.pdf")) as doc:
        page = doc[0]
        r = pdfdoc.page_rect(page)
        tables = tables_on_page(pdfdoc.words(page), r.width, r.height, "s.pdf")
    assert len(tables) == 1 and tables[0]["kind"] == "door" and tables[0]["title"]["text"] == "DOOR SCHEDULE"
    assert tables[0]["headers"] == ["MARK", "WIDTH", "HEIGHT", "TYPE"]
    rows = {row["key"]: row for row in tables[0]["rows"]}
    assert set(rows) == {"101", "102", "103A"} and rows["103A"]["cells"]["TYPE"]["text"] == "F"


def test_find_schedule_and_query_table_answer_locked_from_the_text_layer(client):
    base = f"/api/projects/{client.pid}/reading"
    r = client.get(f"{base}/find-schedule", params={"kind": "door"})
    assert r.status_code == 200, r.text
    assert any("DOOR SCHEDULE" in str(s) for s in r.json().get("schedules") or []), r.json()
    r = client.get(f"{base}/query-table", params={"row_key": "102"})
    assert r.status_code == 200, r.text
    assert any("102" in str(m.get("row", {}).get("key")) for m in r.json().get("matches") or []), r.json()
