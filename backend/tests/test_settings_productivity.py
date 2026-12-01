"""Company settings: per-install-type productivity table (scheduling only).

productivity_by_type is a nested {normalized label → units/guy/day} dict merged
per-key by update_settings — rate>0 sets, 0/blank clears, labels normalize
(lowercase, collapsed whitespace). It rides the same gitignored
company_settings.json as the scalar settings (conftest isolates WORKSPACE_DIR,
so these writes never touch a live workspace).
"""
import settings as settings_mod


def test_productivity_merges_normalizes_and_clears():
    out = settings_mod.update_settings(productivity_by_type={"  Carpet   Tile Labor ": 60})
    assert out["productivity_by_type"] == {"carpet tile labor": 60.0}
    # merge is per-key: adding a second type keeps the first
    out = settings_mod.update_settings(productivity_by_type={"Tile Labor": 125})
    assert out["productivity_by_type"] == {"carpet tile labor": 60.0, "tile labor": 125.0}
    # 0 clears one key without touching the rest
    out = settings_mod.update_settings(productivity_by_type={"carpet tile labor": 0})
    assert out["productivity_by_type"] == {"tile labor": 125.0}
    # bad values are skipped, not fatal
    out = settings_mod.update_settings(productivity_by_type={"tile labor": "not-a-number"})
    assert out["productivity_by_type"] == {"tile labor": 125.0}


def test_productivity_round_trips_and_scalars_unaffected():
    settings_mod.update_settings(productivity_by_type={"vct labor": 90}, default_crew=4)
    got = settings_mod.get_settings()
    assert got["productivity_by_type"] == {"vct labor": 90.0}
    assert got["default_crew"] == 4
    # empty by default on a fresh workspace is a dict, not None
    assert isinstance(settings_mod.DEFAULTS["productivity_by_type"], dict)
