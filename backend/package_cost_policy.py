"""Declared responsibility in the existing cost/order overlay, without quantity changes.

Free-text inclusions/exclusions remain review notes, not automatic component rules.
"""

import re

FIELDS = ("work_package_id", "scope_ownership", "by_owner", "by_others", "responsibility_pending")


def signature(line):
    return tuple(bool(line.get(field)) if field in ("by_owner", "by_others", "responsibility_pending")
                 else line.get(field) for field in FIELDS) if line.get("cost_policy") else None


def packages(record):
    if "work_packages" not in record:
        return None  # Preserve historical Flooring/OFCI behavior.
    from project_scope import projection
    return {row["id"]: row for row in projection(record)["work_packages"]}


def _trade_key(text):
    return re.sub(r"[^a-z0-9]+", "_", str(text or "").lower().replace("&", " and ")).strip("_")


def _serves(package, trade):
    """The package owns a scope of this trade: its own trade (by its trade, label or suite — "doors and windows" is the
    Doors & Windows package), any trade for General (the catch-all), and a general scope in any package."""
    key = _trade_key(trade)
    return (key == "general" or package.get("trade") == "general"
            or key in {_trade_key(package.get(field)) for field in ("trade", "label", "suite_id") if package.get(field)})


def for_line(line, scopes, current_packages, category):
    if current_packages is None:
        return {}
    scope = scopes.get(line.scope_item_ref)
    package_id = getattr(scope, "work_package_id", "") if scope else ""
    package = current_packages.get(package_id)
    # A "general" condition names no trade of its own: the project books it to its General package, or to the
    # active package when the project has none (project_scope.assign_condition_packages). It takes that
    # package's responsibility instead of reading as a trade mismatch, which left every counted item on a
    # Flooring-only project at "resolve responsibility" and $0 (audit #5, 2026-10-30).
    trade = (scope.trade or "flooring") if scope else ""
    if package and scope.trade and not _serves(package, trade):
        # A trade condition booked to another trade's package (the canvas booked every new condition to the active
        # suite: a ceiling or roofing condition drawn while Flooring was active never priced, trade check 2026-10-30):
        # the package of its own trade owns it, else General. With neither it stays unresolved; a missing package is
        # never guessed, and a document-built flooring scope (no trade) keeps its exact package.
        owner = (next((p for p in current_packages.values() if p.get("trade") != "general" and _serves(p, trade)), None)
                 or next((p for p in current_packages.values() if p.get("trade") == "general"), None))
        if owner:
            package_id, package = owner["id"], owner
    if (line.scope_item_ref and scope is None) or (package_id and (not package or not _serves(package, trade))):
        ownership = "unresolved"
        reason = "This component has no valid scope/work-package ownership. Resolve its exact reference before using its cost or order."
    elif not package_id:
        return {}  # Project costs never borrow the active package.
    else:
        ownership = package["scope_ownership"]
        reason = "Resolve this package's responsibility before using its costs or purchase orders."
    return {"work_package_id": package_id, "scope_ownership": ownership,
        "cost_policy": "opentakeoff.package_cost_policy.v1",
        "package_material_by_owner": ownership == "owner_furnished" and line.role != "labor" and category == "material",
        "by_others": ownership == "by_others", "responsibility_pending": ownership == "unresolved",
        **({"scope_issue": reason} if ownership == "unresolved" else {})}
