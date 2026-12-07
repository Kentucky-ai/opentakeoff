"""Manage a hosted OpenTakeoff tenant's seats (backend/otp_users.py).

Run on the host, against ONE tenant's workspace:

    SPLINE_WORKSPACE=/otp/tenants/acme/workspace python scripts/otp_user.py list
    ... otp_user.py add pat@acme.com "Pat Doe" admin      # prints a one-time password
    ... otp_user.py add sam@acme.com "Sam Roe"             # estimator seat
    ... otp_user.py add lee@acme.com "Lee Roe" lead        # works every project; no admin surfaces
    ... otp_user.py add olive@acme.com "Olive Roe" owner   # read-only company view
    ... otp_user.py reset pat@acme.com                     # new one-time password
    ... otp_user.py disable sam@acme.com | enable sam@acme.com   # disable also revokes their agent token
    ... otp_user.py token sam@acme.com          # mint a personal agent (MCP) token — printed ONCE
    ... otp_user.py revoke-token sam@acme.com   # revoke it; the seat itself keeps working

A seat is one person (Terms §2): the password is generated here and handed to that person
only. The running tenant rechecks seats on each authenticated request. A reset
invalidates existing browser sessions for that seat.
"""
from __future__ import annotations

import os
import secrets
import sys
from pathlib import Path

# This tool only ever manages a hosted tenant's seats, so read its roster as one.
os.environ.setdefault("SPLINE_PRODUCT", "opentakeoff")

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

import agent_tokens  # noqa: E402
import config  # noqa: E402
import otp_users  # noqa: E402


def _find(rows: list[dict], email: str) -> dict:
    row = next((u for u in rows if u["email"].lower() == email.lower()), None)
    if not row:
        sys.exit(f"no seat for {email}")
    return row


def main(argv: list[str]) -> None:
    if not argv or argv[0] not in ("list", "add", "reset", "disable", "enable", "token", "revoke-token"):
        sys.exit(__doc__)
    if argv[0] == "list":
        rows = otp_users.load()
        for u in rows:
            print(f"{u['email']:<36} {u['name']:<24} {u.get('role', 'estimator'):<15}"
                  f"{' DISABLED' if u.get('disabled') else ''}  terms={u.get('terms_version', '-')}")
        print(f"{sum(not u.get('disabled') for u in rows)} active seat(s) — {otp_users.users_path()}")
        held = {h["name"]: h["created"] for h in agent_tokens.holders()}
        if held:
            print("agent tokens: " + ", ".join(f"{n} (since {c[:10]})" for n, c in held.items()))
        return
    with otp_users.locked():
        _update(argv)


def _update(argv: list[str]) -> None:
    cmd, rows = argv[0], otp_users.load()
    email = argv[1].strip().lower()
    if cmd == "add":
        if any(u["email"].lower() == email for u in rows):
            sys.exit(f"{email} already has a seat")
        name = argv[2].strip()
        if any(u["name"] == name for u in rows):
            sys.exit(f"the name {name!r} is taken — seats are identified by name in the app")
        role = {"admin": "precon_manager", "lead": "lead", "owner": "owner"}.get((argv[3:] or [""])[0], "estimator")
        pw = secrets.token_urlsafe(12)
        rows.append({"email": email, "name": name, "role": role, "pw": otp_users.hash_password(pw)})
        otp_users.save(rows)
        print(f"added {email} ({name}, {role}). One-time password: {pw}")
    elif cmd == "reset":
        pw = secrets.token_urlsafe(12)
        _find(rows, email)["pw"] = otp_users.hash_password(pw)
        otp_users.save(rows)
        print(f"reset {email}. One-time password: {pw}")
    elif cmd in ("token", "revoke-token"):
        row = _find(rows, email)
        if cmd == "token":
            if row.get("disabled"):
                sys.exit(f"{email} is disabled — enable the seat first")
            config.ROSTER.clear()
            config.ROSTER.update(otp_users.roster())
            print(f"agent token for {row['name']} (put it in their MCP install as SPLINE_AGENT_TOKEN; shown once):")
            print(agent_tokens.mint(row["name"]))
        else:
            print(f"revoked agent token for {row['name']}" if agent_tokens.revoke(row["name"]) else f"{row['name']} held no agent token")
    else:
        row = _find(rows, email)
        row["disabled"] = cmd == "disable"
        otp_users.save(rows)
        msg = f"{cmd}d {email}"
        if cmd == "disable" and agent_tokens.revoke(row["name"]):
            msg += " and revoked their agent token"
        print(msg)


if __name__ == "__main__":
    main(sys.argv[1:])
