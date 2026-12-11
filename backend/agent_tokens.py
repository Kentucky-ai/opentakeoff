"""Personal agent tokens — one X-Spline-Agent-Token per person on the roster.

The shared ``SPLINE_AGENT_TOKEN`` has no person behind it: a project an agent
creates with it is owned by ``agent:mcp``, so the estimator whose terminal made
it never sees it on their own board, and the token cannot be revoked for one
holder. A personal token keeps the SAME principal (role ``agent``, actor
``agent:mcp`` — every pencil-only gate and origin stamp is untouched) and adds
who it acts for, which is what ownership and board visibility key on.

Registry: ``<workspace>/agent_tokens.json`` (the workspace is gitignored and
never deployed over). Only the SHA-256 of a token is stored; the token itself
is shown once, at mint. Read at call time, so minting or revoking takes effect
without a restart. Managed with ``scripts/agent_token.py``.
"""
from __future__ import annotations
import durable

import hashlib
import hmac
import json
import secrets
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import config

from collab.workspace import synchronized

TOKEN_PREFIX = "spl_"


def _path() -> Path:
    return Path(config.WORKSPACE_DIR) / "agent_tokens.json"


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class RegistryUnreadableError(RuntimeError):
    """The token registry exists (or replica storage failed) and could not be read."""


def _load_strict() -> list[dict]:
    from collab import workspace
    if workspace.enabled():
        try:
            data = workspace.read_json(_path(), {"tokens": []})
            rows = data.get("tokens", []) if isinstance(data, dict) else None
            if not isinstance(rows, list):
                raise ValueError("tokens must be a list")
        except Exception as exc:  # noqa: BLE001 - distinguish transient replica read failure from empty registry
            raise RegistryUnreadableError(f"cannot read agent token registry: {exc}") from exc
        return [r for r in rows if isinstance(r, dict) and r.get("sha256") and r.get("name")]
    try:
        raw = _path().read_text()
    except FileNotFoundError:
        return []
    except OSError as exc:
        raise RegistryUnreadableError(f"cannot read agent token registry: {exc}") from exc
    try:
        data = json.loads(raw)
        rows = data.get("tokens", [])
        if not isinstance(rows, list):
            raise ValueError("tokens must be a list")
    except (ValueError, AttributeError) as exc:
        raise RegistryUnreadableError(f"cannot parse agent token registry: {exc}") from exc
    return [r for r in rows if isinstance(r, dict) and r.get("sha256") and r.get("name")]


def _load() -> list[dict]:
    try:
        return _load_strict()
    except RegistryUnreadableError:
        return []


def _save(rows: list[dict]) -> None:
    from collab import workspace
    if workspace.enabled(): return workspace.write_json(_path(), {"tokens":rows})
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps({"tokens": rows}, indent=2) + "\n")
    tmp.chmod(0o600)
    durable.replace(tmp, p)


# ── turn tokens: the in-app assistant acting as the person who asked ─────────
# The assistant's tool loop calls this backend over loopback. It must carry the
# ASKER's identity, not a shared all-projects principal, so every route applies
# exactly the authorization it applies to that person in the browser. A turn token
# is minted for one assistant turn, lives only in this process's memory (one
# process per tenant; nothing is written to disk) and is revoked when the turn
# ends; the TTL is the backstop for a turn that dies without cleaning up.
# Replica mode instead shares token hashes and expiries through Postgres.
TURN_PREFIX = "turn_"
TURN_TTL_S = 45 * 60    # outlives a long stream turn (six segments, a floor model wait); revoked when the turn ends
# sha256 → (roster name, expires at (monotonic), the sheets picked for this run or None)
_TURN: dict[str, tuple[str, float, Optional[tuple[str, ...]]]] = {}
_TURN_IDS: dict[str, str] = {}


