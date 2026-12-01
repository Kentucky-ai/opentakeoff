"""The connected-mailbox records (inbox.sqlite3 `mailboxes`; the tokens are in tokens.py, never here).

A person connects their own mailbox (owner = their stable account id); a company admin may also connect a shared one
(estimating@, shared=1). Everyone sees that the shared box is connected and its address; only its connector's account
or an admin manages a personal one, and only an admin a shared one.
"""
from __future__ import annotations

import secrets
import time

import inbox

FILTER_MODES = ("job", "label")
PUBLIC = ("id", "provider", "address", "owner_name", "shared", "created_at", "last_sync", "last_error", "status",
          "filter_mode", "filter_label", "filter_label_name", "kept", "skipped")


def owner_key(user: dict) -> str:
    """A person's stable key: the account id when there is one (collab), else the sign-in email or name."""
    from collab import identity
    uid = identity.user_id(user or {})
    if uid:
        return f"id:{uid}"
    if (user or {}).get("email"):
        return f"email:{user['email'].strip().lower()}"
    return f"name:{(user or {}).get('name') or ''}"


def is_person(user: dict) -> bool:
    return bool(user) and user.get("role") not in ("agent", "service", "system")


def _dict(r) -> dict:
    return {k: r[k] for k in r.keys()}


def public(row: dict) -> dict:
    out = {k: row.get(k) for k in PUBLIC}
    out["shared"] = bool(row.get("shared"))
    return out


def get(mailbox_id: str) -> dict | None:
    with inbox.connection() as conn:
        r = conn.execute("SELECT * FROM mailboxes WHERE id=?", (mailbox_id,)).fetchone()
    return _dict(r) if r else None


def all_rows() -> list[dict]:
    with inbox.connection() as conn:
        return [_dict(r) for r in conn.execute("SELECT * FROM mailboxes ORDER BY created_at").fetchall()]


def connected() -> list[dict]:
    return [r for r in all_rows() if r["status"] == "connected"]


def visible(user: dict, admin: bool) -> dict:
    """What this person sees: their own mailboxes, the shared ones, and (an admin) everyone's, to disconnect them."""
    me = owner_key(user)
    rows = all_rows()
    return {"mine": [public(r) for r in rows if not r["shared"] and r["owner"] == me],
            "shared": [public(r) for r in rows if r["shared"]],
            "others": [public(r) for r in rows if admin and not r["shared"] and r["owner"] != me]}


def can_manage(row: dict, user: dict, admin: bool) -> bool:
    if row["shared"]:
        return admin
    return admin or row["owner"] == owner_key(user)


def for_sending(user: dict) -> dict | None:
    """The mailbox a person's email leaves from: their own connected one, else the company's shared one."""
    me = owner_key(user)
    rows = connected()
    return (next((r for r in rows if not r["shared"] and r["owner"] == me), None)
            or next((r for r in rows if r["shared"]), None))


def upsert(provider: str, address: str, *, owner: str, owner_name: str, shared: bool) -> dict:
    """The record for this provider + address + owner (a reconnect keeps its id, settings and sync position)."""
    address = address.strip().lower()
    with inbox.connection() as conn:
        r = conn.execute("SELECT id FROM mailboxes WHERE provider=? AND address=? AND shared=? AND (shared=1 OR owner=?)",
                         (provider, address, 1 if shared else 0, owner)).fetchone()
        if r:
            conn.execute("UPDATE mailboxes SET status='connected', last_error='', owner=?, owner_name=? WHERE id=?",
                         (owner, owner_name[:120], r["id"]))
            mid = r["id"]
        else:
            mid = "mbx_" + secrets.token_hex(8)
            conn.execute("INSERT INTO mailboxes (id, provider, address, owner, owner_name, shared, created_at) VALUES (?,?,?,?,?,?,?)",
                         (mid, provider, address, owner, owner_name[:120], 1 if shared else 0, time.time()))
    return get(mid)


def update(mailbox_id: str, **fields) -> dict | None:
    allowed = {"cursor", "last_sync", "last_ok", "last_error", "status", "filter_mode", "filter_label", "filter_label_name",
               "kept", "skipped"}
    sets = {k: v for k, v in fields.items() if k in allowed}
    if sets:
        with inbox.connection() as conn:
            conn.execute(f"UPDATE mailboxes SET {', '.join(f'{k}=?' for k in sets)} WHERE id=?", (*sets.values(), mailbox_id))
    return get(mailbox_id)


def remove(mailbox_id: str) -> None:
    """The record goes; mail already stored from it stays in the Inbox (it is the company's job mail)."""
    with inbox.connection() as conn:
        conn.execute("DELETE FROM mailboxes WHERE id=?", (mailbox_id,))
