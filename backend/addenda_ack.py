"""Acknowledging addenda on the proposal: the bidder's own act, never a side effect of recording one.

Bid forms ask the bidder to list each addendum it received ("Addendum No. 2 dated 2026-11-16"), and an unacknowledged
addendum can make a bid non-responsive (A701 §3.4.4, FAR 14.405). Recording an addendum in the app only files it: its
acknowledgement starts PENDING and the estimator acknowledges it on purpose (Documents > Addenda, or the proposal's
Addenda block). Research plan item 0.2 (docs/research/REVISIONS_ADDENDA_RESEARCH.md, bug B07).

Storage stays where the proposal reads it: ``project.addenda`` (the "Addenda acknowledged" lines, free text the
estimator may also type). Acknowledging a record appends ONE line for it ("Addendum No. 1 dated 2026-11-16"; the
proposal prints the date as "Nov 16, 2026") and keeps ``{line, at, by}`` on the record, so the state is keyed by the
record id. A record counts as acknowledged when any line names it by WHOLE TOKEN ("Addendum 1" never matches
"Addendum 10"), which also reads the lines older versions wrote ("Addendum 1", "Addendum 1 — 2026-11-16") — migration on
read, no rewrite. Deleting a record removes every line that names it.

Phase: an ASI or a sketch is a post-award document (A201 §7.4); it needs no acknowledgement on a bid. Everything else a
bidder receives during bidding does.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone

import addenda

POST_AWARD_KINDS = ("asi", "sketch")
PHASES = ("bidding", "post_award")


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def phase(rec: dict) -> str:
    """bidding | post_award — the record's own choice, else by kind (migrated on read: older records have none)."""
    p = str(rec.get("phase") or "")
    if p in PHASES:
        return p
    return "post_award" if (rec.get("kind") or "addendum") in POST_AWARD_KINDS else "bidding"


def _word(rec: dict) -> str:
    return addenda._KIND_LABEL.get(rec.get("kind") or "addendum", "Addendum")


def ack_line(rec: dict) -> str:
    """The line the proposal prints, in the form bid forms ask for: "Addendum No. 2 dated 2026-11-16"."""
    number = str(rec.get("number") or "").strip()
    base = f"{_word(rec)} No. {number}" if number else str(rec.get("label") or _word(rec)).strip()
    date = str(rec.get("date") or "").strip()[:10]
    return f"{base} dated {date}" if date else base


def _names(rec: dict) -> list[str]:
    number = str(rec.get("number") or "").strip()
    word = _word(rec)
    label = str(rec.get("label") or "").strip()
    # a bare kind word ("Addendum", "Addendum No.") names no record: it would match every acknowledged line
    out = [label] if label.lower().rstrip(" .#") not in _GENERIC else []
    if number:
        out += [f"{word} {number}", f"{word} No. {number}", f"{word} No {number}", f"{word} #{number}",
                f"{word} Nr. {number}"]
        if word == "Addendum":
            out += [f"Add. {number}", f"Add. #{number}", f"Add {number}"]
    return [n for n in dict.fromkeys(out) if n]


_GENERIC = {w.lower() for w in addenda._KIND_LABEL.values()} | {w.lower() + " no" for w in addenda._KIND_LABEL.values()} | {""}


def _token_re(name: str) -> re.Pattern:
    parts = [re.escape(p) for p in name.split()]
    body = r"\s*".join(parts) if len(parts) > 1 else parts[0]
    # whole token: not glued to a letter or digit on either side, and "1" is not the start of "1.2" or "10"
    return re.compile(r"(?<![A-Za-z0-9])" + body + r"(?![A-Za-z0-9]|[.,]\d)", re.IGNORECASE)


def names_record(line: str, rec: dict) -> bool:
    """Does this acknowledged line name the record, by whole token? "Addendum 10" does not name Addendum 1."""
    text = re.sub(r"\s+", " ", str(line or "")).strip()
    if not text:
        return False
    return any(_token_re(n).search(text) for n in _names(rec))