def mint_turn(name: str, ttl_s: float = TURN_TTL_S, sheets: Optional[list[str]] = None, *,
              user_id: str = "") -> str:
    """A short-lived token that authenticates as the agent principal acting for
    ``name``. Refused for anyone not on the roster.

    ``sheets`` is the sheet picker's selection for an AI takeoff run: when given, the
    takeoff write seam (metering.check_write) refuses any shape this token writes on a
    sheet outside it. None = no selection was made this turn."""
    import time
    if user_id:
        from collab.identity import by_id
        person = by_id(user_id)
        if not person or person["name"] != name:
            raise ValueError("not an active account")
    else:
        from collab import workspace
        if workspace.enabled():
            from collab.identity import by_name
            person=by_name(name)
            if not person: raise ValueError("not an unambiguous active account")
            user_id=person["user_id"]
        elif name not in config.ROSTER:
            raise ValueError(f"{name!r} is not on the roster")
    from collab import workspace
    if workspace.enabled():
        import db
        token = TURN_PREFIX + secrets.token_urlsafe(32)
        with db.transaction() as conn:
            conn.execute("delete from turn_tokens where expires_at<=clock_timestamp()")
            conn.execute("insert into turn_tokens(digest,name,user_id,expires_at) values(%s,%s,%s,clock_timestamp() + %s * interval '1 second')", (_digest(token),name,user_id,ttl_s))
        return token
    now = time.monotonic()
    for k in [k for k, row in _TURN.items() if row[1] <= now]:
        _TURN.pop(k, None)
        _TURN_IDS.pop(k, None)
    token = TURN_PREFIX + secrets.token_urlsafe(32)
    scope = tuple(str(s) for s in sheets) if sheets is not None else None
    _TURN[_digest(token)] = (name, now + ttl_s, scope)
    if user_id:
        _TURN_IDS[_digest(token)] = user_id
    return token


# digest -> the turn's Stop check (a collaboration workspace reads it from Postgres). Server work a turn started reads it
# so Stop ends that work too, not only the chat's wait for it (live 2026-10-26, Office Building: the floor takeoff kept going
# minutes after Stop). In memory: the loop's loopback calls land in this process.
_TURN_STOP: dict = {}


def watch_stop(token: str, stopped) -> None:
    if token:
        _TURN_STOP[_digest(token)] = stopped


_STOPPED: dict = {}     # digest -> when a turn that was Stopped ended (its server work still reads it)
STOPPED_KEEP_S = 30 * 60


def turn_stopped(token: str) -> bool:
    return bool(token) and _stopped(_digest(token))


def _stopped(d: str) -> bool:
    if d in _STOPPED:
        return True
    check = _TURN_STOP.get(d)
    try:
        if check and check():
            return True
    except Exception:   # noqa: BLE001 - an unreadable Stop flag never ends the work
        pass
    parent = _RUN_OF.get(d)
    return _stopped(parent) if parent else False


# run token digest -> the turn token digest it was minted from. Server work that outlives its turn (a floor takeoff the
# chat stopped waiting for) writes with its own run token: the turn token is revoked when the turn ends, and every write
# made with it after that was refused (live 2026-10-27, Office Building A161A: 31 rooms found, 0 proposed). A run token acts for
# the same person with the same sheet pick and floor lock, and Stop on its turn still ends it (refused from then on).
_RUN_OF: dict = {}


def mint_run(token: str, ttl_s: float = TURN_TTL_S) -> str:
    """A run token for server work ``token``'s turn started; ``token`` itself when it is not a live turn token."""
    import time
    if not (token or "").startswith(TURN_PREFIX):
        return token
    d = _digest(token)
    from collab import workspace
    if workspace.enabled():
        import db
        with db.read_connection() as conn:
            row = conn.execute("select name,user_id from turn_tokens where digest=%s and expires_at>clock_timestamp()",
                               (d,)).fetchone()
        if not row or _stopped(d):
            return token
        name, uid, sheets = row["name"], row["user_id"] or "", None
    else:
        for k in [k for k in _RUN_OF if k not in _TURN]:
            _RUN_OF.pop(k, None)        # runs that expired without being revoked
        row = _TURN.get(d)
        if row is None or row[1] <= time.monotonic() or _stopped(d):
            return token
        name, uid, sheets = row[0], _TURN_IDS.get(d, ""), (list(row[2]) if row[2] is not None else None)
    try:
        run = mint_turn(name, ttl_s, sheets, user_id=uid)
    except ValueError:
        return token
    _RUN_OF[_digest(run)] = d
    if d in _TURN_LOCK:
        _TURN_LOCK[_digest(run)] = _TURN_LOCK[d]
    return run


