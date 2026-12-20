"""The Compare title-block list shows what changed, not empty placeholders: a revision-table column the reader could
not name ("revision None column 5: — → —") or a text item with nothing on either side is left out."""
import revision_api
import revision_explain


def test_drops_keyless_revision_rows_and_blank_values():
    issue = [
        {"kind": "revision_row", "type": "column_added", "key": None, "column": "column 5", "before": None, "after": None},
        {"kind": "revision_row", "type": "column_removed", "key": "", "column": "DATE", "before": None, "after": None},
        {"kind": "revision_row", "type": "cell", "key": "3", "column": "column 5", "before": None, "after": "  "},
        {"kind": "revision_row", "type": "cell", "key": "3", "column": "DATE", "before": "10/01", "after": "11/02"},
        {"kind": "revision_row", "type": "row_added", "key": "4", "column": None, "before": None, "after": "ADDENDUM 2"},
        {"kind": "text", "type": "modified", "label": "DATE", "before": None, "after": ""},
        {"kind": "text", "type": "added", "label": None, "before": None, "after": None},
        {"kind": "text", "type": "modified", "label": "DATE", "before": "10/01", "after": "11/02"},
        {"kind": "linework", "type": "modified", "count": 3},
        {"kind": "pixels", "type": "modified", "count": 40},
    ]
    kept = revision_api.presentable_issue(issue)
    assert [(i["kind"], i.get("key"), i.get("before")) for i in kept] == [
        ("revision_row", "3", "10/01"), ("revision_row", "4", None), ("text", None, "10/01"),
        ("linework", None, None), ("pixels", None, None)]
    assert "None" not in " ".join(revision_explain.issue_en(i) for i in kept)
