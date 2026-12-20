"""A drawing read on a model that reads text only (live test 2026-12-14): the page showed the provider's raw
"UnsupportedCapability ... Choose a model that reads images in Settings" and a "Try again" that failed the same way, and
the sidebar has no Settings. The read is refused before it starts with plain words and the model picker's place (Library >
Account & AI); a read that still stops on it records the same words, with the code the page uses to offer the picker and no
Try again. Fictional model ids; the model list is a stub."""
import pytest
from fastapi.testclient import TestClient

import claude
import jobs
import kentucky_link
import main
from agent_runtime import provider_settings
from agent_runtime.cerebras_provider import UnsupportedCapability
from test_selected_document_reading import project  # noqa: F401
from test_agent_runs import files  # noqa: F401


@pytest.fixture
def text_only(monkeypatch):
    monkeypatch.setattr(kentucky_link, "rows", lambda: [{"id": "fictional-text-chat", "kind": "llm", "capabilities": {"vision": False}}])
    monkeypatch.setattr(claude, "hosted_enabled", lambda: True)
    monkeypatch.setattr(claude, "extract_model", lambda: "not-in-my-models")
    monkeypatch.setattr(provider_settings, "selection", lambda: {"provider": "kentucky", "model": "fictional-text-chat"})


def test_a_read_on_a_text_only_model_is_refused_before_it_starts(project, text_only, monkeypatch):  # noqa: F811
    monkeypatch.setattr(jobs, "start_parse", lambda *a, **k: pytest.fail("a read that cannot run was started"))
    r = TestClient(main.app).post(f"/api/projects/{project}/parse", json={"sheets": ["plans.pdf#2"]})
    assert r.status_code == 409, r.text
    d = r.json()["detail"]
    assert d["code"] == "needs_image_model" and d["retry"] is False and d["fix_path"] == "/library#account-ai"
    assert "UnsupportedCapability" not in d["message"] and "Settings" not in d["message"]
    assert "Account & AI" in d["message"] and "Nothing was sent or charged" in d["message"]


def test_a_model_that_reads_images_is_not_refused(project, monkeypatch):  # noqa: F811
    monkeypatch.setattr(kentucky_link, "rows", lambda: [{"id": "fictional-vision", "kind": "llm", "capabilities": {"vision": True}}])
    monkeypatch.setattr(claude, "extract_model", lambda: "fictional-vision")
    main._require_image_reader()                                          # no refusal
    monkeypatch.setattr(kentucky_link, "rows", lambda: [])               # the platform says nothing: as before, not refused
    main._require_image_reader()


def test_a_read_that_stops_on_it_says_so_plainly_with_the_picker_and_no_retry(monkeypatch):
    monkeypatch.setattr(jobs, "JOBS", {})
    monkeypatch.setattr(jobs, "_status", lambda pid: jobs.JOBS.get(pid, {"state": "idle", "message": ""}))
    raw = UnsupportedCapability("The model fictional-text-chat reads text only, and this step returned a drawing image; no model "
                                "request was sent. Choose a model that reads images in Settings, or ask for this without the image.")
    jobs.JOBS["p1"] = {"state": "error", "message": jobs._error_message(raw)}
    got = jobs.status("p1")
    assert got["code"] == "needs_image_model" and got["retry"] is False and got["fix_path"] == "/library#account-ai"
    assert "UnsupportedCapability" not in got["message"] and "Settings" not in got["message"]
    jobs.JOBS["p2"] = {"state": "error", "message": jobs._error_message(RuntimeError("disk full"))}
    assert jobs.status("p2")["message"] == "RuntimeError: disk full" and "code" not in jobs.status("p2")   # others as before
