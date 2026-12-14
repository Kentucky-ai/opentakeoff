"""Every per-project route answers only the people who may see that project: admins,
leads and the read-only owner seat see all of them; an estimator only their own. The
owner seat can read but never change a project."""
import pytest
from fastapi.testclient import TestClient

import main
import users

import agent_tokens
import config
import db
import otp_users
import store
from collab import context, projection
try:
    from collab.team.engine import apply_ops
except ImportError:   # the open-source build has no Team code; the tests that use it need Postgres and skip there
    apply_ops = None
try:
    from collab.team.importing import import_project
except ImportError:   # the open-source build has no Team code; the tests that use it need Postgres and skip there
    import_project = None
try:
    from collab.team.members import set_member
except ImportError:   # the open-source build has no Team code; the tests that use it need Postgres and skip there
    set_member = None
from project_access import can_access
from test_db import database


def _client(name=None):
    c = TestClient(main.app)          # conftest signs in as the admin seat
    if name:
        c.cookies.set("spline_session", users.make_token(name))
    return c


@pytest.fixture
def pid():
    r = _client().post("/api/projects", json={"name": "Sample Office Building"})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def test_estimator_cannot_open_someone_elses_project(pid):
    sam = _client("Sam Estimator")
    for path in (f"/api/projects/{pid}", f"/api/projects/{pid}/model", f"/api/projects/{pid}/canvas/annotations"):
        assert sam.get(path).status_code == 403, path
    assert sam.post(f"/api/projects/{pid}/estimate").status_code == 403
    assert pid not in [p["id"] for p in sam.get("/api/projects").json()]


def test_estimator_reaches_their_own_project():
    sam = _client("Sam Estimator")
    own = sam.post("/api/projects", json={"name": "Sam's job"}).json()["id"]
    assert sam.get(f"/api/projects/{own}").status_code == 200


def test_lead_and_admin_see_every_project(pid):
    assert _client("Lee Lead").get(f"/api/projects/{pid}").status_code == 200
    assert _client().get(f"/api/projects/{pid}").status_code == 200


def test_owner_seat_reads_but_cannot_change(pid):
    olive = _client("Olive Owner")
    assert olive.get(f"/api/projects/{pid}").status_code == 200
    assert olive.post(f"/api/projects/{pid}/archive", json={"archived": True}).status_code == 403


def test_unknown_project_still_404s_and_anonymous_still_401s():
    assert _client().get("/api/projects/does-not-exist").status_code == 404
    anon = TestClient(main.app)
    anon.cookies.clear()
    assert anon.get("/api/projects/does-not-exist").status_code == 401


@pytest.fixture
def team(database, monkeypatch, tmp_path):
    monkeypatch.setenv("OTP_COLLAB_STORE", "postgres")
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    rows = [{"email": f"{name.split()[0].lower()}@example.invalid", "name": name, "role": role}
            for name, role in config.ROSTER.items()]
    monkeypatch.setattr(otp_users, "load", lambda: rows)
    db.migrate()
    project = _client().post("/api/projects", json={"name": "Maple Clinic"})
    project.raise_for_status()
    return project.json()["id"], rows


@pytest.mark.parametrize("role,edit,manage,comment", [("viewer", False, False, False), ("reviewer", False, False, True),
                        ("estimator", True, False, True), ("lead", True, True, True)])
def test_project_role_permissions_and_board(team, role, edit, manage, comment):
    pid, _ = team
    admin, sam = _client(), _client("Sam Estimator")
    path = f"/api/projects/{pid}"
    response = admin.post(path + "/members", json={"user_id": "sam@example.invalid", "role": role})
    response.raise_for_status()
    assert sam.get(path).status_code == 200
    assert pid in [p["id"] for p in sam.get("/api/projects").json()]
    assert (sam.post(path + "/status", json={"status": "in_review"}).status_code == 200) == edit
    assert (sam.post(path + "/members", json={"user_id": "lee@example.invalid", "role": "viewer"}).status_code == 200) == manage
    user = {"name": "Sam Estimator", "user_id": "sam@example.invalid", "role": "estimator"}
    assert can_access(pid, user, "comment") == comment
    assert sam.get(path + "/members").json()["can_manage"] == manage
    assert sam.get(path).json()["collaboration"] == {"can_edit": edit, "can_manage": manage}


