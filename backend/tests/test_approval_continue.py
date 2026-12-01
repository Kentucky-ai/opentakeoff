"""An approval card carries the rest of the person's request on (live 2026-11-06, Coffee Shop new-user runs, DeepSeek).

"Delete the extra FT-1 shape, keep the FTB-2 runs, put 10% waste on all tile, WT-3 labor $6" got ONE card; the reply
said "Approve it and I'll carry on with the rest of what you asked", and after the approval nothing carried on (three
times). Now:
* the cards one message needs are raised in the same turn (one "Approve all"), nothing else changes the project while
  they wait, and the same card is never raised twice;
* the turn ledger names what the cards leave for after them (``after_approval``), and once every card is decided the
  continuation is told exactly what is left of the person's own words: done work and approved cards are not redone,
  declined cards are left alone, and a chain of cards stops at MAX_CHAIN.

Fictional fixtures only.
"""
import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace as Block

import pytest

import agent_tools
import ai_context
import assistant_history
import turn_ledger as tl

ASK = "Delete the extra FT-1 shape, keep the FTB-2 runs, put 10% waste on all tile, WT-3 labor $6 per square foot."
CONDS = [{"id": "c-ft1", "finish_tag": "FT-1"}, {"id": "c-ftb2", "finish_tag": "FTB-2"}, {"id": "c-wt3", "finish_tag": "WT-3"}]
SHAPES = [{"id": "f9", "condition_id": "c-ft1", "sheet_id": "s1", "verts_norm": [[0, 0], [1, 0], [1, 1]],
           "computed": {"area_sf": 40}, "origin": {}},
          {"id": "b1", "condition_id": "c-ftb2", "sheet_id": "s1", "measure_role": "linear", "verts_norm": [[0, 0], [1, 0]],
           "computed": {"perimeter_lf": 20}, "origin": {"reviewed": False}}]


def snap():
    a = {"conditions": CONDS, "shapes": SHAPES, "sheets": []}
    s = tl.snapshot_of(a)
    s["_ann"] = a
    return s


def card(aid, tool, **kw):
    return {"tool": tool, "summary": f"{tool} — awaiting your approval; no action ran",
            "link": {"kind": "approval", "approval_id": aid}, **kw}


# ── the ledger: which card carries which ask, and what carries on after them ─────────────────────────────────────

def test_the_ledger_names_each_asks_card_and_what_carries_on_after_them():
    items = tl.requested_items(ASK)
    assert [i["codes"] for i in items if i["kind"] == "change"][:2] == [["FT1"], ["FTB2"]]
    shapes = card("ap-del", "propose_shape_review", card_shapes=["f9"])
    _text, ledger = tl.finish(snap(), snap(), ASK, "Raised the delete card.", [shapes])
    by_text = {r["text"]: r for r in ledger["requested"]}
    delete = next(r for t, r in by_text.items() if "FT-1" in t)
    assert delete["status"] == "awaiting_approval" and delete["card"] == "ap-del"
    rest = ledger["after_approval"]
    assert any("FTB-2" in t for t in rest) and any("10%" in t for t in rest) and any("$6" in t for t in rest)
    assert not any("FT-1 shape" in t for t in rest)

    # every ask on a card: nothing carries on after them
    prices = card("ap-est", "propose_estimate_changes", carried=[i["text"] for i in items if i["kind"] != "change"])
    keep = card("ap-keep", "propose_shape_review", card_shapes=["b1"])
    _text, ledger = tl.finish(snap(), snap(), ASK, "Three cards.", [shapes, keep, prices])
    assert "after_approval" not in ledger
    assert {r["card"] for r in ledger["requested"]} == {"ap-del", "ap-keep", "ap-est"}


def test_the_ledger_fields_survive_the_saved_conversation():
    turn = {"id": "t1", "ask": ASK, "reply": "x", "actions": [card("ap-del", "propose_shape_review")],
            "changes": {"changes": [], "duplicates": [], "requested": [{"text": "a", "status": "awaiting_approval",
                                                                         "reason": "r", "card": "ap-del"}],
                        "after_approval": ["b"], "continues": {"ask": ASK, "depth": 2}}}
    saved = assistant_history._clean_turn(turn)
    assert saved["changes"]["requested"][0]["card"] == "ap-del"
    assert saved["changes"]["after_approval"] == ["b"] and saved["changes"]["continues"] == {"ask": ASK, "depth": 2}
    assert saved["actions"][0]["link"]["approval_id"] == "ap-del"


# ── the continuation: what is left of the person's words ──────────────────────────────────────────────────────────

def _saved_turn():
    shapes = card("ap-del", "propose_shape_review", card_shapes=["f9"])
    prices = card("ap-est", "propose_estimate_changes", carried=["10% waste", "$6 per square foot"])
    _t, ledger = tl.finish(snap(), snap(), ASK, "Two cards.", [shapes, prices])
    return {"id": "t1", "ask": ASK, "actions": [shapes, prices], "changes": ledger}


