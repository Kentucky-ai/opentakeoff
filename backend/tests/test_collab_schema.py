"""The initial collaboration schema preserves versions, attribution and isolation."""
import pytest

psycopg = pytest.importorskip("psycopg")   # optional driver: a files-only venv skips these
from psycopg.types.json import Jsonb  # noqa: E402

import db  # noqa: E402
from test_db import database  # noqa: E402  (shared isolated-schema fixture)


@pytest.fixture
def schema(database, tmp_path):
    # Pin the initial schema contract; later additive migrations have separate tests.
    (tmp_path / "0001_collab.sql").write_text((db.MIGRATIONS_DIR / "0001_collab.sql").read_text())
    assert db.migrate(tmp_path) == ["0001_collab.sql"]
    assert db.migrate(tmp_path) == []
    with db.transaction() as conn:
        conn.execute("insert into projects (id) values ('p1'), ('p2')")


def _log(conn, seq, *, project="p1", op_id=None, actor_kind="user"):
    return conn.execute("""insert into change_log
        (project_id, seq, actor, actor_kind, client_op_id, op, kind, entity_id, before, after,
         on_behalf_of, session_id, group_id)
        values (%s, %s, 'Dana', %s, %s, 'update', 'scope_item', 's1', %s, %s,
                'Robin', 'session-1', 'gesture-1') returning *""",
        (project, seq, actor_kind, op_id, Jsonb({"qty": 3}), Jsonb({"qty": 5}))).fetchone()


def test_project_sequence_and_timestamp_defaults(schema):
    with db.transaction() as conn:
        rows = conn.execute("select * from projects order by id").fetchall()
    assert [row["seq"] for row in rows] == [0, 0]
    assert all(row["created_at"].tzinfo for row in rows)


def test_versioned_entity_roundtrip_and_defaults(schema):
    data = {"id": "s1", "measure": {"area_sf": 50}, "notes": "Synthetic scope"}
    versions = {"measure.area_sf": 2, "notes": 3}
    with db.transaction() as conn:
        row = conn.execute("""insert into entities
            (project_id, kind, id, data, field_versions, version, order_key)
            values ('p1', 'scope_item', 's1', %s, %s, 3, 'a0') returning *""",
            (Jsonb(data), Jsonb(versions))).fetchone()
        default = conn.execute("""insert into entities (project_id, kind, id, data, version)
            values ('p1', 'rfi', 'r1', '{}', 0) returning *""").fetchone()
    assert row["data"] == data and row["field_versions"] == versions
    assert row["version"] == 3 and row["order_key"] == "a0" and row["deleted"] is False
    assert default["field_versions"] == {} and default["deleted"] is False


def test_entity_primary_key_scopes_kind_and_project(schema):
    with db.transaction() as conn:
        for project, kind in [("p1", "shape"), ("p1", "scope_item"), ("p2", "shape")]:
            conn.execute("insert into entities (project_id, kind, id, data, version) values (%s, %s, 'same', '{}', 1)", (project, kind))
    with pytest.raises(psycopg.errors.UniqueViolation):
        with db.transaction() as conn:
            conn.execute("insert into entities (project_id, kind, id, data, version) values ('p1', 'shape', 'same', '{}', 1)")
    with db.transaction() as conn:
        assert conn.execute("select count(*) as n from entities").fetchone()["n"] == 3


def test_change_log_preserves_attribution_and_changed_fields(schema):
    with db.transaction() as conn:
        row = _log(conn, 1, op_id="op-1", actor_kind="agent")
    assert row["before"] == {"qty": 3} and row["after"] == {"qty": 5}
    assert row["actor"] == "Dana" and row["actor_kind"] == "agent"
    assert row["on_behalf_of"] == "Robin" and row["session_id"] == "session-1"
    assert row["group_id"] == "gesture-1" and row["ts"].tzinfo


def test_idempotency_keys_and_sequences_are_project_scoped(schema):
    with db.transaction() as conn:
        _log(conn, 1, op_id="same-op")
        _log(conn, 1, project="p2", op_id="same-op")
        _log(conn, 2)
        _log(conn, 3)  # legacy/import entries may omit client operation IDs
    with pytest.raises(psycopg.errors.UniqueViolation):
        with db.transaction() as conn:
            _log(conn, 4, op_id="same-op")
    with pytest.raises(psycopg.errors.UniqueViolation):
        with db.transaction() as conn:
            _log(conn, 1, op_id="different-op")
    with db.transaction() as conn:
        assert conn.execute("select count(*) as n from change_log").fetchone()["n"] == 4


@pytest.mark.parametrize("kind", ["user", "agent", "service", "system"])
def test_actor_kinds(schema, kind):
    with db.transaction() as conn:
        assert _log(conn, 1, actor_kind=kind)["actor_kind"] == kind


def test_invalid_actor_kind_refused(schema):
    with pytest.raises(psycopg.errors.CheckViolation):
        with db.transaction() as conn:
            _log(conn, 1, actor_kind="unknown")


@pytest.mark.parametrize("role", ["lead", "estimator", "reviewer", "viewer"])
def test_member_roles_and_stable_ids(schema, role):
    with db.transaction() as conn:
        row = conn.execute("""insert into project_members (project_id, user_id, role, added_by)
            values ('p1', 'dana@example.invalid', %s, 'Robin') returning *""", (role,)).fetchone()
    assert row["user_id"] == "dana@example.invalid" and row["role"] == role
    assert row["added_by"] == "Robin" and row["added_at"].tzinfo


def test_invalid_role_and_duplicate_member_refused(schema):
    with db.transaction() as conn:
        conn.execute("insert into project_members (project_id, user_id, role, added_by) values ('p1', 'user-1', 'lead', 'Dana')")
    with pytest.raises(psycopg.errors.CheckViolation):
        with db.transaction() as conn:
            conn.execute("insert into project_members (project_id, user_id, role, added_by) values ('p1', 'user-2', 'owner', 'Dana')")
    with pytest.raises(psycopg.errors.UniqueViolation):
        with db.transaction() as conn:
            conn.execute("insert into project_members (project_id, user_id, role, added_by) values ('p1', 'user-1', 'viewer', 'Dana')")


@pytest.mark.parametrize("query", [
    "insert into entities (project_id, kind, id, data, version) values ('missing', 'shape', 's', '{}', 0)",
    "insert into change_log (project_id, seq, actor, actor_kind, op, kind, entity_id) values ('missing', 1, 'Dana', 'user', 'create', 'shape', 's')",
    "insert into project_members (project_id, user_id, role, added_by) values ('missing', 'user-1', 'lead', 'Dana')",
    "insert into checkpoints (project_id, seq, snapshot) values ('missing', 1, '{}')",
])
def test_children_require_existing_project(schema, query):
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        with db.transaction() as conn:
            conn.execute(query)


def test_checkpoints_roundtrip_and_key(schema):
    snapshot = {"scope_items": [{"id": "s1", "measure": {"area_sf": 50}}], "annotations": {"shapes": []}}
    with db.transaction() as conn:
        row = conn.execute("insert into checkpoints (project_id, seq, snapshot) values ('p1', 10, %s) returning *", (Jsonb(snapshot),)).fetchone()
    assert row["snapshot"] == snapshot
    with pytest.raises(psycopg.errors.UniqueViolation):
        with db.transaction() as conn:
            conn.execute("insert into checkpoints (project_id, seq, snapshot) values ('p1', 10, '{}')")
