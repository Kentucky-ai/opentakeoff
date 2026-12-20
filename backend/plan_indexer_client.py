"""The Plan Indexer client: the paid reading of plans and spec books, run on Kentucky AI.

There is no free indexing (plan_reading.py). Everything that reads a plan or spec book automatically is the Plan
Indexer, a paid feature of the Kentucky AI account: page text, sheet numbers and titles, search, scale reads,
legends, schedules as tables, rooms, drawn tags, callouts, revision markers, the project record, and spec books.

The platform's job routes (contract, under ``{platform}/api/ka``):

    POST /v1/indexer/jobs              start a job (multipart: ``kind`` drawings|specs|auto, a ``manifest`` JSON of the
                                       files by name and sha256, and the bytes of each file the service has not had)
    GET  /v1/indexer/jobs/{uid}        its status: queued | running | done | failed
    GET  /v1/indexer/jobs/{uid}/result ``kentucky.indexer.result.v1`` (store_result maps it; minor versions only add)

A file whose content hash was already sent is never sent again: ``index/plan_indexer.json`` remembers every hash a
job took, and a set already answered under the same key is not asked again. A running job is resumed by its uid, not
started twice. Answers are stored where the readers look: the graph file ``plan_index.graph()`` reads, the project
record (``project_record.storage``), and the spec-book store (``specifications.storage.publish``).

With no Kentucky AI sign-in, or a company without the Plan Indexer, nothing is sent and the index says ``locked``.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import logging
import random
import os
import re
import threading
import time
from pathlib import Path

import kentucky_ai
from kentucky_ai import PaidFeatureLocked, PaidServiceError

log = logging.getLogger("spline.plan_indexer")

FEATURE = "plan_indexer"
CLIENT_VERSION = 1
SET_TIMEOUT_S = float(os.environ.get("OTP_KENTUCKY_INDEX_TIMEOUT_S", "900"))
UPLOAD_TIMEOUT_S = float(os.environ.get("OTP_KENTUCKY_UPLOAD_TIMEOUT_S", "600"))


class JobExpired(PaidServiceError):
    """The service no longer has this job (410 expired, 404 unknown): its answer is gone, the set must be read again."""


class IndexerRefused(PaidServiceError):
    """The platform refused the job for good (a 4xx other than 408 / 429): never retried. The message is the platform's
    own reason, sanitised, for the estimator (live 2026-11-21: a 400 retried several times a second, 122 rejected jobs in
    two minutes, and the person saw only "(400)")."""


class IndexerBusy(PaidServiceError):
    """A failure worth retrying later (429, 408, 5xx, unreachable): ``retry_after`` seconds when the platform said."""
    def __init__(self, message: str, retry_after: float | None = None):
        super().__init__(message)
        self.retry_after = retry_after


RETRY_FIRST_S, RETRY_MAX_S, RETRY_ATTEMPTS = 2.0, 300.0, 8
# the platform's 4xx / 5xx come back to this client (passthrough) so it can tell a final refusal from a busy service
_PASSTHROUGH = tuple(c for c in range(400, 600) if c not in (401, 402, 403))


def platform_message(r) -> str:
    """The platform's own error message as plain text: no markup, no control characters, at most 300 characters."""
    try:
        body = r.json() or {}
        msg = str((body.get("error") or {}).get("message") or body.get("detail") or "")
    except (ValueError, AttributeError, TypeError):
        msg = ""
    msg = re.sub(r"<[^>]*>", "", msg)
    msg = re.sub(r"[\x00-\x1f\x7f]+", " ", msg).strip()
    return msg[:300] or f"it answered {r.status_code}"


def _raise_for(r, what: str) -> None:
    """2xx passes; 429 / 408 / 5xx are busy (retry later); any other 4xx is a final refusal."""
    if 200 <= r.status_code < 300:
        return
    if r.status_code == 429 or r.status_code == 408 or r.status_code >= 500:
        try:
            after = float(r.headers.get("Retry-After")) if r.status_code == 429 else None
        except (TypeError, ValueError):
            after = None
        # with the platform's own words when it gave any (doors trade check: "Too many requests: wait 30 s.")
        said = platform_message(r)
        said = "" if said == f"it answered {r.status_code}" else f": {said}"
        raise IndexerBusy(f"the Plan Indexer is busy ({r.status_code}){said}; it is tried again shortly", after)
    raise IndexerRefused(f"The Plan Indexer refused {what}: {platform_message(r)}")


def retry_wait(attempt: int, retry_after: float | None = None) -> float:
    """Seconds before the next try: the platform's Retry-After when it gave one, else 2 s doubling to 5 min, jittered."""
    if retry_after is not None and retry_after >= 0:
        return min(float(retry_after), RETRY_MAX_S)
    base = min(RETRY_FIRST_S * (2 ** max(0, attempt - 1)), RETRY_MAX_S)
    return min(base * random.uniform(0.8, 1.2), RETRY_MAX_S)


def blocked(project_dir: Path, files: list[dict]) -> bool:
    """True while this set must not be sent again: refused for good, or waiting out its back-off."""
    got = ledger(project_dir)["sets"].get(set_key([f for f in files if not f.get("superseded_by")])) or {}
    return got.get("state") == "error" and (bool(got.get("final")) or float(got.get("retry_at") or 0) > time.time())


EXPIRED_MESSAGE = "The Plan Indexer no longer had this read (it expired before the answer was fetched); read the set again."


class JobStopped(PaidServiceError):
    """The job was cancelled (Stop indexing, here or by a teammate): the set is "stopped" until the person indexes again."""


STOPPED_MESSAGE = "Indexing stopped — not charged"
NOT_ALLOWED_TO_STOP = "Only the person who started it or an admin can stop it."
CANCELLED = ("cancelled", "canceled")


def _ledger_path(project_dir: Path) -> Path:
    return Path(project_dir) / "index" / "plan_indexer.json"


class _Ledger(dict):
    """A ledger as one caller read it, with ``base``: what was on disk then (see _save_ledger)."""
    base: dict = {}


_LEDGER_LOCK = threading.Lock()


def _read_ledger(project_dir: Path) -> dict:
    try:
        data = json.loads(_ledger_path(project_dir).read_text())
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    data.setdefault("files", {})
    data.setdefault("sets", {})
    return data


def ledger(project_dir: Path) -> dict:
    data = _Ledger(_read_ledger(project_dir))
    data.base = json.loads(json.dumps(data))
    return data


def _merge(disk: dict, mine: dict, base: dict) -> dict:
    """Three-way, by entry: what this caller changed since it read (mine vs base) wins; every other entry is the one on
    disk now, so a writer never puts back what another wrote meanwhile."""
    out = dict(disk)
    for k in set(mine) | set(base):
        if mine.get(k) == base.get(k):
            continue
        if k not in mine:
            out.pop(k, None)
        else:
            out[k] = mine[k]
    return out


def _save_ledger(project_dir: Path, data: dict) -> None:
    """Save what this caller changed. The drawings pass and a spec book's job each hold the ledger for minutes and save
    it whole; the later save put back the other's old state (e2e 2026-11-25: the spec job's save turned the drawings'
    "ready" set back to "pending", and the next pass fetched the whole result again). Entries of ``files`` and
    ``sets``, and the other top-level keys, are merged with the file as it is now."""
    path = _ledger_path(project_dir)
    if not Path(project_dir).is_dir():
        return
    with _LEDGER_LOCK:
        if isinstance(data, _Ledger):
            disk, base = _read_ledger(project_dir), data.base
            merged = _merge({k: v for k, v in disk.items() if k not in ("files", "sets")},
                            {k: v for k, v in data.items() if k not in ("files", "sets")},
                            {k: v for k, v in base.items() if k not in ("files", "sets")})
            for part in ("files", "sets"):
                merged[part] = _merge(disk.get(part) or {}, data.get(part) or {}, base.get(part) or {})
            data.clear()
            data.update(merged)
            data.base = json.loads(json.dumps(merged))
        path.parent.mkdir(exist_ok=True)
        tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps(data, sort_keys=True))
        os.replace(tmp, path)


def set_key(files: list[dict]) -> str:
    rows = sorted((f["name"], f["sha256"]) for f in files if not f.get("superseded_by"))
    return hashlib.sha256(json.dumps(rows).encode()).hexdigest()


def retry_in(project_dir: Path, files: list[dict]) -> int:
    """Seconds until this set may be sent again after a refusal or failure (0: it may now), from the one back-off
    (blocked / retry_at); a final refusal waits until the person indexes again (doors trade check 2026-11-21: every poll
    of the summary re-sent a refused set, ~60 passes a minute). "Index again" still sends at once."""
    live = [f for f in files or [] if not f.get("superseded_by")]
    got = ledger(project_dir)["sets"].get(set_key(live)) or {} if live else {}
    if got.get("state") != "error":
        return 0
    if got.get("final"):
        return int(RETRY_MAX_S)
    return max(0, int(float(got.get("retry_at") or 0) - time.time() + 0.999))


