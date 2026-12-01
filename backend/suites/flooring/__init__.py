"""The Flooring suite: Division 9 flooring engines, recipes, prompts and rules.

Everything here is flooring-only. Selected profiles use these entry points, while
legacy estimator module paths alias the same objects for compatibility. Project
availability is resolved by ``suites.is_available("flooring", project_id)``.
"""
from pathlib import Path

SUITE_DIR = Path(__file__).resolve().parent
ASSEMBLIES_DIR = SUITE_DIR / "assemblies"                       # labor-reference recipe YAMLs
RISK_RULES_FILE = SUITE_DIR / "rules" / "risk" / "substrate_moisture.yaml"


def guidance(project_id, record):
    """The floor-takeoff guidance whenever the project enables a Flooring package, active or not (2026-10-18: the
    flooring tools follow the enabled packages, so the method that uses them rides along; a project with no Flooring
    package never sees it)."""
    from project_scope import suite_packages
    import suites
    from .takeoff_guidance import FLOOR_TAKEOFF_GUIDANCE
    if suite_packages(record, "flooring") and suites.is_available("flooring", project_id):
        return "\n\n" + FLOOR_TAKEOFF_GUIDANCE
    return ""
