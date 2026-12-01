"""A connected mailbox's OAuth tokens, encrypted at rest with the workspace's OTP_SECRET_KEY: the same Fernet key and
the same workspace-document path as the Kentucky AI token (sealed_store.py), so the nightly backup carries ciphertext only.
Tokens are read here and in oauth.py; nothing else sees them, and nothing logs them."""
from __future__ import annotations
import durable

import json
import os
import re
import tempfile
from pathlib import Path

import config

_ID = re.compile(r"^mbx_[a-f0-9]{16}$")


def _path(mailbox_id: str) -> Path:
    if not _ID.fullmatch(mailbox_id or ""):
        raise ValueError("invalid mailbox id")
    return Path(config.WORKSPACE_DIR) / "secrets" / "mailboxes" / f"{mailbox_id}.enc"


def save(mailbox_id: str, data: dict) -> None:
    import sealed_store
    p = _path(mailbox_id)
    sealed = sealed_store._fernet().encrypt(json.dumps(data).encode())
    from collab import workspace
    if workspace.enabled():
        return workspace.write_json(p, sealed.decode())
    p.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(p.parent, 0o700)
    fd, temporary = tempfile.mkstemp(prefix="mbx-", dir=p.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(sealed)
            stream.flush()
            os.fsync(stream.fileno())
        durable.replace(temporary, p)
    finally:
        Path(temporary).unlink(missing_ok=True)


def load(mailbox_id: str) -> dict:
    """The stored tokens ({} = none, or unreadable after OTP_SECRET_KEY changed: the person connects again)."""
    import sealed_store
    p = _path(mailbox_id)
    from collab import workspace
    try:
        if workspace.enabled():
            sealed = workspace.read_json(p)
            raw = sealed_store._fernet().decrypt(sealed.encode()) if sealed else b""
        else:
            raw = sealed_store._fernet().decrypt(p.read_bytes()) if p.exists() else b""
        return json.loads(raw) if raw else {}
    except Exception:   # noqa: BLE001 - a rotated secret or a damaged file reads as "not connected"
        return {}


def delete(mailbox_id: str) -> None:
    from collab.workspace import delete_document
    delete_document(_path(mailbox_id))
