"""A decision raised on a project whose estimate model the store cannot reload (live 2026-10-25, a team workspace on the
collaboration store): the floor takeoff that raised it failed with AttributeError 'NoneType' ... 'questions'."""
import pytest
from fastapi import HTTPException

import questions_api


def test_payload_of_a_missing_model_is_a_clear_conflict_not_a_crash():
    with pytest.raises(HTTPException) as err:
        questions_api._payload(None)
    assert err.value.status_code == 409


def test_every_decision_write_hands_over_the_bootstrapped_model():
    import inspect
    src = inspect.getsource(questions_api)
    assert src.count("record_and_project(") == src.count("initial_model=model")


def test_a_failed_decision_never_fails_the_floor_takeoff():
    import inspect
    import main
    src = inspect.getsource(main._raise_floor_decisions)
    assert "except Exception" in src