def status(project_dir: Path, files: list[dict]) -> dict:
    """What the summary shows for the paid half: ready | pending | locked | error | empty."""
    if not files:
        return {"state": "empty", "feature": FEATURE}
    led = ledger(project_dir)
    key = set_key(files)
    got = led["sets"].get(key) or {}
    if got.get("state") == "ready":
        return {"state": "ready", "feature": FEATURE, "indexed_at": got.get("at")}
    if not got and read_already(project_dir, files, led):
        return {"state": "ready", "feature": FEATURE, "indexed_at": _last_ready(led).get("at")}
    if got.get("state") == "needs_card":
        return {"state": "needs_card", "feature": FEATURE, **({"message": got["message"]} if got.get("message") else {})}
    if got.get("state") == "needs_ok" and needs_cost_ok(project_dir, files):
        return {"state": "needs_ok", "feature": FEATURE}   # priced over WARN_USD: waits for the click on its price
    # this app's own account check failing (source "account") while the platform reads a job it was sent: the job is
    # still being read there (pending, its uid), not refused; it is polled again once the account answers
    reading_there = got.get("state") == "pending" and bool(got.get("uid")) and (led.get("locked") or {}).get("source") == "account"
    if led.get("locked") and not reading_there and _lock_holds(led["locked"]):
        meta = kentucky_ai.FEATURES[FEATURE]
        return {"state": "locked", "feature": FEATURE, "title": meta["title"], "message": meta["message"],
                "signed_in": bool(led["locked"].get("signed_in"))}
    if got.get("state") == "error":
        return {"state": "error", "feature": FEATURE, "message": got.get("error", ""), **({"code": got["code"]} if got.get("code") else {})}
    if got.get("state") == "stopped":
        return {"state": "stopped", "feature": FEATURE, "message": STOPPED_MESSAGE, "stopped_at": got.get("at")}
    return {"state": "pending", "feature": FEATURE, **({"job": got["uid"]} if got.get("uid") else {}),
            # locked before (signed out, or without the Plan Indexer then): read free until the next pass asks it
            **({"was_locked": True} if led.get("locked") else {}),
            # the job's early result is stored: the sheets are read, its search index (and record) still to come
            **({"sheets_ready": True, "search": "indexing"} if got.get("early") else {})}


def _lock_holds(lock: dict) -> bool:
    """Whether the ledger's "locked" note still stands. The index pass's own account check (mark_locked, source
    "account") is a copy of plan_reading.allowed() at the time: it stands only while the account is still without the
    Plan Indexer. Kept past that, a set locked before sign-in read "locked" to the client and "stale" to the summary for
    good after it, and every status poll ran a pass that read nothing (live 2026-12-15). A refusal from the platform itself
    (source "platform") also stands for REFUSED_RETRY_S after it, so a platform that refuses is not asked on every poll."""
    import plan_reading
    try:
        if not plan_reading.allowed():
            return True
    except Exception:  # noqa: BLE001 - an unreadable account reads as locked, as plan_reading does
        return True
    return lock.get("source") == "platform" and time.time() - float(lock.get("at") or 0) < REFUSED_RETRY_S


def search_state(project_dir: Path) -> str:
    """Whether the plan set's search index is still to come: "indexing" while the Plan Indexer's job has handed back the
    sheets (its early result) but not yet its search index, "unavailable" when that job then failed (the sheets stay,
    the search index never came), "" otherwise. Search and the Assistant say so rather than answer from a partial index."""
    try:
        sets = (ledger(Path(project_dir)).get("sets") or {}).values()
    except Exception:  # noqa: BLE001 - an unreadable ledger is not a pending search
        return ""
    for got in sets:
        if isinstance(got, dict) and got.get("early"):
            if got.get("state") == "pending":
                return "indexing"
            if got.get("state") == "error":
                return "unavailable"
    return ""


WARN_USD = 10.0   # one read of a set priced above this waits for a click on its price (owner 2026-12-18: "warn them if one index costs over $10")


def set_price_usd(project_dir: Path, files: list[dict]) -> float | None:
    """What reading this set's new pages costs at the platform's prices (ka_stacks.indexer_quote): 0.0 when it has no new
    page to read, None when it could not be priced (needs_cost_ok then asks)."""
    try:
        import ka_account
        import ka_stacks
        import plan_index
        live = [f for f in files or [] if not f.get("superseded_by")]
        total = sum(int(f.get("pages") or 0) or plan_index._page_count(Path(project_dir) / "source" / Path(str(f.get("name") or "")).name,
                                                                         str(f.get("sha256") or "")) for f in live)
        pages = plan_index._new_pages(Path(project_dir), live, total)
        if pages <= 0:
            return 0.0
        got = ka_account.billing_known() or {}
        return float(ka_stacks.indexer_quote(pages, got.get("indexer"))["usd"])
    except Exception:  # noqa: BLE001 - not known: needs_cost_ok asks before reading
        return None


def needs_cost_ok(project_dir: Path | None = None, files: list[dict] | None = None) -> bool:
    """With a card on file the card is the OK (owner 2026-12-18: "the card should be the okay"): a set is read at once,
    except one read priced over WARN_USD, which waits for one click on its price ("warn them if one index costs over $10").
    Asked per set; a set the person OK'd (state cost_ok) is not asked again. Without a set (older callers): never."""
    if project_dir is None or not files:
        return False
    try:
        import ka_account
        if (ka_account.billing_known() or {}).get("card_on_file") is not True:
            return False
    except Exception:  # noqa: BLE001
        return False
    live = [f for f in files if not f.get("superseded_by")]
    got = ledger(Path(project_dir))["sets"].get(set_key(live)) or {} if live else {}
    if got.get("state") == "cost_ok":
        return False
    usd = set_price_usd(project_dir, live)
    # a read that could not be priced may be over $10: the card does not cover it, so it waits for the click too
    # (Michael 2026-12-18: an unavailable quote skipped the prompt)
    return usd is None or usd > WARN_USD + 1e-9


def waiting_for_cost_ok(project_dir: Path, files: list[dict]) -> bool:
    """This set waits for the OK to the Plan Indexer's cost (needs_cost_ok): never sent on its own until then."""
    live = [f for f in files or [] if not f.get("superseded_by")]
    got = ledger(project_dir)["sets"].get(set_key(live)) or {} if live else {}
    return got.get("state") == "needs_ok" and needs_cost_ok(project_dir, live)


def cost_ok_given(project_dir: Path) -> bool:
    """The person agreed to the cost: a set that waited for it is sent by the next pass. True when one waited."""
    led = ledger(project_dir)
    waited = [k for k, e in led["sets"].items() if isinstance(e, dict) and e.get("state") == "needs_ok"]
    for k in waited:
        led["sets"][k] = {"state": "cost_ok", "at": time.time()}   # this set's price was OK'd: read now, not asked again
    if waited:
        _save_ledger(project_dir, led)
    return bool(waited)


def _no_card() -> bool:
    """The platform said the company has no card on file (ka_account.card_on_file; None = not known, then it is sent)."""
    try:
        import ka_account
        return ka_account.card_on_file() is False and ka_account.free_left("pages") <= 0   # free pages left: sent (the starter allowance)
    except Exception:  # noqa: BLE001
        return False


def _card_now() -> bool | None:
    try:
        import ka_account
        return ka_account.card_on_file(force=True)
    except Exception:  # noqa: BLE001
        return None


_ADD_CARD = re.compile(r"\b(add|no|need[s]?|without)\s+(a|your|any)?\s*(payment\s+)?card\b", re.I)


def _card_refusal(e: PaidFeatureLocked) -> bool:
    """A refusal because the company has no card on file (not a missing feature, not the monthly limit)."""
    if not e.signed_in or e.code == "spend_limit":
        return False
    if e.code == "card_required":
        return True
    if e.code not in ("", "payment_required"):
        return False
    if _ADD_CARD.search(e.message or ""):
        return True
    try:
        import ka_account
        return ka_account.card_on_file(force=True) is False
    except Exception:  # noqa: BLE001
        return False


def waiting_for_card(project_dir: Path, files: list[dict]) -> bool:
    """This set waits for a card: not sent while the platform says no card is on file. After a refusal it is sent again
    as soon as the platform says a card is on file, or, when the platform does not say, once REFUSED_RETRY_S has passed
    (so a refused set is not re-sent on every status read)."""
    live = [f for f in files or [] if not f.get("superseded_by")]
    got = ledger(project_dir)["sets"].get(set_key(live)) or {} if live else {}
    if got.get("state") != "needs_card":
        return False
    try:
        import ka_account
        card = ka_account.card_on_file()
    except Exception:  # noqa: BLE001 - an unreadable answer reads as unknown
        card = None
    if card is True and (not got.get("refused") or got.get("card") is False):
        return False        # a card is on file now (and, after a refusal, it was not then): send
    if card is False and not got.get("refused"):
        try:
            if ka_account.free_left("pages") > 0:
                return False    # no card, but free pages left (the starter allowance): send; the platform says if the set is larger
        except Exception:  # noqa: BLE001
            pass
    if got.get("refused") and time.time() - float(got.get("at") or 0) < REFUSED_RETRY_S:
        return True
    # no card on file: wait. Unknown (a platform that does not say): send as before, once a refusal's pause is over
    return card is False


