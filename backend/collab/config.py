"""Explicit storage opt-in; database availability alone never switches a tenant.

files (the default) is the single-user app. dual and postgres are a Team workspace's store (collab.team), which only
Kentucky AI's build carries: the open-source build refuses them at startup with a message instead of failing later."""
import os

import db
from collab import team_gate


def mode() -> str:
    value = os.getenv("OTP_COLLAB_STORE", "files").strip()
    if value not in ("files", "dual", "postgres"):
        raise RuntimeError("OTP_COLLAB_STORE must be files, dual or postgres")
    if value != "files" and not db.enabled():
        raise RuntimeError("OTP_COLLAB_STORE requires DATABASE_URL")
    if value != "files" and not team_gate.available():
        raise RuntimeError("OTP_COLLAB_STORE=" + value + " is a Team workspace store. " + team_gate.MESSAGE
                           + " Unset OTP_COLLAB_STORE (or set it to files).")
    if value == "files" and db.enabled() and team_gate.available():
        # A Team upgrade in progress (collab.team.upgrade): once the boot import compared clean, the
        # workspace is authoritative in Postgres even before the control plane flips the variable.
        upgrade = team_gate.team("upgrade")
        if upgrade.requested() and upgrade.migrated():
            return "postgres"
    return value


def enabled() -> bool:
    return mode() != "files"


def read_enabled(project_id: str) -> bool:
    value = mode()
    return value == "postgres" or (value == "dual" and team_gate.team("project").current(project_id) is not None)
