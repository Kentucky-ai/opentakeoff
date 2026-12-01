"""The hosted Plan Indexer's own progress reaches the app while it reads the set (platform e2e 2026-11-24: the app said
"Reading sheets · 0 of 39 pages read" for the whole half hour the job ran, though the platform reported each step)."""
import json

import kentucky_ai
import plan_index
import plan_indexer_client as pic


class _R:
    def __init__(self, status, body):
        self.status_code, self._body = status, body

    def json(self):
        return self._body


def test_job_progress_reads_the_platforms_steps():
    assert pic.job_progress({"progress": {"stage": "drawings", "done": 21, "total": 26}}) == {"done": 21, "total": 26, "step": "drawings"}
    assert pic.job_progress({"progress": {"stage": "staging"}}) == {"done": 0, "total": 0, "step": "staging"}
    assert pic.job_progress({"progress": {"done": 30, "total": 26}})["done"] == 26
    assert pic.job_progress({"progress": None}) is None
    assert pic.job_progress({"progress": {"done": "x", "total": 2}}) is None
    assert pic.job_progress({"progress": {"stage": "<b>x</b>!", "done": 1, "total": 2}})["step"] == "bxb"


def test_each_poll_saves_the_jobs_progress_in_the_index_state(monkeypatch, tmp_path):
    answers = iter([_R(200, {"state": "running", "progress": {"stage": "drawings", "done": 3, "total": 26}}),
                    _R(200, {"state": "running", "progress": {"stage": "drawings", "done": 21, "total": 26}}),
                    _R(200, {"state": "done", "progress": {"stage": "drawings", "done": 26, "total": 26}}),
                    _R(200, {"schema": pic.RESULT_SCHEMA})])
    seen = []
    monkeypatch.setattr(kentucky_ai, "call", lambda *a, **k: next(answers))
    monkeypatch.setattr(pic.time, "sleep", lambda s: None)
    real_save = plan_index._save_state
    monkeypatch.setattr(plan_index, "_save_state", lambda d, st: (seen.append(dict(st["progress"])), real_save(d, st)))
    (tmp_path / "project.json").write_text("{}")
    st = {"progress": {"stage": "indexer", "done": 0, "total": 0}}
    body = pic._run_job(tmp_path, "auto", [], {}, "ix_1", 60, lambda: "ix_2", on_progress=pic._progress_saver(tmp_path, {"st": st}))
    assert body == {"schema": pic.RESULT_SCHEMA}
    assert seen == [{"stage": "indexer", "done": 3, "total": 26, "step": "drawings"},
                    {"stage": "indexer", "done": 21, "total": 26, "step": "drawings"}]   # a finished job's count is not shown
    saved = json.loads(plan_index._state_path(tmp_path).read_text())
    assert saved["progress"] == {"stage": "indexer", "done": 21, "total": 26, "step": "drawings"}


def test_no_state_to_write_to_polls_as_before(monkeypatch):
    answers = iter([_R(200, {"state": "running", "progress": {"done": 1, "total": 2}}), _R(200, {"state": "running"})])
    monkeypatch.setattr(kentucky_ai, "call", lambda *a, **k: next(answers))
    monkeypatch.setattr(pic.time, "sleep", lambda s: None)
    assert pic._progress_saver("/nowhere", None) is None
    assert pic._wait_result("ix_1", 0, None) is None