def mark_locked(project_dir: Path) -> None:
    """The index pass found the account without the Plan Indexer: nothing was read or sent."""
    import kentucky_ai
    led = ledger(project_dir)
    led["locked"] = {"signed_in": kentucky_ai.signed_in_now(), "source": "account", "at": time.time()}
    _save_ledger(project_dir, led)


def _source_bytes(project_dir: Path, f: dict) -> bytes:
    pdf = Path(project_dir) / "source" / f["name"]
    try:
        from collab import workspace
        pdf = workspace.materialize(pdf)
    except Exception:   # noqa: BLE001 - files-only workspaces read the path directly
        pass
    body = pdf.read_bytes()
    if not hashlib.sha256(body).hexdigest().startswith(f["sha256"]):
        raise PaidServiceError(f"{f['name']} changed on disk since it was uploaded; upload it again")
    return body


def _typed_roles(project_dir: Path, files: list[dict]) -> dict:
    """{file name: "drawing" | "specification"} for the files a person typed by hand; the rest the service sorts."""
    try:
        rows = json.loads((Path(project_dir) / "project.json").read_text()).get("source_files") or []
    except (OSError, ValueError, AttributeError):
        return {}
    names = {f["name"] for f in files}
    return {r["name"]: r["document_role"] for r in rows if isinstance(r, dict) and r.get("name") in names
            and r.get("document_role_origin") == "human" and r.get("document_role") in ("drawing", "specification")}


# One upload, one minimum: the platform charges the Plan Indexer's minimum once for jobs that carry the same "upload" id,
# when the last of them ends. A set's drawings and its spec book run as two jobs, so a job started while another job of
# this project is still being read joins that upload; a job started when none is running begins a new one. (Before, each
# job paid the $2 minimum on its own: 60 drawing pages and a 40-page spec book cost $5.00 where the Marketplace said $4.20.)
_UPLOAD_LOCK = threading.Lock()
_UPLOAD_STALE_S = 6 * 3600     # a job never marked ended (the app quit while it ran) stops holding its upload open


def _upload_path(project_dir: Path) -> Path:
    return Path(project_dir) / "index" / "indexer_upload.json"


def _upload_state(project_dir: Path) -> dict:
    try:
        got = json.loads(_upload_path(project_dir).read_text())
        if isinstance(got, dict) and isinstance(got.get("open"), dict):
            return got
    except (OSError, ValueError):
        pass
    return {"id": "", "open": {}}


def _upload_write(project_dir: Path, st: dict) -> None:
    path = _upload_path(project_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(st))
    os.replace(tmp, path)


def upload_id(project_dir: Path) -> str:
    """The "upload" id for a job about to start: the running upload's while one of its jobs is still being read, else a
    new one (letters, digits, "-", up to 64 characters, as the platform takes it)."""
    with _UPLOAD_LOCK:
        st = _upload_state(project_dir)
        now = time.time()
        st["open"] = {u: t for u, t in st["open"].items() if now - float(t or 0) < _UPLOAD_STALE_S}
        if not st["id"] or not st["open"]:
            st["id"] = f"up-{hashlib.sha256(f'{project_dir}:{now}:{random.random()}'.encode()).hexdigest()[:24]}"
            st["open"] = {}
        _upload_write(project_dir, st)
        return st["id"]


def _upload_opened(project_dir: Path, uid: str) -> None:
    with _UPLOAD_LOCK:
        st = _upload_state(project_dir)
        st["open"][uid] = time.time()
        _upload_write(project_dir, st)


def _upload_closed(project_dir: Path, uid: str) -> None:
    with _UPLOAD_LOCK:
        st = _upload_state(project_dir)
        if st["open"].pop(uid, None) is not None:
            _upload_write(project_dir, st)


def _start_job(project_dir: Path, kind: str, files: list[dict], led: dict, extra: dict | None = None,
               roles: dict | None = None) -> str:
    """POST /v1/indexer/jobs with every file's bytes under "files" (the platform's field). Returns the uid.
    ``roles``: {file name: type} for the files a person typed (the form field is a JSON string). The manifest rides
    along but is never relied on: the platform reads the files it is sent (live 2026-11-21: the app sent "file" and only
    the bytes a ledger said were new, and the platform refused every job). The ledger is a local note of what was sent."""
    manifest = [{"name": f["name"], "sha256": f["sha256"]} for f in files]
    parts = [("files", (Path(f["name"]).name[:200], _source_bytes(project_dir, f), "application/pdf")) for f in files]
    data = {"kind": kind, "client_version": str(CLIENT_VERSION), "manifest": json.dumps(manifest), "upload": upload_id(project_dir),
            **({"options": json.dumps(extra)} if extra else {}), **({"roles": json.dumps(roles)} if roles else {})}
    # the same set, sent again after a lost answer or a back-off, is the same job on the platform (never billed twice);
    # a new generation (an expired job, a re-read) is a new job
    idem = hashlib.sha256(f"{kind}:{set_key(files)}:{int(led.get('generation') or 0)}".encode()).hexdigest()
    r = kentucky_ai.call(FEATURE, "POST", "/v1/indexer/jobs", data=data, files=parts, timeout=UPLOAD_TIMEOUT_S,
                         headers={"Idempotency-Key": idem}, passthrough=_PASSTHROUGH)
    _raise_for(r, "this file" if len(files) == 1 else "these files")
    uid = job_id(r.json())
    if not uid:
        raise PaidServiceError("the Plan Indexer sent no job id")
    _upload_opened(project_dir, uid)
    for f in files:
        seen = led["files"].get(f["sha256"]) or {}
        led["files"][f["sha256"]] = {**seen, "name": f["name"], "kinds": sorted({*(seen.get("kinds") or []), kind}),
                                     "at": time.time()}
    _save_ledger(project_dir, led)
    return uid


def read_before(project_dir: Path, files: list[dict]) -> list[dict]:
    """The files of ``files`` a ready job of this project already read (sent under "auto" and their pages stored here):
    adding a page to a read set must not read, or bill, the set again (live test 2026-12-14: a 1-page file added to a
    read 45-sheet set re-read the whole set)."""
    led = ledger(project_dir)
    out = []
    for f in files or []:
        if f.get("superseded_by"):
            continue
        seen = led["files"].get(f.get("sha256")) or {}
        if "auto" in (seen.get("kinds") or []) and _pages_stored(project_dir, f["sha256"]):
            out.append({"name": f["name"], "sha256": f["sha256"]})
    return out


def new_files(project_dir: Path, files: list[dict]) -> list[dict]:
    """The live files no job of this project has read yet: the pages a new job reads and is billed for."""
    done = {f["sha256"] for f in read_before(project_dir, files)}
    return [f for f in files or [] if not f.get("superseded_by") and f.get("sha256") not in done]


def _last_ready(led: dict) -> dict:
    ready = [v for v in (led.get("sets") or {}).values() if isinstance(v, dict) and v.get("state") == "ready"]
    return max(ready, key=lambda v: float(v.get("at") or 0)) if ready else {}


def read_already(project_dir: Path, files: list[dict], led: dict | None = None) -> bool:
    """A set every live file of which an earlier ready job of this project read, its pages stored here: what is left when
    a file is taken out of a read set (Remove). Nothing in it is new, so no job is sent and it reads as ready; before, its
    new key read "pending", the set "stale", and the Documents banner said it was reading, or asked for a card or the
    price of 0 new pages, and stayed (live test r30, item 13c). A file added later is new again and sent as before."""
    live = [f for f in files or [] if not f.get("superseded_by")]
    if not live:
        return False
    led = led if led is not None else ledger(project_dir)
    if not _last_ready(led):
        return False
    return not new_files(project_dir, live)


def _previous_job(led: dict) -> str:
    """The uid of the last job this project's set was read by (a ready set), or ""."""
    ready = [v for v in (led.get("sets") or {}).values() if isinstance(v, dict) and v.get("state") == "ready" and v.get("uid")]
    return str(max(ready, key=lambda v: float(v.get("at") or 0))["uid"]) if ready else ""


def job_id(body) -> str:
    """The job's id as the platform answers it ({"id": ...}; "uid" from the first draft of the contract)."""
    body = body if isinstance(body, dict) else {}
    return str(body.get("id") or body.get("uid") or "")


def job_state(body) -> tuple[str, str]:
    """(state, the platform's failure message): queued | running | done | failed | cancelled ("status" from the first
    draft of the contract). Live 2026-11-21 the app read "uid" / "status" and lost every job the platform took."""
    body = body if isinstance(body, dict) else {}
    state = str(body.get("state") or body.get("status") or "")
    err = body.get("error")
    msg = str((err.get("message") if isinstance(err, dict) else err) or "")
    msg = re.sub(r"[\x00-\x1f\x7f]+", " ", re.sub(r"<[^>]*>", "", msg)).strip()[:300]
    return state, msg
def _why(r) -> str:
    """The platform's own reason for a refusal (its error.message), for the person and the log: never just a code."""
    try:
        err = (r.json() or {}).get("error")
        msg = err.get("message") if isinstance(err, dict) else err
    except ValueError:
        msg = ""
    return f": {str(msg)[:240]}" if msg else ""


# A set the service refused or failed is not sent again on every status read (the refusal came back in a second, and the
# app asked again each time): it is retried after this long, or at once when the person indexes the set again.
REFUSED_RETRY_S = 300


