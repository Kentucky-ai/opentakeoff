"""Hosted OpenTakeoff seats: one person per account, email + password.

A shared-password name picker is right for a
small in-house department, wrong for paid seats (the roster would be readable by anyone
who opens the tenant URL, and a seat could be shared). A hosted tenant keeps its seats in
``<workspace>/otp_users.json``:

    [{"email": "pat@acme.com", "name": "Pat Doe", "role": "precon_manager", "pw": "scrypt$..."}]

``precon_manager`` is the customer's admin seat; everyone else is ``estimator``. Seats are
added with ``scripts/otp_user.py`` (Kentucky AI provisions them — the seat count is what the
customer pays for) and the roster is read at startup into ``config.ROSTER`` so every
existing role check keeps working unchanged.
"""
from __future__ import annotations
import durable

import base64
import hashlib
import hmac
import json
import os
import secrets
from contextlib import contextmanager
from pathlib import Path

import config
from collab.workspace import Lock as _WorkspaceLock

# precon_manager = company admin; lead = estimator who works the whole board;
# owner = read-only company view (deps.py gives each its access).
ROLES = ("precon_manager", "lead", "estimator", "owner")
_N, _R, _P = 2 ** 14, 8, 1
_REPLICA_LOCK = _WorkspaceLock("otp_users")


def users_path() -> Path:
    return Path(config.WORKSPACE_DIR) / "otp_users.json"


def load() -> list[dict]:
    from collab import workspace
    if workspace.enabled(): return workspace.read_json(users_path(), [])
    p = users_path()
    if not p.exists():
        return []
    try:
        data = json.loads(p.read_text())
    except (OSError, ValueError):
        return []
    return [u for u in data if isinstance(u, dict) and u.get("email") and u.get("name")]


def session_seat(name: str, user_id: str = "") -> dict | None:
    """Resolve a cookie against the current seats. A legacy display name must be unique."""
    raw = load()
    rows = [row for row in (raw if isinstance(raw, list) else [])
            if isinstance(row, dict) and isinstance(row.get("email"), str) and isinstance(row.get("name"), str)]
    if user_id:
        matches = [row for row in rows if row["email"].strip().lower() == user_id]
    else:
        matches = [row for row in rows if row["name"] == name]
    return matches[0] if len(matches) == 1 and not matches[0].get("disabled") else None


@contextmanager
def locked():
    """Serialize seat updates, including the separate CLI process."""
    from collab import workspace
    if workspace.enabled():
        with _REPLICA_LOCK:
            yield
    else:
        from platform_compat import fcntl
        path = users_path().with_suffix(".lock")
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            yield


def save(rows: list[dict]) -> None:
    from collab import workspace
    if workspace.enabled(): return workspace.write_json(users_path(), rows)
    p = users_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(rows, indent=1))
    os.chmod(tmp, 0o600)
    durable.replace(tmp, p)


def hash_password(pw: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(pw.encode(), salt=salt, n=_N, r=_R, p=_P, dklen=32)
    return "scrypt$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(dk).decode()


def check_password(pw: str, stored: str) -> bool:
    try:
        scheme, salt_b64, dk_b64 = stored.split("$")
    except ValueError:
        return False
    if scheme != "scrypt":
        return False
    dk = hashlib.scrypt(pw.encode(), salt=base64.b64decode(salt_b64), n=_N, r=_R, p=_P, dklen=32)
    return hmac.compare_digest(dk, base64.b64decode(dk_b64))


def authenticate(email: str, pw: str) -> dict | None:
    """The seat for this email + password, or None. Runs the hash even for an unknown
    email so a miss and a wrong password take the same time."""
    email = (email or "").strip().lower()
    row = next((u for u in load() if u["email"].lower() == email), None)
    ok = check_password(pw or "", row["pw"] if row else hash_password("x"))
    return row if (row and ok and not row.get("disabled")) else None


def record_terms(email: str, version: str) -> None:
    """Stamp the seat's acceptance of the Terms (version + UTC time) — the clickwrap record."""
    with locked():
        _record_terms(email, version)


def _record_terms(email, version):
    import datetime
    rows = load()
    for u in rows:
        if u["email"].lower() == (email or "").strip().lower():
            u["terms_version"] = version
            u["terms_accepted_at"] = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    save(rows)


def roster() -> dict[str, str]:
    """{display name: role} for the enabled seats — what ``config.ROSTER`` holds on a tenant."""
    seats = {u["name"]: (u.get("role") if u.get("role") in ROLES else "estimator")
             for u in load() if not u.get("disabled")}
    import local_mode
    if local_mode.enabled():
        # The desktop app's one person (local_mode.py): always a seat, never stored in the seat file.
        seats.setdefault(local_mode.user_name(), local_mode.LOCAL_ROLE)
    return seats
