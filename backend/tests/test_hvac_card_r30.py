"""The HVAC card's words agree with what Add to sheet puts on the estimate (live test 2026-12-15, item 10). Fictional data."""
import hvac_model_api


def _item(label, **kw):
    return {"label": label, "attrs": {}, **kw}


def test_the_card_carries_the_flex_length_when_the_audit_has_none():
    """The card read "416 ft of duct" while the estimate carried 450 LF: the 34 ft of flex was on the estimate only."""
    result = {"items": [_item("supply_duct", length_ft=416.0), _item("flex_duct", length_ft=20.0), _item("flex_duct", length_ft=14.0)],
              "audit": {"total_duct_lf": 416.0}}
    got = hvac_model_api._summary(result)
    assert got["duct_lf"] == 416.0 and got["flex_lf"] == 34.0
    # the model's own flex total wins when it sends one
    assert hvac_model_api._summary({**result, "audit": {"total_duct_lf": 416.0, "total_flex_lf": 33.5}})["flex_lf"] == 33.5
    # no flex at all: nothing to say
    assert hvac_model_api._summary({"items": [_item("supply_duct", length_ft=10.0)], "audit": {}})["flex_lf"] is None


from test_agent_shapes import ws  # noqa: E402,F401 — the env fixture's workspace
from test_hvac_model import BASE, RESULT, SHEET, env  # noqa: E402,F401


def test_the_card_counts_what_add_to_sheet_places_and_the_toast_says_the_same(env):  # noqa: F811
    """Item 10b: the card printed the model's own totals (34 grilles, 72 fittings) while the add placed 3 grilles and 1
    fitting, and its toast counted every shape as "items": the two never matched. Both now count the same rows by kind."""
    client, root, calls = env
    client.post(BASE + "/start", json={"sheet_id": SHEET})
    calls["status"]["hv_1"] = {**RESULT}
    st = client.get(BASE, params={"sheet_id": SHEET}).json()
    assert st["items_by_kind"] == {"runs": 6, "grilles": 3, "equipment": 1, "fittings": 1, "accessories": 1, "total": 12}
    out = client.post(BASE + "/propose", json={"sheet_id": SHEET}).json()
    assert out["proposed_count"] == 12 and out["by_kind"] == st["items_by_kind"]
    again = client.post(BASE + "/propose", json={"sheet_id": SHEET}).json()        # nothing new: nothing counted
    assert again["by_kind"]["total"] == 0


TAB = "3f2c1a9e-0b7d-4c55-9a51-2f1d6c0e8b11"


def test_the_add_s_server_writes_carry_the_tab_that_asked_for_them(env):  # noqa: F811
    """Item 10d: the add writes the sheet on the server in batches for the person who pressed it; the canvas's next save drew
    a 409 and said "Synced the latest changes from another session" with one session open. Every rev the add makes is
    stamped with the asking tab's session, and the canvas reads them beside the document (X-OTP-Writers)."""
    import writer_sessions
    client, root, calls = env
    client.post(BASE + "/start", json={"sheet_id": SHEET})
    calls["status"]["hv_1"] = {**RESULT}
    client.get(BASE, params={"sheet_id": SHEET})
    before = client.get("/api/projects/p1/canvas/annotations").json()["rev"]
    assert client.post(BASE + "/propose", json={"sheet_id": SHEET}, headers={"X-OTP-Session-Id": TAB}).json()["proposed_count"] == 12
    got = client.get("/api/projects/p1/canvas/annotations")
    after = got.json()["rev"]
    pairs = dict(p.split(":", 1) for p in got.headers["X-OTP-Writers"].split(","))
    assert after > before + 1, "the add wrote more than once"
    assert all(pairs.get(str(rev)) == TAB for rev in range(before + 1, after + 1)), pairs
    # a write from no tab (or a header that is not a session id) is nobody's own
    client.post(BASE + "/propose", json={"sheet_id": SHEET}, headers={"X-OTP-Session-Id": "not-a-uuid"})
    assert writer_sessions.session_of("not-a-uuid") == "" and writer_sessions.session_of(TAB) == TAB


def test_the_add_says_its_real_totals_of_takeoffs_and_conditions(env):  # noqa: F811
    """Item 10c: the toast after Add to sheet read "52 takeoffs · 5 new conditions" (the canvas's notice of the first batch it
    saw) for an add of 228 takeoffs under 21 conditions. The add's answer carries its own totals for its toast."""
    client, root, calls = env
    client.post(BASE + "/start", json={"sheet_id": SHEET})
    calls["status"]["hv_1"] = {**RESULT}
    client.get(BASE, params={"sheet_id": SHEET})
    out = client.post(BASE + "/propose", json={"sheet_id": SHEET}).json()
    assert out["proposed_count"] == sum(out["by_condition"].values()) == 12
    assert out["conditions_count"] == len(out["by_condition"]) and out["new_conditions_count"] == out["conditions_count"]
    again = client.post(BASE + "/propose", json={"sheet_id": SHEET}).json()
    assert again["new_conditions_count"] == 0, "the conditions are there already: none new"