def refused_recently(project_dir: Path, files: list[dict]) -> bool:
    got = ledger(project_dir)["sets"].get(set_key(files)) or {}
    return got.get("state") == "error" and time.time() - float(got.get("at") or 0) < REFUSED_RETRY_S


def _forget_sent(led: dict, files: list[dict], kind: str) -> None:
    """After an expired job: the service may have dropped the bytes with it, so the next job sends them again, as a new
    job (a new Idempotency-Key generation)."""
    led["generation"] = int(led.get("generation") or 0) + 1
    for f in files:
        seen = led["files"].get(f["sha256"])
        if seen:
            seen["kinds"] = [k for k in seen.get("kinds") or [] if k != kind]


def _run_job(project_dir: Path, kind: str, files: list[dict], led: dict, uid: str, budget_s: float, start,
             on_progress=None, on_early=None, early_seen: bool = False) -> dict | None:
    """Wait for the job's result; a job the service no longer has (410/404) is started once more, with its files sent
    again, before the person is told. ``start()`` returns the new uid (and records it). ``on_early(uid, body)`` gets the
    job's early result once (_wait_result)."""
    try:
        try:
            return _wait_result(uid, budget_s, on_progress, on_early=on_early and (lambda b: on_early(uid, b)),
                                early_seen=early_seen)
        except JobExpired:
            log.warning("plan indexer: job %s expired; starting it again", uid)
            _forget_sent(led, files, kind)
            _upload_closed(project_dir, uid)
            uid = start()
            return _wait_result(uid, budget_s, on_progress, on_early=on_early and (lambda b, u=uid: on_early(u, b)))
    finally:
        _upload_closed(project_dir, uid)     # ended (or the wait gave up): it no longer holds the upload open


def job_progress(body) -> dict | None:
    """The job's own progress as the platform reports it ({stage, done, total}: steps of the service's pass, not pages),
    or None when it says nothing countable yet."""
    p = body.get("progress") if isinstance(body, dict) else None
    if not isinstance(p, dict):
        return None
    try:
        done, total = int(p.get("done") or 0), int(p.get("total") or 0)
    except (TypeError, ValueError):
        return None
    step = re.sub(r"[^a-z_ -]", "", str(p.get("stage") or "").lower())[:40]
    out = {"done": max(0, min(done, total)), "total": max(0, total), "step": step} if total > 0 or step else None
    # behind a platform switch: each page's table boxes as soon as its table read is back (live_tables)
    live = live_tables(p.get("live"))
    if live is not None:
        out = {**(out or {"done": 0, "total": 0, "step": ""}), "live": live}
    return out


LIVE_MAX_PAGES = 5000      # a set's pages, well past any real set
LIVE_MAX_BOXES = 64        # tables on one page


def _live_box(b) -> list[float] | None:
    """[x0, y0, x1, y1] in page fractions (0..1, y down), x0 < x1 and y0 < y1, or None."""
    if not isinstance(b, (list, tuple)) or len(b) != 4:
        return None
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in b):
        return None
    x0, y0, x1, y1 = (float(v) for v in b)
    if not all(0.0 <= v <= 1.0 for v in (x0, y0, x1, y1)) or x1 <= x0 or y1 <= y0:
        return None
    return [round(x0, 5), round(y0, 5), round(x1, 5), round(y1, 5)]


def live_tables(raw) -> dict | None:
    """The job's ``progress.live`` checked: {file sha: {"<1-based page>": [[x0, y0, x1, y1], ...]}} with every box in page
    fractions. A page whose list is not a list, or whose boxes are all malformed, is left out (never said as "no
    tables"); [] stays: the page was read and has none. None when the field is absent or not a dict."""
    if not isinstance(raw, dict):
        return None
    import plan_index
    out: dict = {}
    n = 0
    for sha, pages in raw.items():
        if not isinstance(pages, dict) or not plan_index._SHA_RE.fullmatch(str(sha)):
            continue
        for page, boxes in pages.items():
            if not isinstance(boxes, list) or not re.fullmatch(r"[1-9][0-9]{0,5}", str(page)) or n >= LIVE_MAX_PAGES:
                continue
            good = [b for b in (_live_box(x) for x in boxes[:LIVE_MAX_BOXES]) if b is not None]
            if boxes and not good:
                continue
            out.setdefault(str(sha), {})[str(page)] = good
            n += 1
    return out


def merge_live(st: dict, live: dict | None) -> bool:
    """Add a poll's live pages to the index state: ``live_tables`` {sha: {page: boxes}} and ``live_order`` ["sha:page", ...]
    in the order they arrived. A page already seen is never dropped (a poll that lists fewer pages takes none back).
    True when anything changed."""
    if not live:
        return False
    tables = st.get("live_tables") if isinstance(st.get("live_tables"), dict) else {}
    order = st.get("live_order") if isinstance(st.get("live_order"), list) else []
    changed = False
    for sha, pages in live.items():
        held = tables.setdefault(sha, {})
        for page, boxes in pages.items():
            if page not in held:
                if len(order) >= LIVE_MAX_PAGES:
                    continue
                order.append(f"{sha}:{page}")
            elif held[page] == boxes:
                continue
            held[page] = boxes
            changed = True
    st["live_tables"], st["live_order"] = tables, order
    return changed


def clear_live(st) -> None:
    """A new read of the set: the boxes of the read before are not this read's."""
    if isinstance(st, dict):
        st.pop("live_tables", None)
        st.pop("live_order", None)


RESULT_SCHEMA = "kentucky.indexer.result.v1"
# the result's per-file parts, keyed by the file's hash (a split piece's hash where the service split an upload)
SHA_KEYED = ("pages", "sheet_index", "doors", "walls", "windows", "page_text", "page_blocks", "text_coverage")


def _gz_json(path: Path, doc) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_bytes(gzip.compress(json.dumps(doc, separators=(",", ":")).encode(), 6))
    os.replace(tmp, path)


def _json(path: Path, doc) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(doc))
    os.replace(tmp, path)