def test_the_continuation_lists_only_what_is_left_and_leaves_declined_cards_alone():
    turns = [{"id": "t0", "ask": "Take off the floors", "actions": []}, _saved_turn()]
    got = tl.continuation(turns, "ap-est", {"ap-del": "committed", "ap-est": "committed"})
    assert got["ask"] == ASK and got["cards"] == ["ap-del", "ap-est"] and got["depth"] == 1
    assert len(got["left"]) == 1 and "FTB-2" in got["left"][0]
    assert got["declined"] == [] and got["waiting"] == []

    got = tl.continuation(turns, "ap-est", {"ap-del": "declined", "ap-est": "committed"})
    assert any("FT-1" in t for t in got["declined"]) and not any("FT-1" in t for t in got["left"])
    got = tl.continuation(turns, "ap-est", {"ap-est": "committed"})       # ap-del not decided yet
    assert any("FT-1" in t for t in got["waiting"])
    assert tl.continuation(turns, "ap-unknown", {}) is None


def test_a_chain_of_cards_keeps_the_persons_words_and_stops_at_the_cap():
    first = _saved_turn()
    # the continuation turn raised the next card; its ledger carries the original ask on
    _t, ledger = tl.finish(snap(), snap(), "Continue the approved request.", "Raised the keep card.",
                           [card("ap-keep", "propose_shape_review", card_shapes=["b1"])],
                           continues={"ask": ASK, "left": [r for r in tl.continuation([first], "ap-est", {})["left"]],
                                      "depth": 1})
    assert ledger["continues"] == {"ask": ASK[:2000], "depth": 1}
    second = {"id": "t2", "ask": "Continue the approved request.", "actions": [card("ap-keep", "propose_shape_review")],
              "changes": ledger}
    got = tl.continuation([first, second], "ap-keep", {"ap-keep": "committed"})
    assert got["ask"] == ASK and got["depth"] == 2 and got["left"] == []
    # a continuation turn with no ledger falls back to the person's last real ask
    bare = {"id": "t3", "ask": "Continue the approved request.", "actions": [card("ap-x", "propose_price_edit")]}
    assert tl.continuation([first, bare], "ap-x", {})["ask"] == ASK
    # deep in a chain the ledger no longer offers to carry on (no loop)
    _t, deep = tl.finish(snap(), snap(), "Continue the approved request.", "Another card.",
                         [card("ap-y", "propose_shape_review", card_shapes=["f9"])],
                         continues={"ask": ASK, "left": [i["text"] for i in tl.requested_items(ASK)], "depth": tl.MAX_CHAIN})
    assert "after_approval" not in deep


def test_a_continuation_judges_only_what_was_left_and_never_calls_saved_prices_unstored():
    left = [i["text"] for i in tl.requested_items(ASK) if "FTB-2" in i["text"]]
    text, ledger = tl.finish(snap(), snap(), "Continue the approved request.", "Kept the FTB-2 runs.", [],
                             continues={"ask": ASK, "left": left, "depth": 1})
    assert [r["text"] for r in ledger["requested"]] == left
    assert "Not stored" not in text and "not_stored" not in ledger


# ── the loop: every card the message needs in one turn, nothing else while they wait ─────────────────────────────

def _use(name, args, i):
    return Block(type="tool_use", name=name, input=args, id=f"tu{i}")


# ── the panel ─────────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
def test_the_panel_carries_on_once_every_card_is_decided():
    src = Path(__file__).resolve().parents[2] / "frontend" / "src" / "lib" / "assistantTurns.js"
    script = f"""
import {{ carryOnTarget, cleanChanges }} from {json.dumps(src.as_uri())};
const direct = ["propose_estimate_changes", "propose_shape_review"];
const later = new Date(Date.now() + 60000).toISOString();
const out = {{
  pending: carryOnTarget([{{ state: "committed", approval_id: "a" }}, {{ state: "pending", expires_at: later }}], direct),
  done: carryOnTarget([{{ state: "committed", approval_id: "a" }}, {{ state: "declined", approval_id: "b" }}], direct),
  declined: carryOnTarget([{{ state: "declined", approval_id: "b" }}], direct),
  own: carryOnTarget([{{ state: "approved", action: "start_parse", approval_id: "c" }}], direct),
  ledger: cleanChanges({{ requested: [], after_approval: ["keep the FTB-2 runs"] }}),
}};
console.log(JSON.stringify(out));
"""
    res = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=30)
    assert res.returncode == 0, res.stderr
    out = json.loads(res.stdout)
    assert out["pending"] is None and out["done"] == "a" and out["declined"] is None and out["own"] is None
    assert out["ledger"]["afterApproval"] == ["keep the FTB-2 runs"]
    card_src = (src.parents[1] / "components" / "assistant" / "ApprovalCard.jsx").read_text()
    turn_src = (src.parents[1] / "components" / "assistant" / "Turn.jsx").read_text()
    assert "onSettled?.()" in card_src and "onSettled={carryOn}" in turn_src and "carryOn();" in turn_src
