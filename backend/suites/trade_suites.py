"""The exterior and specialty trade suites' methods for the Assistant's project reference (2026-11-20).

Each suite's GUIDANCE rides along only on a project the suite is available to (suites.is_available: the project's own
package, or General for a trade the company bids), like the Plumbing and Doors & Windows methods. Soffit & fascia is bid
by roofers and siders alike, so it rides with either.
"""
from __future__ import annotations

import importlib

SUITES = ("roofing", "siding", "soffit_fascia", "glazing", "acoustical_ceilings", "insulation")
ALSO_WITH = {"soffit_fascia": ("roofing", "siding")}


def available(name: str, project_id) -> bool:
    import suites
    return any(suites.is_available(n, project_id) for n in (name, *ALSO_WITH.get(name, ())))


def guidance(project_id, record) -> str:
    out = ""
    for name in SUITES:
        if available(name, project_id):
            out += "\n\n" + importlib.import_module(f"suites.{name}").GUIDANCE
    return out