def store_result(project_id: str, project_dir: Path, body: dict, *, graph_path: Path | None = None,
                 index_version: int = 1, inputs_sent: bool = False) -> dict:
    """Write a ``kentucky.indexer.result.v1`` answer into the stores the app's readers already use. Returns what was
    written ({output: count}). Every part is optional; a part the result lacks leaves the stored one as it is.

        drawings.pages[sha]       -> index/pages/<sha>.v<N>…json.gz   {"pages": rows}  (plan_index.pages_for)
        drawings.graph            -> the graph file plan_index.graph() reads ({version, graph})
        record                    -> index/record.json.gz (project_record.storage)
        drawings.sheet_index[sha] -> sheet_index's cache for the file (titles and numbers)
        drawings.scale_reads      -> index/scale_reads.json (the printed scales)
        drawings.legends          -> index/legends.json.gz (legend_index)
        drawings.doors/walls[sha] -> index/door_reader|wall_reader/<sha>.v<reader_version>.json (the placed readers)
        drawings.text_coverage    -> the record's text-coverage cache per file (project_record.text_coverage)
        drawings.page_text[sha]   -> doc_locate's page-texts cache for the source (retrieval reads a page with no lines by it)
        drawings.page_blocks[sha] -> sheet_image's blocks file for the source (the sheet on screen in a chat turn)
        drawings.plans_info       -> index/plans_info.json under the source files' key (title_block.from_plans)
        search_index.units        -> index/search_index.json.gz (agent_v2.retrieval adds the units it lacks)
        search_index.ocr[name]    -> retrieval/ocr/<name> as is (the words OCR read on scanned sheets)
        specifications            -> specifications.storage.publish of each file's active generation
    """
    if not isinstance(body, dict):
        raise PaidServiceError("the Plan Indexer sent an answer this app does not understand")
    if body.get("schema") not in (None, RESULT_SCHEMA):
        raise PaidServiceError(f"the Plan Indexer sent {body.get('schema')!r}, not {RESULT_SCHEMA}")
    project_dir = Path(project_dir)
    wrote: dict = {}
    drawings = body.get("drawings") if isinstance(body.get("drawings"), dict) else {}
    import plan_index
    if isinstance(body.get("documents"), list):
        # first: a mixed upload becomes the two documents the result's parts are keyed by (document_split)
        import document_split
        got = document_split.apply(project_id or project_dir.name, project_dir, body["documents"])
        if got:
            wrote["documents"] = got
        alias = document_split.aliases(project_dir)
        if alias:
            drawings = {**drawings, **{part: {alias.get(k, k): v for k, v in drawings[part].items()}
                                       for part in SHA_KEYED if isinstance(drawings.get(part), dict)}}
    for sha, entry in (drawings.get("pages") or {}).items():
        rows = (entry or {}).get("pages") if isinstance(entry, dict) else None
        if isinstance(rows, list) and plan_index._SHA_RE.fullmatch(str(sha)):
            if plan_index._pages_for(project_dir, sha) != rows:     # pages already held as they are stay untouched
                _gz_json(plan_index._pages_path(project_dir, sha), {"pages": rows})
            wrote["pages"] = wrote.get("pages", 0) + 1
    g = drawings.get("graph")
    graph = g.get("graph") if isinstance(g, dict) and isinstance(g.get("graph"), dict) else None
    if graph is None and isinstance(body.get("graph"), dict):
        graph = body["graph"]                          # an older answer carried the graph at the top level
    if graph is not None:
        _write_graph(Path(graph_path or plan_index._graph_path(project_dir)), graph, index_version)
        wrote["graph"] = 1
    record = body.get("record")
    if isinstance(record, dict) and record:
        from project_record import storage as record_storage
        record_storage.save(project_dir, record, inputs_sent=inputs_sent)
        wrote["record"] = 1
    import sheet_index
    for sha, rows in (drawings.get("sheet_index") or {}).items():
        if isinstance(rows, list) and plan_index._SHA_RE.fullmatch(str(sha)):
            _json(sheet_index._cache_path(project_dir, sha), rows)
            wrote["sheet_index"] = wrote.get("sheet_index", 0) + 1
    scales = drawings.get("scale_reads")
    if isinstance(scales, dict):
        import scale_reads
        reads = scales.get("reads") if isinstance(scales.get("reads"), dict) else scales
        _json(project_dir / "index" / "scale_reads.json",
              {"version": scale_reads._VERSION, "reads": reads, "unindexed": scales.get("unindexed") or {}})
        wrote["scale_reads"] = len(reads)
    legends = drawings.get("legends")
    if isinstance(legends, dict):
        import legend_index
        _gz_json(legend_index._path(project_dir), legends)
        legend_index._LOADED.clear()
        wrote["legends"] = 1
    for part, folder in (("doors", "door_reader"), ("walls", "wall_reader"), ("windows", "window_reader")):
        for sha, entry in (drawings.get(part) or {}).items():
            if isinstance(entry, dict) and plan_index._SHA_RE.fullmatch(str(sha)) and "read" in entry:
                version = int(entry.get("reader_version") or 0)
                _json(project_dir / "index" / folder / f"{sha}.v{version}.json", entry["read"])
                wrote[part] = wrote.get(part, 0) + 1
    for sha, texts in (drawings.get("page_text") or {}).items():
        path = _source_path(project_dir, sha)
        if isinstance(texts, list) and path is not None:
            from modules.estimator_guide import doc_locate
            _json(doc_locate._texts_cache(path), [str(t or "") for t in texts])
            wrote["page_text"] = wrote.get("page_text", 0) + 1
    for sha, pages in (drawings.get("page_blocks") or {}).items():
        path = _source_path(project_dir, sha)
        if isinstance(pages, list) and path is not None:
            import sheet_image
            _json(sheet_image._blocks_file(path), pages)
            wrote["page_blocks"] = wrote.get("page_blocks", 0) + 1
    info = drawings.get("plans_info")
    if isinstance(info, dict):
        import title_block
        # the service's whole cache file {key, data}: kept under this app's own source-file key (from_plans ignores
        # a file whose key differs)
        data = info.get("data") if isinstance(info.get("data"), dict) else info
        _json(project_dir / "index" / "plans_info.json", {"key": title_block.plans_key(project_dir), "data": data})
        title_block._FROM_PLANS.clear()
        wrote["plans_info"] = 1
    search = body.get("search_index") if isinstance(body.get("search_index"), dict) else {}
    if isinstance(search.get("units"), list):
        units = [u for u in search["units"] if isinstance(u, dict) and str(u.get("text") or "").strip()
                 and u.get("sheet_id")]
        _gz_json(project_dir / "index" / "search_index.json.gz",
                 {"engine": search.get("engine"), "units": units, "searched": list(search.get("searched") or []),
                  "not_searched": list(search.get("not_searched") or [])})
        wrote["search_units"] = len(units)
    # {"<file name>.json": the retrieval/ocr file the app's own OCR pass writes ({sheet_id, w, h, words})}
    for name, doc in (search.get("ocr") or {}).items() if isinstance(search.get("ocr"), dict) else ():
        if isinstance(doc, dict) and doc.get("sheet_id") and isinstance(doc.get("words"), list):
            from agent_v2 import retrieval
            path = retrieval.ocr_path(project_dir, str(doc["sheet_id"]))
            if re.fullmatch(r"[A-Za-z0-9._-]+\.json", str(name)):
                path = path.with_name(str(name))
            _json(path, doc)
            wrote["ocr"] = wrote.get("ocr", 0) + 1
    from project_record import text_coverage
    for sha, doc in (drawings.get("text_coverage") or {}).items():
        if isinstance(doc, dict) and isinstance(doc.get("pages"), dict) and plan_index._SHA_RE.fullmatch(str(sha)):
            _json(text_coverage.cache_path(project_dir, sha),
                  {"version": doc.get("version") or text_coverage.COVERAGE_VERSION, "sha256": sha, **doc})
            wrote["text_coverage"] = wrote.get("text_coverage", 0) + 1
    specs = body.get("specifications") if isinstance(body.get("specifications"), dict) else {}
    if specs.get("generations"):
        from specifications import storage as spec_storage
        for sha, pointer in (specs.get("active") or {}).items():
            gid = (pointer or {}).get("generation_id") if isinstance(pointer, dict) else pointer
            generation = _unwrap_generation(((specs.get("generations") or {}).get(sha) or {}).get(gid))
            if generation:
                spec_storage.publish(project_id, generation)
                wrote["specifications"] = wrote.get("specifications", 0) + 1
    elif body.get("generation"):
        from specifications import storage as spec_storage
        spec_storage.publish(project_id, body["generation"])     # an older answer
        wrote["specifications"] = 1
    return wrote


def _unwrap_generation(doc):
    """The generation itself. The Plan Indexer sends each one as its store keeps it, ``{"sha256": <digest of the
    generation>, "generation": {...}}`` (live 2026-11-24: "9 validation errors for Generation: id Field required" and
    the X2534 spec book never published); an older answer sent the generation bare."""
    if isinstance(doc, dict) and isinstance(doc.get("generation"), dict) and "id" not in doc:
        return doc["generation"]
    return doc


def fetch_result(project_dir: Path, uid: str) -> dict:
    """The job's result fetched again and stored (a part the app lacks, such as page_blocks). Returns what was written."""
    r = kentucky_ai.call(FEATURE, "GET", f"/v1/indexer/jobs/{uid}/result", timeout=120)
    if r.status_code in (404, 410):
        raise JobExpired(EXPIRED_MESSAGE)
    if r.status_code != 200:
        raise PaidServiceError(f"the Plan Indexer answered {r.status_code} for the job's result")
    return store_result("", Path(project_dir), r.json() or {})


def _source_path(project_dir: Path, sha: str) -> Path | None:
    """The project's source file with this content hash, if it is on disk."""
    import plan_index
    if not plan_index._SHA_RE.fullmatch(str(sha)):
        return None
    try:
        rows = json.loads((project_dir / "project.json").read_text()).get("source_files") or []
    except (OSError, ValueError, AttributeError):
        return None
    for r in rows:
        if isinstance(r, dict) and sha in (r.get("sha256"), r.get("indexer_sha256")) and r.get("name"):
            path = project_dir / "source" / Path(str(r["name"])).name
            return path if path.is_file() else None
    return None


FAST_POLL_S = 180.0   # how long a job is asked about every 2 s before the poll backs off


def _early_result(uid: str) -> dict | None:
    """The job's early result (the sheets read, before its search index), or None when there is none now (409: not
    yet, or the job ended; an older platform answers 409 too, or ignores the query and answers 409 while it runs)."""
    try:
        res = kentucky_ai.call(FEATURE, "GET", f"/v1/indexer/jobs/{uid}/result?part=early", timeout=SET_TIMEOUT_S,
                               passthrough=(400, 404, 409, 410))
    except Exception as e:  # noqa: BLE001 - a head start only: the final result is waited for as before
        log.info("plan indexer: early result of %s not fetched: %s", uid, e)
        return None
    if res.status_code != 200:
        return None
    try:
        body = res.json()
    except Exception:  # noqa: BLE001 - an unreadable early answer: the final result follows
        return None
    # only a document that says it is the early one: a platform that ignored ?part never hands the final result here
    return body if isinstance(body, dict) and isinstance(body.get("early"), dict) else None


