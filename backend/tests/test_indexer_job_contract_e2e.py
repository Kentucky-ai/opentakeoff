"""Two answers of the hosted Plan Indexer the app mishandled in the platform e2e (2026-11-24, X2534 plans + spec book):
the spec book's generation arrives in its store's wrapper, and a spec book's job carries a record of the spec part only."""
import json

import plan_indexer_client as pic
from project_record import storage


def test_a_wrapped_generation_is_unwrapped():
    gen = {"id": "generation-" + "a" * 64, "source_sha256": "b" * 64}
    assert pic._unwrap_generation({"sha256": "c" * 64, "generation": gen}) == gen
    assert pic._unwrap_generation(gen) == gen                 # an older answer: the generation bare
    assert pic._unwrap_generation(None) is None


def _record(state, plans=None, specs=None, sources=None):
    parts = {"plans": {"entities": plans or {}, "links": {}, "report": {} if plans else {"failed": "no plan graph"}},
             "specs": {"entities": specs or {}, "links": {}, "report": None}, "canvas": {"entities": {}, "links": {}}}
    return {"state": state, "parts": parts, "entities": {**(plans or {}), **(specs or {})}, "links": {},
            "key": {"sources": sources or {}}}


ROOM = {"room:101": {"id": "room:101", "kind": "room", "sheet_ids": ["A.pdf#3"]}}
SPEC = {"spec:09 65 13": {"id": "spec:09 65 13", "kind": "spec", "sheet_ids": ["S.pdf#40"]}}


def _project(tmp_path, *files):
    (tmp_path / "source").mkdir()
    for f in files:
        (tmp_path / "source" / f).write_bytes(b"%PDF")
    (tmp_path / "project.json").write_text(json.dumps({}))
    return tmp_path


def test_the_spec_books_record_keeps_the_drawings_part(tmp_path):
    d = _project(tmp_path, "A.pdf", "S.pdf")
    storage.save(d, _record("ready", plans=ROOM, sources={"plan_sha256s": ["a" * 64]}), inputs_sent=False)
    storage.save(d, _record("failed", specs=SPEC, sources={"spec_generation": {"s": "g"}}), inputs_sent=False)
    got = storage.load(d)
    assert got["state"] == "ready"
    assert set(got["entities"]) == {"room:101", "spec:09 65 13"}
    assert got["parts"]["plans"]["entities"] == ROOM and got["parts"]["specs"]["entities"] == SPEC
    assert got["key"]["sources"]["plan_sha256s"] == ["a" * 64] and got["key"]["sources"]["spec_generation"] == {"s": "g"}
    # and the other way round: a drawings record (refreshed, or the drawings job finishing last) keeps the spec part
    storage.save(d, _record("ready", plans=ROOM), inputs_sent=True)
    assert set(storage.load(d)["entities"]) == {"room:101", "spec:09 65 13"}


def test_a_part_whose_files_are_gone_is_not_kept(tmp_path):
    d = _project(tmp_path, "S.pdf")                       # the drawings were removed from the project
    storage.save(d, _record("ready", plans=ROOM), inputs_sent=False)
    storage.save(d, _record("failed", specs=SPEC), inputs_sent=False)
    got = storage.load(d)
    assert set(got["entities"]) == {"spec:09 65 13"} and got["state"] == "failed"


def test_a_new_part_replaces_the_stored_one(tmp_path):
    d = _project(tmp_path, "A.pdf")
    storage.save(d, _record("ready", plans=ROOM), inputs_sent=False)
    other = {"room:102": {"id": "room:102", "kind": "room", "sheet_ids": ["A.pdf#4"]}}
    storage.save(d, _record("ready", plans=other), inputs_sent=False)
    assert set(storage.load(d)["entities"]) == {"room:102"}
