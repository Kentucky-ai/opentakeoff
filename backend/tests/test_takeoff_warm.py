"""Once a set is indexed only the cover sheet is read in the background; takeoffs run when someone asks for them."""
import takeoff_warm


def test_index_ready_queues_one_background_warm_up_per_project(monkeypatch):
    ran = []
    monkeypatch.setenv("OTP_TAKEOFF_WARM", "1")
    monkeypatch.setattr(takeoff_warm, "_job", lambda pid: ran.append(pid) or takeoff_warm._QUEUED.discard(pid))
    class Inline:
        def submit(self, fn, *args):
            fn(*args)
    monkeypatch.setattr(takeoff_warm, "_POOL", Inline())
    assert takeoff_warm.on_index_ready("proj-a")
    assert ran == ["proj-a"]
    assert not takeoff_warm.on_index_ready("../escape")
    monkeypatch.setenv("OTP_TAKEOFF_WARM", "0")
    assert not takeoff_warm.on_index_ready("proj-a") and ran == ["proj-a"]


def test_the_warm_up_reads_the_cover_and_runs_no_takeoff(monkeypatch):
    """Live 2026-10-27, Office Building A161A: an electrical read after indexing stalled the person's floor takeoff."""
    ran = []
    monkeypatch.setattr(takeoff_warm.store, "get_project", lambda pid: {"id": pid})
    monkeypatch.setattr(takeoff_warm, "_project_info", lambda pid: ran.append("project_info") or {"state": "kept"})
    takeoff_warm._job("proj-a")
    assert ran == ["project_info"]
    assert not hasattr(takeoff_warm, "electrical") and not hasattr(takeoff_warm, "_doors_windows")
