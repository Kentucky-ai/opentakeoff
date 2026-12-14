"""A person's scale confirmation that lands while an agent, a verified read or a same-scale carry is between its check and
its write is kept (#749, #755, #757); restore_held takes the project lock before _ANN_LOCK (#756)."""
import pytest
import main
from test_agent_scale_confirm import Q, E, _entry, _plan_pdf  # noqa: F401  (fixture)
from test_agent_shapes import ws  # noqa: F401  (fixture)

PERSON = {"selected_label": E, "actor": "person", "confirmed": True}


def _person_lands_first(monkeypatch, sheet):
    """The next guarded write is preceded by a person confirming ``sheet`` at 1/8" (the race window)."""
    real = main._set_sheet_scale

    def racing(project_id, sid, upp, origin, **kw):
        if kw.get("only_if") is not None:
            real(project_id, sheet, 1 / 18, dict(PERSON))
        return real(project_id, sid, upp, origin, **kw)
    monkeypatch.setattr(main, "_set_sheet_scale", racing)


def test_749_agent_confirm_keeps_a_person_confirmation_made_meanwhile(ws, monkeypatch):  # noqa: F811
    _client, root = ws
    _person_lands_first(monkeypatch, "plan.pdf#3")
    out = main._agent_confirm_scale("p1", "plan.pdf#3", Q, 1 / 36, {}, source="seen_printed")
    assert out["kept"] is True and out["confirmed_by"] == "person"
    e = _entry(root, "plan.pdf#3")
    assert e["units_per_px"] == 1 / 18 and e["scale_origin"]["actor"] == "person"


def test_755_verified_scale_keeps_a_person_confirmation_made_meanwhile(ws, monkeypatch):  # noqa: F811
    _client, root = ws
    _person_lands_first(monkeypatch, "plan.pdf#4")
    out = main.set_verified_scale("p1", "plan.pdf#4", {"label": Q, "verified": True, "source": "plan_scale"})
    assert out is None
    e = _entry(root, "plan.pdf#4")
    assert e["units_per_px"] == 1 / 18 and e["scale_origin"]["actor"] == "person"


def test_757_same_scale_carry_skips_a_sibling_confirmed_during_the_scan(ws, monkeypatch):  # noqa: F811
    _client, root = ws
    import floor_auto
    started = []
    monkeypatch.setattr(floor_auto, "on_scale_confirmed", lambda pid, sheets: started.append(list(sheets)))
    monkeypatch.setattr(main, "_same_scale_sheets", lambda pid, sid, label: ["plan.pdf#5", "plan.pdf#6"])
    _person_lands_first(monkeypatch, "plan.pdf#5")
    done = main._confirm_same_scale("p1", [("plan.pdf#2", Q, 1 / 36, {"actor": "person", "confirmed": True})])
    assert done == ["plan.pdf#6"] and started == [["plan.pdf#6"]]
    assert _entry(root, "plan.pdf#5")["units_per_px"] == 1 / 18
    assert _entry(root, "plan.pdf#6")["units_per_px"] == 1 / 36


def test_agent_unconfirmed_scale_keeps_a_person_confirmation_made_meanwhile(ws, monkeypatch):  # noqa: F811
    client, root = ws
    from test_agent_shapes import HDR
    _person_lands_first(monkeypatch, "plan.pdf#8")
    r = client.post("/api/projects/p1/canvas/agent-scale", json={"sheet_id": "plan.pdf#8", "label": Q}, headers=HDR)
    assert r.status_code == 200, r.text
    assert r.json()["kept"] is True
    e = _entry(root, "plan.pdf#8")
    assert e["units_per_px"] == 1 / 18 and e["scale_origin"]["actor"] == "person"


def test_unguarded_path_still_writes(ws):  # noqa: F811
    _client, root = ws
    out = main._agent_confirm_scale("p1", "plan.pdf#7", Q, 1 / 36, {}, source="seen_printed")
    assert out["confirmed_by"] == "agent" and _entry(root, "plan.pdf#7")["units_per_px"] == 1 / 36


def test_756_restore_held_takes_the_project_lock_before_ann_lock(ws, monkeypatch):  # noqa: F811
    import oss_import
    order = []
    real_pwl = main.project_write_lock

    class Spy:
        def __init__(self, name, inner):
            self.name, self.inner = name, inner

        def __enter__(self):
            order.append(self.name)
            return self.inner.__enter__()

        def __exit__(self, *a):
            return self.inner.__exit__(*a)
    monkeypatch.setattr(main, "project_write_lock", lambda pid: Spy("project", real_pwl(pid)))
    monkeypatch.setattr(main, "_ANN_LOCK", Spy("ann", main._ANN_LOCK))
    monkeypatch.setattr(oss_import, "read_extras", lambda pid: {"held": {"shapes": [{"id": "x", "sheet_id": "plan.pdf#1"}]}})
    monkeypatch.setattr(oss_import, "write_extras", lambda *a, **k: None, raising=False)
    try:
        oss_import.restore_held("p1", {})
    except Exception:  # noqa: BLE001 - only the lock order is under test
        pass
    assert order and order[0] == "project", order


def test_first_page_reports_the_protected_scale_even_with_a_stale_alias(monkeypatch):
    sheets = [{"sheet_id": "plan.pdf", "units_per_px": 1 / 36, "scale_origin": {"confirmed": False}},
              {"sheet_id": "plan.pdf#1", "units_per_px": 1 / 18, "scale_origin": dict(PERSON)}]
    monkeypatch.setattr(main, "_read_annotations", lambda pid: {"sheets": sheets})
    monkeypatch.setattr(main, "_write_annotations", lambda *_: pytest.fail("protected sheet was written"))
    out = main._agent_confirm_scale("p1", "plan.pdf#1", Q, 1 / 36, {})
    assert out["kept"] and out["units_per_px"] == 1 / 18
