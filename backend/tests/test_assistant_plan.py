"""The work card's plan: only server steps that are already known become a checklist, each item's state follows the real
tool result, and the saved turn keeps the plan (bounded) so a reloaded conversation shows the same card."""
import agent_tools
import assistant_history
import assistant_plan


def test_a_plan_is_bounded_and_only_known_states_move_it():
    plan = assistant_plan.clean_plan({"goal": "x" * 500, "items": [{"id": "a", "label": "Read"}, {"id": "a", "label": "dup"},
                                                                     {"id": "", "label": "no id"}, *[{"id": f"i{k}", "label": "L"} for k in range(20)]]})
    assert len(plan["goal"]) == 200 and len(plan["items"]) == assistant_plan.MAX_ITEMS
    assert [i["id"] for i in plan["items"][:2]] == ["a", "i0"] and plan["items"][0]["state"] == "pending"
    moved = assistant_plan.apply_event(plan, "plan_step", {"id": "a", "state": "done"})
    assert moved["items"][0]["state"] == "done" and plan["items"][0]["state"] == "pending"
    assert assistant_plan.apply_event(moved, "plan_step", {"id": "a", "state": "finished?"}) == moved
    assert assistant_plan.apply_event(moved, "say", {"text": "hi"}) is moved
    assert assistant_plan.clean_plan({"goal": "nothing"}) is None


def test_the_saved_turn_keeps_a_clean_plan():
    turn = assistant_history._clean_turn({"id": "t1", "ask": "x", "plan": {"goal": "Walls", "items": [{"id": "s0", "label": "Read", "state": "done"}]}})
    assert turn["plan"] == {"goal": "Walls", "items": [{"id": "s0", "label": "Read", "state": "done"}]}
    assert "plan" not in assistant_history._clean_turn({"id": "t2", "ask": "x", "plan": {"items": "nope"}})


def test_rooms_a_floor_takeoff_held_back_become_one_answerable_question():
    import assistant_questions
    payload = {"rooms": [{"candidate_id": "c1", "room": "101"},
                         {"index": 4, "room": "102", "withheld_reason": "merged with a corridor"},
                         {"index": 5, "withheld_reason": "merged with a corridor"},
                         {"index": 6, "room": "110", "withheld_reason": "no room tag inside"}]}
    q = assistant_questions.from_result("floor_takeoff", {"sheet_id": "a.pdf#2"}, payload)
    assert q["text"] == "3 rooms weren't added (102, 110). I couldn't measure them cleanly."
    assert q["detail"][0] == "Room 102: its outline runs into the next space, so I can't measure it on its own"
    assert q["detail"][1].startswith("Unnamed room") and q["detail"][2] == "Room 110: I couldn't find its room tag on the drawing"
    assert [c["label"] for c in q["choices"]] == ["Show them on the plan", "Add them for review anyway", "Skip them"]
    assert not q["rfi"] and q["id"] == "withheld:floor_takeoff:a.pdf#2"
    assert assistant_questions.from_result("floor_takeoff", {}, {"rooms": [{"candidate_id": "c1"}]}) is None
    assert assistant_questions.from_result("floor_takeoff", {}, None) is None


def test_one_held_back_room_is_named_in_plain_words():
    import assistant_questions
    one = lambda reason, room="120": assistant_questions.from_result("floor_takeoff", {"sheet_id": "a.pdf"}, {"rooms": [{"room": room, "withheld_reason": reason}]})
    q = one("merged with a corridor")
    assert q["text"] == "Room 120 wasn't added. Its outline runs into the next space, so I can't measure it on its own."
    assert [c["label"] for c in q["choices"]] == ["Show it on the plan", "Add it for review anyway", "Skip it"]
    assert "cut-out" in one("geometry has islands/holes unsupported by this proposal contract")["text"]
    assert "contract" not in one("geometry has islands/holes unsupported by this proposal contract")["text"]
    assert "another sheet" in one("dependencies outside this analysis capture; constrain explicit sheet_ids and retry")["text"]
    assert one("weird internal failure 0x3")["text"] == "Room 120 wasn't added. I couldn't trace a clean outline."
    assert one("weird", room="")["text"].startswith("One room wasn't added.")
    two = assistant_questions.from_result("floor_takeoff", {}, {"rooms": [{"room": "1", "withheld_reason": "merged"}, {"room": "2", "withheld_reason": "merged"}]})
    assert two["text"] == "2 rooms weren't added (1, 2). Their outlines run into the next space, so I can't measure them on their own."
    assert one("weird internal failure 0x3")["detail"] == ["Room 120: I couldn't trace a clean outline"]


def test_held_back_room_choices_name_what_the_app_does_and_where_the_rooms_are():
    """Showing and skipping run in the app (no model turn); only adding them anyway asks the assistant. The rooms'
    spots are what "Show them on the plan" steps through."""
    import assistant_questions
    payload = {"rooms": [{"room": "102", "withheld_reason": "merged with a corridor",
                          "verts_norm": [[0.1, 0.2], [0.3, 0.2], [0.3, 0.4], [0.1, 0.4]]},
                         {"room": "110", "withheld_reason": "no room tag inside"}]}
    q = assistant_questions.from_result("floor_takeoff", {"sheet_id": "a.pdf#2"}, payload)
    assert [c.get("action") for c in q["choices"]] == ["show_rooms", "ask", "skip"]
    assert q["spots"] == [{"sheet_id": "a.pdf#2", "bbox_norm": [0.1, 0.2, 0.3, 0.4], "label": "Room 102"}]
    assert q["sheet_id"] == "a.pdf#2"
    assert "pencil" not in " ".join(c["reply"] for c in q["choices"])
    saved = assistant_history._clean_turn({"id": "t1", "ask": "x", "questions": [q]})["questions"][0]
    assert saved["spots"] == q["spots"] and saved["choices"][2]["action"] == "skip"
    assert assistant_questions.clean({"id": "q", "text": "t", "choices": [{"label": "a", "reply": "b", "action": "rm -rf"}]})[
        "choices"] == [{"label": "a", "reply": "b"}]


def test_the_saved_turn_keeps_clean_questions():
    turn = assistant_history._clean_turn({"id": "t1", "ask": "x", "questions": [
        {"id": "q1", "text": "Which scale?", "choices": [{"label": "1/8", "reply": "Use 1/8"}, {"label": "", "reply": "x"}]},
        {"id": "", "text": "no id"}]})
    assert turn["questions"] == [{"id": "q1", "text": "Which scale?", "detail": [], "choices": [{"label": "1/8", "reply": "Use 1/8"}], "rfi": False}]


