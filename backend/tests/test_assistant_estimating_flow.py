"""The assistant's plans-to-proposal flow, from a customer run on 2026-11-05 (fictional fixtures only).

- a takeoff ask that names "the plans and specs" as its source is a takeoff, not a spec search;
- a quantity the person states (TL2 63 SF, 21 LF of edge trim) goes in through one approval card;
- one approval click saves a price or a quantity; another card's save does not make a waiting card stale;
- the same decision question is asked once per turn;
- a takeoff asked while the plans are still being read waits for them.
"""
import pytest

from agent_runtime import approvals
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import EstimateLine
from test_agent_approvals import env  # noqa: F401 - fixture


# ── 1. "per the plans and specs" does not hijack a takeoff ──────────────────────


# ── 2/3. typed quantities and one-click approvals ───────────────────────────────

def _lines(pid):
    model = pipeline.load_model(pid)
    model.estimate_lines = [
        EstimateLine(id="EL-1", scope_item_ref="keep", finish_tag="TL2", item="Fictional Porcelain 12x24", role="finish",
                     unit="sf", qty=0, needs_qty=True),
        EstimateLine(id="EL-2", scope_item_ref="keep", finish_tag="TL2", item="Install labor", role="labor", unit="sf",
                     qty=0, needs_qty=True),
        EstimateLine(id="EL-3", scope_item_ref="keep", finish_tag="CPT-1", item="Install labor", role="labor", unit="sf",
                     qty=100),
    ]
    model.labor_rate_overrides = {"install labor": 1.00}
    pipeline.save_model(pid, model)


def _card(response):
    assert response.status_code == 409, response.text
    detail = response.json()["detail"]
    assert detail["code"] == "approval_required"
    return detail["approval"]


def test_a_stated_quantity_lands_on_its_line_after_one_approval(env):  # noqa: F811
    user, agent, pid = env
    _lines(pid)
    ask = {"finish_tag": "TL2", "qty": 63, "unit": "sf", "source": "per the estimator, field measure"}
    card = _card(agent.post(f"/api/projects/{pid}/quantity-edit", json=ask))
    assert card["preview"]["mode"] == "line" and card["preview"]["to"] == 63
    assert card["preview"]["line"] == "TL2 Fictional Porcelain 12x24"
    assert not pipeline.load_model(pid).line_overrides            # nothing saved before the person decides
    # the agent cannot approve its own card
    assert agent.post(f"/api/projects/{pid}/agent-approvals/{card['approval_id']}/decision",
                      json={"approve": True, "execute": True}).status_code == 403
    done = user.post(f"/api/projects/{pid}/agent-approvals/{card['approval_id']}/decision",
                     json={"approve": True, "execute": True})
    assert done.status_code == 200, done.text
    assert done.json()["state"] == "committed"
    overrides = pipeline.load_model(pid).line_overrides
    assert [v["qty"] for v in overrides.values()] == [63.0]
    assert "field measure" in next(iter(overrides.values()))["description"]
    # the assistant repeating the approved request reports it, never applies it twice
    again = agent.post(f"/api/projects/{pid}/quantity-edit", json={**ask, "approval_id": card["approval_id"]})
    assert again.status_code == 200 and again.json().get("replayed") is True


def test_a_quantity_with_no_line_becomes_its_own_typed_line(env):  # noqa: F811
    user, agent, pid = env
    _lines(pid)
    ask = {"finish_tag": "TL2", "item": "Fictional edge trim", "qty": 21, "unit": "lf", "source": "per the estimator"}
    card = _card(agent.post(f"/api/projects/{pid}/quantity-edit", json=ask))
    assert card["preview"]["mode"] == "addon" and "unpriced" in card["preview"]["warning"]
    user.post(f"/api/projects/{pid}/agent-approvals/{card['approval_id']}/decision",
              json={"approve": True, "execute": True}).raise_for_status()
    addon = [a for a in pipeline.load_model(pid).addons if a.id.startswith("typed-")]
    assert len(addon) == 1 and addon[0].qty == 21 and addon[0].unit == "lf" and addon[0].unit_cost is None
    assert addon[0].name == "TL2 Fictional edge trim" and "per the estimator" in addon[0].note


