"""A request to set, change, confirm or calibrate a sheet's scale is always offered the scale tools, and the Assistant is
told the scale is its to set (field report 2026-12-05: it answered "I can't set or change scales")."""
import pytest

from agent_core import loop
from agent_core.registry import Context, Registry, scale_ask


@pytest.fixture
def reg():
    return Registry(Context(project_id="p1", catalogue_source=lambda: ([], {})))


@pytest.mark.parametrize("ask", ["Set the scale on A1.1 to 1/8\" = 1'-0\"", "calibrate sheet 3", "can you change the scales?",
                                 "confirm the scale on sheet A101", "use 1/4\" = 1'-0\" on page 5", "the plans are scaled wrong"])
def test_scale_asks_get_set_scale(reg, ask):
    assert scale_ask(ask)
    offered = reg.preselect(ask)
    assert "set_scale" in offered and "read_printed_scale" in offered


def test_other_asks_do_not_force_it():
    assert not scale_ask("how many doors are on A101?")


def test_the_prompt_says_the_scale_is_settable():
    assert "set_scale" in loop.SYSTEM and "Never say you cannot set or change a scale" in loop.SYSTEM
