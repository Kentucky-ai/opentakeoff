"""Featured stacks (ka_stacks.py, GET /api/marketplace/stacks, POST /api/marketplace/stacks/<key>/add): the platform's catalogue in
its published shape cleaned for display, the built-in fallback, the active mark, and the one-click add with its refusals.
Every name here is fictional."""
import ka_account
import ka_stacks
from tests.test_portal_api import client, platform, sign_in  # noqa: F401  (fixtures)

NO_PAGE = lambda row: None  # noqa: E731


def stack(key, **over):
    base = {"key": key, "name": key.title(), "featured": False, "complete": True, "all_added": False,
            "items": [{"kind": "llm", "slug": f"{key}-model", "name": "Model", "added": False},
                      {"kind": "extension", "key": "plan-indexer", "name": "Plan Indexer", "added": False,
                       "drawing_page_usd": "0.05", "spec_page_usd": "0.03", "min_job_usd": "2.00"}]}
    base.update(over)
    return base


def test_normalize_cleans_orders_and_drops_bad_rows():
    payload = {"stacks": [
        stack("b", name="<b>Beta</b>", typical_job={"usd": "4.36", "estimate": True, "label": "a typical bid package"}),
        stack("a", featured=True, badge="Recommended", also=["Fastest", ""]),
        stack("not-on-sale", complete=False),
        stack("empty", items=[]),
        stack("a", name="Duplicate"),
        stack("bad key!"), "junk", None,
    ], "billing": {"card_on_file": False, "problem": "Add a card first."}, "job": {"drawing_pages": 60, "spec_pages": 40, "label": "a typical bid package"}}
    out = ka_stacks.normalize(payload, NO_PAGE)
    assert [s["key"] for s in out["stacks"]] == ["a", "b"]          # recommended first; not-on-sale, empty, duplicate, junk dropped
    a, b = out["stacks"]
    assert a["badge"] == "Recommended" and a["also"] == ["Fastest"] and a["featured"] is True
    assert b["name"] == "Beta" and b["job_usd"] == "4.36" and b["job_estimate"] is True      # markup stripped, price kept
    assert a["items"][0] == {"id": "a-model", "kind": "model", "name": "Model", "provider": "", "origin": "", "price_label": "", "added": False}
    assert a["items"][1]["id"] == "plan-indexer" and a["items"][1]["drawing_page_usd"] == "0.05" and a["items"][1]["min_job_usd"] == "2.00"
    assert out["billing"] == {"card_on_file": False, "problem": "Add a card first."}
    assert out["job"]["drawing_pages"] == 60


def test_unlocks_follow_the_items():
    out = ka_stacks.normalize({"stacks": [stack("a")]}, NO_PAGE)["stacks"][0]
    assert out["unlocks"] == ["assistant", "schedules", "find_doors", "search"]
    team = stack("t", items=[{"kind": "extension", "key": "teams", "name": "Teams"}])
    assert ka_stacks.normalize({"stacks": [team]}, NO_PAGE)["stacks"][0]["unlocks"] == ["shared_projects"]


def test_a_stack_with_teams_is_offered_only_in_a_hosted_workspace():
    # owner 2026-12-04: Teams is kept for hosted workspaces; a stack carrying it is left out whole elsewhere
    team = stack("t", items=[{"kind": "extension", "key": "teams", "name": "Teams"}])
    stacks = ka_stacks.normalize({"stacks": [stack("a"), team]}, NO_PAGE)["stacks"]
    assert [s["key"] for s in ka_stacks.offered(stacks, hosted=False)] == ["a"]
    assert [s["key"] for s in ka_stacks.offered(stacks, hosted=True)] == ["a", "t"]


def test_the_indexer_prices_default_when_the_platform_omits_them():
    s = stack("a", items=[{"kind": "extension", "key": "plan-indexer", "name": "Plan Indexer", "drawing_page_usd": "nope"}])
    item = ka_stacks.normalize({"stacks": [s]}, NO_PAGE)["stacks"][0]["items"][0]
    assert (item["drawing_page_usd"], item["spec_page_usd"], item["min_job_usd"]) == ("0.05", "0.03", "2.00")


