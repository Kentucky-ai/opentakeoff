"""Assistant conversations, kept in the tenant workspace.

One JSON file per conversation. A project's conversations live under that project
(``projects/<id>/assistant_chats/``) so they travel with it — archived, backed up
and deleted together — and a conversation id from one project never resolves under
another. Chats started with no project open (how-to questions) live under
``<workspace>/assistant_chats/``.

Conversations are private to the seat that started them: every read, write and
delete compares the stored ``user`` with the caller, and a mismatch reads as "not
found" (no hint that someone else's chat exists).

What is stored per turn: the ask, the reply, the step trace, the actions, and for
any image the person attached only a small JPEG thumbnail the browser made — never
the full screenshot or screen-share frame.
"""
from __future__ import annotations
import durable

import json
import re
import secrets
import threading
import time
from pathlib import Path
from typing import Any, Optional

import config
import store

from collab.workspace import Lock
_LOCK = Lock("assistant_history")
_CID = re.compile(r"^c_[0-9a-f]{16}$")

MAX_TURNS = 200            # per conversation; the oldest fall off
MAX_LIST = 50              # conversations returned by list_for
MAX_TEXT = 40_000          # chars kept of any one ask / reply
MAX_STEPS = 80             # trace lines kept per turn
HISTORY_TURNS = 6          # turns replayed to the model as context (at least; see HISTORY_STEP)
# The replayed window's first turn moves in steps of this many turns, not every turn: the provider caches only an
# identical prefix, and a window that slid one turn per message changed its very first message, so every later message
# of a long chat re-sent the whole replayed history uncached. HISTORY_TURNS to HISTORY_TURNS + HISTORY_STEP - 1 turns.
HISTORY_STEP = 3
HISTORY_MESSAGES = 2 * (HISTORY_TURNS + HISTORY_STEP - 1) + 1   # the most messages model_history returns


def _root(project_id: Optional[str]) -> Path:
    if project_id:
        if not store.is_safe_id(project_id):
            raise ValueError("bad project id")
        return store.PROJECTS_DIR / project_id / "assistant_chats"
    return Path(config.WORKSPACE_DIR) / "assistant_chats"


def valid_id(cid: str) -> bool:
    return bool(cid) and bool(_CID.match(cid))


def _path(project_id: Optional[str], cid: str) -> Path:
    if not valid_id(cid):
        raise ValueError("bad conversation id")
    return _root(project_id) / f"{cid}.json"


def _read(p: Path) -> Optional[dict]:
    from collab import workspace
    if workspace.enabled(): return workspace.read_json(p)
    try:
        data = json.loads(p.read_text())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _write(p: Path, data: dict) -> None:
    from collab import workspace
    if workspace.enabled(): return workspace.write_json(p, data)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False))
    durable.replace(tmp, p)


def _title(ask: str) -> str:
    t = " ".join((ask or "").split())
    return (t[:72] + "…") if len(t) > 72 else (t or "Untitled chat")


def get(project_id: Optional[str], user: str, cid: str) -> Optional[dict]:
    """The conversation, or None when it does not exist here or is not ``user``'s."""
    try:
        p = _path(project_id, cid)
    except ValueError:
        return None
    with _LOCK:
        data = _read(p)
        if not data or data.get("project_id") != (project_id or None):
            return None
        if data.get("user_id") and data["user_id"] != user:
            return None
        if data.get("user") != user:
            from collab.config import enabled
            from collab.identity import by_name

            person = by_name(data.get("user", "")) if enabled() else None
            if not person or person["user_id"] != user:
                return None
            # Adopt an unambiguous legacy label once, then renames use only its ID.
            data["user"] = user
            data["user_id"] = user
            _write(p, data)
        return data


def create(project_id: Optional[str], user: str) -> dict:
    now = time.time()
    conv = {"id": "c_" + secrets.token_hex(8), "project_id": project_id or None, "user": user,
            "title": "", "created": now, "updated": now, "turns": []}
    from collab.config import enabled
    from collab.identity import by_id

    if enabled() and by_id(user):
        conv["user_id"] = user
    with _LOCK:
        _write(_path(project_id, conv["id"]), conv)
    return conv