def _wait_result(uid: str, budget_s: float, on_progress=None, *, on_early=None, early_seen: bool = False) -> dict | None:
    """Poll the job until it is done (its result), failed (PaidServiceError) or the budget runs out (None).
    ``on_progress(progress)`` gets the job's own progress on each poll (job_progress), so the app shows it moving
    (platform e2e 2026-11-24: "0 of 39 pages read" for the whole half hour the Plan Indexer was reading).
    ``on_early(body)`` gets the job's early result once, when the platform says it has one (early_result_available): the
    sheets are read, the search index still to come (owner 2026-12-11: plans read at ~25 s, not ~70 s). A platform or
    indexer without it never says so, and this waits for the final result exactly as before."""
    started = time.monotonic()
    deadline, wait = started + budget_s, 2.0
    while True:
        r = kentucky_ai.call(FEATURE, "GET", f"/v1/indexer/jobs/{uid}", timeout=60)
        if r.status_code in (404, 410):
            raise JobExpired(EXPIRED_MESSAGE)
        if r.status_code != 200:
            raise PaidServiceError(f"the Plan Indexer answered {r.status_code}")
        state, msg = job_state(r.json())
        if on_early is not None and not early_seen and state == "running" \
                and isinstance(r.json(), dict) and r.json().get("early_result_available") is True:
            early = _early_result(uid)
            if early is not None:
                early_seen = True
                try:
                    on_early(early)
                except Exception:  # noqa: BLE001 - the final result still comes, and is stored whole
                    log.warning("plan indexer: early result of %s not stored", uid, exc_info=True)
        if on_progress is not None and state not in ("done", "failed", *CANCELLED):
            prog = job_progress(r.json())
            if prog is not None:
                try:
                    on_progress(prog)
                except Exception:  # noqa: BLE001 - showing progress never stops the job's polling
                    log.debug("plan indexer: progress not shown", exc_info=True)
        if state in CANCELLED:
            raise JobStopped(STOPPED_MESSAGE)       # stopped (Stop indexing, or a teammate): not a failure, not charged
        if state == "failed":
            raise IndexerRefused(f"The Plan Indexer could not read this set: {msg or state}")
        if state == "done":
            res = kentucky_ai.call(FEATURE, "GET", f"/v1/indexer/jobs/{uid}/result", timeout=SET_TIMEOUT_S,
                                   passthrough=(409,))
            if res.status_code in (404, 410):
                raise JobExpired(EXPIRED_MESSAGE)
            if res.status_code == 200:
                body = res.json()
                return body if isinstance(body, dict) else {}
            if res.status_code != 409:      # 409 result_not_ready: the result is still being stored, ask again
                raise PaidServiceError(f"the Plan Indexer answered {res.status_code} for the result")
        if time.monotonic() > deadline:
            return None
        time.sleep(wait)   # still reading: ask again
        # every 2 s for the first 3 minutes — a set is usually read in that time, and backing off from the start meant the
        # app learned a finished read up to 30 s late (11 sheets: polls at 2/5/10/16/26/42/64/94 s; owner 2026-12-11) —
        # then backing off to half a minute for a long set
        if time.monotonic() - started > FAST_POLL_S:
            wait = min(30.0, wait * 1.5)


def _read_graph(path: Path) -> dict | None:
    try:
        return (json.loads(gzip.decompress(path.read_bytes())) or {}).get("graph")
    except (OSError, ValueError, EOFError):
        return None


def _write_graph(path: Path, graph: dict, index_version: int) -> None:
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_bytes(gzip.compress(json.dumps({"version": index_version, "graph": graph}).encode(), 6))
    os.replace(tmp, path)


# Tests set this to the indexer stand-in's drawings job: f(project_id, project_dir, files, context) -> the v1 result.
# A test's child process finds it through OTP_TEST_INDEXER_STANDIN (served_reading); the app's own runs never set it.
STANDIN = None
# And to the stand-in's record refresh: f(project_dir, parts, payload) -> the v1 result (refresh_record).
REFRESH_STANDIN = None
# And to the stand-in's specs job: f(project_id, project_dir, file row) -> the v1 result's specifications part.
SPEC_STANDIN = None
if os.environ.get("OTP_TEST_INDEXER_STANDIN", "").endswith(".py"):
    try:
        import importlib.util as _ilu
        _spec = _ilu.spec_from_file_location("_otp_test_standin_jobs", os.environ["OTP_TEST_INDEXER_STANDIN"])
        _mod = _ilu.module_from_spec(_spec)
        _spec.loader.exec_module(_mod)
        STANDIN = _mod.drawings_result
        REFRESH_STANDIN = getattr(_mod, "refresh_result", None)
        SPEC_STANDIN = getattr(_mod, "spec_result", None)
    except (ImportError, OSError, AttributeError):
        pass


def index_plans(project_id: str, project_dir: Path, files: list[dict], pages_path=None, *, index_version: int,
                graph_path: Path, extra: dict | None = None, context: dict | None = None) -> dict | None:
    """Index the set on Kentucky AI and store its graph and record. Returns the graph, or None when locked, failed or
    still running (the reason is in the ledger, read by ``status``). Never raises into the index pass."""
    project_dir = Path(project_dir)
    live = [f for f in files if not f.get("superseded_by")]
    led = ledger(project_dir)
    key = set_key(live)
    if not live:
        return None
    try:
        if project_id == SAMPLE_PROJECT_ID:
            return _sample_job(project_id, project_dir, live, led, key, graph_path, index_version)
        if STANDIN is not None:
            return _standin_job(project_id, project_dir, live, led, key, graph_path, index_version, context)
        kentucky_ai.require(FEATURE)
        led.pop("locked", None)
        got = led["sets"].get(key) or {}
        # answered before AND its pages are stored for this reader version: nothing new to ask. A ready set whose pages
        # are not (an app update that changed the pages' reading key) fetches that job's result again, by its uid: no
        # page is read again and nothing is billed (painting trade check, live 2026-11-21: "indexing, 0 pages" for good)
        stored = all(_pages_stored(project_dir, f["sha256"]) for f in live)
        if got.get("state") == "ready" and Path(graph_path).exists() and stored:
            return None
        if not got and Path(graph_path).exists() and stored and read_already(project_dir, live, led):
            return None    # a file taken out of a read set: every file left was read, nothing is new to ask
        if got.get("state") == "stopped":
            return None    # the person stopped it (billed per page): never sent again until they index it again
        if blocked(project_dir, live):
            return None    # refused for good, or waiting out its back-off: nothing is sent until then
        uid = got.get("uid") if got.get("state") == "pending" or (got.get("state") == "ready" and not stored) else None
        if got.get("state") == "error" and float(got.get("retry_at") or 0) > time.time():
            return None    # the Plan Indexer asked us to wait (429 Retry-After): no new job before then

        def start() -> str:
            if got.get("state") == "expired":      # a read query or a refresh found the job gone: its bytes may be too
                _forget_sent(led, live, "auto")
            # "auto": the service sorts each file nobody typed (and splits a mixed one, its documents[]); a file a
            # person typed goes in as that type (roles), never re-sorted
            # every file's bytes go with the job (the platform builds the set's graph from what it is sent), and the
            # job names the files an earlier job already read and that job, so only the new files' pages are read
            # and billed again (incremental: read_before / new_files; docs/INDEXER_API_GAPS.md 9)
            before = read_before(project_dir, live)
            incremental = {"read_before": before, "new_files": [f["sha256"] for f in new_files(project_dir, live)],
                           **({"previous_job": _previous_job(led)} if before and _previous_job(led) else {})} if before else {}
            new = _start_job(project_dir, "auto", live, led, {"project": project_id[:80], **incremental, **(extra or {})},
                             roles=_typed_roles(project_dir, live))
            st_now = (context or {}).get("st")
            if isinstance(st_now, dict) and ("live_tables" in st_now or "live_order" in st_now):
                clear_live(st_now)         # a new read: the boxes the reading screen shows start over
                try:
                    import plan_index
                    plan_index._save_state(Path(project_dir), st_now)
                except Exception:  # noqa: BLE001 - the job's first progress saves the state again
                    log.debug("plan indexer: state not saved after a new job", exc_info=True)
            led["sets"] = {key: {"state": "pending", "uid": new, "at": time.time()}}
            _save_ledger(project_dir, led)
            return new
        if not uid and _no_card():
            # nothing is sent on its own while the company has no card (the platform would refuse it): the free readers keep
            # answering (plan_index.free_reading) and the summary offers this set's price with "Add a card"
            led["sets"][key] = {"state": "needs_card", "at": time.time()}
            _save_ledger(project_dir, led)
            return None
        if not uid and needs_cost_ok(project_dir, live):
            # billed per page and its price not yet said: nothing is sent until the person agrees (asked once); the free
            # readers answer meanwhile and the summary offers this set's price with "Read it"
            led["sets"][key] = {"state": "needs_ok", "at": time.time()}
            _save_ledger(project_dir, led)
            return None
        if not uid:
            uid = start()
        early_for = (led["sets"].get(key) or {}).get("early") or {}

        def on_early(job_uid: str, early: dict) -> None:
            # the sheets are read: stored now (pages, graph, titles, scales, legends), so the canvas shows the set read;
            # the job stays pending here until its final result (search index, OCR words, record) is stored over it
            wrote_early = store_result(project_id, project_dir, early, graph_path=Path(graph_path),
                                       index_version=index_version)
            led["sets"][key] = {**(led["sets"].get(key) or {}), "state": "pending", "uid": job_uid,
                                "early": {"at": time.time(), "uid": job_uid, "wrote": wrote_early}}
            _save_ledger(project_dir, led)
            st = (context or {}).get("st")
            if isinstance(st, dict):
                st["progress"] = {"stage": "indexer", "done": 0, "total": 0, "step": "search_index"}
                try:
                    import plan_index
                    plan_index._save_state(Path(project_dir), st)
                except Exception:  # noqa: BLE001 - the ledger already says the sheets are read
                    log.debug("plan indexer: state not saved after the early result", exc_info=True)
        body = _run_job(project_dir, "auto", live, led, uid, SET_TIMEOUT_S, start,
                        on_progress=_progress_saver(project_dir, context), on_early=on_early,
                        early_seen=early_for.get("uid") == uid and stored)
        if body is None:
            return None    # still reading: the next pass resumes this job
        wrote = store_result(project_id, project_dir, body, graph_path=Path(graph_path), index_version=index_version)
        if not wrote.get("graph"):
            raise PaidServiceError("the Plan Indexer sent no sheet graph")
        graph = _read_graph(Path(graph_path))
        key = _key_after(project_dir, key, wrote)
        led["sets"] = {key: {"state": "ready", "uid": uid, "at": time.time(), "wrote": wrote}}
        _save_ledger(project_dir, led)
        import app_events
        app_events.track("plan_set_indexed")   # the event name only (app_events.py)
        app_events.first_paid_result("indexer")
        return graph
    except PaidFeatureLocked as e:
        if _card_refusal(e):
            # refused for lack of a card: said as "add a card", never as a failure, and the free reading stays
            # what the platform says about the card right after refusing: only a change from "no card" to "a card" sends
            # the set again before REFUSED_RETRY_S (a platform that says "card on file" yet refuses is not asked every poll)
            led["sets"][key] = {"state": "needs_card", "refused": True, "message": e.message[:500], "code": e.code,
                                "card": _card_now(), "at": time.time()}
            _save_ledger(project_dir, led)
            return None
        if kentucky_ai.money_refusal(e):
            # the company has the Plan Indexer; this set would go over its monthly spending limit (or the card failed):
            # said in the platform's words, not sent again until the person indexes again (e2e 2026-11-25: it read
            # "Reading your plans is the Plan Indexer ... add it" for a company that had it)
            led["sets"][key] = {"state": "error", "error": e.message[:500], "final": True, "code": e.code, "at": time.time()}
            _save_ledger(project_dir, led)
            return None
        # the platform's refusal stands REFUSED_RETRY_S; this app's own account check ("account": kentucky_ai.require, also
        # inside each call while the job is polled) stands only while the account says so. Noted as the platform's, one
        # failed check while the platform read the set held it "locked" for five minutes, its job unpolled, and Foreman
        # said the company has no Plan Indexer while it read (timed run 2026-12-15)
        led["locked"] = {"signed_in": e.signed_in, "source": "platform" if getattr(e, "source", "platform") == "platform" else "account",
                         "at": time.time()}
        _save_ledger(project_dir, led)
        return None
    except JobStopped:
        log.info("plan indexer: %s indexing stopped", project_id)
        led["sets"][key] = {"state": "stopped", "uid": (led["sets"].get(key) or {}).get("uid"), "at": time.time()}
        _save_ledger(project_dir, led)
        return None
    except Exception as e:   # noqa: BLE001 - any failure to start or finish the job is the set's failure, in the ledger
        if type(e).__name__ == "ProjectGone":
            raise                # the project was deleted mid-pass (plan_index.ProjectGone): nothing to record
        # a network error, a 5xx, a refusal, or anything the client did not expect (live 2026-12-15: an exception at start
        # was caught by the index pass only; the set stayed "pending" with no job and every status poll ran another pass)
        log.warning("plan indexer: %s not indexed: %s", project_id, e)
        prev = led["sets"].get(key) or {}
        led["sets"][key] = {**_error_entry(prev, e), **({"early": prev["early"]} if prev.get("early") else {})}
        _save_ledger(project_dir, led)
        return None


