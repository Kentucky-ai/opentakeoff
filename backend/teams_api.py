"""Teams in the app: share a project with your team, join one a teammate shared, and see each other live (teams_sync.py).

Everything runs in this app. The only outside parts are Kentucky AI (does the company pay for Teams, how many seats: kentucky_ai)
and the Teams relay (passes edits and presence between teammates' apps). Nothing about the project is hosted there except, for 14
days, the copy a teammate downloads to join.

* ``GET  /api/teams``                         is Teams on, the seats, this app's shared projects and the team's to join
* ``POST /api/projects/{id}/team/share``       share this project with the team
* ``POST /api/teams/join``                     ``{"project": <team project>}``: a copy of a teammate's project, kept in step
* ``GET  /api/projects/{id}/team``             who is here and where they are (sheet, view, cursor), link status
* ``POST /api/projects/{id}/team/presence``    where I am (sent on to teammates, never stored)
* ``POST /api/projects/{id}/team/signal``      a one-off message (follow me, look here)
"""
from __future__ import annotations

import io
import json
import os
import tempfile
import threading
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

import config
import teams_sync as T

router = APIRouter()
import contextvars  # noqa: E402
_RECEIVING = contextvars.ContextVar("teams_receiving", default=False)   # adding a teammate's plan: not shared back
_links: dict[str, T.Link] = {}
_projects: dict[str, T.Project] = {}
_lock = threading.RLock()


# ------------------------------------------------------------------------------------------------ this app's shared projects
def _dir() -> Path:
    return Path(config.WORKSPACE_DIR) / "team_sync"


def _registry() -> dict:
    try:
        import store
        return store.read_record(_dir() / "links.json", "teams", label="Teams project links", scope="workspace")
    except (OSError, ValueError, store.ProjectUnreadable):
        return {}


def _save_registry(reg: dict) -> None:
    import store
    from collab.workspace import atomic_write
    atomic_write(_dir() / "links.json", json.dumps(reg).encode(), before_replace=store.keep_previous_save)


def _docs(local_id: str) -> dict[str, T.DocIO]:
    import main
    from collab.workspace import atomic_write
    from modules.estimator_guide import pipeline
    from project_lock import project_write_lock

    @contextmanager
    def ann_lock():
        with project_write_lock(local_id), main._ANN_LOCK:
            yield

    def write_ann(doc):
        doc["project_id"] = local_id
        atomic_write(main._ann_path(local_id), json.dumps(doc).encode())

    def read_model():
        p = pipeline.model_path(local_id)
        try:
            return json.loads(p.read_text())
        except (OSError, ValueError):
            return None

    def write_model(doc):
        doc["project_id"] = local_id
        atomic_write(pipeline.model_path(local_id), json.dumps(doc, indent=2).encode())

    return {"annotations": T.DocIO(read=lambda: main._read_annotations(local_id), write_raw=write_ann, lock=ann_lock),
            "model": T.DocIO(read=read_model, write_raw=write_model, lock=lambda: project_write_lock(local_id))}


def _project(local_id: str) -> T.Project | None:
    with _lock:
        if local_id in _projects:
            return _projects[local_id]
        entry = _registry().get(local_id)
        if not entry:
            return None
        p = T.Project(entry["team_project"], _dir() / local_id, _docs(local_id))
        p.on_extra = lambda op, lid=local_id: _on_extra(lid, op)
        p.rejoin = lambda lid=local_id: _rejoin(lid)
        _projects[local_id] = p
        return p


def _on_extra(local_id: str, op: dict) -> None:
    """A teammate's non-document op: decisions join the log; a plan file is fetched; a request to re-share one is answered."""
    if op.get("doc") == "_decisions":
        _receive_decisions(local_id, op)
    elif op.get("request"):
        threading.Thread(target=_serve_plan_request, args=(local_id, op), daemon=True).start()
    else:
        if op.get("add"):
            _manifest_add(local_id, op["add"])
        threading.Thread(target=_receive_plan, args=(local_id, op), daemon=True).start()


def _manifest_add(local_id: str, entry: dict) -> None:
    """The project's plan files as the team knows them (name, sha256, blob id, who added it): carried by every snapshot, so a
    teammate who was away still learns of every file. A file re-shared under a new blob replaces its entry's blob."""
    p = _project(local_id)
    if p is None or not entry.get("sha256"):
        return
    with p.lock:
        files = p.state.setdefault("files", [])
        cur = next((f for f in files if f.get("sha256") == entry["sha256"]), None)
        if cur is None:
            files.append({k: entry.get(k) for k in ("name", "sha256", "blob", "document_type", "by_name", "by")})
        elif entry.get("blob"):
            cur["blob"] = entry["blob"]
        p._save()


def _plan_missing(local_id: str, add: dict) -> None:
    """A plan file we are missing is no longer on the relay (blobs are kept 14 days): say so, and ask whoever has it to share it again."""
    p = _project(local_id)
    who = add.get("by_name") or add.get("by") or "the teammate who added it"
    p.add_notice(f"plan:{add.get('sha256')}", f"Plan {add.get('name') or 'file'} was added while you were away and is no longer in your team's cloud storage "
                                              f"(it is deleted a while after a cancelled subscription); ask {who} to re-share it", kind="plan", name=add.get("name"))
    p.send_extra([{"doc": "_files", "request": {"sha256": add.get("sha256"), "name": add.get("name")}}])


