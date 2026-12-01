"""Module registry — the shell mounts modules listed here.

Only the Estimator Guide is live now. The registry exists so further
modules can be added later as additive entries;
we do NOT pre-create empty department stubs.
"""
from __future__ import annotations

MODULES = [
    {
        "key": "estimator_guide",
        "label": "Estimator Guide",
        "icon": "spec",
        "status": "live",
        "blurb": "Specs + plans in, guided estimating walkthrough out.",
    },
]


def registry() -> list[dict]:
    return MODULES