def _lines(project: dict) -> list[str]:
    return [str(x) for x in (project.get("addenda") or []) if str(x).strip()]


def state(project: dict, rec: dict) -> dict:
    """{ack: acknowledged|pending|not_required, line, at, by, phase}."""
    ph = phase(rec)
    line = next((ln for ln in _lines(project) if names_record(ln, rec)), None)
    mine = rec.get("acknowledged") if isinstance(rec.get("acknowledged"), dict) else {}
    if line:
        return {"ack": "acknowledged", "line": line, "at": mine.get("at"), "by": mine.get("by"), "phase": ph}
    return {"ack": "not_required" if ph == "post_award" else "pending", "line": None, "at": None, "by": None,
            "phase": ph}


def acknowledge(project: dict, rec: dict, actor: str) -> str:
    """Add the record's line unless a line already names it (idempotent). Returns the line that names it."""
    lines = _lines(project)
    have = next((ln for ln in lines if names_record(ln, rec)), None)
    if have is None:
        have = ack_line(rec)
        lines.append(have)
    project["addenda"] = lines
    rec["acknowledged"] = {"line": have, "at": now(), "by": actor}
    return have


def unacknowledge(project: dict, rec: dict) -> list[str]:
    """Remove every line that names the record. Returns the removed lines."""
    lines = _lines(project)
    gone = [ln for ln in lines if names_record(ln, rec)]
    project["addenda"] = [ln for ln in lines if ln not in gone]
    rec.pop("acknowledged", None)
    return gone


def on_delete(project: dict, rec: dict) -> list[str]:
    """A deleted record is not printed as acknowledged (B07)."""
    return unacknowledge(project, rec)


def _int(number) -> int | None:
    s = str(number or "").strip()
    return int(s) if s.isdigit() and len(s) < 6 else None


def numbering_gaps(project: dict) -> dict:
    """Addenda numbered 1..max with holes, per kind; and addenda logged from mail that were never recorded."""
    recs = addenda.records(project)
    out: dict = {"missing": [], "mail_only": []}
    for kind in ("addendum", "bulletin"):
        have = sorted({n for n in (_int(a.get("number")) for a in recs if (a.get("kind") or "addendum") == kind) if n})
        if not have:
            continue
        missing = [n for n in range(1, have[-1] + 1) if n not in have]
        if missing:
            out["missing"].append({"kind": kind, "word": addenda._KIND_LABEL[kind], "recorded": have, "missing": missing})
    for entry in project.get("addenda_log") or []:
        label = str((entry or {}).get("label") or "").strip() if isinstance(entry, dict) else ""
        m = re.search(r"(\d+)", label)
        if not m:
            continue
        fake = {"kind": "addendum", "number": m.group(1), "label": label}
        if not any(names_record(a.get("label") or "", fake) or str(a.get("number")) == m.group(1)
                   for a in recs if (a.get("kind") or "addendum") == "addendum"):
            out["mail_only"].append(label)
    return out


def annotate(project: dict, rec: dict) -> dict:
    """The fields GET /addenda adds to each record."""
    st = state(project, rec)
    return {"ack": st["ack"], "ack_line": st["line"], "ack_suggested": ack_line(rec), "phase": st["phase"],
            **({"acknowledged_at": st["at"], "acknowledged_by": st["by"]} if st["at"] else {})}


