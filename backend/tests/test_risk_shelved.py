"""Risk engine shelf — config.RISK_ENGINE outranks everything.

The risk engine is shelved until it is properly built out. The shelf is ONE
switch, deliberately not a per-project toggle: no stored ai_settings.risk on any live
project may re-arm the spend, and final-parse's forced {"risk": True} must be inert.
Un-shelving is SPLINE_RISK_ENGINE=1 — at which point the old behavior returns whole.
"""
from unittest.mock import patch

import config
import jobs
import store
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import WorksheetModel


def test_shelf_defaults_off():
    assert config.RISK_ENGINE is False


def _derive(monkeypatch, tmp_path, ai):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    rec = store.create_project("P")
    model = WorksheetModel(project_id=rec["id"])
    with patch("modules.estimator_guide.engines.risk.run_risk") as run_risk, \
         patch("modules.estimator_guide.engines.compliance.run_compliance") as run_comp:
        jobs._derive_and_project(rec["id"], model, rec, decisions=[], ai=ai)
    return run_risk, run_comp


def test_shelved_engine_never_runs_even_when_forced(monkeypatch, tmp_path):
    # ai={"risk": True} is exactly what final-parse forces — the shelf must win
    monkeypatch.setattr(config, "RISK_ENGINE", False)
    run_risk, run_comp = _derive(monkeypatch, tmp_path, ai={"risk": True})
    run_risk.assert_not_called()
    run_comp.assert_called_once()          # compliance is NOT shelved — it stays


def test_the_risk_step_is_gone_even_with_the_old_flag_on(monkeypatch, tmp_path):
    # owner 2026-10-27: "drop this completely ... we never do this": no flag brings the moisture step back
    monkeypatch.setattr(config, "RISK_ENGINE", True)
    run_risk, _ = _derive(monkeypatch, tmp_path, ai={"risk": True})
    run_risk.assert_not_called()


def test_reassess_respects_the_shelf(monkeypatch, tmp_path):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(config, "RISK_ENGINE", False)
    rec = store.create_project("P")
    pipeline.save_model(rec["id"], WorksheetModel(project_id=rec["id"]))
    with patch("modules.estimator_guide.engines.risk.run_risk") as run_risk, \
         patch("modules.estimator_guide.engines.compliance.run_compliance"), \
         patch("notify.send"):
        jobs._run_reassess(rec["id"])
    run_risk.assert_not_called()
    assert jobs.JOBS[rec["id"]]["state"] == "done"
    assert "risks" not in jobs.JOBS[rec["id"]]["message"]   # message doesn't advertise a shelved engine
