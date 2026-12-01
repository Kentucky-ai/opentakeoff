"""Loading a plan set stays fast on a free account (founder retest 2026-11-28: 9 sheets took 18.8 s against 0.7 s on the
open-source server). name_sheets reads only what the sheet list needs (size, title-block number, printed scale: a light
read, no operator lists or search index), a big file's full read splits across a few readers, and neither changes an
answer."""
import json

import pdf_fixtures as fitz
import pytest
from fastapi.testclient import TestClient

import kentucky_ai
import main
import os_reading
import plan_reading
import store

AGENT = "agent-secret-for-tests-0123456789"


def _set(path, pages=7):
    doc = fitz.open()
    for i in range(pages):
        p = doc.new_page(width=1224 + 100 * (i % 2), height=792)
        p.insert_text((1080, 760), f"A-10{i + 1}", fontsize=18)
        if i % 2 == 0:
            p.insert_text((1000, 735), 'SCALE: 1/4" = 1\'-0"', fontsize=8)
        p.insert_text((200, 300), "OFFICE", fontsize=8)
    doc.save(path)
    return path


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setenv("OTP_MARKETPLACE_OPEN", "0")
    import config
    monkeypatch.setattr(config, "AGENT_TOKEN", AGENT)
    monkeypatch.setattr(kentucky_ai, "me", lambda force=False: {"signed_in": False, "account": None,
        "features": {n: False for n in kentucky_ai.FEATURES}, "teams": None, "error": None})
    plan_reading.forget()
    c = TestClient(main.app)
    c.pid = store.create_project("Load speed", "", "", "")["id"]
    with open(_set(tmp_path / "set-src.pdf"), "rb") as fh:
        assert c.post(f"/api/projects/{c.pid}/upload", files={"files": ("set.pdf", fh, "application/pdf")}).status_code == 200
    c.cookies.clear()
    c.headers = {"X-Spline-Agent-Token": AGENT, "X-OTP-Connector": "opentakeoff-mcp/1.0.0"}
    return c


@pytest.mark.plan_reading_locked
def test_a_split_read_is_the_one_readers_answer(client):
    f = os_reading.files(client.pid)[0]
    one = os_reading.run("read", {"files": [{"path": f["path"], "name": f["name"]}], "graph": False})
    split = os_reading._read_pages(f)
    assert [p["key"] for p in split["pages"]] == [p["key"] for p in one["pages"]] == ["set.pdf"] + [f"set.pdf#{n}" for n in range(2, 8)]
    assert json.dumps(split["pages"], sort_keys=True) == json.dumps(one["pages"], sort_keys=True)


@pytest.mark.plan_reading_locked
def test_the_light_read_agrees_with_the_full_read_on_what_the_sheet_list_shows(client):
    f = os_reading.files(client.pid)[0]
    light = os_reading._read_pages(f, quick=True)["pages"]
    full = os_reading._read_pages(f)["pages"]
    keys = ("key", "page", "width_pt", "height_pt", "width_px", "height_px", "sheet_number", "detected_scale", "rotate")
    assert [{k: p[k] for k in keys} for p in light] == [{k: p[k] for k in keys} for p in full]
    assert all("spans" not in p and "index" not in p for p in light)      # no search index, no operator lists


@pytest.mark.plan_reading_locked
def test_name_sheets_carries_size_and_printed_scale_without_a_full_read(client):
    r = client.get(f"/api/projects/{client.pid}/reading/name-sheets", headers=client.headers)
    assert r.status_code == 200, r.text
    rows = {x["sheet"]: x for x in r.json()["sheets"]}
    assert len(rows) == 7 and rows["set.pdf"]["number"] == "A-101"
    assert (rows["set.pdf"]["width_pt"], rows["set.pdf"]["height_pt"]) == (1224, 792)
    assert (rows["set.pdf#2"]["width_pt"], rows["set.pdf#2"]["height_pt"]) == (1324, 792)
    assert rows["set.pdf"]["detected_scale"] == '1/4" = 1\'-0"' and rows["set.pdf#2"]["detected_scale"] is None
    assert not any(p.name.startswith("file-") for p in (store.PROJECTS_DIR / client.pid / "os_read").glob("*.json")), "no full read was needed"
    assert any(p.name.startswith("quick-") for p in (store.PROJECTS_DIR / client.pid / "os_read").glob("*.json"))
    # a later search does the full read, and the list is the same from it
    os_reading.pages(client.pid)
    again = client.get(f"/api/projects/{client.pid}/reading/name-sheets", headers=client.headers).json()["sheets"]
    assert {x["sheet"]: (x["number"], x["width_pt"], x["detected_scale"]) for x in again} == {k: (v["number"], v["width_pt"], v["detected_scale"]) for k, v in rows.items()}
