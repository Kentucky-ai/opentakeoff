"""A refusal for money from the floor model's route is the paid-feature lock whatever HTTP status it comes with (the gap
hvac_model._raise had, fixed there 2026-12-15): a 409 / 429 / 400 carrying payment_required, card_required or spend_limit
passed through floor_model._raise as a plain error, and the Floors card's look at the sheet turned it into "Ready to find
rooms on this sheet" with the refusal's words under it."""
import httpx
import pdf_fixtures as fitz
import pytest
from fastapi.testclient import TestClient

import floor_model
import kentucky_ai
import main
from test_agent_shapes import ws  # noqa: F401 — ws is a fixture
from test_floor_model import _hosted

SHEET = "plan.pdf#16"
CV = "/api/projects/p1/floor-model/cv"
_real_status = floor_model.status


def _pdf(root):
    source = root / "p1" / "source"
    source.mkdir(exist_ok=True)
    doc = fitz.open()
    for _ in range(16):
        doc.new_page(width=200, height=300)
    doc.save(source / "plan.pdf")
    doc.close()
    return source / "plan.pdf"


@pytest.mark.parametrize("status, code", [(409, "payment_required"), (429, "spend_limit"), (400, "card_required")])
def test_a_refusal_for_money_in_another_status_is_the_lock(ws, monkeypatch, status, code):  # noqa: F811
    _, root = ws
    _hosted(monkeypatch)
    kentucky_ai.clear_refusals()
    body = {"error": {"code": code, "message": "Add a card first to run this model."}}
    monkeypatch.setattr(floor_model, "_send", lambda transport, method, path, **kw: httpx.Response(status, json=body))
    # the run itself
    with pytest.raises(kentucky_ai.PaidFeatureLocked):
        floor_model.start(_pdf(root), 15, 10.0)
    kentucky_ai.clear_refusals()
    # the card's look at the sheet: a job to look at, whose status check is refused for the card
    with main.project_write_lock("p1"), main._ANN_LOCK:
        ann = main._read_annotations("p1")
        floor_model.remember(ann, "sh_money", SHEET, "someone", {})
        main._write_annotations("p1", ann, server_state=True)
    client = TestClient(main.app)          # a signed-in person: the card's own route
    r = client.get(CV, params={"sheet_id": SHEET})
    assert r.status_code == 402, r.text
    d = r.json()["detail"]
    assert d["code"] == "paid_feature_locked" and d["feature"] == "hosted_models" and d["reason"] == code
    assert d["message"] == "Add a card first to run this model."
    kentucky_ai.clear_refusals()


def test_a_busy_model_without_a_money_code_stays_an_error_to_retry(monkeypatch):
    _hosted(monkeypatch)
    monkeypatch.setattr(floor_model, "_send",
                        lambda transport, method, path, **kw: httpx.Response(429, json={"error": {"message": "busy"}}))
    with pytest.raises(floor_model.FloorModelError):
        _real_status("sh_1")
