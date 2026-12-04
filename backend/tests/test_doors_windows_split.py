"""Doors and Windows are two trades (review 2026-12-03: "they should be different in app, especially if they have a model
dedicated to each"). The catalog offers Doors and Windows, not the combined trade; saved "doors and windows" still
resolves; a Doors takeoff reads doors only and books Doors conditions, a Windows takeoff the same for windows."""
import trade_catalog
from procedures import trades as trade_specs
from procedures.trades import doors_windows as dw


def test_the_catalog_offers_doors_and_windows_not_the_combined_trade():
    offered = {t["id"]: t for t in trade_catalog.as_dicts()}
    assert offered["doors"]["label"] == "Doors" and offered["windows"]["label"] == "Windows"
    assert "doors and windows" not in offered
    # a company or project that saved the combined trade keeps it
    assert trade_catalog.find("doors and windows").label == "Doors & windows"
    assert trade_catalog.find("doors_windows").id == "doors and windows"
    assert trade_catalog.find("door").id == "doors" and trade_catalog.find("door hardware").id == "doors"
    assert trade_catalog.find("window").id == "windows"
    assert trade_catalog.suites_for(["doors"]) == {"doors_windows"} == trade_catalog.suites_for(["windows"])


def test_each_trade_has_its_own_cost_codes():
    assert ("08 71 00", "Door hardware") in trade_catalog.COST_CODES["doors"]
    assert all("Door" not in title for _c, title in trade_catalog.COST_CODES["windows"])
    assert ("08 50 00", "Windows") in trade_catalog.COST_CODES["windows"]


def test_the_procedure_is_held_to_one_object_with_its_own_trade():
    spec = trade_specs.resolve("doors")
    assert spec.name == "doors_windows"
    assert dw.object_of("doors") == "doors" and dw.object_of("door_hardware") == "doors"
    assert dw.object_of("windows") == "windows" and dw.object_of("doors_windows") == ""
    d = dw.narrowed(spec, "doors")
    assert (d.condition_trade, d.package_trade, d.schedule_kinds) == ("doors", "doors", ("door", "hardware"))
    w = dw.narrowed(spec, "windows")
    assert (w.condition_trade, w.package_trade, w.schedule_kinds) == ("windows", "windows", ("window",))
    # conditions saved under the combined trade still count as the narrowed trade's own
    assert "doors_windows" in d.also_trades and "doors_windows" in w.also_trades
    assert dw.narrowed(spec, "") is spec


def test_a_doors_run_and_a_windows_run_are_different_runs():
    from procedures import engine
    spec = trade_specs.resolve("doors_windows")
    assert engine._key("p", dw.narrowed(spec, "doors"), ["a#1"]) != engine._key("p", dw.narrowed(spec, "windows"), ["a#1"])


def test_the_engine_narrows_a_doors_trade_to_doors(monkeypatch):
    """engine.run("doors") runs the procedure with object doors and the Doors trade (the run itself is stubbed)."""
    from procedures import engine
    seen = {}

    class Stop(Exception):
        pass

    def fake_run_init(self, project_id, spec, platform, options, sheets):
        seen.update(spec=spec, options=options)
        raise Stop()

    monkeypatch.setattr(engine.Run, "__init__", fake_run_init)
    for trade, obj in (("doors", "doors"), ("Windows", "windows"), ("doors_windows", None)):
        seen.clear()
        try:
            engine.run("p", trade, ["a#1"], None, {"platform": object()})
        except Stop:
            pass
        assert seen["options"].get("object") == obj, trade
        assert seen["spec"].condition_trade == (obj or "doors_windows"), trade