def gate_items(project: dict | None) -> list[tuple[str, str, str, str]]:
    """(key, severity, label, detail) for the client-document gate: an unacknowledged bidding addendum blocks (the bid
    could be non-responsive); a hole in the numbering warns."""
    project = project or {}
    recs = addenda.records(project)
    out: list[tuple[str, str, str, str]] = []
    pending = [a for a in recs if state(project, a)["ack"] == "pending"]
    if pending:
        names = ", ".join(str(a.get("label") or a.get("id")) for a in pending)
        out.append(("addenda_unacknowledged", "block", "Addenda not acknowledged",
                    f"{names} {'is' if len(pending) == 1 else 'are'} recorded but not acknowledged on the proposal. "
                    "Acknowledge each one you priced (Proposal › Addenda, or Documents › Addenda)."))
    gaps = numbering_gaps(project)
    msgs = []
    for g in gaps["missing"]:
        have = ", ".join(str(n) for n in g["recorded"])
        miss = ", ".join(str(n) for n in g["missing"])
        msgs.append(f"{g['word']} {have} recorded; {miss} missing")
    if gaps["mail_only"]:
        msgs.append(", ".join(gaps["mail_only"]) + " arrived by e-mail but " + ("is" if len(gaps["mail_only"]) == 1 else "are")
                    + " not recorded")
    if msgs:
        out.append(("addenda_numbering", "warn", "Addenda numbering", "; ".join(msgs) + ". Check with the plan room."))
    return out


def _ranges(nums: list[int]) -> str:
    """[1, 2, 3] → "1–3"; [1, 3] → "1 and 3"; [1, 2, 4, 6, 7] → "1–2, 4 and 6–7"."""
    runs: list[list[int]] = []
    for n in sorted(set(nums)):
        if runs and n == runs[-1][-1] + 1:
            runs[-1].append(n)
        else:
            runs.append([n])
    parts = [f"{r[0]}–{r[-1]}" if len(r) > 1 else str(r[0]) for r in runs]
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


def _in_freeze(rec: dict, freeze: dict | None) -> bool:
    """Is the record's pricing inside the frozen bid? Priced at or before the freeze, or the freeze (a reprice) was made
    for it. A record priced after the bid went out is not in the price the proposal states."""
    if not freeze:
        return True
    if freeze.get("addendum_id") and freeze["addendum_id"] == rec.get("id"):
        return True
    number = rec.get("reprice_bid_number")
    if isinstance(number, int) and isinstance(freeze.get("number"), int) and number <= freeze["number"]:
        return True
    at = str(freeze.get("created_at") or "")
    priced = rec.get("priced") if isinstance(rec.get("priced"), dict) else {}
    when = str(priced.get("at") or "") if priced.get("snapshot_id") else str(rec.get("created_at") or "")
    return bool(at and when and when <= at)


def included(project: dict, freeze: dict | None = None) -> list[dict]:
    """The bidding-phase addenda that are acknowledged AND priced (Mark priced, or no cost impact): the ones a proposal
    may say it includes (revisions plan 3.3). With the bid frozen (``freeze``: the latest freeze), only those priced
    into it. Records in issue order."""
    out = []
    for rec in addenda.ordered(project):
        if phase(rec) != "bidding" or state(project, rec)["ack"] != "acknowledged":
            continue
        priced = rec.get("priced") if isinstance(rec.get("priced"), dict) else {}
        if (priced.get("snapshot_id") or rec.get("money_state") == "no_cost_impact") and _in_freeze(rec, freeze):
            out.append(rec)
    return out


def included_sentence(project: dict, freeze: dict | None = None) -> str:
    """"Addenda 1–3 acknowledged and included." — only acknowledged and priced addenda (a numbered addendum each), or ""
    when there is none. Other kinds (a bulletin) are named by their label."""
    recs = included(project, freeze)
    if not recs:
        return ""
    nums = [n for n in (_int(r.get("number")) for r in recs if (r.get("kind") or "addendum") == "addendum") if n]
    named = [str(r.get("label") or ack_line(r)) for r in recs if (r.get("kind") or "addendum") != "addendum" or not _int(r.get("number"))]
    parts = []
    if nums:
        parts.append(("Addendum " if len(nums) == 1 else "Addenda ") + _ranges(nums))
    parts += named
    what = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]
    return f"{what} acknowledged and included."
