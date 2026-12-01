"""A reply asks the person only for what a tool this turn listed under needs (owner 2026-10-28, Office Building, DeepSeek):
asked to put PTL-2 paint above the PWT-1 wall tile, the reply said it still needed the tile height from A261A, though
wall_finish_takeoff reads 4'-0" from the interior elevations and that turn ran no tool listing a tile height under needs.
Reply text reconstructed from the session notes (the gist is exact; the wording may differ)."""
import reply_checks

REPLY = ("I couldn't withdraw the four PTL-2 restroom wall runs, because they are no longer pencil. All four are already "
         "accepted. I also haven't re-run the wall finish takeoff. To get PTL-2 above the PWT-1 tile I need the tile "
         "height from A261A: tell me the tile height and I'll rerun it.")

ACTIONS = [
    {"tool": "withdraw_proposal", "failed": True,
     "summary": "withdraw_proposal: 4 refused (accepted shapes are not pencil)",
     "result": {"withdrawn": [], "refused": [{"shape_id": "s1", "reason": "accepted"}]}},
]

ACTIONS_THAT_NEED_IT = [
    {"tool": "wall_finish_takeoff", "summary": "wall_finish_takeoff: 0 placed, 1 needs you",
     "result": {"placed": 0, "needs": [{"what": "PWT-1 height in A102", "why": "no interior elevation names A102"}]}},
]


def test_a_reply_that_asks_for_a_value_no_tool_needed_is_caught():
    found = reply_checks.asked_for_unneeded(REPLY, ACTIONS)
    assert found and "tile height" in found[0]["said"].lower()
    assert "tile height" in reply_checks.asked_note(found)


def test_a_reply_that_relays_a_tools_own_need_is_fine():
    assert reply_checks.asked_for_unneeded(REPLY, ACTIONS_THAT_NEED_IT) == []


def test_a_needs_you_row_counts_too():
    acts = [{"tool": "trade_takeoff", "result": {"needs_you": [{"kind": "scale", "what": "sheet A101 has no scale"}]}}]
    assert reply_checks.asked_for_unneeded("Please confirm the scale of A101.", acts) == []
    assert reply_checks.asked_for_unneeded("Please confirm the scale of A101.", []) != []


def test_offers_and_answers_are_not_asks():
    for reply in ("Let me know if you want the finish schedule exported.",
                  "The tile height is 4'-0\" per A261A.",
                  "Would you like me to add the base to the estimate?"):
        assert reply_checks.asked_for_unneeded(reply, []) == [], reply