def revoke_turn(token: str) -> None:
    import time
    _TURN_LOCK.pop(_digest(token or ""), None)
    # A Stopped turn ends at once while server work it started still runs (live 2026-10-26, Office Building: the floor
    # takeoff kept going after Stop because the turn's Stop check went with its token): keep the answer.
    if token and turn_stopped(token):
        now = time.monotonic()
        for k in [k for k, at in _STOPPED.items() if now - at > STOPPED_KEEP_S]:
            _STOPPED.pop(k, None)
        _STOPPED[_digest(token)] = now
    _TURN_STOP.pop(_digest(token or ""), None)
    _RUN_OF.pop(_digest(token or ""), None)
    from collab import workspace
    if workspace.enabled():
        import db
        with db.transaction() as conn: conn.execute("delete from turn_tokens where digest=%s", (_digest(token or ""),))
        return
    _TURN.pop(_digest(token or ""), None)
    _TURN_IDS.pop(_digest(token or ""), None)


def _turn_row(token: str):
    import time
    parent = _RUN_OF.get(_digest(token))
    if parent and _stopped(parent):
        revoke_turn(token)      # its turn was Stopped: the run's later writes are refused, as the turn's own are
        return None
    from collab import workspace
    if workspace.enabled():
        import db
        with db.read_connection() as conn:
            row = conn.execute("select name from turn_tokens where digest=%s and expires_at>clock_timestamp()",(_digest(token),)).fetchone()
        return row["name"] if row else None
    row = _TURN.get(_digest(token))
    if row is None:
        return None
    if row[1] <= time.monotonic():
        _TURN.pop(_digest(token), None)
        _TURN_IDS.pop(_digest(token), None)
        return None
    return row


def _turn_lookup(token: str) -> Optional[str]:
    row = _turn_row(token)
    return row[0] if row else None


def turn_sheets(token: str) -> Optional[list[str]]:
    """The sheets picked for the run this turn token belongs to (None = no pick)."""
    row = _turn_row(token) if (token or "").startswith(TURN_PREFIX) else None
    return list(row[2]) if row and row[2] is not None else None


_TURN_LOCK: dict = {}    # turn token digest -> the sheets the person picked or named this turn (the run's floor lock)


def lock_turn_sheets(token: str, sheets: list[str]) -> None:
    """Lock a run's FLOOR takeoff to the sheets the person picked or named in their message (open-model eval 2026-10-20:
    DeepSeek redrew Coffee Shop I105's rooms on I104 and Restaurant A120's on A110, sheets nobody picked; both jobs scored 0
    against the picked sheet). Other trades still open and write the sheets their work is drawn on (a plumbing count with
    A1.0 picked lands on the P-sheets, live 2026-10-17); metering.check_write and floor_takeoff enforce the lock."""
    if (token or "").startswith(TURN_PREFIX):
        for k in [k for k in _TURN_LOCK if k not in _TURN]:
            _TURN_LOCK.pop(k, None)
        _TURN_LOCK[_digest(token)] = tuple(str(s) for s in sheets)


def turn_lock(token: str) -> Optional[list[str]]:
    """The sheets this turn's floor takeoff may land on (None = no lock)."""
    lock = _TURN_LOCK.get(_digest(token or "")) if (token or "").startswith(TURN_PREFIX) else None
    return list(lock) if lock is not None else None


def locked_out(token: str, sheets: list[str]) -> list[str]:
    """The sheets of ``sheets`` this turn's lock keeps out of the run ([] when the turn has no lock)."""
    lock = _TURN_LOCK.get(_digest(token or "")) if (token or "").startswith(TURN_PREFIX) else None
    if lock is None:
        return []
    from metering import same_sheet
    return [s for s in sheets if not any(same_sheet(str(s), x) for x in lock)]


def add_turn_sheets(token: str, sheets: list[str], start: bool = False) -> Optional[list[str]]:
    """Widen a run's picked sheets with sheets the assistant opened for the person (open_sheet). A run with no pick
    (None) stays unrestricted unless `start` (a metered workspace, where no pick means no writes): then the opened
    sheets become its scope. Returns the new scope."""
    if not (token or "").startswith(TURN_PREFIX):
        return None
    parent = _RUN_OF.get(_digest(token))
    if parent:
        _widen(parent, sheets, start)       # a sheet a run opened is opened for its turn too
    return _widen(_digest(token), sheets, start)


