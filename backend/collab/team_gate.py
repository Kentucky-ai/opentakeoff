"""The Team plan's server code (collab.team): present in Kentucky AI's private build, absent from the open-source one.

collab.team holds the Postgres multi-user workspace store and every feature built on it (live updates, presence,
members, comments, notifications, sheet claims and locks, history, proposals, QA review, durable jobs, the Team
upgrade). The single-user desktop app never needs it: it runs in files mode (OTP_COLLAB_STORE=files, collab.config),
and reaches a hosted Team only through the relay client (teams_api, teams_sync).

Public code reaches a Team module only through ``team(name)``, on a code path that runs when the store is dual or
postgres or a Team-only route is hit. In the open-source build that raises ``TeamUnavailable``: a 404 that names the
paid plan, never an ImportError.
"""
from __future__ import annotations

import functools
import importlib

from fastapi import HTTPException

PACKAGE = "collab.team"   # public-build: optional (absent from the open-source build)
MESSAGE = ("Team is a paid plan: shared multi-user workspaces run on Kentucky AI's servers. "
           "This build of OpenTakeoff is the single-user app.")


class TeamUnavailable(HTTPException):
    def __init__(self, what: str = ""):
        super().__init__(status_code=404, detail={"error": "team_plan", "message": MESSAGE, **({"feature": what} if what else {})})


@functools.lru_cache(maxsize=1)
def available() -> bool:
    """True in a build that carries the Team server code (Kentucky AI's private build). Asked on every request
    (collab.config.mode), so the answer is kept: the build does not change while the app runs."""
    try:
        importlib.import_module(PACKAGE)
    except ModuleNotFoundError as error:
        if error.name == PACKAGE:
            return False
        raise
    return True


def team(name: str):
    """The Team module ``collab.team.<name>``; TeamUnavailable (404) in a build without the Team server code."""
    if not available():
        raise TeamUnavailable(name)
    return importlib.import_module(f"{PACKAGE}.{name}")
