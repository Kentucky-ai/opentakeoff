"""The agent's sheet lists (get_plan_index, name_sheets) come in sheet-number order, not PDF page order.

Founder test 2026-11-25 (Claude Code over MCP against the desktop app): the agent listed a set as A203 before A200,
with the sheets that carry no number interleaved, because both tools answered in page order. Pinned here: discipline
then natural sheet-number order, numberless sheets last in page order, page_index on every row, order:"page" for the
old order, and paging over the ordered list (never a sort of each page alone).
"""
import agent_tools
import main
import sheet_order

# page order as an addendum-appended set arrives: numbers out of order, two sheets with no number
PAGE_ORDER = ["A203", "G020", "", "S-101", "A200", "A106B", "G001", "A110A", "A000", None, "G102", "A106A", "S001"]
EXPECTED = ["G001", "G020", "G102", "A000", "A106A", "A106B", "A110A", "A200", "A203", "S001", "S-101", "", None]


def test_discipline_then_natural_number_with_numberless_sheets_last_in_page_order():
    rows = [{"n": n} for n in PAGE_ORDER]
    got = sheet_order.order_rows(rows, lambda r: r["n"])
    assert [r["n"] for r in got] == EXPECTED
    # each row keeps its place in the page order; numberless rows keep theirs among themselves
    assert [r["page_index"] for r in got][-2:] == [3, 10]
    assert {r["page_index"] for r in got} == set(range(1, len(PAGE_ORDER) + 1))
    assert rows[0] == {"n": "A203"}                          # the input rows are not touched


def test_natural_order_details():
    key = sheet_order.sheet_number_key
    assert key("A2") < key("A10") < key("A100")
    assert key("A106") < key("A106A") < key("A106B") < key("A107")
    assert key("A1.2") < key("A1.10")
    assert key("a-101")[:2] == key("A101")[:2]               # case and the dash do not change the place
    assert key("G001") < key("C101") < key("L101") < key("A101") < key("S101") < key("M101") < key("E101")
    assert key("FP-1") < key("P101") and key("ID101") < key("S101")
    assert key("") is None and key(None) is None and key(" - ") is None


def test_page_order_is_still_available():
    got = sheet_order.order_rows([{"n": n} for n in PAGE_ORDER], lambda r: r["n"], "page")
    assert [r["n"] for r in got] == PAGE_ORDER
    assert [r["page_index"] for r in got] == list(range(1, len(PAGE_ORDER) + 1))


def _index():
    return {"state": "ready", "sheets": [{"sheet_id": f"set.pdf#{i + 1}", "file": "set.pdf", "page": i + 1,
                                          "sheet_no": n or "", "title": f"Sheet {i + 1}", "has_text": True}
                                         for i, n in enumerate(PAGE_ORDER)]}


def test_get_plan_index_lists_sheets_in_sheet_number_order_with_page_index():
    out = agent_tools._view_plan_index(_index(), {})
    assert out["order"] == "sheet_number" and out["sheets_total"] == len(PAGE_ORDER)
    assert [s["sheet_no"] for s in out["sheets"]] == [n or "" for n in EXPECTED]
    first = out["sheets"][0]
    assert first["sheet_id"] == "set.pdf#7" and first["page_index"] == 7
    paged = agent_tools._view_plan_index(_index(), {"offset": 0, "limit": 4})
    assert [s["sheet_no"] for s in paged["sheets"]] == ["G001", "G020", "G102", "A000"]
    assert paged["next_tool"] == {"name": "get_plan_index", "args": {"offset": 4, "limit": 4}}
    rest = agent_tools._view_plan_index(_index(), {"offset": 4, "limit": 4})
    assert [s["sheet_no"] for s in rest["sheets"]] == ["A106A", "A106B", "A110A", "A200"]


def test_get_plan_index_order_page():
    out = agent_tools._view_plan_index(_index(), {"order": "page", "limit": 5})
    assert [s["sheet_no"] for s in out["sheets"]] == [n or "" for n in PAGE_ORDER[:5]]
    assert out["next_tool"]["args"] == {"offset": 5, "limit": 5, "order": "page"}
    schema = agent_tools.BY_NAME["get_plan_index"]["input_schema"]["properties"]["order"]
    assert schema["enum"] == ["sheet_number", "page"]


def _named(monkeypatch):
    calls = []
    rows = [{"sheet": f"set.pdf#{i + 1}", "number": n or None, "title": None, "status": "number_read" if n else "number_not_found"}
            for i, n in enumerate(PAGE_ORDER)]

    def op(mode, context, options):
        calls.append(options)
        return {"coverage": {"complete": True, "searched": [], "not_searched": [], "failed": []},
                "sheets": rows, "count": len(rows), "offset": 0, "has_more": False, "next_offset": None, "truncated": False}
    monkeypatch.setattr(main, "_reading_operation", op)
    monkeypatch.setattr(main, "_reading_context", lambda *a, **k: {})
    return calls


def test_name_sheets_orders_the_whole_set_before_paging(monkeypatch):
    calls = _named(monkeypatch)
    page = main.reading_name_sheets("p1", max_sheets=2000, q="", offset=4, limit=4, order="sheet_number", _=None)
    assert calls[-1]["offset"] == 0 and calls[-1]["limit"] == 2000          # every match read, then ordered and paged
    assert [s["number"] for s in page["sheets"]] == ["A106A", "A106B", "A110A", "A200"]
    assert [s["page_index"] for s in page["sheets"]] == [12, 6, 8, 5]
    assert page["count"] == len(PAGE_ORDER) and page["has_more"] and page["next_offset"] == 8 and page["truncated"]
    assert page["coverage"]["complete"] is False and {"reason": "result_limit"} in page["coverage"]["not_searched"]
    whole = main.reading_name_sheets("p1", max_sheets=2000, q="", offset=0, limit=2000, order="sheet_number", _=None)
    assert [s["number"] for s in whole["sheets"]] == [n or None for n in EXPECTED]
    assert whole["coverage"]["complete"] is True and not whole["truncated"]


def test_name_sheets_order_page(monkeypatch):
    _named(monkeypatch)
    page = main.reading_name_sheets("p1", max_sheets=2000, q="", offset=0, limit=3, order="page", _=None)
    assert [s["number"] for s in page["sheets"]] == ["A203", "G020", None]
    assert [s["page_index"] for s in page["sheets"]] == [1, 2, 3]
    spec = agent_tools.BY_NAME["name_sheets"]
    assert spec["query"]["order"] == "order" and spec["input_schema"]["properties"]["order"]["enum"] == ["sheet_number", "page"]