def test_run_again_on_the_same_sheet_and_scale_says_it_reused_the_run(env, monkeypatch):  # noqa: F811
    """Item 10e: Run again did nothing visible: the platform answers a repeat of the same page at the same scale with the
    run it already made (deduplicated, not charged). The start's answer says so, for the card to say it."""
    import hvac_model
    client, root, calls = env
    monkeypatch.setattr(hvac_model, "start", lambda *a, **k: {**RESULT, "id": "hv_1", "status": "done",
                                                              "deduplicated": True, "charged_usd": 0.0})
    got = client.post(BASE + "/start", json={"sheet_id": SHEET}).json()
    assert got["state"] == "done" and got["reused"] is True
    monkeypatch.setattr(hvac_model, "start", lambda *a, **k: {**RESULT, "id": "hv_2", "status": "done",
                                                              "deduplicated": False, "charged_usd": 1.0})
    assert client.post(BASE + "/start", json={"sheet_id": SHEET}).json()["reused"] is False


def test_a_finished_sheet_says_what_the_platform_billed(env):  # noqa: F811
    """Item 10f: the card never said a free sheet was used or what the next costs. The done answer carries the job's charge
    (charged_usd from the platform: 0 for a free sheet); the card words it from the listed price and the free sheets left."""
    client, root, calls = env
    client.post(BASE + "/start", json={"sheet_id": SHEET})
    calls["status"]["hv_1"] = {**RESULT, "charged_usd": 0.0}
    assert client.get(BASE, params={"sheet_id": SHEET}).json()["charged_usd"] == 0.0
    calls["status"].clear()                                  # kept: read from the job record from now on
    assert client.get(BASE, params={"sheet_id": SHEET}).json()["charged_usd"] == 0.0


def test_the_card_and_the_add_count_the_same_items_to_check(env):  # noqa: F811
    """Retest 2026-12-16 (B3): the card said "15 to check" while the Add to sheet toast said "18". The card counted the
    model's own n_review; the add counts the rows it places marked to check (low confidence and unsized runs too)."""
    client, root, calls = env
    client.post(BASE + "/start", json={"sheet_id": SHEET})
    calls["status"]["hv_1"] = {**RESULT, "n_review": 1}
    st = client.get(BASE, params={"sheet_id": SHEET}).json()
    out = client.post(BASE + "/propose", json={"sheet_id": SHEET}).json()
    assert out["review_count"] > 1
    assert st["review_count"] == out["review_count"], "one count on the card and in the toast"


def test_the_card_flex_is_what_the_flex_condition_carries():
    """Retest 2026-12-16 (B5): the card said "39 ft flex" (the model's printed total) while the Flex duct condition showed
    33.69 LF. The card's flex is now each flex run's shape as the sheet carries it: the traced line times the run's length
    factor when it has one, else the traced line alone (a factor outside 1.02-5 is not applied)."""
    frame = {"frame": {"width_px": 1000, "height_px": 1000}, "px_per_ft": 10.0}

    def flex(x0, length_ft):
        return _item("flex_duct", line=[[x0, 50], [x0 + 100, 50]], length_ft=length_ft)   # a 10 ft line at the model's scale

    result = {**frame, "items": [_item("supply_duct", line=[[0, 0], [500, 0]], length_ft=50.0),
                                 flex(0, 18.0),     # factor 1.8: the run carries the model's 18 ft
                                 flex(200, 60.0),   # factor 6, past 5: not applied, the shape is the 10 ft line
                                 flex(400, 10.1)],  # factor 1.01: not applied, 10 ft
              "audit": {"total_duct_lf": 50.0, "total_flex_lf": 88.1}}
    got = hvac_model_api._summary(result)
    assert got["flex_lf"] == 38.0, got["flex_lf"]


def test_the_conditions_the_cards_add_makes_are_not_the_assistants(env):  # noqa: F811
    """Retest 2026-12-16 (B2): dismissing a model card's suggestions toasted "1 condition the Assistant made has no takeoff
    left" though the Assistant was never used: the add runs under the person's agent token, which stamped the conditions it
    made created_via "assistant". The card's own conditions say they are the HVAC model's."""
    import json
    client, root, calls = env
    client.post(BASE + "/start", json={"sheet_id": SHEET})
    calls["status"]["hv_1"] = {**RESULT}
    out = client.post(BASE + "/propose", json={"sheet_id": SHEET}).json()
    assert out["new_conditions_count"] > 0
    doc = json.loads((root / "p1" / "takeoff_canvas" / "annotations.json").read_text())
    made = [c.get("created_via") for c in doc.get("conditions", [])]
    assert "assistant" not in made and made.count("hvac_model") == out["new_conditions_count"], made


def test_hvac_conditions_carry_what_the_library_prices_them_by():
    """Retest 2026-12-16 (B6): every grille, register and diffuser came in as one condition with no size, so the Library
    offered nothing for them; a damper's or a fitting's printed size was dropped from its condition. From the model's own
    answer (its sys_name and attached_size), no model change."""
    import hvac_model
    assert hvac_model.system_of({"sys_name": "SA"}) == "supply" and hvac_model.system_of({"sys_name": "EA_KEX"}) == "exhaust"
    assert hvac_model.system_of({"sys_name": "OA_MA"}) == "outside_air" and hvac_model.system_of({}) == ""
    assert hvac_model.condition_name("grille", "24x24", "supply") == "Supply diffusers & registers 24x24"
    assert hvac_model.condition_name("grille", None, "return") == "Return grilles"
    assert hvac_model.condition_name("grille", None, "") == "Grilles, registers & diffusers"
    assert hvac_model.condition_name("accessory", '8"Ø') == 'Dampers, valves & risers 8"Ø'
    assert hvac_model.condition_name("fitting", "12x10") == "Duct fittings 12x10"
    assert hvac_model.condition_name("supply_duct", '8"Ø') == 'Supply duct 8"Ø'
