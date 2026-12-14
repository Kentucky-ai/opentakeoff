"""A sheet named by its title-block number reaches its page without the Plan Indexer (MCP audit 2026-12-02:
read_sheet_text "A-601", roof_takeoff "A-121" and reconcile_rooms "A-101" answered "source sheet not found"). The numbers
are the open-source reader's (os_reading.sheet_numbers: the open-source app read them too), nothing paid."""
import agent_tools


def _free(monkeypatch, numbers):
    from project_record import api as record_api
    import os_reading
    monkeypatch.setattr(record_api, "sheet_identities", lambda pid: [])
    monkeypatch.setattr(os_reading, "use", lambda pid="": True)
    monkeypatch.setattr(os_reading, "sheet_numbers", lambda pid: numbers)


def test_a_sheet_number_becomes_its_page_without_a_project_record(monkeypatch):
    _free(monkeypatch, {"set.pdf#10": "A-101", "set.pdf#24": "A-601"})
    args = {"sheet_id": "A-601", "sheet_ids": ["a101", "set.pdf#3", "Z-9"]}
    agent_tools._sheet_refs("p", args)
    assert args == {"sheet_id": "set.pdf#24", "sheet_ids": ["set.pdf#10", "set.pdf#3", "Z-9"]}


def test_a_number_two_pages_share_names_neither(monkeypatch):
    _free(monkeypatch, {"a.pdf#2": "A-101", "b.pdf#2": "A-101"})
    args = {"sheet_id": "A-101"}
    agent_tools._sheet_refs("p", args)
    assert args == {"sheet_id": "A-101"}


def test_with_the_plan_indexer_reading_the_project_the_free_reader_is_not_asked(monkeypatch):
    _free(monkeypatch, {"set.pdf#24": "A-601"})
    import os_reading
    monkeypatch.setattr(os_reading, "use", lambda pid="": False)
    args = {"sheet_id": "A-601"}
    agent_tools._sheet_refs("p", args)
    assert args == {"sheet_id": "A-601"}
