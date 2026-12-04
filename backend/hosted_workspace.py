"""Is this a hosted workspace? The one switch for the Team features' UI: Team features (seats, roles, invites, Teams in
the Marketplace) are offered in hosted workspaces; the app on someone's own computer is a single-user workspace.

A hosted workspace is a Team workspace Kentucky AI runs: the shared store is on (``OTP_COLLAB_STORE`` dual or postgres,
collab.config). The desktop app and every other copy on someone's own computer run in files mode (the desktop shell
unsets ``OTP_COLLAB_STORE``), so this is False there, which is the default.

Off, the app shows no Team features: no Teams in the Marketplace's list or its stacks, no Team sheet in company
setup or Settings › Company, no "Invite your team" step in the setup checklist, no Teams section or "Share with team".
The capability itself stays: the Teams routes (teams_api.py), the relay client (teams_sync.py), seats and roles, and
saved Team data all keep loading and answering as before. The frontend reads the same answer from
``GET /api/auth/config`` (``hosted_workspace``, lib/hostedWorkspace.js) and from the setup view.
"""
from __future__ import annotations


def enabled() -> bool:
    try:
        from collab.config import enabled as shared_store
        return bool(shared_store())
    except Exception:  # noqa: BLE001 - a store that is not set up is not a hosted workspace (collab.config refuses at startup)
        return False