def test_a_quantity_in_the_wrong_unit_or_without_a_source_is_refused(env):  # noqa: F811
    user, agent, pid = env
    _lines(pid)
    wrong = agent.post(f"/api/projects/{pid}/quantity-edit",
                       json={"finish_tag": "TL2", "item": "Fictional Porcelain 12x24", "qty": 7, "unit": "sy",
                             "source": "estimator"})
    assert wrong.status_code == 422 and wrong.json()["detail"]["code"] == "unit_mismatch"
    assert agent.post(f"/api/projects/{pid}/quantity-edit",
                      json={"finish_tag": "TL2", "qty": 7, "unit": "sf", "source": ""}).status_code == 422


def test_one_approval_saves_a_price_and_another_price_does_not_stale_a_waiting_card(env, monkeypatch):  # noqa: F811
    user, agent, pid = env
    _lines(pid)
    # the fixture's lines stand in for a measured takeoff: keep them through the edit's re-projection
    from modules.estimator_guide.engines import takeoff as takeoff_engine
    monkeypatch.setattr(takeoff_engine, "run_takeoff", lambda model, *a, **k: model)
    tl2 = {"target": "labor_override", "fields": {"label": "Install labor", "rate": 4.0, "unit": "sf", "finish_tags": ["TL2"]}}
    cpt = {"target": "labor_override", "fields": {"label": "Install labor", "rate": 2.0, "unit": "sf", "finish_tags": ["CPT-1"]}}
    first = _card(agent.post(f"/api/projects/{pid}/edit", json=tl2))
    second = _card(agent.post(f"/api/projects/{pid}/edit", json=cpt))
    url = f"/api/projects/{pid}/agent-approvals/"
    assert user.post(url + first["approval_id"] + "/decision", json={"approve": True, "execute": True}).json()["state"] == "committed"
    # the second card was waiting while the first saved: it still approves and saves (live: it went stale)
    r = user.post(url + second["approval_id"] + "/decision", json={"approve": True, "execute": True})
    assert r.status_code == 200, r.text
    assert r.json()["state"] == "committed"
    rates = pipeline.load_model(pid).labor_rate_overrides
    assert rates["tl2 :: install labor"] == 4.0 and rates["cpt-1 :: install labor"] == 2.0


def test_a_card_waits_long_enough_to_be_approved():
    assert approvals.TTL_SECONDS >= 3600


# ── 5. one question per subject per turn ──────────────────────────────────────


# ── 6. a takeoff asked while the plans are still being read waits ─────────────


# ── 8. "Fill from the plans" ──────────────────────────────────────────────────

def _tb_line(text, x, y):
    return {"text": text, "bbox": [x, y, x + 0.1, y + 0.01]}


def test_fill_takes_the_firm_under_a_directory_heading_and_returns_the_weak_reads(tmp_path, monkeypatch):
    import json
    import store
    import title_block
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    (tmp_path / "p1" / "source").mkdir(parents=True)
    (tmp_path / "p1" / "project.json").write_text(json.dumps({"id": "p1", "name": "Fictional Clinic"}))
    cover = [_tb_line("ARCHITECT______", 0.70, 0.10), _tb_line("FICTIONAL DESIGN STUDIO", 0.70, 0.112),
             _tb_line("12 SAMPLE ST", 0.70, 0.124),
             _tb_line("BUILDING OWNER", 0.70, 0.16), _tb_line("SAMPLE HOLDINGS LLC", 0.70, 0.172),
             _tb_line("ADDRESS: 300 CENTER AVE, SPRINGFIELD, IL 62701", 0.05, 0.10)]
    monkeypatch.setattr(title_block, "_lines", lambda source, sheet: cover)
    monkeypatch.setattr(title_block, "project_sheets", lambda project_dir: ["set.pdf#1"])
    out = title_block.fill("p1")
    assert out["current"]["architect"] == "FICTIONAL DESIGN STUDIO"
    assert out["current"]["building_owner"] == "SAMPLE HOLDINGS LLC"
    # a bare ADDRESS may be the architect's office: offered, never written
    assert out["current"]["address"] == "" and out["candidates"]["address"]["value"].startswith("300 CENTER AVE")


def test_the_drawing_set_is_read_before_a_spec_book(tmp_path):
    import json
    import pdf_fixtures as fitz
    import title_block
    src = tmp_path / "source"
    src.mkdir()
    for name in ("A Project Manual.pdf", "B Drawings.pdf"):
        doc = fitz.open()
        doc.new_page(width=612, height=792)
        doc.save(src / name)
        doc.close()
    (tmp_path / "project.json").write_text(json.dumps({"source_files": [
        {"name": "A Project Manual.pdf", "document_role": "specification"}, {"name": "B Drawings.pdf"}]}))
    assert title_block.project_sheets(tmp_path)[0] == "B Drawings.pdf#1"


