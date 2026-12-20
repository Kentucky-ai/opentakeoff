"""The Marketplace printed a raw template comment ("{# The OpenTakeoff portal pane can be short ... #}", QA 2026-12-15): the
platform's template engine leaves a comment that spans lines in the page as text. Whatever platform text the app shows on the
Marketplace (the Stack Shelf's stacks, the extensions the company added) is cleaned by ka_stacks.plain_text, which drops such
comments with the markup. Every name here is fictional."""
import kentucky_link
import ka_stacks
from test_ka_account import _sign_in, client, platform  # noqa: F401  (the fake platform + the local app)

COMMENT = "{# The portal pane can be short:\n   keep this card to two lines. #}"


def test_plain_text_drops_template_comments_and_markup():
    assert ka_stacks.plain_text(f"{COMMENT}Fast answers <b>at a fair price</b>.", 200) == "Fast answers at a fair price."
    assert ka_stacks.plain_text("One {# a note #}two {#\nanother\n#} three", 200) == "One two three"
    assert ka_stacks.plain_text("No comment here: {braces} and # signs stay", 200) == "No comment here: {braces} and # signs stay"
    assert ka_stacks.plain_text(None, 10) == ""


def test_the_stack_shelf_never_shows_a_template_comment():
    payload = {"stacks": [{"key": "fictional", "name": "Fictional", "complete": True, "tagline": f"{COMMENT}\nReads every sheet.",
                           "best_for": COMMENT, "items": [{"kind": "extension", "key": "plan-indexer", "name": f"{COMMENT}Plan Indexer"}]}]}
    s = ka_stacks.normalize(payload, lambda _row: None)["stacks"][0]
    assert s["tagline"] == "Reads every sheet." and s["best_for"] == "" and s["items"][0]["name"] == "Plan Indexer"


def test_an_added_extension_from_the_platform_is_shown_without_its_template_comment(platform, client):  # noqa: F811
    _sign_in(client, platform)
    platform.extensions["fictional-inbox"] = {"name": "Fictional inbox", "price_month_usd": "1.00",
                                              "description": f"{COMMENT}\nFiles bid mail into the project.", "usage": {}}
    kentucky_link._last_force = 0
    client.post("/api/kentucky/refresh")
    ext = next(e for e in client.get("/api/marketplace").json()["extensions"] if e["id"] == "fictional-inbox")
    assert ext["what"] == "Files bid mail into the project." and "{#" not in ext["name"]