def test_unassigned_has_no_access_and_removal_is_immediate(team):
    pid, _ = team
    path = f"/api/projects/{pid}"
    sam, admin = _client("Sam Estimator"), _client()
    assert sam.get(path).status_code == 403
    admin.post(path + "/members", json={"user_id": "sam@example.invalid", "role": "estimator"}).raise_for_status()
    assert sam.get(path).status_code == 200
    admin.delete(path + "/members/sam@example.invalid").raise_for_status()
    assert sam.get(path).status_code == 403
    assert pid not in [p["id"] for p in sam.get("/api/projects").json()]
    with db.read_connection() as conn:
        assert conn.execute("select deleted from entities where project_id=%s and kind='member' and id='sam@example.invalid'", (pid,)).fetchone()["deleted"]
        assert conn.execute("select count(*) as n from change_log where project_id=%s and kind='member' and entity_id='sam@example.invalid'", (pid,)).fetchone()["n"] == 2
    # Re-adding a known account restores the membership tombstone at the current version.
    admin.post(path + "/members", json={"user_id": "sam@example.invalid", "role": "reviewer"}).raise_for_status()
    assert sam.get(path).status_code == 200


def test_renaming_keeps_session_membership_and_current_company_role(team):
    pid, rows = team
    set_member(pid, "sam@example.invalid", "estimator")
    sam = _client("Sam Estimator")
    row = next(row for row in rows if row["email"] == "sam@example.invalid")
    row["name"] = "Robin"
    assert sam.get(f"/api/projects/{pid}").status_code == 200
    assert sam.get("/api/me").json()["name"] == "Robin"
    row["disabled"] = True
    assert sam.get(f"/api/projects/{pid}").status_code == 401


def test_company_manager_lead_and_owner_permissions(team):
    pid, _ = team
    assert _client().get(f"/api/projects/{pid}/members").json()["can_manage"]
    assert _client("Lee Lead").get(f"/api/projects/{pid}/members").json()["can_manage"]
    owner = _client("Olive Owner")
    assert owner.get(f"/api/projects/{pid}").status_code == 200
    assert owner.post(f"/api/projects/{pid}/members", json={"user_id": "sam@example.invalid", "role": "lead"}).status_code == 403
    assert owner.post("/api/projects", json={"name": "Maple Clinic"}).status_code == 403


def test_demoted_company_manager_cannot_use_old_cookie_for_manager_actions(team):
    pid, rows = team
    manager = _client()
    next(row for row in rows if row["email"] == "pat@example.invalid")["role"] = "estimator"
    # Project lead membership still permits editing, but not company manager actions.
    assert manager.get(f"/api/projects/{pid}").status_code == 200
    response = manager.post(f"/api/projects/{pid}/owner", json={"owner": "Sam Estimator"})
    assert response.status_code == 403


def test_delegated_agent_uses_membership_and_survives_rename(team):
    pid, rows = team
    set_member(pid, "sam@example.invalid", "estimator")
    token = agent_tokens.mint("Sam Estimator")
    agent = _client()
    agent.cookies.clear()
    agent.headers["X-Spline-Agent-Token"] = token
    assert agent.get(f"/api/projects/{pid}").status_code == 200
    assert agent.post(f"/api/projects/{pid}/members", json={"user_id": "lee@example.invalid", "role": "viewer"}).status_code == 403
    next(row for row in rows if row["email"] == "sam@example.invalid")["name"] = "Robin"
    assert agent.get("/api/me").json()["on_behalf_of"] == "Robin"
    set_member(pid, "sam@example.invalid", "viewer")
    assert agent.post(f"/api/projects/{pid}/status", json={"status": "in_review"}).status_code == 403
    set_member(pid, "sam@example.invalid", None)
    assert agent.get(f"/api/projects/{pid}").status_code == 403


def test_turn_delegation_uses_explicit_stable_id(team):
    _, rows = team
    token = agent_tokens.mint_turn("Sam Estimator", user_id="sam@example.invalid")
    try:
        next(row for row in rows if row["email"] == "sam@example.invalid")["name"] = "Robin"
        assert agent_tokens.lookup_identity(token)["name"] == "Robin"
    finally:
        agent_tokens.revoke_turn(token)
    assert agent_tokens.lookup_identity(token) is None
    # A new turn after a rename must not require the old name-based roster entry.
    token = agent_tokens.mint_turn("Robin", user_id="sam@example.invalid")
    assert agent_tokens.lookup_identity(token)["user_id"] == "sam@example.invalid"
    agent_tokens.revoke_turn(token)