def adopt(project_id: str, user: str, cid: str, from_project: Optional[str] = None) -> Optional[dict]:
    """Move one of ``user``'s conversations into a project — the chat that STARTED a job
    ("I have a bid due Friday…") follows it there once a tool has created or opened it,
    and a project chat in which a tool opened ANOTHER project follows the person there too
    (otherwise the panel, now on the new project, asks for a conversation that is not there).
    ``from_project`` is where it lives now (None = the workspace). Anything that is not the
    caller's own conversation is "not found"; an already-moved conversation is a no-op."""
    if not project_id or project_id == from_project:
        return None
    with _LOCK:
        conv = get(from_project, user, cid)
        if conv is None:
            return get(project_id, user, cid)
        conv = {**conv, "project_id": project_id}
        _write(_path(project_id, cid), conv)
        _path(from_project, cid).unlink(missing_ok=True)
    return conv


def list_for(project_id: Optional[str], user: str) -> list[dict]:
    """``user``'s conversations here, newest first, without the turns."""
    root = _root(project_id)
    from collab import workspace
    if not workspace.enabled() and not root.is_dir():
        return []
    rows = []
    for p in workspace.document_paths(root) if workspace.enabled() else root.glob("c_*.json"):
        data = get(project_id, user, p.stem)
        if not data:
            continue
        rows.append({"id": data.get("id"), "title": data.get("title") or "Untitled chat",
                     "created": data.get("created"), "updated": data.get("updated"),
                     "turns": len(data.get("turns") or [])})
    rows.sort(key=lambda r: r.get("updated") or 0, reverse=True)
    return rows[:MAX_LIST]


def delete(project_id: Optional[str], user: str, cid: str) -> bool:
    with _LOCK:
        if get(project_id, user, cid) is None:
            return False
        from collab.workspace import delete_document
        delete_document(_path(project_id, cid))
    return True


def _clean_ids(ids) -> dict:
    """A tool step's handles (analysis / candidate / job / shape / operation / condition IDs), bounded."""
    if not isinstance(ids, dict):
        return {}
    out = {}
    for k, v in list(ids.items())[:16]:
        key = str(k)[:40]
        if isinstance(v, str):
            out[key] = v[:160]
        elif isinstance(v, list):
            out[key] = [str(x)[:160] for x in v[:31] if isinstance(x, (str, int))]
    return out