def test_normalize_survives_garbage():
    for bad in (None, 5, "x", {}, {"stacks": "nope"}, {"stacks": [None]}, {"stacks": [{"key": "k", "items": "x"}]}):
        out = ka_stacks.normalize(bad, NO_PAGE)
        assert out["stacks"] == [] and out["billing"] is None


def test_links_only_to_the_platform():
    from ka_account_api import _page_path
    s = stack("a", items=[{"kind": "llm", "slug": "m", "name": "M", "href": "https://evil.example/ka/x/"},
                          {"kind": "extension", "key": "e", "name": "E", "href": "/ka/extensions/e/"}])
    items = ka_stacks.normalize({"stacks": [s]}, _page_path)["stacks"][0]["items"]
    assert "path" not in items[0] and items[1]["path"] == "/ka/extensions/e/"


def test_mark_active_needs_every_item_or_the_platforms_flag():
    s = ka_stacks.normalize({"stacks": [stack("a")]}, NO_PAGE)["stacks"]
    assert ka_stacks.mark_active(s, {"plan-indexer"})[0]["active"] is False
    assert ka_stacks.mark_active(s, {"plan-indexer", "a-model"})[0]["active"] is True
    done = ka_stacks.normalize({"stacks": [stack("a", all_added=True)]}, NO_PAGE)["stacks"]
    assert ka_stacks.mark_active(done, set())[0]["active"] is True


def test_signed_out_gets_the_builtin_balanced_stack(platform, client):  # noqa: F811
    r = client.get("/api/marketplace/stacks").json()
    assert r["source"] == "builtin" and [s["key"] for s in r["stacks"]] == ["balanced"] and r["stacks"][0]["featured"] is True
    assert r["billing"] is None and r["stacks"][0]["active"] is False


def test_signed_in_gets_the_platforms_catalogue_in_its_order(platform, client):  # noqa: F811
    platform.stacks_on = True
    sign_in(client, platform)
    r = client.get("/api/marketplace/stacks").json()
    assert r["source"] == "platform" and [s["key"] for s in r["stacks"]] == ["balanced", "us-only", "capable"]
    assert r["billing"]["card_on_file"] is True and all(not s["active"] for s in r["stacks"])
    assert r["stacks"][0]["job_usd"] == "4.36"


def test_a_platform_without_the_catalogue_falls_back(platform, client):  # noqa: F811
    sign_in(client, platform)                                   # stacks_on is False: the platform answers 404
    r = client.get("/api/marketplace/stacks").json()
    assert r["source"] == "builtin" and r["stacks"]


def test_add_adds_the_whole_stack_and_the_shelf_reads_it_as_active(platform, client):  # noqa: F811
    platform.stacks_on = True
    platform.users["pat"]["can_add_paid"] = True
    sign_in(client, platform)
    r = client.post("/api/marketplace/stacks/balanced/add")
    assert r.status_code == 200, r.text
    assert r.json()["added"] == ["deepseek-v4-1-flash-1017-fast", "plan-indexer"] and r.json()["card_required"] is False
    assert platform.stack_adds == ["balanced"]
    again = client.post("/api/marketplace/stacks/balanced/add")           # idempotent
    assert again.status_code == 200
    shelf = client.get("/api/marketplace/stacks").json()["stacks"]
    assert shelf[0]["active"] is True and shelf[2]["active"] is False       # the Opus stack still needs its own model


def test_add_by_a_member_who_may_not_add_says_who_to_ask(platform, client):  # noqa: F811
    platform.stacks_on = True
    sign_in(client, platform)                                            # pat: can_add_paid False
    r = client.post("/api/marketplace/stacks/balanced/add")
    assert r.status_code == 403 and r.json()["detail"]["code"] == "not_allowed" and "Olive Owner" in r.json()["detail"]["message"]
    assert platform.stack_adds == []


