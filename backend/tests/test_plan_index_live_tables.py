"""The reading screen boxes each sheet's tables WHILE the Plan Indexer reads the set (owner 2026-12-16: the step-through
after the read added 25-30 s on a 40-sheet set). Behind a platform switch, the job's progress carries
``live = {file sha: {"<page>": [[x0, y0, x1, y1], ...]}}``: each page's table boxes in page fractions, a page listed once
its table read is back ([] = read, no tables), growing over the read.

plan_indexer_client.job_progress keeps it; _progress_saver merges it into the index state (``live_tables``, with the
order pages arrived in): it accumulates, never drops a page already seen, and is cleared when a new read of the set
starts. plan_marks lists the boxes per sheet key (the final result's own mapping: file name + page) while the set is
read, and only for pages the indexer's final pages have not replaced."""
import json

import httpx
import pytest

import kentucky_ai
import plan_index
import plan_indexer_client as pic
import plan_marks
from test_plan_indexer_client import SHA, Service

OTHER = "b" * 64


@pytest.fixture(autouse=True)
def _the_real_client(monkeypatch):
    monkeypatch.setattr(pic, "STANDIN", None)
    monkeypatch.setattr(pic, "REFRESH_STANDIN", None)
    monkeypatch.setattr(pic, "SPEC_STANDIN", None)
    monkeypatch.setattr(pic.time, "sleep", lambda s: None)
    monkeypatch.setattr(kentucky_ai, "require", lambda f: None)


def test_job_progress_keeps_a_well_formed_live_field_and_nothing_else():
    live = {SHA: {"1": [[0.1, 0.2, 0.5, 0.6]], "2": []}}
    got = pic.job_progress({"progress": {"stage": "drawings", "done": 1, "total": 3, "live": live}})
    assert got == {"done": 1, "total": 3, "step": "drawings", "live": live}
    # absent (switch off, an older platform) or not a dict: the progress is as before
    assert pic.job_progress({"progress": {"stage": "drawings", "done": 1, "total": 3}}) == {"done": 1, "total": 3, "step": "drawings"}
    assert "live" not in pic.job_progress({"progress": {"stage": "drawings", "done": 1, "total": 3, "live": [1, 2]}})
    # live alone is progress worth showing
    assert pic.job_progress({"progress": {"live": {SHA: {"1": []}}}}) == {"done": 0, "total": 0, "step": "", "live": {SHA: {"1": []}}}


def test_the_live_field_is_validated_defensively():
    raw = {
        SHA: {
            "1": [[0.1, 0.2, 0.5, 0.6], [0.5, 0.5, 0.2, 0.9], [0, 0, 1, 1.5], [0.1, 0.1, 0.2], ["a", 0, 1, 1],
                  [True, 0, 1, 1], [0.1, 0.1, 0.1, 0.4]],
            "2": [],
            "3": [[2, 2, 3, 3]],            # every box bad: not said as "no tables"
            "0": [], "-1": [], "x": [], "1.5": [],
            "4": "nope",
        },
        "not-a-sha": {"1": []},
        OTHER: [],
    }
    assert pic.live_tables(raw) == {SHA: {"1": [[0.1, 0.2, 0.5, 0.6]], "2": []}}
    assert pic.live_tables(None) is None and pic.live_tables([]) is None
    assert pic.live_tables({}) == {}


def _saver(tmp_path):
    (tmp_path / "project.json").write_text("{}")
    st = {"state": "indexing", "progress": {"stage": "indexer", "done": 0, "total": 0}}
    return st, pic._progress_saver(tmp_path, {"st": st})


