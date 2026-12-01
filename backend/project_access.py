"""One permission check for project routes, boards and live subscriptions."""
import db
import store
from collab import config, identity, projection
from deps import acting_name, is_manager, sees_all_projects


def project_record(project_id: str) -> dict | None:
    if not config.enabled():
        return store.get_project(project_id)
    record = projection.project_record(project_id)
    if record is None and config.mode() == "dual" and not _in_database(project_id):
        # Dual keeps reading the JSON files; a project not yet imported still exists and must
        # still be gated, or every signed-in seat could open it.
        return store.get_project(project_id)
    return record


def _in_database(project_id: str) -> bool:
    """False for a dual-mode project that has never been imported: it has only its JSON files,
    so main's name-based rule still governs it (a project mid-creation already has its row)."""
    with db.read_connection() as conn:
        return conn.execute("select 1 from projects where id=%s", (project_id,)).fetchone() is not None


def _legacy_access(project_id: str, user: dict, need: str) -> bool:
    """Main's rule, for a project with no database copy yet: owner, claimer or assignee."""
    record = store.get_project(project_id)
    bid = (record or {}).get("bid") or {}
    owned = bool(record) and bool(acting_name(user)) and acting_name(user) in (
        record.get("owner"), bid.get("claimed_by"), record.get("assigned_to"))
    return (is_manager(user) or owned) if need == "manage" else (sees_all_projects(user) or owned)


def member_role(project_id: str, user: dict) -> str | None:
    """The caller's explicit team role on this project (database modes only)."""
    uid = identity.user_id(user) if config.enabled() else ""
    if not uid:
        return None
    with db.read_connection() as conn:
        row = conn.execute("select role from project_members where project_id=%s and user_id=%s", (project_id, uid)).fetchone()
    return row["role"] if row else None


def can_access(project_id: str, user: dict, need: str) -> bool:
    if need not in ("read", "comment", "edit", "manage"):
        raise ValueError("unknown project permission")
    enabled = config.enabled()
    roles = (user.get("role"), user.get("person_role"))
    if "owner" in roles and need != "read":
        return False
    if enabled and need == "manage" and user.get("role") == "agent":
        return False
    if not enabled:
        return _legacy_access(project_id, user, need)
    if sees_all_projects(user):
        return True
    if config.mode() == "dual" and not _in_database(project_id):
        return _legacy_access(project_id, user, need)
    uid = identity.user_id(user)
    if not uid:
        return False
    with db.read_connection() as conn:
        member = conn.execute("select role from project_members where project_id=%s and user_id=%s", (project_id, uid)).fetchone()
    if not member:
        return False
    return need == "read" or need == "comment" and member["role"] != "viewer" or (
        need == "edit" and member["role"] in ("lead", "estimator")) or need == "manage" and member["role"] == "lead"