def test_add_without_a_card_is_flagged_for_the_card_step(platform, client):  # noqa: F811
    platform.stacks_on = True
    platform.card_on_file = False
    platform.users["pat"]["can_add_paid"] = True
    sign_in(client, platform)
    shelf = client.get("/api/marketplace/stacks").json()
    assert shelf["billing"] == {"card_on_file": False, "problem": "Add a card on the Billing page first."}
    assert client.post("/api/marketplace/stacks/balanced/add").json()["card_required"] is True


def test_add_refusals_are_plain_words(platform, client, monkeypatch):  # noqa: F811
    platform.users["pat"]["can_add_paid"] = True
    sign_in(client, platform)
    assert client.post("/api/marketplace/stacks/balanced/add").status_code == 502           # the platform has no such endpoint yet
    assert client.post("/api/marketplace/stacks/bad%20key/add").status_code == 404
    monkeypatch.setattr(ka_account, "authorized", lambda *a, **k: (402, {"detail": "Add a card first."}))
    r = client.post("/api/marketplace/stacks/balanced/add")
    assert r.status_code == 402 and r.json()["detail"]["code"] == "card_required"
    monkeypatch.setattr(ka_account, "authorized", lambda *a, **k: (400, {"detail": "That model is not on sale."}))
    r = client.post("/api/marketplace/stacks/balanced/add")
    assert r.status_code == 400 and r.json()["detail"]["message"] == "That model is not on sale."


def test_can_add_is_read_at_the_top_and_per_stack():
    out = ka_stacks.normalize({"can_add": False, "stacks": [stack("a"), stack("b", can_add=True), stack("c", can_add=False)]}, NO_PAGE)
    assert out["can_add"] is False
    assert [s["can_add"] for s in out["stacks"]] == [None, True, False]
    assert ka_stacks.normalize({"stacks": [stack("a")]}, NO_PAGE)["can_add"] is None        # an older platform: not said


def test_the_job_breakdown_is_the_structured_parts_and_the_old_text_is_ignored():
    job = {"usd": "4.36", "estimate": True, "label": "a typical bid package", "parts": [
        {"kind": "llm", "name": "Model", "questions": 25, "usd": "0.16"},
        {"kind": "indexer", "name": "Plan Indexer", "drawing_pages": 60, "spec_pages": 40, "usd": "4.20"},
        {"what": "Model: 25 questions", "usd": "0.16"}, {"kind": "llm", "name": "No price"}, "junk"]}
    parts = ka_stacks.normalize({"stacks": [stack("a", typical_job=job)]}, NO_PAGE)["stacks"][0]["job_parts"]
    assert parts == [{"kind": "llm", "name": "Model", "usd": "0.16", "questions": 25},
                     {"kind": "indexer", "name": "Plan Indexer", "usd": "4.20", "drawing_pages": 60, "spec_pages": 40}]


def test_the_builtin_stack_uses_the_platforms_default_slugs():
    ids = [i["id"] for i in ka_stacks.normalize(ka_stacks.BUILTIN, NO_PAGE)["stacks"][0]["items"]]
    assert ids == ["deepseek-v4-1-flash-1017-fast", "plan-indexer"]      # Kentucky AI stacks.py DEFAULT_STACKS (claude/mkt-web-ui)


def test_a_member_sees_can_add_false_from_the_platform(platform, client):  # noqa: F811
    platform.stacks_on = True
    sign_in(client, platform)                                            # pat: a member
    assert client.get("/api/marketplace/stacks").json()["can_add"] is False