def test_duplicate_display_names_cannot_alias_access_or_financial_conflicts(team):
    pid, rows = team
    rows.append({"email": "other@example.invalid", "name": "Sam Estimator", "role": "estimator"})
    set_member(pid, "sam@example.invalid", "estimator")
    first, second = _client(), _client()
    first.cookies.set("spline_session", users.make_token("Sam Estimator", user_id="sam@example.invalid"))
    second.cookies.set("spline_session", users.make_token("Sam Estimator", user_id="other@example.invalid"))
    assert first.get(f"/api/projects/{pid}").status_code == 200
    assert second.get(f"/api/projects/{pid}").status_code == 403
    assert _client("Sam Estimator").get(f"/api/projects/{pid}").status_code == 401
    a = {"by": "Sam Estimator", "actor_kind": "user", "actor_id": "sam@example.invalid"}
    b = {**a, "actor_id": "other@example.invalid"}
    created = apply_ops(pid, [{"kind": "addon", "id": "a", "op": "create", "fields": {"qty": 1}}], actor=a, base_seq=None)
    apply_ops(pid, [{"kind": "addon", "id": "a", "op": "update", "fields": {"qty": 2}}], actor=b, base_seq=created["seq"])
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as error:
        apply_ops(pid, [{"kind": "addon", "id": "a", "op": "update", "fields": {"qty": 3}}], actor=a, base_seq=created["seq"])
    assert error.value.detail["error"] == "field_conflict"


def test_financial_ownership_and_idempotency_survive_rename(team):
    pid, _ = team
    actor = {"by": "Dana", "actor_kind": "user", "actor_id": "dana@example.invalid"}
    first = apply_ops(pid, [{"kind": "addon", "id": "a", "op": "create", "fields": {"qty": 1}}], actor=actor, base_seq=None)
    op = {"kind": "addon", "id": "a", "op": "update", "fields": {"qty": 3}, "client_op_id": "gesture-1"}
    updated = apply_ops(pid, [op], actor=actor, base_seq=first["seq"])
    renamed = {**actor, "by": "Robin"}
    assert apply_ops(pid, [op], actor=renamed, base_seq=first["seq"]) == updated
    assert apply_ops(pid, [{"kind": "addon", "id": "a", "op": "update", "fields": {"qty": 5}}], actor=renamed, base_seq=first["seq"])["seq"] > updated["seq"]


def test_estimate_decision_conflict_check_uses_stable_identity_after_rename(team):
    from modules.estimator_guide import pipeline
    from modules.estimator_guide.model import EstimateAddon, WorksheetModel

    pid, rows = team
    set_member(pid, "sam@example.invalid", "estimator")
    pipeline.save_model(pid, WorksheetModel(project_id=pid, addons=[EstimateAddon(id="a", name="Allowance", qty=1)]), by="system:seed")
    sam = _client("Sam Estimator")
    path = f"/api/projects/{pid}/edit"
    sam.post(path, json={"target": "addon_update", "id": "a", "fields": {"qty": 2}, "base_rev": 1}).raise_for_status()
    next(row for row in rows if row["email"] == "sam@example.invalid")["name"] = "Robin"
    response = sam.post(path, json={"target": "addon_update", "id": "a", "fields": {"qty": 3}, "base_rev": 1})
    response.raise_for_status()
    assert response.json()["addons"][0]["qty"] == 3
    assert projection.decisions(pid)[-1]["actor_id"] == "sam@example.invalid"


def test_id_membership_survives_display_name_change(team, monkeypatch):
    pid, _ = team
    set_member(pid, "user_synthetic", "estimator")
    user = {"name": "Dana", "role": "estimator", "user_id": "user_synthetic"}
    assert can_access(pid, user, "edit")
    user["name"] = "Robin"
    assert can_access(pid, user, "edit")
    other = {**user, "user_id": "user_other"}
    assert not can_access(pid, other, "read")


def test_apply_rechecks_permissions_after_middleware(team):
    pid, _ = team
    set_member(pid, "sam@example.invalid", "estimator")
    user = {"name": "Sam Estimator", "role": "estimator", "user_id": "sam@example.invalid"}
    assert can_access(pid, user, "edit")
    set_member(pid, "sam@example.invalid", "viewer")
    actor = {"by": "Sam Estimator", "actor_kind": "user", "actor_id": "sam@example.invalid"}
    token = context.ACTOR.set({**actor, "user": user})
    from fastapi import HTTPException
    try:
        with pytest.raises(HTTPException) as error:
            apply_ops(pid, [{"kind": "addon", "id": "a", "op": "create", "fields": {"qty": 1}}], actor=actor, base_seq=None)
        assert error.value.status_code == 403
    finally:
        context.ACTOR.reset(token)


