"""The Doors & Windows suite: doors per type and size, frames, hardware sets and windows per type from the schedules.

Engine: doors_windows_takeoff.py (schedule rows from wall_openings.schedule_rows, tags on the plans from
wall_openings.door_tags, which tells a door tag from a room tag by the symbol around it). The suite adds the package, its conditions and the short method below; the tool stays on every project.
Availability is ``suites.is_available("doors_windows", project_id)``.
"""

CONDITION_DEFAULTS = {"trade": "doors_windows", "measure_kind": "count", "unit": "ea"}

DOORS_WINDOWS_GUIDANCE = """\
# DOORS & WINDOWS TAKEOFF (Doors & Windows package)

Call doors_windows_takeoff ONCE. It reads the door and window schedules, finds the tags on the plan sheets and makes one
condition per door type+size and per window type (each citing its schedule rows). It places no count markers: canvas counts
come from propose_symbol_count (the symbol sweep). It costs no model tokens:
do not re-read the schedules or recount tags by hand.
Report: EA per door type and size, frames per frame type, doors per hardware set (only where the schedule names sets), windows
per type, and every needs_you row. Each scheduled door number counts once; a door listed in the schedule but tagged on no plan
is counted from the schedule and named, not dropped. A tag with no schedule row, an existing-to-remain door and a window count
that differs from the schedule's QTY are the person's to settle: say so, never guess a size or type.
status no_schedule: find the schedule (find_schedule / query_table) and say it is missing. Hardware pricing, glazing specs and
installation labor are not part of this tool. Painted leaves and frames are painter_trim_takeoff.
"""


def guidance(project_id, record):
    """The doors & windows method whenever the project enables the package, active or not."""
    from project_scope import suite_packages
    import suites
    if suite_packages(record, "doors_windows") and suites.is_available("doors_windows", project_id):
        return "\n\n" + DOORS_WINDOWS_GUIDANCE
    return ""