def _progress_saver(project_dir: Path, context: dict | None):
    """The index pass's state (context["st"]) gets the job's progress as ``progress`` {stage: "indexer", done, total,
    step}, saved so GET /plan-index shows it, and its live table boxes in ``live_tables`` (merge_live; plan_marks lists
    them per sheet while the set is read); None when the pass gave no state to write to."""
    st = (context or {}).get("st")
    if not isinstance(st, dict):
        return None

    def save(prog: dict) -> None:
        prog = dict(prog)
        grew = merge_live(st, prog.pop("live", None))   # kept beside the progress, never inside it
        if st.get("progress") == {"stage": "indexer", **prog} and not grew:
            return
        st["progress"] = {"stage": "indexer", **prog}
        # when the job's progress last moved: a platform that stops reporting is said as stalled, never a silent "55%"
        st["progress_at"] = time.time()
        import plan_index
        plan_index._save_state(Path(project_dir), st)
    return save


def cancel(project_dir: Path, files: list[dict]) -> dict:
    """Stop the set's queued or running job (POST /v1/indexer/jobs/{uid}/cancel; indexing is billed per page).
    {"state": "stopped"} | {"state": "finished"} (409 not_cancellable: the job is done; the next pass fetches its
    answer) | {"state": "not_allowed", "message"} (403 cancel_not_allowed) | {"state": "not_running"}.
    Raises PaidServiceError / PaidFeatureLocked as kentucky_ai.call does."""
    project_dir = Path(project_dir)
    live = [f for f in files if not f.get("superseded_by")]
    key = set_key(live)
    got = ledger(project_dir)["sets"].get(key) or {}
    uid = got.get("uid") if got.get("state") == "pending" else None
    if not uid:
        return {"state": "not_running"}
    r = kentucky_ai.call(FEATURE, "POST", f"/v1/indexer/jobs/{uid}/cancel", json_body={}, timeout=60,
                         passthrough=(403, 404, 409, 410))
    code = str((kentucky_ai._error_of(r) or {}).get("code") or "")
    if r.status_code == 409:
        return {"state": "finished"}
    if r.status_code == 403:
        if code == "cancel_not_allowed":
            return {"state": "not_allowed", "message": NOT_ALLOWED_TO_STOP}
        raise PaidFeatureLocked(FEATURE, str((kentucky_ai._error_of(r) or {}).get("message") or ""), signed_in=True)
    if r.status_code not in (200, 202, 404, 410):
        raise PaidServiceError(f"the Plan Indexer answered {r.status_code} to Stop indexing")
    led = ledger(project_dir)          # read again: an index pass may have written meanwhile
    led["sets"][key] = {"state": "stopped", "uid": uid, "at": time.time()}
    _save_ledger(project_dir, led)
    return {"state": "stopped"}


def clear_stopped(project_dir: Path) -> bool:
    """Index again after a stop: the stopped set is forgotten, so the next pass sends it. True when one was stopped."""
    led = ledger(project_dir)
    stopped = [k for k, v in led["sets"].items() if v.get("state") == "stopped"]
    for k in stopped:
        led["sets"].pop(k, None)
    if stopped:
        _save_ledger(project_dir, led)
    return bool(stopped)


def _error_entry(prev: dict, e: Exception) -> dict:
    """The ledger's note of a failed set: a refusal is final; anything else (a busy or unreachable platform, a failure the
    client did not expect) waits its back-off, then is tried again, up to RETRY_ATTEMPTS times."""
    now = time.time()
    if isinstance(e, IndexerRefused):
        return {"state": "error", "error": str(e)[:300], "final": True, "at": now}
    attempts = int(prev.get("attempts") or 0) + 1 if prev.get("state") == "error" else 1
    if attempts >= RETRY_ATTEMPTS:
        return {"state": "error", "error": f"{str(e)[:250]} (gave up after {attempts} tries)", "final": True,
                "attempts": attempts, "at": now}
    wait = retry_wait(attempts, getattr(e, "retry_after", None))
    return {"state": "error", "error": str(e)[:300], "final": False, "attempts": attempts, "retry_at": now + wait,
            "at": now}


def clear_wait(project_dir: Path) -> bool:
    """A person asked for the set again (Index again, Re-read): a refused or backed-off set (final, retry_at) may be
    asked for at once. Without this, a 4xx stopped the set for good and "Index again" asked nothing (live 2026-11-21).
    True when a set was waiting."""
    led = ledger(project_dir)
    waited = False
    for entry in led["sets"].values():
        if isinstance(entry, dict) and entry.get("state") == "error":
            for key in ("final", "retry_at", "attempts"):
                waited = entry.pop(key, None) is not None or waited
        elif isinstance(entry, dict) and entry.get("state") == "needs_card" and entry.pop("refused", None):
            waited = True       # asked again now; still only sent once the platform says a card is on file
    if waited:
        _save_ledger(project_dir, led)
    return waited


def forget_set(project_dir: Path) -> None:
    """The next index pass asks the Plan Indexer for a fresh job (a re-read)."""
    led = ledger(project_dir)
    led["sets"] = {}
    led["generation"] = int(led.get("generation") or 0) + 1
    _save_ledger(project_dir, led)


def _standin_job(project_id, project_dir, live, led, key, graph_path, index_version, context):
    """The test suite's Plan Indexer: the stand-in answers the drawings job; the access check is the plan-reading
    gate the tests grant."""
    import plan_reading
    plan_reading.require()
    led.pop("locked", None)          # as the real client does once the account has the Plan Indexer
    got = led["sets"].get(key) or {}
    if got.get("state") == "ready" and all(_pages_stored(project_dir, f["sha256"]) for f in live):
        return None
    body = STANDIN(project_id, project_dir, live, context)
    wrote = store_result(project_id, project_dir, body, graph_path=Path(graph_path), index_version=index_version)
    key = _key_after(project_dir, key, wrote)
    led["sets"] = {key: {"state": "ready", "uid": "standin", "at": time.time(), "wrote": wrote}}
    _save_ledger(project_dir, led)
    return _read_graph(Path(graph_path)) if wrote.get("graph") else None