def _serve_plan_request(local_id: str, op: dict) -> None:
    """A teammate asked for a plan file the relay no longer has. A copy that holds it uploads it again and announces it."""
    import store
    sha = (op.get("request") or {}).get("sha256")
    record = store.get_project(local_id)
    p = _project(local_id)
    if not sha or record is None or p is None:
        return
    mine = next((s for s in record.get("source_files") or [] if isinstance(s, dict) and s.get("sha256") == sha), None)
    if mine is None or not mine.get("name"):
        return
    path = store.PROJECTS_DIR / local_id / "source" / mine["name"]
    if not path.is_file():
        return
    entry = _registry().get(local_id) or {}
    key = _current_key()
    if not key:
        return
    blob = json.loads(_http_retry("POST", f"/v1/blobs/{p.project_id}?name={urllib.request.quote(mine['name'])}", key,
                                  entry.get("member", ""), path.read_bytes(), timeout=600))
    add = {"name": mine["name"], "blob": blob["id"], "sha256": blob["sha256"], "document_type": mine.get("document_type") or mine.get("kind"),
           "by": p.me[0], "by_name": p.me[1]}
    _manifest_add(local_id, add)
    p.send_extra([{"doc": "_files", "add": add}])


def note(local_id: str, name: str, old: dict | None, new: dict) -> None:
    """Called by the app's two save seams (files mode) before a document is written: a shared project's edits go to the team."""
    try:
        p = _project(local_id)
        if p is not None:
            p.local_write(name, old, new)
    except Exception:  # noqa: BLE001 — a save never fails because of Teams; the edit is resent with the next save's diff
        import logging
        logging.getLogger("teams").exception("teams: queueing an edit failed")


def note_plans(local_id: str, entries: list[dict], source_dir: Path) -> None:
    """Called after plan files are added to a project (every upload path): a shared project sends them to the team once."""
    if _RECEIVING.get() or not entries:
        return
    p = _project(local_id)
    if p is None:
        return
    entry = _registry().get(local_id) or {}

    def send():
        try:
            key, _ = _key_and_teams_or_readonly()
            for e in entries:
                path = source_dir / e["name"]
                if not path.is_file():
                    continue
                blob = json.loads(_http_retry("POST", f"/v1/blobs/{p.project_id}?name={urllib.request.quote(e['name'])}", _current_key() or key,
                                              entry.get("member", ""), path.read_bytes(), timeout=600))
                add = {"name": e["name"], "blob": blob["id"], "sha256": blob["sha256"],
                       "document_type": e.get("document_type") or e.get("kind"), "by": p.me[0], "by_name": p.me[1]}
                _manifest_add(local_id, add)
                p.send_extra([{"doc": "_files", "add": add}])
        except HTTPException as e:
            if e.status_code in (402, 403):   # Teams is off or read-only (a cancelled subscription): the file stays here, shared when Teams is back
                for e2 in entries:
                    _unshared_add(local_id, {"name": e2["name"], "document_type": e2.get("document_type") or e2.get("kind")})
            else:
                import logging
                logging.getLogger("teams").exception("teams: sending a new plan file failed")
        except Exception as e:  # noqa: BLE001 — Teams never fails an upload
            import logging
            if type(e).__name__ == "PaidFeatureLocked":   # signed out: same as read-only, the file waits
                for e2 in entries:
                    _unshared_add(local_id, {"name": e2["name"], "document_type": e2.get("document_type") or e2.get("kind")})
            else:
                logging.getLogger("teams").exception("teams: sending a new plan file failed")
    threading.Thread(target=send, name="teams-plan-out", daemon=True).start()


def _decision_key(record: dict) -> str:
    import hashlib
    keep = {k: record.get(k) for k in ("ts", "target", "id", "fields", "by", "actor_kind", "on_behalf_of")}
    return hashlib.sha256(json.dumps(keep, sort_keys=True, default=str).encode()).hexdigest()[:24]


def note_decisions(local_id: str, records: list[dict]) -> None:
    """Called after estimator decisions are appended: a shared project sends them to the team, so every copy keeps the same
    decision log (the estimate itself syncs as rows; the log is what a later re-read of the plans replays)."""
    if _RECEIVING.get() or not records:
        return
    try:
        p = _project(local_id)
        if p is not None:
            p.send_extra([{"doc": "_decisions", "add": json.loads(json.dumps(records, default=str))}])
    except Exception:  # noqa: BLE001
        import logging
        logging.getLogger("teams").exception("teams: sending decisions failed")


