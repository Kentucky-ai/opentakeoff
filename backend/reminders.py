"""Bid follow-up reminders — a desktop nudge one week after the bid due date.

When a project is marked **submitted**, we stamp a `follow_up_date` (bid due + 7 days).
A lightweight sweep (run on startup as a catch-up, then every few hours while the
backend is up) fires a single macOS notification per project telling the estimator to
follow up with the GC they submitted to. Idempotent: each project reminds at most once
(`follow_up_reminded`), re-armed if it's re-submitted.

Desktop-only by design: the notification only fires while the
backend is running on the Mac; the startup sweep covers reminders that came due while
it was down.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import notify
import store

FOLLOW_UP_DAYS = 7


def _parse_date(s: str) -> date | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(str(s)[:10]).date()
    except (ValueError, TypeError):
        return None


def _bid_due_date(project: dict) -> str:
    """The bid due date for a project — the primary bid's, else the earliest GC's."""
    bid = project.get("bid") or {}
    due = bid.get("bid_due_date") or ""
    if not due:
        gcs = [g.get("bid_due_date") for g in (bid.get("gcs") or []) if g.get("bid_due_date")]
        due = min(gcs) if gcs else ""
    return due or ""


def submission_fields(project: dict | None) -> dict:
    """Fields to stamp when a project is marked submitted: when, and when to nudge.
    Returns {} if there's no usable bid due date (nothing to remind off of)."""
    if not project:
        return {}
    today = datetime.now(timezone.utc).date()
    fields: dict = {"submitted_at": today.isoformat(), "follow_up_reminded": False}
    due = _parse_date(_bid_due_date(project))
    if due is not None:
        fields["follow_up_date"] = (due + timedelta(days=FOLLOW_UP_DAYS)).isoformat()
    return fields


def _gc_name(project: dict) -> str:
    if project.get("gc"):
        return project["gc"]
    gcs = (project.get("bid") or {}).get("gcs") or []
    names = [g.get("gc") for g in gcs if g.get("gc")]
    return ", ".join(names) if names else "the GC"


def sweep() -> int:
    """Fire any due follow-up reminders. Returns the number sent. Never raises."""
    sent = 0
    try:
        today = datetime.now(timezone.utc).date()
        for p in store.list_projects():
            if p.get("status") != "submitted" or p.get("follow_up_reminded"):
                continue
            fud = _parse_date(p.get("follow_up_date", ""))
            if fud is None or fud > today:
                continue
            due = _bid_due_date(p)
            notify.send(
                f"Follow up: {p.get('name', 'a bid')}",
                f"Submitted to {_gc_name(p)} — bid was due {due or 'about a week ago'}. "
                "Time to follow up with the GC.",
            )
            store.update_project(p["id"], follow_up_reminded=True, touch=False)  # sweep bookkeeping
            sent += 1
    except Exception:
        pass
    return sent
