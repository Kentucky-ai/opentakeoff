"""`ai_settings.parse_all_pages` — read the WHOLE plan set (the default since 2026-10-12).

Division-9 triage keeps pages by keyword and tag density. What it cannot do is know about a page
whose flooring content doesn't read like flooring: a unit matrix with no keyword header, an
enlarged bath plan, a finish note on a life-safety sheet. Those got dropped and the parse
SUCCEEDED — the takeoff was simply partial, with nothing to say so (Everett Station kept 24 of 87
pages). So a full set over 30 pages or 16 MB now comes in whole; triage runs only when the
estimator switches this off to save cost.

The flag is per PROJECT (it is a property of the documents, not of one call), read straight off
the record so it needs no new plumbing through five signatures. The large-planset confirm already
quotes the FULL page count, so the number the estimator approves is the number they spend.
"""
import json

import pytest

import config
import main
import store
from modules.estimator_guide import pipeline


@pytest.fixture
def proj(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / "p1").mkdir()

    def write(ai):
        rec = {"id": "p1", "name": "Everett"}
        if ai is not None:
            rec["ai_settings"] = ai
        (tmp_path / "p1" / "project.json").write_text(json.dumps(rec))
    write(None)
    return write


def test_whole_set_by_default_and_for_a_legacy_project(proj):
    assert pipeline._parse_all_pages("p1") is True
    proj({"parser": True})
    assert pipeline._parse_all_pages("p1") is True
    assert main._AI_DEFAULTS["parse_all_pages"] is True, "the whole set is the default"
    assert store.NEW_PROJECT_AI_SETTINGS["parse_all_pages"] is True


def test_triage_only_when_the_estimator_turns_it_off(proj):
    proj({"parser": True, "parse_all_pages": True})
    assert pipeline._parse_all_pages("p1") is True
    proj({"parser": True, "parse_all_pages": False})
    assert pipeline._parse_all_pages("p1") is False


def test_a_missing_project_or_broken_record_never_fails_a_parse(proj, tmp_path):
    """A settings read is not allowed to be the thing that breaks a parse."""
    assert pipeline._parse_all_pages("nope") is True
    (tmp_path / "p1" / "project.json").write_text("{ not json")
    assert pipeline._parse_all_pages("p1") is True   # doubt reads the whole set


def test_the_flag_survives_the_settings_merge(proj):
    """`_ai_settings` merges defaults over the record — the flag has to come back out."""
    proj({"parser": True, "parse_all_pages": True})
    rec = store.get_project("p1")
    assert main._ai_settings(rec)["parse_all_pages"] is True
    proj({"parser": True, "parse_all_pages": False})
    assert main._ai_settings(store.get_project("p1"))["parse_all_pages"] is False
    proj({"parser": True})   # never stored → the whole set
    assert main._ai_settings(store.get_project("p1"))["parse_all_pages"] is True


def test_triage_thresholds_are_unchanged(monkeypatch):
    """When an estimator does switch to triage, its trigger conditions are the ones it always had."""
    assert pipeline._TRIAGE_MIN_PAGES == 30
    assert pipeline._TRIAGE_TRIGGER_B64 == 16 * 1024 * 1024
    big = [{"b64": "x" * (17 * 1024 * 1024)}]
    assert pipeline._should_triage(big) is True          # by bytes, as before
    monkeypatch.setattr(pipeline, "_total_pages", lambda pdfs: 40)
    assert pipeline._should_triage([{"b64": "x"}]) is True   # by page count, as before
    monkeypatch.setattr(pipeline, "_total_pages", lambda pdfs: 12)
    assert pipeline._should_triage([{"b64": "x"}]) is False  # small set: never triaged