def _receive_decisions(local_id: str, op: dict) -> None:
    """A teammate's decisions join this copy's log once each, in time order (no re-projection: the estimate rows come too)."""
    from modules.estimator_guide import pipeline
    from project_lock import project_write_lock
    incoming = [r for r in op.get("add") or [] if isinstance(r, dict)]
    if not incoming:
        return
    with project_write_lock(local_id):
        log = pipeline.load_decisions(local_id)
        have = {_decision_key(r) for r in log}
        new = [r for r in incoming if _decision_key(r) not in have]
        if not new:
            return
        merged = sorted(log + new, key=lambda r: str(r.get("ts") or ""))
        from collab.workspace import atomic_write
        atomic_write(pipeline.decisions_path(local_id), json.dumps(merged).encode())


def _receive_plan(local_id: str, op: dict) -> None:
    """A teammate added a plan file: download it once and add it through this app's own upload pipeline (revisions, reading)."""
    import main
    import store
    add = op.get("add") or {}
    record = store.get_project(local_id)
    if record is None or not add.get("blob"):
        return
    if any(isinstance(s, dict) and s.get("sha256") == add.get("sha256") for s in record.get("source_files") or []):
        return   # already here
    entry = _registry().get(local_id) or {}
    try:
        data = _http_retry("GET", f"/v1/blobs/{_project(local_id).project_id}/{add['blob']}", _current_key() or _key_and_teams_or_readonly()[0],
                           entry.get("member", ""), timeout=600)
    except HTTPException as e:
        if e.status_code == 404:   # kept 14 days on the relay
            _plan_missing(local_id, add)
            return
        raise
    kind = add.get("document_type") if add.get("document_type") in ("drawing", "specification", "reference") else None
    token = _RECEIVING.set(True)
    try:
        main.ingest_source_bytes(local_id, [(add.get("name") or "plans.pdf", data)], kind)
    finally:
        _RECEIVING.reset(token)


def _key_and_teams() -> tuple[str, dict]:
    """The signed-in Kentucky AI token and the company's Teams seats (raises PaidFeatureLocked without them)."""
    import kentucky_ai
    kentucky_ai.require("teams")
    key = kentucky_ai.access_token()
    v = kentucky_ai.view()
    if not key or not v.get("teams"):
        raise kentucky_ai.PaidFeatureLocked("teams")
    return key, v["teams"]


def _key_and_teams_or_readonly() -> tuple[str, dict]:
    """The sign-in token for reading what the team shared, also while Teams is cancelled (the relay still serves downloads)."""
    import kentucky_ai
    try:
        return _key_and_teams()
    except kentucky_ai.PaidFeatureLocked:
        key = kentucky_ai.access_token()
        if not key:
            raise
        return key, {}


def _current_key() -> str:
    """The sign-in token to present to the relay right now, or '' when Teams is not available (signed out, not paid, offline).
    The link asks at every connect, so a token that expired while it was connected is replaced and Teams turned on after the app
    started takes effect without a restart."""
    try:
        return _key_and_teams()[0]
    except Exception:  # noqa: BLE001 — PaidFeatureLocked, offline, a refused refresh: the link waits and asks again
        return ""


def _refreshed_key() -> str:
    """A new sign-in token now, after the relay refused the current one as expired ("" when there is none)."""
    try:
        import ka_account
        return ka_account.refreshed_token()
    except Exception:  # noqa: BLE001
        return ""


def _me(request: Request) -> tuple[str, str]:
    """Who this person is to the team: their sign-in email, else the email they gave in Settings, else their Kentucky AI account's.

    The desktop app's own login is a placeholder (``local@localhost``) for everyone: it is never a team identity, or every
    teammate would be the same member to the relay (one seat for all, one person on every presence roster)."""
    import kentucky_ai
    import local_mode
    import main
    u = main.current_user(request)
    email = next((v for v in (u.get("email"), u.get("user_id")) if isinstance(v, str) and "@" in v
                  and v.strip().lower() != local_mode.DEFAULT_USER_EMAIL), "")
    try:
        mine = json.loads((_dir() / "me.json").read_text())
    except (OSError, ValueError):
        mine = {}
    account = {}
    try:
        account = (kentucky_ai.view().get("account") or {}) if not (email or mine.get("email")) else {}
    except Exception:  # noqa: BLE001
        pass
    email = (email or mine.get("email", "") or account.get("email", "")).strip().lower()
    if not email:
        raise HTTPException(status_code=400, detail="Add your email under Settings › Kentucky AI to use Teams.")
    placeholder = (u.get("name") or "") in ("", local_mode.DEFAULT_USER_NAME)
    return email, mine.get("name") or (u.get("name") if not placeholder else "") or account.get("name") or email


class MeBody(BaseModel):
    email: str
    name: str = ""