def _clean_turn(turn: dict) -> dict:
    """Only the fields the panel renders (plus each step's IDs for the next turn), each bounded."""
    steps = []
    for s in (turn.get("steps") or [])[:MAX_STEPS]:
        if not isinstance(s, dict):
            continue
        step = {k: (str(v)[:600] if isinstance(v, str) else v) for k, v in s.items()
                if k in ("tool", "label", "state", "summary", "said", "link", "writes")}
        if s.get("ids"):
            step["ids"] = _clean_ids(s["ids"])
        steps.append(step)
    images = []
    for im in (turn.get("images") or [])[:4]:
        if isinstance(im, dict) and isinstance(im.get("thumb"), str):
            images.append({"thumb": im["thumb"], "name": str(im.get("name") or "")[:80]})
    cleaned = {
        "id": str(turn.get("id") or "")[:40],
        "at": turn.get("at") or time.time(),
        "ask": str(turn.get("ask") or "")[:MAX_TEXT],
        "reply": str(turn.get("reply") or "")[:MAX_TEXT],
        "error": str(turn.get("error") or "")[:2000],
        "error_code": str(turn.get("error_code") or "")[:40],
        "stopped": bool(turn.get("stopped")),
        "suggestions": [str(c)[:60] for c in (turn.get("suggestions") or [])[:3] if c],
        # the one-click printed scale per unscaled sheet (the panel's scale button)
        "scale_offers": [{k: str(o.get(k) or "")[:300] for k in ("sheet_id", "sheet", "label", "why", "source")}
                         for o in (turn.get("scale_offers") or [])[:4] if isinstance(o, dict) and o.get("sheet_id")],
        "images": images,
        "had_attachments": bool(turn.get("had_attachments") or images),
        "steps": steps,
        "actions": [{"tool": str(a.get("tool") or "")[:80], "summary": str(a.get("summary") or "")[:600],
                     **({"link": a["link"]} if isinstance(a.get("link"), dict) else {}),
                     **({"failed": True} if a.get("failed") else {}),
                     **({"ids": _clean_ids(a["ids"])} if a.get("ids") else {})}
                    for a in (turn.get("actions") or [])[:MAX_STEPS] if isinstance(a, dict)],
    }
    ledger = turn.get("changes") if isinstance(turn.get("changes"), dict) else None
    if ledger:
        # the turn ledger (turn_ledger.py): what the turn changed, duplicated and left undone, as the panel shows it
        cleaned["changes"] = {
            "changes": [{"text": str(c.get("text") or "")[:300], "asked": str(c.get("asked") or "")[:20]}
                        for c in (ledger.get("changes") or [])[:60] if isinstance(c, dict) and c.get("text")],
            "duplicates": [{"label": str(d.get("label") or "")[:120], "sheet_id": str(d.get("sheet_id") or "")[:300],
                            "shape_ids": [str(x)[:128] for x in (d.get("shape_ids") or [])[:40]]}
                           for d in (ledger.get("duplicates") or [])[:20] if isinstance(d, dict)],
            "requested": [{**{k: str(r.get(k) or "")[:300] for k in ("text", "status", "reason")},
                           **({"card": str(r["card"])[:80]} if r.get("card") else {})}
                          for r in (ledger.get("requested") or [])[:20] if isinstance(r, dict)]}
        # what carries on after this turn's approval cards, and the request a continuation carries on
        # (turn_ledger.continuation reads both back when the person approves)
        if ledger.get("after_approval"):
            cleaned["changes"]["after_approval"] = [str(x)[:300] for x in ledger["after_approval"][:20]]
        if isinstance(ledger.get("continues"), dict):
            cleaned["changes"]["continues"] = {"ask": str(ledger["continues"].get("ask") or "")[:MAX_TEXT],
                                               "depth": int(ledger["continues"].get("depth") or 0)}
    import assistant_plan
    plan = assistant_plan.clean_plan(turn.get("plan"))
    if plan:
        cleaned["plan"] = plan
    import assistant_questions
    questions = [q for q in (assistant_questions.clean(q) for q in (turn.get("questions") or [])[:4]) if q]
    if questions:
        cleaned["questions"] = questions
    from specifications.evidence import clean
    packet=clean(turn.get('specification_evidence'))
    if packet:cleaned['specification_evidence']=packet
    instruction_id=turn.get('confirmed_spec_instruction_id')
    if isinstance(instruction_id,str) and re.fullmatch(r'spec-instruction-[a-f0-9]{64}',instruction_id):
        cleaned['confirmed_spec_instruction_id']=instruction_id
    return cleaned


def append_turn(project_id: Optional[str], user: str, cid: str, turn: dict,
                replace_last: bool = False) -> Optional[dict]:
    """Add one finished turn (``replace_last`` = a retry: the last turn is swapped
    for this one). Returns the conversation, or None if it is not ``user``'s."""
    with _LOCK:
        conv = get(project_id, user, cid)
        if conv is None:
            return None
        turns = list(conv.get("turns") or [])
        if replace_last and turns:
            turns.pop()
        turns.append(_clean_turn(turn))
        conv["turns"] = turns[-MAX_TURNS:]
        if not conv.get("title"):
            conv["title"] = _title(turn.get("ask") or "")
        conv["updated"] = time.time()
        _write(_path(project_id, cid), conv)
    return conv


REPLAY_REPLY_CHARS = 6000   # a replayed reply; the saved work record below carries the handles in full
WORK_RECORD_CHARS = 2400


def work_record(turn: dict) -> str:
    """The server's record of what a turn's tools did and the handles they produced, appended to its replayed reply:
    "continue", "do the rest" or "fix room 104" can then use the analysis / candidate / job / shape IDs from that turn
    (candidate IDs live an hour; a stale one says so and the analysis is re-run). Built from the saved actions, or the
    step trace for a turn that failed before it returned them. Never the model's own words."""
    rows = [a for a in (turn.get("actions") or []) if isinstance(a, dict)]
    if not rows:
        rows = [{"tool": s.get("tool"), "summary": s.get("summary"), "ids": s.get("ids"), "failed": s.get("state") == "fail"}
                for s in (turn.get("steps") or []) if isinstance(s, dict) and s.get("tool") and s.get("state") != "run"]
    lines = []
    for a in rows:
        summary = str(a.get("summary") or a.get("tool") or "")[:220]
        if a.get("failed"):
            summary = "FAILED: " + summary
        ids = a.get("ids") or {}
        handles = "; ".join(f"{k}={','.join(v) if isinstance(v, list) else v}" for k, v in ids.items())
        lines.append("- " + summary + (f" [{handles}]" if handles else ""))
    if not lines:
        return ""
    text = "\n".join(lines)
    if len(text) > WORK_RECORD_CHARS:
        text = text[:WORK_RECORD_CHARS].rsplit("\n", 1)[0] + "\n- …more steps in the panel trace"
    return (WORK_RECORD_HEAD + " Proposals stay pending until the person Accepts them; re-read current state before "
            "relying on it. Never copy this record into a reply.]\n" + text)