# The sample project (modules/demo_tour.py): its plan set's Plan Indexer result ships with the app. It is stored from there
# (again when an app update changed where a part is kept), never sent to the Plan Indexer, never billed; its ledger names no
# real job (SAMPLE_UID), so nothing is ever asked of the service about it (refresh_record, served_reading._job).
SAMPLE_PROJECT_ID = "demo-tour"
SAMPLE_UID = "sample"


def _sample_job(project_id, project_dir, live, led, key, graph_path, index_version):
    got = led["sets"].get(key) or {}
    if got.get("state") == "ready" and Path(graph_path).exists() and all(_pages_stored(project_dir, f["sha256"]) for f in live):
        return None
    from modules import demo_tour
    body = demo_tour.index_result()
    if not body:
        led["sets"] = {key: {"state": "error", "at": time.time(), "message": "the sample project's index is missing"}}
        _save_ledger(project_dir, led)
        return None
    wrote = store_result(project_id, project_dir, body, graph_path=Path(graph_path), index_version=index_version)
    if not all(_pages_stored(project_dir, f["sha256"]) for f in live):
        # An upgraded workspace whose demo-tour/source still holds an older sample PDF does not match the bundled
        # sample index; recording "ready" with missing pages trapped jobs._run_index in an infinite loop.
        led["sets"] = {key: {"state": "error", "uid": SAMPLE_UID, "at": time.time(),
                             "message": "the sample project's drawings are from an earlier version; reset the sample project to refresh them"}}
        _save_ledger(project_dir, led)
        return None
    led["sets"] = {key: {"state": "ready", "uid": SAMPLE_UID, "at": time.time(), "wrote": wrote}}
    _save_ledger(project_dir, led)
    return _read_graph(Path(graph_path)) if wrote.get("graph") else None


def _key_after(project_dir: Path, key: str, wrote: dict) -> str:
    """The set's key once the result's documents[] split an upload: the set indexed is the project's files as they now
    are, so the next pass finds it indexed and asks nothing again."""
    if not (wrote.get("documents") or {}).get("split"):
        return key
    try:
        rows = json.loads((Path(project_dir) / "project.json").read_text()).get("source_files") or []
    except (OSError, ValueError, AttributeError):
        return key
    import plan_index
    files = plan_index.plan_files(Path(project_dir), {"source_files": rows})
    return set_key(files) if files else key


def _pages_stored(project_dir: Path, sha: str) -> bool:
    import plan_index
    return plan_index._pages_for(project_dir, sha) is not None


# The platform no longer has the job: 410 (expired), or 404 for a job id it does not know for this company (a job made
# under another account or company, or a stale id from an earlier app). Every call here is gated on the company having
# the Plan Indexer (kentucky_ai.call), so a 404 is the job, not the extension. Live 2026-12-03: an app kept refreshing
# five such ids for half an hour (404 each time) while its sets showed as indexed.
GONE = (404, 410)


def mark_gone(project_dir: Path, uid: str) -> None:
    """Mark every set indexed by ``uid`` expired: nothing asks that job again, and the set offers a new read."""
    led = ledger(project_dir)
    hit = False
    for k, v in (led.get("sets") or {}).items():
        if v.get("uid") == uid and v.get("state") != "expired":
            led["sets"][k] = {**v, "state": "expired"}
            hit = True
    if hit:
        _save_ledger(project_dir, led)


def refresh_record(project_dir: Path, parts: set[str] | None = None, payload: dict | None = None) -> dict | None:
    """Rebuild the project record on the indexed set's job after the person's own inputs changed (schedule review,
    record corrections, takeoff canvas): ``POST /v1/indexer/jobs/{uid}/refresh`` with those documents as they are, then
    the job's result. No page is read again and nothing is billed. Returns the new record, or None when locked,
    unreachable or not indexed (the stored record keeps serving). An expired job (410) marks the set for a reindex.

    ``parts`` is kept for the callers; the service rebuilds what the documents change."""
    project_dir = Path(project_dir)
    led = ledger(project_dir)
    ready = [(k, v) for k, v in led["sets"].items() if v.get("state") == "ready" and v.get("uid")]
    if not ready:
        return None
    key, entry = ready[-1]
    if entry.get("uid") == SAMPLE_UID:
        return None    # the sample's index is the one it ships with: its stored record keeps serving
    body = {k: (payload or {})[k] for k in ("schedule_review", "corrections", "canvas") if k in (payload or {})}
    if REFRESH_STANDIN is not None:
        return _standin_refresh(project_dir, parts, body)
    try:
        r = kentucky_ai.call(FEATURE, "POST", f"/v1/indexer/jobs/{entry['uid']}/refresh", json_body=body, timeout=120)
        if r.status_code in GONE:
            mark_gone(project_dir, entry["uid"])
            return None
        if r.status_code != 200:
            raise PaidServiceError(f"the Plan Indexer answered {r.status_code} to a record refresh")
        got = kentucky_ai.call(FEATURE, "GET", f"/v1/indexer/jobs/{entry['uid']}/result", timeout=120)
        if got.status_code in GONE:
            mark_gone(project_dir, entry["uid"])
            return None
        if got.status_code != 200:
            raise PaidServiceError(f"the Plan Indexer answered {got.status_code} for the refreshed record")
        result = got.json() or {}
    except (PaidFeatureLocked, PaidServiceError, ValueError, OSError):
        return None
    return _store_refreshed(project_dir, result)


def _store_refreshed(project_dir: Path, result: dict) -> dict | None:
    record = result.get("record") if isinstance(result, dict) else None
    if not isinstance(record, dict):
        return None
    store_result("", project_dir, inputs_sent=True, body={"schema": result.get("schema"), "record": record,
                                   **({"search_index": result["search_index"]} if result.get("search_index") else {})})
    return record


def _standin_refresh(project_dir: Path, parts, body: dict) -> dict | None:
    """The test suite's record refresh: the stand-in answers it; the access check is the plan-reading gate the tests
    grant, as for the drawings job."""
    import plan_reading
    try:
        plan_reading.require()
    except PaidFeatureLocked:
        return None
    return _store_refreshed(project_dir, REFRESH_STANDIN(project_dir, set(parts or ()), body))


def index_specs(project_id: str, project_dir: Path, rows: list[dict]) -> dict:
    """Spec books through the Plan Indexer (``kind=specs`` jobs): send each specification source once, fetch its
    evidence generation and publish it locally. Returns ``{"state", "published": [sha…], "message"}``."""
    project_dir = Path(project_dir)
    led = ledger(project_dir)
    published = []
    try:
        if SPEC_STANDIN is not None:
            import plan_reading
            plan_reading.require()                 # the access check is the plan-reading gate, as for the drawings job
        else:
            kentucky_ai.require(FEATURE)
        for f in rows:
            entry = led["files"].get(f["sha256"]) or {}
            if entry.get("specs_published"):
                continue
            if SPEC_STANDIN is not None:
                if not store_result(project_id, project_dir, SPEC_STANDIN(project_id, project_dir, f)).get("specifications"):
                    raise PaidServiceError(f"the Plan Indexer sent no specification generation for {f['name']}")
                led["files"].setdefault(f["sha256"], {})["specs_published"] = time.time()
                _save_ledger(project_dir, led)
                published.append(f["sha256"])
                continue
            def start(f=f) -> str:
                new = _start_job(project_dir, "specs", [f], led, {"project": project_id[:80]})
                led["files"].setdefault(f["sha256"], {})["specs_uid"] = new
                _save_ledger(project_dir, led)
                return new
            uid = entry.get("specs_uid") or start()
            led["files"].setdefault(f["sha256"], {})["specs_uid"] = uid
            _save_ledger(project_dir, led)
            body = _run_job(project_dir, "specs", [f], led, uid, SET_TIMEOUT_S, start)
            if body is None:
                continue   # still reading after the whole budget; the next pass resumes it
            if not store_result(project_id, project_dir, body).get("specifications"):
                raise PaidServiceError(f"the Plan Indexer sent no specification generation for {f['name']}")
            led["files"][f["sha256"]]["specs_published"] = time.time()
            _save_ledger(project_dir, led)
            published.append(f["sha256"])
    except PaidFeatureLocked as e:
        if kentucky_ai.money_refusal(e):   # over the company's monthly limit: the platform's words, not "add the Plan Indexer"
            return {"state": "error", "published": published, "code": e.code, "message": e.message[:500]}
        return {"state": "locked", "published": published, "signed_in": e.signed_in,
                "message": kentucky_ai.FEATURES[FEATURE]["message"]}
    except (PaidServiceError, OSError, ValueError) as e:
        if isinstance(e, JobExpired):
            for f in rows:       # never resume a uid the service no longer has: the next pass starts a new job
                (led["files"].get(f["sha256"]) or {}).pop("specs_uid", None)
            _save_ledger(project_dir, led)
        return {"state": "error", "published": published, "message": str(e)[:300]}
    return {"state": "ready", "published": published, "message": ""}