@router.put("/api/teams/me")
def set_me(body: MeBody, request: Request) -> dict:
    import kentucky_ai
    import local_mode
    import main
    u = main.current_user(request)
    email = body.email.strip().lower()
    if "@" not in email or len(email) > 200:
        raise HTTPException(status_code=422, detail="that doesn't look like an email address")
    # Signed in, the team identity is the signed-in account's email: any other address would act as another member
    # (QA: PUT /api/teams/me accepted any email). Only the desktop app with no sign-in names its own.
    signed = next((v.strip().lower() for v in (u.get("email"), u.get("user_id")) if isinstance(v, str) and "@" in v
                   and v.strip().lower() != local_mode.DEFAULT_USER_EMAIL), "")
    if not signed:
        try:
            v = kentucky_ai.view()
            signed = str(((v.get("account") or {}).get("email") or "") if v.get("signed_in") else "").strip().lower()
        except Exception:  # noqa: BLE001 - no account view: nobody is signed in to compare with
            signed = ""
    if signed and email != signed:
        raise HTTPException(status_code=403, detail=f"You're signed in as {signed}: Teams uses that email. Sign in as "
                                                    f"{email} to use Teams with it.")
    _dir().mkdir(parents=True, exist_ok=True)
    (_dir() / "me.json").write_text(json.dumps({"email": email, "name": body.name.strip()[:120]}))
    return {"email": email}


def _start(local_id: str, member: str, name: str) -> T.Link | None:
    with _lock:
        link = _links.get(local_id)
        if link and link.thread.is_alive():
            return link
        p = _project(local_id)
        if p is None:
            return None
        link = T.Link(p, _current_key, member, name, refresh_key=_refreshed_key).start()
        _links[local_id] = link
        threading.Thread(target=_snapshot_loop, args=(local_id, link), name=f"teams-snapshot-{local_id}", daemon=True).start()
        return link


def start_all() -> None:
    """At startup: reconnect every shared project on this app (they wait quietly if Teams is not paid)."""
    for local_id, entry in _registry().items():
        try:
            _start(local_id, entry["member"], entry.get("name") or entry["member"])
        except Exception:  # noqa: BLE001
            pass