def test_apply_rechecks_company_role_after_request_authentication(team):
    from fastapi import HTTPException

    pid, rows = team
    user = {"name": "Pat Manager", "role": "precon_manager", "user_id": "pat@example.invalid"}
    # Remove project lead membership, then demote the company manager while a write waits.
    set_member(pid, "pat@example.invalid", None)
    next(row for row in rows if row["email"] == "pat@example.invalid")["role"] = "estimator"
    actor = {"by": "Pat Manager", "actor_kind": "user", "actor_id": "pat@example.invalid"}
    token = context.ACTOR.set({**actor, "user": user})
    try:
        with pytest.raises(HTTPException) as error:
            apply_ops(pid, [{"kind": "addon", "id": "a", "op": "create", "fields": {"qty": 1}}], actor=actor, base_seq=None)
        assert error.value.status_code == 403
    finally:
        context.ACTOR.reset(token)


def test_a_stale_roster_cannot_elevate_signed_role_after_membership_removal(team, monkeypatch):
    from fastapi import HTTPException

    pid, _ = team
    set_member(pid, "user_synthetic", "estimator")
    user = {"name": "Dana", "role": "estimator", "user_id": "user_synthetic"}
    assert can_access(pid, user, "edit")
    set_member(pid, "user_synthetic", None)
    monkeypatch.setattr("collab.identity.by_id", lambda _: {"name": "Dana", "role": "precon_manager", "user_id": "user_synthetic"})
    actor = {"by": "Dana", "actor_kind": "user", "actor_id": "user_synthetic"}
    token = context.ACTOR.set({**actor, "user": user})
    try:
        with pytest.raises(HTTPException) as error:
            apply_ops(pid, [{"kind": "addon", "id": "a", "op": "create", "fields": {"qty": 1}}], actor=actor, base_seq=None)
        assert error.value.status_code == 403
    finally:
        context.ACTOR.reset(token)


def test_import_migrates_unique_owner_claim_and_assignment_to_leads(team, tmp_path):
    import json
    _, _ = team
    project = {"id": "legacy", "name": "Maple Clinic", "owner": "Sam Estimator", "bid": {"claimed_by": "Lee Lead"}, "assigned_to": "Olive Owner"}
    path = store.PROJECTS_DIR / "legacy" / "project.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(project))
    result = import_project("legacy")
    assert result["unresolved_members"] == 0
    with db.read_connection() as conn:
        rows = conn.execute("select user_id,role from project_members where project_id='legacy' order by user_id").fetchall()
    assert rows == [{"user_id": uid + "@example.invalid", "role": "lead"} for uid in ("lee", "olive", "sam")]
    assert projection.project_record("legacy") == project


def test_member_picker_returns_only_public_active_account_fields(team):
    pid, rows = team
    rows[1]["pw"] = "synthetic-password-hash"
    result = _client().get(f"/api/projects/{pid}/members").json()
    assert "pw" not in repr(result) and "synthetic-password-hash" not in repr(result)
    assert _client().post(f"/api/projects/{pid}/members", json={"user_id": "missing@example.invalid", "role": "lead"}).status_code == 422


def test_ambiguous_legacy_owner_is_reported_without_granting_membership(team):
    import json
    _, rows = team
    rows.append({"email": "other@example.invalid", "name": "Sam Estimator", "role": "estimator"})
    project = {"id": "legacy", "name": "Maple Clinic", "owner": "Sam Estimator"}
    path = store.PROJECTS_DIR / "legacy" / "project.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(project))
    assert import_project("legacy")["unresolved_members"] == 1
    with db.read_connection() as conn:
        assert conn.execute("select count(*) as n from project_members where project_id='legacy'").fetchone()["n"] == 0


def test_repeat_import_preserves_deliberate_member_removal(team):
    import json
    _, _ = team
    project = {"id": "legacy", "name": "Maple Clinic", "owner": "Sam Estimator"}
    path = store.PROJECTS_DIR / "legacy" / "project.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(project))
    import_project("legacy")
    set_member("legacy", "sam@example.invalid", None)
    before = import_project("legacy")["seq"]
    assert import_project("legacy")["seq"] == before
    assert not can_access("legacy", {"role": "estimator", "user_id": "sam@example.invalid"}, "read")


