"""Per-job capture mirror — the corpus filed WITH the job in the estimates
share. Resolution must be conservative: a wrong folder guess files training
data into another GC's job, so ambiguity resolves to skip, never to a coin
flip. Folder fixtures mirror the real share (legal suffixes, typos, decoy
folders sharing generic tokens). No Claude, no network.
"""
import json
import threading
import time

import pytest
from fastapi.testclient import TestClient

import config
import main
import store
import takeoff_capture


@pytest.fixture
def proj(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    (tmp_path / "projects" / "p1").mkdir(parents=True)
    root = tmp_path / "estimates"
    root.mkdir()
    monkeypatch.setenv("SPLINE_CAPTURE_JOB_MIRROR_ROOT", str(root))

    def make(name="Maple Apartments", gc="Northside Builders", **extra):
        rec = {"id": "p1", "name": name, "gc": gc, **extra}
        (tmp_path / "projects" / "p1" / "project.json").write_text(json.dumps(rec))
        return rec

    return make, root


def _ann():
    return {
        "sheets": [{"sheet_id": "A1", "units_per_px": 0.05}],
        "conditions": [{"id": "c1", "finish_tag": "LVT-1", "flooring_type": "lvt",
                        "substrate": "concrete"}],
        "shapes": [{"id": "s1", "condition_id": "c1", "sheet_id": "A1",
                    "measure_role": "floor_area",
                    "verts_norm": [[0.1, 0.1], [0.4, 0.1], [0.4, 0.3], [0.1, 0.3]],
                    "computed": {"area_sf": 300}}],
    }


def _resolve(rec, root, create=False):
    return takeoff_capture._resolve_job_dir(rec, str(root), create=create)


def test_fuzzy_gc_match_and_job_create(proj):
    # "Northside Builders" must find the real folder "Northside Builders Inc" despite decoy
    # job folders that share the generic token "apartments".
    make, root = proj
    nb = root / "Northside Builders Inc"
    nb.mkdir()
    (nb / "Oak Ridge apartments").mkdir()
    (nb / "Riverbend Apartments Springfield ST").mkdir()
    rec = make()
    rel, reason = _resolve(rec, root, create=True)
    assert rel == "Northside Builders Inc/Maple Apartments"
    assert reason == "resolved"
    assert (nb / "Maple Apartments").is_dir()


def test_job_matches_existing_folder(proj):
    make, root = proj
    nb = root / "Northside Builders Inc"
    nb.mkdir()
    (nb / "Maple Apartments Springfield ST").mkdir()
    (nb / "cedar crossing apartments").mkdir()
    rel, _ = _resolve(make(), root)
    assert rel == "Northside Builders Inc/Maple Apartments Springfield ST"


def test_ambiguous_gc_skips(proj):
    # gc "granite/summitview" plausibly means either real folder — never guess.
    make, root = proj
    (root / "Granite Construction Group").mkdir()
    (root / "Summitview Commercial Develpment").mkdir()
    rel, reason = _resolve(make(name="Lakeside Animal Hospital", gc="granite/summitview"),
                           root, create=True)
    assert rel is None
    assert "ambiguous" in reason
    assert len(list(root.iterdir())) == 2  # nothing created


def test_no_gc_skips(proj):
    make, root = proj
    for gc in ("", "null", "None", "TBD"):
        rel, reason = _resolve(make(gc=gc), root, create=True)
        assert rel is None
        assert reason == "no gc on project"


def test_creates_gc_and_job_when_no_match(proj):
    make, root = proj
    rel, reason = _resolve(make(name="Elm Street Village", gc="Elmwood Construction"),
                           root, create=True)
    assert rel == "Elmwood Construction/Elm Street Village"
    assert (root / "Elmwood Construction" / "Elm Street Village").is_dir()


def test_exact_beats_ambiguity(proj):
    # Three "Harbor Construction*" folders qualify, but one is token-identical.
    make, root = proj
    for d in ("Harbor Construction", "Harbor Construction Solutions",
              "Harbor Construction Solutions,Inc"):
        (root / d).mkdir()
    rel, _ = _resolve(make(name="Depot", gc="Harbor Construction"), root, create=True)
    assert rel == "Harbor Construction/Depot"


def test_explicit_pin_wins_and_sanitizes_nothing(proj):
    make, root = proj
    rec = make(gc="granite/summitview",
               job_folder="Granite Construction Group/Lakeside Animal hospital Springfield ST")
    rel, reason = _resolve(rec, root, create=True)
    assert rel == "Granite Construction Group/Lakeside Animal hospital Springfield ST"
    assert reason == "explicit"
    assert (root / rel).is_dir()


def test_invalid_pin_rejected(proj):
    make, root = proj
    rel, reason = _resolve(make(job_folder="../outside"), root, create=True)
    assert rel is None and reason == "job_folder invalid"


def test_capture_writes_job_mirror(proj):
    make, root = proj
    (root / "Northside Builders Inc").mkdir()
    make()
    n = takeoff_capture.capture("p1", object(), _ann(), commit_seq=1)
    assert n == 1
    dst = root / "Northside Builders Inc" / "Maple Apartments" / "OpenTakeoff Capture"
    rows = [json.loads(l) for l in (dst / "takeoff_labels.jsonl").read_text().splitlines()]
    assert rows[0]["finish_tag"] == "LVT-1"
    meta = json.loads((dst / "project.json").read_text())
    assert meta == {"id": "p1", "name": "Maple Apartments", "gc": "Northside Builders"}


def test_unresolved_capture_still_succeeds(proj):
    make, root = proj
    make(gc="")  # nowhere to file it — capture itself must be unaffected
    assert takeoff_capture.capture("p1", object(), _ann(), commit_seq=1) == 1
    assert list(root.iterdir()) == []


def test_summary_reports_job_mirror(proj):
    make, root = proj
    (root / "Northside Builders Inc").mkdir()
    make()
    takeoff_capture.capture("p1", object(), _ann(), commit_seq=1)
    s = takeoff_capture.summary("p1")
    assert s["job_mirror"] == {"path": "Northside Builders Inc/Maple Apartments",
                               "status": "resolved", "root": str(root)}


def test_wedged_share_cannot_stall_capture(proj, monkeypatch):
    # The 2026-07-13 outage: a share path that hangs at the kernel (dataless
    # OneDrive open() during a fileproviderd stall) froze the event loop for
    # hours. A wedged share may now cost capture at most the mirror timeout.
    make, root = proj
    (root / "Northside Builders Inc").mkdir()
    make()
    gate = threading.Event()
    monkeypatch.setattr(takeoff_capture, "_mirror_job_unbounded", lambda pid: gate.wait())
    monkeypatch.setenv("SPLINE_MIRROR_TIMEOUT_S", "0.2")
    t0 = time.monotonic()
    n = takeoff_capture.capture("p1", object(), _ann(), commit_seq=1)
    assert n == 1                          # local corpus write unaffected
    assert time.monotonic() - t0 < 5       # returned at the cap, not wedged
    assert not (root / "Northside Builders Inc" / "Maple Apartments").exists()
    gate.set()                             # unwedge; stranded thread frees its slot


def test_strand_budget_skips_and_self_heals(proj, monkeypatch):
    # With every strand slot held by a wedged thread, further mirror attempts
    # skip instantly instead of queueing more threads; when the share recovers
    # the slots come back on their own.
    make, root = proj
    make()
    gate = threading.Event()
    monkeypatch.setattr(takeoff_capture, "_mirror_job_unbounded", lambda pid: gate.wait())
    monkeypatch.setenv("SPLINE_MIRROR_TIMEOUT_S", "0.05")
    for seq in range(1, 4):                # strand all 3 budget slots
        takeoff_capture.capture("p1", object(), _ann(), commit_seq=seq)
    assert not takeoff_capture._SHARE_STRANDS.acquire(blocking=False)
    t0 = time.monotonic()
    takeoff_capture.capture("p1", object(), _ann(), commit_seq=4)
    assert time.monotonic() - t0 < 1       # skipped outright — no 4th thread
    gate.set()
    for _ in range(3):                     # share recovered → slots free again
        assert takeoff_capture._SHARE_STRANDS.acquire(timeout=2)
    for _ in range(3):
        takeoff_capture._SHARE_STRANDS.release()


def test_summary_survives_wedged_share(proj, monkeypatch):
    make, root = proj
    (root / "Northside Builders Inc").mkdir()
    make()
    takeoff_capture.capture("p1", object(), _ann(), commit_seq=1)
    gate = threading.Event()
    monkeypatch.setattr(takeoff_capture, "_resolve_job_dir",
                        lambda *a, **k: gate.wait())
    monkeypatch.setenv("SPLINE_MIRROR_TIMEOUT_S", "0.2")
    s = takeoff_capture.summary("p1")
    assert s["rows"] == 1                  # corpus counts still served
    assert s["job_mirror"] == {"path": None, "status": "share unresponsive"}
    gate.set()


def test_job_folder_endpoint(proj):
    make, root = proj
    (root / "Granite Construction Group").mkdir()
    make(gc="granite/summitview")
    client = TestClient(main.app)
    r = client.post("/api/projects/p1/job-folder",
                    json={"job_folder": "Granite Construction Group/LAH Westfield"})
    assert r.status_code == 200
    assert r.json()["status"] == "explicit"
    assert store.get_project("p1")["job_folder"] == "Granite Construction Group/LAH Westfield"
    bad = client.post("/api/projects/p1/job-folder", json={"job_folder": "a/../b"})
    assert bad.status_code == 400


# ── multi-root resolution (2026-07-24): estimators file in DIFFERENT shares ──
# One estimator files in the new share; others keep the older one. SPLINE_CAPTURE_JOB_MIRROR_ROOT
# is now os.pathsep-ordered roots: the job's filing home is wherever its folder
# ALREADY EXISTS (first match wins), and only the primary root ever creates.

def _multi(rec, roots, create=False):
    return takeoff_capture._resolve_job_dir_multi(rec, [str(r) for r in roots], create=create)


def test_multi_root_follows_the_job_to_the_old_share(tmp_path):
    new, old = tmp_path / "new-share", tmp_path / "old-share"
    (old / "Brookside Construction" / "Maple Clinic").mkdir(parents=True)
    new.mkdir()
    rec = {"name": "Maple Clinic", "gc": "Brookside Construction"}
    root, rel, reason = _multi(rec, [new, old], create=True)
    assert root == str(old) and rel == "Brookside Construction/Maple Clinic"
    assert reason == "resolved"
    # and NOTHING was created in the primary — the job lives where it lives
    assert list(new.iterdir()) == []


def test_multi_root_prefers_the_primary_when_both_match(tmp_path):
    new, old = tmp_path / "new-share", tmp_path / "old-share"
    (new / "Northside Builders" / "Maple Apartments").mkdir(parents=True)
    (old / "Northside Builders" / "Maple Apartments").mkdir(parents=True)
    rec = {"name": "Maple Apartments", "gc": "Northside Builders"}
    root, rel, _ = _multi(rec, [new, old])
    assert root == str(new), "priority order is the tiebreak, deterministically"


def test_multi_root_creates_only_in_the_primary(tmp_path):
    new, old = tmp_path / "new-share", tmp_path / "old-share"
    new.mkdir(); old.mkdir()
    rec = {"name": "R.V.C.C", "gc": "Horizon Builders"}
    root, rel, _ = _multi(rec, [new, old], create=True)
    assert root == str(new) and rel == "Horizon Builders/R.V.C.C"
    assert (new / "Horizon Builders" / "R.V.C.C").is_dir()
    assert list(old.iterdir()) == [], "the secondary share is never written by creation"


def test_multi_root_explicit_pin_finds_its_share(tmp_path):
    new, old = tmp_path / "new-share", tmp_path / "old-share"
    (old / "Sam Estimator" / "Feed Store").mkdir(parents=True)
    new.mkdir()
    rec = {"name": "whatever", "gc": "whoever", "job_folder": "Sam Estimator/Feed Store"}
    root, rel, reason = _multi(rec, [new, old])
    assert root == str(old) and rel == "Sam Estimator/Feed Store" and reason == "explicit"


def test_multi_root_missing_dirs_are_skipped_not_fatal(tmp_path):
    old = tmp_path / "old-share"
    (old / "Northside Builders" / "Maple Apartments").mkdir(parents=True)
    rec = {"name": "Maple Apartments", "gc": "Northside Builders"}
    root, rel, _ = _multi(rec, [tmp_path / "unmounted", old])
    assert root == str(old) and rel == "Northside Builders/Maple Apartments"


def test_single_root_env_keeps_historical_behavior(proj):
    # the existing fixture sets ONE root — bounded resolver output shape holds,
    # with the additive `root` key naming the share
    make, root = proj
    (root / "Northside Builders" / "Maple Apartments").mkdir(parents=True)
    rec = make()
    out = takeoff_capture.resolve_job_dir_bounded(rec)
    assert out["path"] == "Northside Builders/Maple Apartments"
    assert out["status"] == "resolved"
    assert out["root"] == str(root)