# ------------------------------------------------------------------------------------------------ relay HTTP (plans and snapshots)
def _http(method: str, path: str, key: str, member: str, body: bytes | None = None, timeout=120):
    """One call to the relay. A token refused as expired (401, or 403 "unauthorized") is refreshed once and the call sent
    again; any other refusal is the relay's answer."""
    import ka_account
    import ka_terms
    if method.upper() != "GET" and key:
        # the key is the signed-in account's token: no plan or project state leaves before that account accepts the Terms
        # (no key, nothing can be sent: the relay refuses)
        ka_terms.require_accepted("teams upload", has_account=True)
    url = T.relay_url().replace("wss://", "https://").replace("ws://", "http://") + path
    for attempt in (1, 2):
        req = urllib.request.Request(url, data=body, method=method,
                                     headers={"Authorization": f"Bearer {key}", "X-KA-Member": member, "User-Agent": "opentakeoff"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            try:
                parsed = json.loads(e.read() or b"{}")
            except Exception:  # noqa: BLE001
                parsed = {}
            if attempt == 1 and ka_account.expired_token(e.code, parsed):
                fresh = _refreshed_key()
                if fresh:
                    key = fresh
                    continue
            err = parsed.get("error") if isinstance(parsed, dict) and isinstance(parsed.get("error"), dict) else {}
            refused = RelayRefused(status_code=e.code if e.code in (402, 403, 404, 413) else 502,
                                   detail=err.get("message") or f"The Teams relay answered {e.code}.")
            refused.code = str(err.get("code") or "")
            raise refused from None
        except (urllib.error.URLError, TimeoutError, OSError):
            raise HTTPException(status_code=503, detail="The Teams relay could not be reached. Try again shortly.") from None
    raise HTTPException(status_code=502, detail="The Teams relay refused the refreshed sign-in.")


class RelayRefused(HTTPException):
    """The relay's refusal, with its own code ("seats_full", "teams_required", ...) kept for the caller."""
    code = ""


# the relay's codes for a member with no active seat, and what the person reads instead of the code (QA: a raw
# "seats_full" in a 503 after the registry was already written)
SEAT_CODES = ("seats_full", "member_required")
SEAT_MESSAGE = ("Your Teams seat isn't active: every seat your company pays for is taken. Ask your company's admin to "
                "free one or add a seat (Kentucky AI › Teams), then share again. Nothing was shared.")
STATUS_WORDS = {"teams_required": "Teams isn't active for your company", "unauthorized": "your sign-in was refused",
                "connecting": "it is still connecting", "offline": "it is offline", "error": "it answered with an error"}


RETRY_WAITS = (2, 5, 15, 30, 60)   # seconds between tries when the relay cannot be reached (a restart, a dropped connection)


def _http_retry(*args, **kw):
    """``_http`` that waits out a relay restart or a dropped connection (503/502): a plan file is never lost to one blip."""
    for wait in (*RETRY_WAITS, None):
        try:
            return _http(*args, **kw)
        except HTTPException as e:
            if e.status_code not in (502, 503) or wait is None:
                raise
            time.sleep(wait)


def _team_snapshot(local_id: str, key: str, member: str) -> tuple[dict, dict]:
    """(the relay's entry for this project, its latest snapshot's state)."""
    p = _project(local_id)
    team = json.loads(_http_retry("GET", "/v1/projects", key, member, timeout=15)).get("projects", [])
    entry = next((x for x in team if x["project"] == p.project_id), None)
    if not entry or not entry.get("snapshot"):
        raise RuntimeError("the team has no snapshot of this project")
    return entry, json.loads(_http_retry("GET", f"/v1/blobs/{p.project_id}/{entry['snapshot']}", key, member))


def _rejoin(local_id: str) -> None:
    """We were offline past the relay's backlog: take the team's latest snapshot and put our held edits back on top of it
    (teams_sync.Project.adopt_snapshot); the link then asks for everything after the snapshot's number."""
    key, _ = _key_and_teams()
    member = (_registry().get(local_id) or {}).get("member", "")
    entry, state = _team_snapshot(local_id, key, member)
    _project(local_id).adopt_snapshot({d: state.get(d) for d in T.DOCS}, int(entry.get("snapshot_seq") or 0), state.get("batch_ids") or ())
    if state.get("decisions"):
        _receive_decisions(local_id, {"doc": "_decisions", "add": state["decisions"]})
    for f in state.get("files") or []:   # every plan file the team has: fetch the ones we do not have (or say they are gone)
        try:
            _manifest_add(local_id, f)
            _receive_plan(local_id, {"add": f})
        except Exception:  # noqa: BLE001 — one file must not stop the rejoin; the next snapshot or request brings it
            import logging
            logging.getLogger("teams").exception("teams: fetching a plan file after rejoining failed")


SNAPSHOT_CHECK_S = 60   # how often this copy looks at whether a snapshot is due
SNAPSHOT_EVERY = 300   # numbers of team edits between the snapshots this copy uploads: a teammate who was away longer rejoins from one


def snapshot_if_due(local_id: str) -> bool:
    """Upload a fresh snapshot of the shared documents when this copy is caught up with nothing held back and the team's latest
    one is SNAPSHOT_EVERY numbers behind. The snapshot is exactly the state at ``last_seq``: a teammate who rejoins from it
    continues from there (the relay's backlog is limited; the snapshot is what survives a long absence)."""
    from modules.estimator_guide import pipeline
    p = _project(local_id)
    if p is None or p.status != "live" or p.state["pending"] or p.state["last_seq"] - int(p.state.get("snap_seq", 0)) < SNAPSHOT_EVERY:
        return False
    key, _ = _key_and_teams()
    member = (_registry().get(local_id) or {}).get("member", "")
    entry, old = _team_snapshot(local_id, key, member)
    if p.state["last_seq"] - int(entry.get("snapshot_seq") or 0) < SNAPSHOT_EVERY:
        p.state["snap_seq"] = int(entry.get("snapshot_seq") or 0)   # a teammate already did
        return False
    docs: dict = {}
    with p.remote_mu:   # nothing is applied while the documents are read, so they are exactly the state at this number
        seq = p.state["last_seq"]
        for name in T.DOCS:
            io = p.docs[name]
            with io.lock():
                with p.lock:
                    if any(o.get("doc") == name for q in p.state["pending"] for o in q["ops"]):
                        return False   # a save landed meanwhile: not the team's state any more; try again next time
                docs[name] = io.read()
    state = {"name": old.get("name"), "plans": old["plans"], "annotations": docs["annotations"], "model": docs["model"],
             "decisions": pipeline.load_decisions(local_id),
             "files": list(p.state.get("files") or []), "batch_ids": list(p.state.get("seen_ids") or [])}
    blob = json.loads(_http_retry("POST", f"/v1/blobs/{p.project_id}?name=state.json", key, member, json.dumps(state).encode()))
    link = _links.get(local_id)
    if link is None or not link._send({"t": "snapshot", "blob": blob["id"], "seq": seq}):
        return False
    with p.lock:
        p.state["snap_seq"] = seq
        p._save()
    return True


def _snapshot_loop(local_id: str, link: T.Link) -> None:
    while not link.stop_event.wait(SNAPSHOT_CHECK_S):
        if not link.thread.is_alive():
            return
        try:
            _refresh_storage(local_id)
            _retry_unshared(local_id)
            snapshot_if_due(local_id)
        except Exception:  # noqa: BLE001 — a snapshot is a convenience for whoever is away a long time; try again next minute
            import logging
            logging.getLogger("teams").exception("teams: uploading a snapshot failed")


# ------------------------------------------------------------------------------------------------ the team's cloud storage
GB = 10 ** 9
_storage: dict = {"at": 0.0, "value": None}


def storage_view(st: dict | None) -> dict | None:
    """What the relay says about the team's cloud storage (``GET /v1/projects`` -> ``storage``), with the sentences the app shows.
    Going over the quota is billed, never refused; a cancelled subscription is read-only for a grace period, then deleted."""
    if not isinstance(st, dict):
        return None
    state = st.get("state") or "active"
    used, quota = int(st.get("used_bytes") or 0), int(st.get("quota_bytes") or 0)
    gb = lambda b: f"{b / GB:.1f}"   # noqa: E731
    out = {**st, "state": state, "used_bytes": used, "quota_bytes": quota, "over_bytes": max(0, used - quota) if quota else 0}
    if state == "read_only":
        until = str(st.get("deletes_at") or "")[:10]
        out["text"] = f"Teams was cancelled — read-only until {until or 'the grace period ends'}. Download what you need"
    elif state == "deleted":
        out["text"] = "Teams was cancelled and its cloud storage has been deleted. Your own copies of the projects are unchanged."
    elif out["over_bytes"]:
        out["text"] = f"Over by {gb(out['over_bytes'])} GB — billed $1 per extra 25 GB ({gb(used)} of {gb(quota)} GB used)"
    elif not quota:   # the platform did not say what is included: show what is used
        out["text"] = f"{gb(used)} GB used"
    else:
        out["text"] = f"{gb(used)} of {gb(quota)} GB used"
    return out


def _read_projects(key: str, member: str) -> dict:
    data = json.loads(_http("GET", "/v1/projects", key, member, timeout=15))
    _storage.update(at=time.time(), value=storage_view(data.get("storage")))
    return data


def _refresh_storage(local_id: str | None = None, max_age: float = 60.0) -> None:
    """Keep the cached storage state fresh (the team panel and the pill read it; the project list is not fetched on every poll)."""
    if time.time() - _storage["at"] < max_age or _storage.get("busy"):
        return
    _storage["busy"] = True
    try:
        _refresh_storage_now()
    finally:
        _storage["busy"] = False


def _refresh_storage_now() -> None:
    key = _current_key()
    member = next((e.get("member") for e in _registry().values() if e.get("member")), "")
    if key and member:
        _read_projects(key, member)


def _unshared_add(local_id: str, entry: dict) -> None:
    p = _project(local_id)
    with p.lock:
        files = p.state.setdefault("unshared", [])
        if not any(f.get("name") == entry.get("name") for f in files):
            files.append(entry)
        p._save()


def _retry_unshared(local_id: str) -> None:
    """Plan files added while the relay refused uploads (a cancelled subscription) are shared once it takes them again."""
    import store
    p = _project(local_id)
    if p is None or p.status != "live" or not p.state.get("unshared"):
        return
    with p.lock:
        entries, p.state["unshared"] = list(p.state["unshared"]), []
        p._save()
    note_plans(local_id, entries, store.PROJECTS_DIR / local_id / "source")


def _wait(cond, seconds=15) -> bool:
    end = time.time() + seconds
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.1)
    return False


# ------------------------------------------------------------------------------------------------ routes
@router.get("/api/teams")
def teams_status(request: Request) -> dict:
    import kentucky_ai
    import main
    main.current_user(request)
    v = kentucky_ai.view()
    reg = _registry()
    mine = [{"project_id": lid, "team_project": e["team_project"], "status": (_projects.get(lid).status if lid in _projects else "offline")}
            for lid, e in reg.items()]
    out = {"on": bool(v.get("teams")), "seats": (v.get("teams") or {}).get("seats", 0), "shared": mine, "to_join": []}
    if out["on"]:
        try:
            key, _ = _key_and_teams()
            email, _ = _me(request)
            joined = {e["team_project"] for e in reg.values()}
            team = _read_projects(key, email).get("projects", [])
            out["to_join"] = [p for p in team if p["project"] not in joined]
            out["storage"] = _storage["value"]
            if (out["storage"] or {}).get("state") == "deleted":
                out["on"] = False   # the team's cloud storage is gone: treated as no Teams (local copies stay)
        except HTTPException as e:
            out["error"] = e.detail
    elif reg:   # Teams is off here but this app has shared projects: the relay may say why (read-only until a date, deleted)
        try:
            key, _ = _key_and_teams_or_readonly()
            email = next(iter(reg.values())).get("member", "")
            _read_projects(key, email)
            out["storage"] = _storage["value"]
        except Exception:  # noqa: BLE001 — the plain "not on" answer stands
            pass
    return out


@router.post("/api/projects/{project_id}/team/share")
def share(project_id: str, request: Request) -> dict:
    """Share this project with the team: its plans and its takeoff and estimate go to the relay once, for teammates to join."""
    import main
    import project_archive
    import store
    from modules.estimator_guide import pipeline

    email, name = _me(request)   # signed in first: an anonymous caller never learns whether Teams is on
    key, _ = _key_and_teams()
    record = store.get_project(project_id)
    if record is None:
        raise HTTPException(status_code=404, detail="project not found")
    reg = _registry()
    if project_id in reg:
        return {"shared": True, "team_project": reg[project_id]["team_project"]}
    if not any(isinstance(f, dict) and f.get("name") for f in record.get("source_files") or []):
        # a teammate joins from the plans; a project without any would share fine here and then fail to open on every other copy
        raise HTTPException(status_code=409, detail="Add the project's plans before sharing it with your team: teammates join from the plans.")
    # The seat first: a member the relay will not let in is told so before anything is uploaded or recorded.
    try:
        _read_projects(key, email)
    except RelayRefused as e:
        if e.code in SEAT_CODES:
            raise HTTPException(status_code=403, detail=SEAT_MESSAGE) from None
        raise
    with main._ANN_LOCK:
        takeoff = main._read_annotations(project_id)
    fd, tmp = tempfile.mkstemp(suffix=".otk")
    os.close(fd)
    try:
        project_archive.build_archive(record, store.PROJECTS_DIR / project_id / "source", takeoff, Path(tmp))
        plans = json.loads(_http("POST", f"/v1/blobs/{project_id}?name=plans.otk", key, email, Path(tmp).read_bytes(), timeout=600))
    finally:
        os.unlink(tmp)
    try:
        model = json.loads(pipeline.model_path(project_id).read_text())
    except (OSError, ValueError):
        model = None
    state = {"name": record.get("name") or project_id, "plans": plans["id"], "annotations": takeoff, "model": model,
             "decisions": pipeline.load_decisions(project_id), "plan_indexer": _indexer_jobs(store.PROJECTS_DIR / project_id)}
    snap = json.loads(_http("POST", f"/v1/blobs/{project_id}?name=state.json", key, email, json.dumps(state).encode()))
    reg[project_id] = {"team_project": project_id, "member": email, "name": name}
    _save_registry(reg)
    p = _project(project_id)
    for doc_name in T.DOCS:   # this copy's row order is the shared starting point
        doc = state.get(doc_name)
        if doc:
            p._remember_order(doc_name, T.encode(doc_name, doc, {}))
    p._save()
    link = _start(project_id, email, name)
    if link is None or not _wait(lambda: p.status == "live" or p.status in SEAT_CODES):
        why = STATUS_WORDS.get(p.status, "it is not answering yet")
        raise HTTPException(status_code=503, detail=f"Shared, but the Teams relay can't be reached right now ({why}). It will connect on its own.")
    if p.status in SEAT_CODES:
        # the relay let the upload in but not the member: nothing stays recorded as shared
        with _lock:
            _links.pop(project_id, None)
        link.stop()
        reg = _registry()
        reg.pop(project_id, None)
        _save_registry(reg)
        raise HTTPException(status_code=403, detail=SEAT_MESSAGE)
    link._send({"t": "ops", "id": "share", "ops": [{"doc": "_meta", "shared": True}]})
    _wait(lambda: p.state["last_seq"] >= 1, 10)
    link._send({"t": "snapshot", "blob": snap["id"], "seq": max(1, p.state["last_seq"]), "name": state["name"]})
    return {"shared": True, "team_project": project_id}


def _indexer_jobs(project_dir: Path) -> dict:
    """The Plan Indexer jobs that read this project's plans and spec books, by uid, for the shared copy. A teammate's
    app fetches those results by uid (the company's own jobs) instead of sending the same pages again: e2e 2026-11-25,
    joining a shared project started a second paid job for the same set and the company was billed twice."""
    import plan_indexer_client
    led = plan_indexer_client.ledger(project_dir)
    sets = {k: {"uid": v["uid"]} for k, v in led["sets"].items()
            if isinstance(v, dict) and v.get("uid") and v.get("state") in ("ready", "pending")}
    files = {sha: {"specs_uid": e["specs_uid"]} for sha, e in led["files"].items() if isinstance(e, dict) and e.get("specs_uid")}
    return {"sets": sets, "files": files}


def _adopt_indexer_jobs(project_id: str, jobs) -> None:
    """Before the joined copy's first index pass: its ledger names the sharer's jobs as this set's (pending: the pass
    fetches each result by its uid, nothing is read or billed again). A set or file this copy does not have is never
    asked for; a missing or odd entry just leaves the pass to index as before."""
    if not isinstance(jobs, dict):
        return
    import plan_indexer_client
    import store
    project_dir = store.PROJECTS_DIR / project_id
    led = plan_indexer_client.ledger(project_dir)
    for key, v in (jobs.get("sets") or {}).items():
        if isinstance(key, str) and isinstance(v, dict) and isinstance(v.get("uid"), str) and key not in led["sets"]:
            led["sets"][key] = {"state": "pending", "uid": v["uid"], "at": time.time(), "from_team": True}
    for sha, v in (jobs.get("files") or {}).items():
        if isinstance(sha, str) and isinstance(v, dict) and isinstance(v.get("specs_uid"), str):
            entry = led["files"].setdefault(sha, {})
            entry.setdefault("specs_uid", v["specs_uid"])
    try:
        plan_indexer_client._save_ledger(project_dir, led)
    except OSError:
        import logging
        logging.getLogger("teams").warning("teams: the shared index jobs were not kept for %s", project_id, exc_info=True)


class JoinBody(BaseModel):
    project: str


@router.post("/api/teams/join")
def join(body: JoinBody, request: Request) -> dict:
    """A teammate's shared project: download it once, then keep this copy in step."""
    import main
    from modules.estimator_guide import pipeline

    email, name = _me(request)   # signed in first: an anonymous caller never learns whether Teams is on
    key, _ = _key_and_teams()
    reg = _registry()
    for lid, e in reg.items():
        if e["team_project"] == body.project:
            return {"project_id": lid, "joined": True}
    team = json.loads(_http("GET", "/v1/projects", key, email, timeout=15)).get("projects", [])
    entry = next((p for p in team if p["project"] == body.project), None)
    if not entry or not entry.get("snapshot"):
        raise HTTPException(status_code=404, detail="That project is not shared with your team (or its shared copy expired: ask the "
                                                    "teammate who shared it to share it again).")
    state = json.loads(_http("GET", f"/v1/blobs/{body.project}/{entry['snapshot']}", key, email))
    plans = _http("GET", f"/v1/blobs/{body.project}/{state['plans']}", key, email, timeout=600)
    u = main.current_user(request)
    out = main._import_archive(io.BytesIO(plans), f"{state.get('name') or 'Team project'}.otk", u,
                               before_index=lambda lid: _adopt_indexer_jobs(lid, state.get("plan_indexer")))
    local_id = out["project"]["id"]
    docs = _docs(local_id)
    for doc_name in T.DOCS:
        doc = state.get(doc_name)
        if doc:
            with docs[doc_name].lock():
                docs[doc_name].write_raw({**doc, "rev": int(doc.get("rev") or 0) + 1})
    if state.get("decisions"):
        from collab.workspace import atomic_write
        atomic_write(pipeline.decisions_path(local_id), json.dumps(state["decisions"]).encode())
    reg[local_id] = {"team_project": body.project, "member": email, "name": name}
    _save_registry(reg)
    p = _project(local_id)
    p.state["last_seq"] = int(entry.get("snapshot_seq") or 0)
    for doc_name in T.DOCS:
        if state.get(doc_name):
            p._remember_order(doc_name, T.encode(doc_name, state[doc_name], {}))
    p._save()
    _start(local_id, email, name)
    return {"project_id": local_id, "joined": True, "plans": out.get("plans")}


@router.get("/api/projects/{project_id}/team")
def team_here(project_id: str, request: Request) -> dict:
    import main
    main.current_user(request)
    p = _projects.get(project_id) or _project(project_id)
    if p is None:
        return {"shared": False}
    link = _links.get(project_id)
    now = time.time()
    if p.status == "teams_required" and now - _storage["at"] > 15:   # why is Teams off? read-only until a date, or deleted: ask, off this request
        threading.Thread(target=_refresh_storage, kwargs={"max_age": 15.0}, daemon=True).start()
    peers = [{k: v for k, v in x.items() if k in ("conn", "email", "name", "presence", "signal")} for x in p.peers.values()
             if not x.get("at") or now - x["at"] < 60]
    return {"shared": True, "status": p.status, "peers": peers, "error": (link.error or {}).get("message") if link else None,
            "pending": len(p.state.get("pending", [])),
            "notices": [n for n in p.state.get("notices", []) if not n.get("seen")], "storage": _storage["value"]}


@router.post("/api/projects/{project_id}/team/plans/download")
def team_plans_download(project_id: str, request: Request) -> dict:
    """Download every plan file the team shared that this copy does not have (works while the subscription is read-only)."""
    import main
    import store
    main.current_user(request)
    p = _project(project_id)
    if p is None:
        raise HTTPException(status_code=404, detail="not shared")
    key, _ = _key_and_teams_or_readonly()
    member = (_registry().get(project_id) or {}).get("member", "")
    entry, state = _team_snapshot(project_id, key, member)
    files = {f["sha256"]: f for f in [*(state.get("files") or []), *(p.state.get("files") or [])] if f.get("sha256")}
    have = {s.get("sha256") for s in store.get_project(project_id).get("source_files") or [] if isinstance(s, dict)}
    got, gone = [], []
    for sha, f in files.items():
        if sha in have:
            continue
        _manifest_add(project_id, f)
        _receive_plan(project_id, {"add": f})
        now = {s.get("sha256") for s in store.get_project(project_id).get("source_files") or [] if isinstance(s, dict)}
        (got if sha in now else gone).append(f.get("name"))
    return {"downloaded": got, "not_available": gone, "already_here": len(have & set(files))}


class SeenBody(BaseModel):
    ids: list[str]


@router.post("/api/projects/{project_id}/team/notices/seen")
def team_notices_seen(project_id: str, body: SeenBody, request: Request) -> dict:
    """The person has been shown these conflict notices (a teammate's value replaced theirs): they are not shown again."""
    import main
    main.current_user(request)
    p = _projects.get(project_id) or _project(project_id)
    if p is None:
        raise HTTPException(status_code=404, detail="not shared")
    with p.lock:
        for n in p.state.get("notices", []):
            if n["id"] in body.ids:
                n["seen"] = True
        p._save()
    return {"ok": True}


class PresenceBody(BaseModel):
    state: dict


@router.post("/api/projects/{project_id}/team/presence")
def team_presence(project_id: str, body: PresenceBody, request: Request) -> dict:
    import main
    main.current_user(request)
    link = _links.get(project_id)
    return {"sent": bool(link and link.presence(body.state))}


class SignalBody(BaseModel):
    data: dict


@router.post("/api/projects/{project_id}/team/signal")
def team_signal(project_id: str, body: SignalBody, request: Request) -> dict:
    import main
    main.current_user(request)
    link = _links.get(project_id)
    return {"sent": bool(link and link.signal(body.data))}
