"""Sign-in brute-force protection: per-IP and per-account failure limiter with backoff.

In memory on purpose — a tenant is one process, so the counters are exact, and a restart
only ever forgives an attacker one window. Failures inside the window count against both
the client IP and the (lower-cased) email; once either passes its free allowance every
further attempt is refused with a lockout that doubles per extra failure up to a cap.
A success clears the account counter (never the IP's — one valid login must not launder
a spray from the same address).
"""
from __future__ import annotations

import os
import threading
import time

WINDOW = 15 * 60                      # failures older than this are forgotten
EMAIL_FREE = int(os.getenv("OTP_LOGIN_EMAIL_FREE", "5"))   # wrong passwords before lockout starts
IP_FREE = int(os.getenv("OTP_LOGIN_IP_FREE", "20"))
BASE_LOCK = 30                        # seconds for the first lockout
MAX_LOCK = 15 * 60
MAX_KEYS = 50_000                     # in-memory counters kept at most (files mode)
EVICT = 10_000                        # forgotten per eviction pass

_lock = threading.Lock()
_fails: dict[str, list[float]] = {}   # key -> failure timestamps within WINDOW


def _key_ip(ip: str) -> str:
    return "ip:" + (ip or "?")


def _key_email(email: str) -> str:
    return "em:" + (email or "").strip().lower()[:254]


def _recent(key: str, now: float) -> list[float]:
    ts = [t for t in _fails.get(key, []) if now - t < WINDOW]
    if ts:
        _fails[key] = ts
    else:
        _fails.pop(key, None)
    return ts


def _wait(ts: list[float], free: int, now: float) -> int:
    over = len(ts) - free
    if over < 0:
        return 0
    lock = min(MAX_LOCK, BASE_LOCK * (2 ** over))
    return max(0, int(ts[-1] + lock - now) + 1)


def retry_after(ip: str, email: str) -> int:
    """Seconds the caller must wait before another attempt (0 = go ahead)."""
    from collab import workspace
    if workspace.enabled():
        from collab.team_gate import team
        failures = team("runtime").failures
        ipkey,emailkey=_key_ip(ip),_key_email(email)
        now,rows=failures([ipkey,emailkey])
        return max(_wait(rows[ipkey],IP_FREE,now),_wait(rows[emailkey],EMAIL_FREE,now))
    now = time.time()
    with _lock:
        return max(_wait(_recent(_key_ip(ip), now), IP_FREE, now),
                   _wait(_recent(_key_email(email), now), EMAIL_FREE, now))


def record_failure(ip: str, email: str) -> None:
    from collab import workspace
    if workspace.enabled():
        from collab.team_gate import team
        failure = team("runtime").failure
        return failure([_key_ip(ip),_key_email(email)])
    now = time.time()
    with _lock:
        for k in (_key_ip(ip), _key_email(email)):
            _recent(k, now)
            _fails.setdefault(k, []).append(now)
        if len(_fails) > MAX_KEYS:   # bound memory under a spray of random emails
            _evict(now)


def _evict(now: float) -> None:
    """Forget expired keys, then the least recently failed ones that are not locked out: a spray
    of random emails must never evict (and so reset) an active lockout. Called under _lock."""
    for k in list(_fails):
        _recent(k, now)
    if len(_fails) <= MAX_KEYS - EVICT:
        return
    free = lambda k: IP_FREE if k.startswith("ip:") else EMAIL_FREE   # noqa: E731
    unlocked = sorted((ts[-1], k) for k, ts in _fails.items() if _wait(ts, free(k), now) == 0)
    for _, k in unlocked[:EVICT]:
        _fails.pop(k, None)
    if len(_fails) > 2 * MAX_KEYS:   # nothing left but lockouts: still bounded, oldest first
        for _, k in sorted((ts[-1], k) for k, ts in _fails.items())[:EVICT]:
            _fails.pop(k, None)


def record_success(email: str) -> None:
    from collab import workspace
    if workspace.enabled():
        from collab.team_gate import team
        success = team("runtime").success
        return success(_key_email(email))
    with _lock:
        _fails.pop(_key_email(email), None)


def reset() -> None:
    with _lock:
        _fails.clear()