def test_private_assistant_history_uses_id_across_renames_and_revocation(team):
    import assistant_history as ah

    pid, rows = team
    set_member(pid, "sam@example.invalid", "estimator")
    sam = _client("Sam Estimator")
    legacy = ah.create(pid, "Sam Estimator")
    path = f"/api/assistant/conversations/{legacy['id']}?project_id={pid}"
    assert sam.get(path).status_code == 200
    assert ah.get(pid, "sam@example.invalid", legacy["id"])["user"] == "sam@example.invalid"
    next(row for row in rows if row["email"] == "sam@example.invalid")["name"] = "Robin"
    assert sam.get(path).status_code == 200
    set_member(pid, "sam@example.invalid", None)
    assert sam.get(path).status_code == 403


def test_duplicate_names_cannot_read_each_others_private_conversations(team):
    import assistant_history as ah

    pid, rows = team
    rows.append({"email": "other@example.invalid", "name": "Sam Estimator", "role": "estimator"})
    for uid in ("sam@example.invalid", "other@example.invalid"):
        set_member(pid, uid, "estimator")
    a, b = _client(), _client()
    a.cookies.set("spline_session", users.make_token("Sam Estimator", user_id="sam@example.invalid"))
    b.cookies.set("spline_session", users.make_token("Sam Estimator", user_id="other@example.invalid"))
    conv, _ = main._assistant_history(main.ChatBody(project_id=pid, message="Synthetic note"),
                                     {"name": "Sam Estimator", "user_id": "sam@example.invalid"})
    path = f"/api/assistant/conversations/{conv['id']}?project_id={pid}"
    assert a.get(path).status_code == 200
    assert b.get(path).status_code == 404
    ambiguous = ah.create(pid, "Sam Estimator")
    path = f"/api/assistant/conversations/{ambiguous['id']}?project_id={pid}"
    assert a.get(path).status_code == 404 and b.get(path).status_code == 404


def test_display_name_equal_to_another_account_id_cannot_adopt_private_history(team):
    import assistant_history as ah

    pid, rows = team
    rows.append({"email": "other@example.invalid", "name": "sam@example.invalid", "role": "estimator"})
    for uid in ("sam@example.invalid", "other@example.invalid"):
        set_member(pid, uid, "estimator")
    conv = ah.create(pid, "sam@example.invalid")
    other = _client()
    other.cookies.set("spline_session", users.make_token("sam@example.invalid", user_id="other@example.invalid"))
    assert other.get(f"/api/assistant/conversations/{conv['id']}?project_id={pid}").status_code == 404


def test_stable_private_history_remains_readable_after_files_fallback(team, monkeypatch):
    import json
    import assistant_history as ah

    pid, _ = team
    set_member(pid, "sam@example.invalid", "estimator")
    conv = ah.create(pid, "sam@example.invalid")
    sam = _client("Sam Estimator")
    monkeypatch.setenv("OTP_COLLAB_STORE", "files")
    # Restored files carry their own project permissions after a storage switch.
    record = store.PROJECTS_DIR / pid / "project.json"
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text(json.dumps({"id": pid, "name": "Sample clinic", "assigned_to": "Sam Estimator"}))
    path = f"/api/assistant/conversations/{conv['id']}?project_id={pid}"
    assert sam.get(path).status_code == 200
    listed = sam.get(f"/api/assistant/conversations?project_id={pid}").json()["conversations"]
    assert [row["id"] for row in listed] == [conv["id"]]
    restored, _ = main._assistant_history(main.ChatBody(project_id=pid, message="Continue", conversation_id=conv["id"]),
                                          {"name": "Sam Estimator", "user_id": "sam@example.invalid"})
    assert restored["user"] == "sam@example.invalid"


def test_owner_seat_cannot_create_or_import_projects():
    """Collection routes name no project, so the per-project check never saw them: the
    read-only owner seat must be refused on any write there too (create, import-archive)."""
    olive = _client("Olive Owner")
    assert olive.post("/api/projects", json={"name": "Nope"}).status_code == 403
    r = olive.post("/api/projects/import-archive", files={"file": ("a.otk", b"x")})
    assert r.status_code == 403 and r.json()["detail"] == "This seat is read-only."
    assert olive.get("/api/projects").status_code == 200
    # the other seats keep creating
    assert _client("Sam Estimator").post("/api/projects", json={"name": "Sam's"}).status_code == 200


def test_owner_seat_can_read_the_priced_estimate(pid):
    """The Estimate tab loads prices for the read-only owner seat. The route answers GET (the
    SPA uses it) and the owner write gate refuses POST, so a client that POSTs shows the
    owner a 'This seat is read-only' banner instead of the priced lines."""
    olive = _client("Olive Owner")
    assert olive.get(f"/api/projects/{pid}/priced-estimate").status_code != 403
    assert olive.post(f"/api/projects/{pid}/priced-estimate").status_code == 403
