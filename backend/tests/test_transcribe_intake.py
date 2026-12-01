"""Site-walk audio intake: local transcription → structured findings → durable
decisions that materialize as RFIs and survive a reparse.

The mlx-whisper subprocess and the structuring LLM are stubbed so the test is
deterministic and offline. What's exercised is the real intake wiring: the
endpoint stores the audio + kicks the job, and the worker turns findings into
``site_walk_finding`` decisions that project into the model idempotently.
"""
import json

import pytest
from fastapi.testclient import TestClient

import jobs
import config
import main
import store
import transcribe
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import WorksheetModel


@pytest.fixture
def proj(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    jobs.JOBS.clear()  # module-global; don't leak state between tests
    (tmp_path / "p1").mkdir()
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Mayflower", "source_files": []}))
    # a parsed (empty) model so findings can materialize immediately
    pipeline.save_model("p1", WorksheetModel(project_id="p1", project_name="Mayflower"))
    return "p1"


def _run_worker(pid):
    """Invoke the worker the way start_transcribe does (it seeds the JOBS entry first)."""
    jobs.JOBS[pid] = {"state": "running", "message": "", "started": None, "finished": None}
    jobs._run_transcribe(pid, "rec.wav")


_FINDINGS = {
    "summary": "Historic hotel reno; wood floors on sleepers, water damage, transitions everywhere.",
    "findings": [
        {"room": "214", "product": "LVP-1", "title": "LVP spec conflict in units",
         "rationale": "Plans say LVP, schedule differs.", "priority": "high", "kind": "rfi",
         "prep_responsibility": "unknown"},
        {"title": "asbestos-suspect mastic under VCT", "rationale": "Old resilient; testing by others.",
         "priority": "medium", "kind": "exclusion", "prep_responsibility": "unknown"},
        {"area": "Lobby", "title": "checkerboard tile", "rationale": "Observed only.",
         "priority": "low", "kind": "note", "prep_responsibility": "unknown"},
        {"room": "110", "title": "slab needs grinding", "rationale": "High spots.",
         "priority": "high", "kind": "prep", "prep_responsibility": "sfg_prep"},
        {"room": "112", "title": "floor prep", "rationale": "Existing mud bed.",
         "priority": "high", "kind": "prep", "prep_responsibility": "by_others_prep"},
        {"room": "120", "product": "polished concrete", "title": "structural leveling then finish",
         "rationale": "GC levels the deck first.", "priority": "high", "kind": "prep",
         "prep_responsibility": "others_prep_structure_then_sfg"},
    ],
}


def _stub(monkeypatch):
    monkeypatch.setattr(transcribe, "is_available", lambda: True)
    monkeypatch.setattr(transcribe, "transcribe", lambda path: "raw transcript text")
    monkeypatch.setattr(transcribe, "structure_walk", lambda text, project_name="": _FINDINGS)


def test_worker_creates_decisions_and_materializes_rfis(proj, monkeypatch):
    _stub(monkeypatch)
    _run_worker(proj)

    decs = pipeline.load_decisions(proj)

    # rfi + prep(handoff) → site_walk_finding decisions, room folded into the title
    swf = [d for d in decs if d["target"] == "site_walk_finding"]
    assert len(swf) == 2
    titles = {d["fields"]["title"] for d in swf}
    assert "Rm 214 — LVP spec conflict in units" in titles
    # the structural-prep handoff carries a floor-prep-allowance fallback
    handoff = next(d for d in swf if d["fields"]["title"].startswith("Rm 120"))
    assert "allowance" in handoff["fields"]["alternative"].lower()
    assert handoff["fields"]["product"] == "polished concrete"

    # exclusion + prep(by_others) → additive exclusion_add decisions (real exclusions, not RFIs)
    excl = [d for d in decs if d["target"] == "exclusion_add"]
    assert len(excl) == 2
    assert any(d["fields"]["text"].startswith("By-others:") for d in excl)

    # RFIs materialize (2); exclusions land in model.exclusions (2), not as RFIs
    model = pipeline.load_model(proj)
    sw_rfis = [r for r in model.rfis if r.source == "site-walk"]
    assert len(sw_rfis) == 2
    assert len(model.exclusions) == 2
    assert any("asbestos" in e for e in model.exclusions)
    assert any("Rm 112" in e for e in model.exclusions)

    # transcript + room-grouped findings doc attached; site_walk record stamped
    rec = store.get_project(proj)
    att = {s["name"]: s for s in rec["source_files"]}
    assert "Transcript_rec.md" in att and att["Transcript_rec.md"]["role"] == "site-walk"
    assert "Walk-Findings_rec.md" in att
    doc = (store.PROJECTS_DIR / proj / "source" / "Walk-Findings_rec.md").read_text()
    assert "## Room 214" in doc  # grouped by room
    assert "## Lobby" in doc
    assert rec["site_walk"]["summary"].startswith("Historic hotel")
    # in-scope prep + observation both kept as notes (not RFIs); by-others listed as exclusions
    assert set(rec["site_walk"]["notes"]) == {"Lobby — checkerboard tile", "Rm 110 — slab needs grinding"}
    assert len(rec["site_walk"]["exclusions"]) == 2


def test_findings_are_stamped_with_the_revision_that_contains_them(proj, monkeypatch):
    """#38: the findings were appended in the loop and saved at the end, two steps. A save by
    someone else in between took the revision they were stamped with, so they read as part of
    a revision that never contained them (and a client holding it skipped them)."""
    _stub(monkeypatch)
    attach = jobs._attach_file

    def attach_while_someone_saves(project_id, name, *a, **kw):
        attach(project_id, name, *a, **kw)
        if name.startswith("Walk-Findings"):   # after the findings loop, before the job's own save
            pipeline.save_model(project_id, pipeline.load_model(project_id), by="Dana")

    monkeypatch.setattr(jobs, "_attach_file", attach_while_someone_saves)
    _run_worker(proj)
    model = pipeline.load_model(proj)
    walk = [d for d in pipeline.load_decisions(proj) if d["target"] in ("site_walk_finding", "exclusion_add")]
    assert len(walk) == 4 and model.rev == 3        # 1 seed, 2 Dana, 3 the walk
    assert {d["rev"] for d in walk} == {model.rev}
    assert len([r for r in model.rfis if r.source == "site-walk"]) == 2


def test_reproject_is_idempotent(proj, monkeypatch):
    _stub(monkeypatch)
    _run_worker(proj)
    _run_worker(proj)  # run again
    model = pipeline.load_model(proj)
    # deduped by content-stable id — not doubled, for both RFIs and exclusions
    assert len([r for r in model.rfis if r.source == "site-walk"]) == 2
    assert len(model.exclusions) == 2


def test_endpoint_stores_audio_and_starts_job(proj, monkeypatch):
    _stub(monkeypatch)
    called = {}
    monkeypatch.setattr(jobs, "start_transcribe", lambda pid, name: called.update(pid=pid, name=name) or
                        {"state": "running", "message": "", "started": None, "finished": None})
    client = TestClient(main.app)
    r = client.post(f"/api/projects/{proj}/ingest-audio",
                    files=[("file", ("walk.wav", b"RIFFfakewav", "audio/wav"))])
    assert r.status_code == 200, r.text
    assert called == {"pid": proj, "name": "walk.wav"}
    rec = store.get_project(proj)
    audio = [s for s in rec["source_files"] if s.get("role") == "site-walk-audio"]
    assert len(audio) == 1 and audio[0]["name"] == "walk.wav"


def test_endpoint_503_when_unavailable(proj, monkeypatch):
    monkeypatch.setattr(transcribe, "is_available", lambda: False)
    client = TestClient(main.app)
    r = client.post(f"/api/projects/{proj}/ingest-audio",
                    files=[("file", ("walk.wav", b"x", "audio/wav"))])
    assert r.status_code == 503


def test_endpoint_never_overwrites_a_stored_source(proj, tmp_path, monkeypatch):
    _stub(monkeypatch)
    started = []
    monkeypatch.setattr(jobs, "start_transcribe", lambda pid, name: started.append(name) or {"state": "running"})
    source = tmp_path / proj / "source"
    source.mkdir(parents=True, exist_ok=True)
    (source / "A101.pdf").write_bytes(b"%PDF-fictional plan")
    store.update_project(proj, source_files=[{"name": "A101.pdf", "bytes": 19, "sha256": "a" * 64, "kind": "plan"}])
    client = TestClient(main.app)
    # a plan's name with a non-audio extension is refused before anything is stored
    refused = client.post(f"/api/projects/{proj}/ingest-audio", files=[("file", ("A101.pdf", b"RIFFfake", "audio/wav"))])
    assert refused.status_code == 415
    assert (source / "A101.pdf").read_bytes() == b"%PDF-fictional plan"
    # a second, different recording under a taken name is kept beside the first
    for body in (b"RIFFfirst walk", b"RIFFsecond walk", b"RIFFsecond walk"):
        assert client.post(f"/api/projects/{proj}/ingest-audio",
                           files=[("file", ("walk.wav", body, "audio/wav"))]).status_code == 200
    rows = store.get_project(proj)["source_files"]
    assert [r["name"] for r in rows] == ["A101.pdf", "walk.wav", "walk-2.wav"]
    assert (source / "walk.wav").read_bytes() == b"RIFFfirst walk"
    assert (source / "walk-2.wav").read_bytes() == b"RIFFsecond walk"
    assert started == ["walk.wav", "walk-2.wav", "walk-2.wav"]   # the same recording re-transcribes its copy