# The record rides the NEXT user message, never the assistant's own (audit 2026-10-22: appended to each replayed reply,
# it taught the model to end its replies with one, after the [[next:]] chips, and the panel lost the chips).
WORK_RECORD_HEAD = "[OpenTakeoff server record of what your previous reply's tools did — not written by you or the person."
_LEAKED_RECORD = re.compile(r"\n*\[(?:Saved work record for this turn|OpenTakeoff server record of what)[^\]]*\]\n?"
                            r"(?:[ \t]*- [^\n]*(?:\n|$))*", re.I)


def strip_work_record(text: str) -> str:
    """``text`` without a server work record a model copied into its reply (and the record's step lines)."""
    return _LEAKED_RECORD.sub("\n", text or "").strip()


def model_history(conv: Optional[dict], *, drop_last: bool = False) -> list[dict]:
    """The recent turns as Messages-API history: text only (thumbnails stay out —
    a screenshot is evidence for the turn it was sent with, not every turn after, so the
    ask says one was attached), each turn's saved work record at the head of the next user message. A stopped or
    failed turn replays its work record without its half answer; one that did nothing is skipped."""
    if not conv:
        return []
    turns = list(conv.get("turns") or [])
    if drop_last and turns:
        turns = turns[:-1]
    out: list[dict[str, Any]] = []
    pending = ""        # the previous turn's work record, carried into the next user message
    for t in turns[max(0, (len(turns) - HISTORY_TURNS) // HISTORY_STEP * HISTORY_STEP):]:
        work = work_record(t)
        unfinished = not t.get("reply") or t.get("error") or t.get("stopped")
        if unfinished and not work:
            continue                    # nothing ran and nothing was said: nothing to carry
        ask = t.get("ask") or ("(sent a screenshot)" if t.get("images") else "")
        if not ask:
            continue
        if t.get("images") or t.get("had_attachments"):
            n = len(t.get("images") or []) or 1
            ask += (f"\n[{n} attachment(s) came with this message; they are not available in later turns. Ask the "
                    "person to attach them again if you need to look at them.]")
        if unfinished:
            # A half answer is never replayed as fact, but the work that ran is: proposals it saved are still pending.
            how = "was stopped by the person" if t.get("stopped") else "failed before it finished"
            reply = f"[This turn {how}; no answer was given.]"
        else:
            said = strip_work_record(t["reply"])
            reply = said[:REPLAY_REPLY_CHARS] + ("\n[…reply shortened in history]" if len(said) > REPLAY_REPLY_CHARS else "")
        if pending:
            ask = pending + "\n\n" + ask
        out += [{"role": "user", "content": ask}, {"role": "assistant", "content": reply}]
        if t.get('confirmed_spec_instruction_id'):
            out[-1]['content']+='\n[Project instruction reference: '+t['confirmed_spec_instruction_id']+'. Recheck current source evidence before reusing this instruction.]'
        pending = work.strip()
    if pending and out:
        # the newest turn's record: the caller folds it into the person's new message (assistant._chat)
        out.append({"role": "user", "content": pending})
    return out


def attach_spec_instruction(project_id,user,cid,turn_id,evidence_id,instruction_id):
    """Link a confirmed project instruction to its owner's original evidence turn."""
    with _LOCK:
        conv=get(project_id,user,cid)
        if not conv:return False
        turn=next((t for t in conv.get('turns',[]) if t.get('id')==turn_id),None)
        if not turn or (turn.get('specification_evidence') or {}).get('id')!=evidence_id:return False
        turn['confirmed_spec_instruction_id']=instruction_id
        _write(_path(project_id,cid),conv)
        return True
