"""Live 2026-11-08, Fire Station proof 2 (team workspace): "Run a flooring takeoff" read the finishes per room and set
A2.02's scale, then ended with "say yes and I'll trace every room" and nothing drawn. A floor takeoff that ends with no
floor area on a scaled plan goes back once to trace; a quantity question and a turn that drew rooms do not."""
from types import SimpleNamespace as Block

import agent_tools


STOP = "A2.02 prints 1/8\" = 1'-0\". Say yes and I'll trace every room from the wall faces."


def test_every_suite_can_trace_a_floor_takeoff_by_hand():
    """Live 2026-11-08: with the floor model off, General and Doors & windows projects (the defaults for a new project)
    had no propose_floor_from_walls / trace_open_area, so a floor takeoff there could not be traced at all."""
    from agent_runtime import suite_scope
    for profile in ("general", "doors_windows", "electrical", "plumbing", "mechanical", "drywall", "ceilings",
                    "wall_finishes", "roofing", "flooring"):
        names = suite_scope.tool_names(profile, "Run a flooring takeoff")
        for tool in ("takeoff_method", "get_sheet_vectors", "propose_floor_from_walls", "trace_open_area", "reconcile_rooms"):
            assert tool in names, (profile, tool)