def test_the_pane_is_opened_without_the_platforms_own_shelf(platform, client):  # noqa: F811
    body = {"next": "/ka/", "app": "opentakeoff", "shelf": "off", "theme": "dark", "lang": "fr"}
    out = client.post("/api/portal/open", json=body).json()               # signed out: the portal's own page
    assert "app=opentakeoff" in out["url"] and "shelf=off" in out["url"]
    sign_in(client, platform)
    out = client.post("/api/portal/open", json=body).json()               # signed in: the one-time link
    assert "shelf=off" in out["url"] and "app=opentakeoff" in out["url"]
    plain = client.post("/api/portal/open", json={"next": "/ka/", "app": "opentakeoff"}).json()
    assert "shelf" not in plain["url"]                                    # only when asked
    assert client.post("/api/portal/open", json={"next": "/ka/", "shelf": "on"}).json()["url"].count("shelf") == 0


def test_billing_passes_on_the_first_set_offer_and_who_adds_the_card():
    b = ka_stacks.billing_of({"billing": {"card_on_file": False, "problem": None, "first_set_free": {"usd": "10.00", "drawing_pages": 200},
                                          "can_add": False, "owner_name": "<b>Olive</b> Owner"}})
    assert b["first_set_free"] == {"usd": "10.00", "drawing_pages": 200} and b["can_add"] is False and b["owner_name"] == "Olive Owner"
    used = ka_stacks.billing_of({"billing": {"card_on_file": True, "first_set_free": None, "can_add": True}})
    assert "first_set_free" not in used and used["can_add"] is True
    pages = ka_stacks.billing_of({"billing": {"card_on_file": False, "first_set_free": {"usd": "2.50", "drawing_pages": 50, "pages": 50}}})
    assert pages["first_set_free"] == {"usd": "2.50", "drawing_pages": 50, "pages": 50}   # the first 50 pages free (2026-12-03)
    odd = ka_stacks.billing_of({"billing": {"card_on_file": True, "first_set_free": {"usd": "free", "drawing_pages": True}}})
    assert "first_set_free" not in odd and "can_add" not in odd                 # an older platform or junk: not said


def test_a_member_asks_the_owner_once_and_is_told_it_was_sent(platform, client):  # noqa: F811
    platform.stacks_on = True
    sign_in(client, platform)                                            # pat: a member
    body = {"kind": "indexer", "what": "Riverside bid set", "pages": 84, "cost": "$4.20"}
    r = client.post("/api/marketplace/ask-owner", json=body)
    assert r.status_code == 200 and r.json() == {"sent": True, "owner_name": "Olive Owner"}
    assert platform.owner_asks == [{"user": "pat", **body}]
    again = client.post("/api/marketplace/ask-owner", json={"kind": "nonsense", "pages": "lots"})
    assert again.status_code == 429 and again.json()["detail"]["code"] == "already_asked"
    platform.users["pat"]["can_add_paid"] = True
    platform.owner_asks.clear()
    assert client.post("/api/marketplace/ask-owner", json=body).status_code == 400


def test_billing_passes_on_the_free_model_sheets_only_when_sent():
    b = ka_stacks.billing_of({"billing": {"card_on_file": False, "first_set_free": {"pages": 50},
                                          "first_model_sheets": {"granted": 10, "used": 3, "left": 7}}})
    assert b["first_set_free"]["pages"] == 50 and b["first_model_sheets"] == {"granted": 10, "used": 3, "left": 7}
    assert "first_model_sheets" not in ka_stacks.billing_of({"billing": {"card_on_file": True}})
    assert "first_model_sheets" not in ka_stacks.billing_of({"billing": {"card_on_file": True, "first_model_sheets": {"granted": "10"}}})

def test_first_model_sheets_are_kept_only_as_whole_counts():
    ok = ka_stacks.billing_of({"billing": {"card_on_file": True, "first_model_sheets": {"granted": 10, "used": 3, "left": 7}}})
    assert ok["first_model_sheets"] == {"granted": 10, "used": 3, "left": 7}
    assert "first_model_sheets" not in ka_stacks.billing_of({"billing": {"card_on_file": True}})
    assert "first_model_sheets" not in ka_stacks.billing_of({"billing": {"card_on_file": True, "first_model_sheets": {"granted": "x", "used": 0, "left": -1}}})