def test_live_tables_accumulate_in_arrival_order_and_a_page_seen_is_never_dropped(tmp_path):
    st, save = _saver(tmp_path)
    save({"done": 1, "total": 9, "step": "drawings", "live": {SHA: {"2": [[0.1, 0.1, 0.4, 0.3]]}}})
    save({"done": 2, "total": 9, "step": "drawings", "live": {SHA: {"2": [[0.1, 0.1, 0.4, 0.3]], "1": []},
                                                              OTHER: {"3": [[0.5, 0.5, 0.9, 0.9]]}}})
    # a poll that lists fewer pages (or none, or no live field at all) never takes a page back
    save({"done": 3, "total": 9, "step": "drawings", "live": {OTHER: {}}})
    save({"done": 4, "total": 9, "step": "drawings"})
    saved = json.loads(plan_index._state_path(tmp_path).read_text())
    assert saved["live_tables"] == {SHA: {"2": [[0.1, 0.1, 0.4, 0.3]], "1": []}, OTHER: {"3": [[0.5, 0.5, 0.9, 0.9]]}}
    assert saved["live_order"] == [f"{SHA}:2", f"{SHA}:1", f"{OTHER}:3"]
    # the job's progress is saved without the boxes (the summary stays small)
    assert saved["progress"] == {"stage": "indexer", "done": 4, "total": 9, "step": "drawings"}


def test_live_boxes_alone_move_the_progress_clock(tmp_path, monkeypatch):
    st, save = _saver(tmp_path)
    clock = iter(range(100, 10000, 100))
    monkeypatch.setattr(pic.time, "time", lambda: float(next(clock)))
    save({"done": 1, "total": 9, "step": "drawings"})
    first = st["progress_at"]
    save({"done": 1, "total": 9, "step": "drawings", "live": {SHA: {"1": []}}})
    moved = st["progress_at"]
    assert moved > first, "a page's tables coming back is the read moving"
    save({"done": 1, "total": 9, "step": "drawings", "live": {SHA: {"1": []}}})   # nothing new: not saved again
    assert st["progress_at"] == moved


class LiveService(Service):
    """A platform job whose progress carries ``live`` growing over its polls (the platform switch on), then done."""

    def __init__(self, script, during=None):
        super().__init__()
        self.script, self.during, self.polls = script, during, 0

    def __call__(self, feature, method, path, json_body=None, content=None, headers=None, timeout=None, files=None,
                 data=None, passthrough=()):
        req = httpx.Request(method, "https://ka.example.test/api/ka" + path)
        if path == "/v1/indexer/jobs/job_1":
            self.calls.append((method, path))
            self.polls += 1
            if self.polls > len(self.script):
                return httpx.Response(200, json={"id": "job_1", "object": "index_job", "state": "done"}, request=req)
            live = self.script[self.polls - 1]
            body = {"id": "job_1", "object": "index_job", "state": "running",
                    "progress": {"stage": "drawings", "done": self.polls, "total": len(self.script) + 1,
                                 **({"live": live} if live is not None else {})}}
            if self.during:
                self.during(self.polls)
            return httpx.Response(200, json=body, request=req)
        return super().__call__(feature, method, path, json_body, content, headers, timeout, files, data, passthrough)


@pytest.fixture
def project(tmp_path):
    """The client's project (test_plan_indexer_client), with its record: a state is only written for a live project."""
    d = tmp_path / "p1"
    (d / "source").mkdir(parents=True)
    (d / "index").mkdir()
    (d / "source" / "A101.pdf").write_bytes(b"%PDF-1.4 fictional plan")
    (d / "project.json").write_text("{}")
    return d, [{"name": "A101.pdf", "sha256": SHA}]


def _marks_during(d, files):
    return plan_marks.live_marks(d, files, skip=plan_marks._from_indexer(d, files, {}))


def test_boxes_reach_the_marks_while_the_set_is_read_and_the_final_pages_replace_them(project, monkeypatch):
    d, files = project
    seen = []
    script = [None, {SHA: {"1": [[0.6, 0.1, 0.95, 0.4]]}}, {SHA: {"1": [[0.6, 0.1, 0.95, 0.4]]}}]
    svc = LiveService(script, during=lambda n: seen.append(_marks_during(d, files)))
    monkeypatch.setattr(kentucky_ai, "call", svc)
    st = {"state": "indexing", "progress": {"stage": "indexer"}}
    assert pic.index_plans("p1", d, files, index_version=1, graph_path=d / "index" / "g.json.gz", context={"st": st})
    # each poll's "during" runs before that poll's progress is saved: the 3rd poll sees what the 2nd brought
    assert seen[0] == {"live": {}, "order": []} and seen[1] == {"live": {}, "order": []}
    assert seen[2] == {"live": {"A101.pdf": [[0.6, 0.1, 0.95, 0.4]]}, "order": ["A101.pdf"]}, "boxes before the read ends"
    # the read is over and its pages are stored: the final result's boxes stand, the live ones are not listed again
    assert _marks_during(d, files) == {"live": {}, "order": []}