def _widen(d: str, sheets: list[str], start: bool) -> Optional[list[str]]:
    import time
    row = _TURN.get(d)
    if row is None or row[1] <= time.monotonic() or (row[2] is None and not start):
        return list(row[2]) if row and row[2] is not None else None
    scope = tuple(dict.fromkeys([*(row[2] or ()), *(str(s) for s in sheets)]))
    _TURN[d] = (row[0], row[1], scope)
    return list(scope)


def lookup(token: str, *, strict: bool = False) -> Optional[str]:
    """The roster name a presented token acts for, or None. Constant-time per row."""
    if not token:
        return None
    if token.startswith(TURN_PREFIX):
        return _turn_lookup(token)
    d = _digest(token)
    hit = None
    for r in (_load_strict() if strict else _load()):
        if hmac.compare_digest(d, str(r["sha256"])):
            hit = r["name"]
    return hit


@synchronized("agent_tokens")
def _holder_row(name: str) -> dict | None:
    return next((dict(r) for r in _load() if r["name"] == name), None)


@synchronized("agent_tokens")
def _rollback_mint(name: str, minted_token: str, previous_row: dict | None) -> None:
    """Restore ``name``'s previous hashed token row if ``minted_token`` is still the active entry."""
    rows = _load()
    digest = _digest(minted_token)
    if not any(r["name"] == name and hmac.compare_digest(digest, str(r["sha256"])) for r in rows):
        return
    kept = [r for r in rows if r["name"] != name]
    if previous_row is not None:
        kept.append(dict(previous_row))
    _save(kept)


@synchronized("agent_tokens")
def mint(name: str) -> str:
    """Issue a token for ``name``, replacing any they already hold. Returns the
    token — the only time it exists in the clear."""
    from collab import workspace
    if workspace.enabled():
        from collab.identity import by_name
        if not by_name(name): raise ValueError("not an unambiguous active account")
    elif name not in config.ROSTER:
        raise ValueError(f"{name!r} is not on the roster")
    token = TOKEN_PREFIX + secrets.token_urlsafe(32)
    # Strict read: an unreadable registry must abort the mint, not look empty —
    # _save would otherwise drop every other holder's token (see RegistryUnreadableError).
    rows = [r for r in _load_strict() if r["name"] != name]
    rows.append({"name": name, "sha256": _digest(token),
                 "created": datetime.now(timezone.utc).isoformat()})
    from collab.config import enabled
    if enabled():
        from collab.identity import by_name
        person = by_name(name)
        if person is None:
            raise ValueError("Choose an unambiguous active account for this token")
        rows[-1]["user_id"] = person["user_id"]
    _save(rows)
    return token


@synchronized("agent_tokens")
def revoke(name: str) -> bool:
    rows = _load()
    kept = [r for r in rows if r["name"] != name]
    if len(kept) == len(rows):
        return False
    _save(kept)
    return True


def holders() -> list[dict]:
    """Who holds a token and since when — never the digests."""
    return [{"name": r["name"], "created": r.get("created", "")} for r in _load()]


def lookup_identity(token: str) -> dict | None:
    """Resolve delegation using the bound account, including after a rename."""
    from collab import identity

    if token.startswith(TURN_PREFIX):
        name = _turn_lookup(token)
        if name is None:
            return None
        from collab import workspace
        if workspace.enabled():
            import db
            with db.read_connection() as conn:
                row = conn.execute("select user_id from turn_tokens where digest=%s and expires_at>clock_timestamp()",(_digest(token),)).fetchone()
            if not row: return None
            uid = row["user_id"]
        else: uid = _TURN_IDS.get(_digest(token))
    else:
        row = next((row for row in _load() if hmac.compare_digest(_digest(token), str(row["sha256"]))), None)
        if row is None:
            return None
        name, uid = row["name"], row.get("user_id")
    return identity.by_id(uid) if uid else identity.by_name(name)