def test_a_new_read_of_the_set_clears_the_live_boxes(project, monkeypatch):
    d, files = project
    st = {"state": "indexing", "live_tables": {OTHER: {"7": []}}, "live_order": [f"{OTHER}:7"]}
    got = []
    svc = LiveService([{SHA: {"1": []}}], during=lambda n: got.append(json.loads(plan_index._state_path(d).read_text())))
    monkeypatch.setattr(kentucky_ai, "call", svc)
    assert pic.index_plans("p1", d, files, index_version=1, graph_path=d / "index" / "g.json.gz", context={"st": st})
    # the job was started anew: the earlier read's pages are gone from the state before its first poll
    assert "live_tables" not in got[0] or got[0]["live_tables"] == {}
    assert st["live_tables"] == {SHA: {"1": []}} and st["live_order"] == [f"{SHA}:1"]


def test_a_resumed_pass_keeps_the_pages_it_had(project, monkeypatch):
    d, files = project
    led = pic.ledger(d)
    led["sets"] = {pic.set_key(files): {"state": "pending", "uid": "job_1", "at": 1.0}}
    pic._save_ledger(d, led)
    st = {"state": "indexing", "live_tables": {SHA: {"2": [[0.1, 0.1, 0.2, 0.2]]}}, "live_order": [f"{SHA}:2"]}
    monkeypatch.setattr(kentucky_ai, "call", LiveService([{SHA: {"1": []}}]))
    pic.index_plans("p1", d, files, index_version=1, graph_path=d / "index" / "g.json.gz", context={"st": st})
    assert st["live_order"] == [f"{SHA}:2", f"{SHA}:1"]


def test_live_marks_map_sha_and_page_to_the_canvas_sheet_keys(tmp_path):
    d = tmp_path / "p"
    (d / "index").mkdir(parents=True)
    split = "c" * 64          # a split piece whose bytes differ here: known by the service's hash (document_split)
    (d / "project.json").write_text(json.dumps({"source_files": [{"name": "B - Drawings.pdf", "sha256": "d" * 64,
                                                                   "indexer_sha256": split}]}))
    files = [{"name": "A.pdf", "sha256": SHA}, {"name": "B - Drawings.pdf", "sha256": "d" * 64}]
    st = {"state": "indexing",
          "live_tables": {SHA: {"3": [[0.1, 0.1, 0.3, 0.3]], "1": []}, split: {"2": [[0.2, 0.2, 0.4, 0.4]]},
                          OTHER: {"1": [[0.1, 0.1, 0.2, 0.2]]}},       # a piece not split here yet: no sheet to put it on
          "live_order": [f"{SHA}:3", f"{split}:2", f"{OTHER}:1", f"{SHA}:1"]}
    plan_index._save_state(d, st)
    got = plan_marks.live_marks(d, files, skip=set())
    assert got == {"live": {"A.pdf#3": [[0.1, 0.1, 0.3, 0.3]], "B - Drawings.pdf#2": [[0.2, 0.2, 0.4, 0.4]], "A.pdf": []},
                   "order": ["A.pdf#3", "B - Drawings.pdf#2", "A.pdf"]}
    # a page the indexer's final pages already hold is not listed live
    assert plan_marks.live_marks(d, files, skip={"A.pdf#3"})["order"] == ["B - Drawings.pdf#2", "A.pdf"]
    # only while the set is being read
    plan_index._save_state(d, {**st, "state": "ready"})
    assert plan_marks.live_marks(d, files, skip=set()) == {"live": {}, "order": []}
