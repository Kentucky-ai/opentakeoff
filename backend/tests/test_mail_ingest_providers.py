"""Mail ingestion against fake Gmail and Microsoft Graph servers that answer in the providers' own shapes (Gmail's
users.messages / history / raw, Graph's delta pages / attachments / $value), serving corpus mail: a whole simulated
mailbox month, rate limits, token expiry mid-pass, a message deleted between listing and download, an offline week
that outlives the provider's sync position, and duplicates across two mailboxes. Fictional mail only."""
import base64
import json
import re
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

import config
import inbox
import kentucky_ai
import store
from mail_ingest import pipeline, platforms
from mailboxes import http as mhttp, store as mstore, sync, tokens
from mailcorpus import generator, mime


class FakeProvider:
    """Gmail and Graph at once (each test connects one or the other), with failure switches."""

    def __init__(self):
        self.gmail: dict = {}                # id -> (example msg, history id)
        self.graph: list = []                # [(id, msg)]
        self.history_id = 1000
        self.history_floor = 0               # history ids at or below this are forgotten (404)
        self.delta_gone = False
        self.fail_next = []                  # queue of (path regex, status) to answer once
        self.refreshes = 0
        self.valid_tokens = {"tok-1"}
        self.deleted: set = set()
        self.calls = []

    def add(self, msg: dict, gid: str):
        self.history_id += 1
        self.gmail[gid] = (msg, self.history_id)
        self.graph.append((gid, msg))

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = urlsplit(str(request.url))
        q = parse_qs(url.query)
        self.calls.append((request.method, url.netloc, url.path))
        for i, (rx, status) in enumerate(self.fail_next):
            if re.search(rx, url.path):
                self.fail_next.pop(i)
                return httpx.Response(status, json={"error": {"code": status, "status": "RATE_LIMIT_EXCEEDED"}})
        if url.path.endswith("/token"):
            self.refreshes += 1
            tok = f"tok-{self.refreshes + 1}"
            self.valid_tokens = {tok}
            first = b"authorization_code" in (request.content or b"")
            return httpx.Response(200, json={"access_token": tok, "expires_in": 3600,
                                             **({"refresh_token": "fictional-refresh"} if first else {})})
        if request.headers.get("Authorization", "").split()[-1] not in self.valid_tokens:
            return httpx.Response(401, json={"error": {"code": 401, "status": "UNAUTHENTICATED"}})
        if url.netloc == "gmail.googleapis.com":
            return self._gmail(request, url.path.removeprefix("/gmail/v1/users/me"), q)
        if url.netloc == "graph.microsoft.com":
            return self._graph(request, url, q)
        return httpx.Response(404)

    def _gmail(self, request, path, q):
        if path == "/profile":
            return httpx.Response(200, json={"emailAddress": "estimating@bluegrassfloor.test", "historyId": str(self.history_id)})
        if path == "/messages":
            # users.messages.list as Gmail answers it: newest first, maxResults per page, a nextPageToken until the end
            ids = [g for g in reversed(list(self.gmail)) if g not in self.deleted]
            size = int((q.get("maxResults") or ["100"])[0])
            at = int((q.get("pageToken") or ["0"])[0])
            body = {"messages": [{"id": g} for g in ids[at:at + size]]}
            if at + size < len(ids):
                body["nextPageToken"] = str(at + size)
            return httpx.Response(200, json=body)
        if path == "/history":
            start = int(q["startHistoryId"][0])
            if start <= self.history_floor:
                return httpx.Response(404, json={"error": {"code": 404, "status": "NOT_FOUND"}})
            added = [{"id": str(h), "messagesAdded": [{"message": {"id": g}}]} for g, (_m, h) in self.gmail.items() if h > start]
            return httpx.Response(200, json={"history": added, "historyId": str(self.history_id)})
        m = re.fullmatch(r"/messages/([\w-]+)", path)
        if m:
            gid = m.group(1)
            if gid in self.deleted or gid not in self.gmail:
                return httpx.Response(404, json={"error": {"code": 404, "status": "NOT_FOUND"}})
            msg = self.gmail[gid][0]
            if q.get("format") == ["raw"]:
                return httpx.Response(200, json=mime.gmail_raw(msg, gid))
            return httpx.Response(200, json=mime.gmail_resource(msg, gid))
        return httpx.Response(404)

    def _graph(self, request, url, q):
        path = url.path.removeprefix("/v1.0")
        if "/messages/delta" in path or q.get("deltatoken"):
            if self.delta_gone and q.get("deltatoken"):
                return httpx.Response(410, json={"error": {"code": "syncStateNotFound"}})
            seen = int((q.get("deltatoken") or ["0"])[0])
            skip = int((q.get("skip") or ["0"])[0])
            fresh = [(i, g, m) for i, (g, m) in enumerate(self.graph) if i >= seen]
            page = fresh[skip:skip + 50]
            body = {"value": [mime.graph_message(m, g) for _i, g, m in page if g not in self.deleted]}
            if skip + 50 < len(fresh):
                body["@odata.nextLink"] = f"https://graph.microsoft.com/v1.0/me/mailFolders/inbox/messages/delta?deltatoken={seen}&skip={skip + 50}"
            else:
                body["@odata.deltaLink"] = f"https://graph.microsoft.com/v1.0/me/mailFolders/inbox/messages/delta?deltatoken={len(self.graph)}"
            return httpx.Response(200, json=body)
        m = re.fullmatch(r"/me/messages/([\w-]+)/attachments", path)
        if m:
            msg = dict(self.graph)[m.group(1)]
            return httpx.Response(200, json={"value": [{"name": a["name"]} for a in msg.get("attachments") or []]})
        m = re.fullmatch(r"/me/messages/([\w-]+)/\$value", path)
        if m:
            if m.group(1) in self.deleted:
                return httpx.Response(404, json={"error": {"code": "ErrorItemNotFound"}})
            return httpx.Response(200, content=mime.to_mime(dict(self.graph)[m.group(1)]))
        return httpx.Response(404)


@pytest.fixture
def env(tmp_path, monkeypatch, paid):
    import plan_index
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setattr(plan_index, "schedule", lambda pid: None)
    monkeypatch.setenv("OTP_SECRET_KEY", "fictional-workspace-secret")
    for k in ("GOOGLE_OAUTH_CLIENT_ID", "GOOGLE_OAUTH_CLIENT_SECRET", "MS_OAUTH_CLIENT_ID", "MS_OAUTH_CLIENT_SECRET"):
        monkeypatch.setenv(k, "fictional-" + k.lower())
    paid("mail_ingestion")
    monkeypatch.setattr(pipeline, "_llm", lambda: None)
    monkeypatch.setattr(inbox, "_ask", lambda *a, **k: None)
    monkeypatch.setattr(inbox, "read_and_route", lambda mid: None)       # reading runs below, through resume()
    fake = FakeProvider()
    monkeypatch.setattr(mhttp, "TRANSPORT", httpx.MockTransport(fake))
    return fake


def _connect(provider: str, address: str = "estimating@bluegrassfloor.test", shared: bool = True) -> dict:
    row = mstore.upsert(provider, address, owner="id:1", owner_name="Terry Ballard", shared=shared)
    tokens.save(row["id"], {"access_token": "tok-1", "refresh_token": "fictional-refresh", "expires_at": time.time() + 3600})
    return mstore.get(row["id"])


def _reads():
    return [e for e in kentucky_ai.usage_events() if e["feature"] == "mail_ingestion"]


def _month(n: int = 120, seed: int = 41) -> tuple[list[dict], dict]:
    """A month of one mailbox: corpus mail in date order, the jobs it is about already in the workspace."""
    ex = generator.generate("dev", n=n, seed=seed)
    base = datetime(2026, 11, 2, 8, tzinfo=timezone.utc)
    for i, e in enumerate(ex):
        sent = base + timedelta(hours=6 * i)
        e["msg"]["date"] = sent.strftime("%a, %d %b %Y %H:%M:%S +0000")
        e["msg"]["date_iso"] = sent.isoformat()
    ids = {}
    for e in ex:
        for j in e["world"]["jobs"]:
            if j["key"] != "J1":
                continue
            rec = store.create_project(j["name"], j["gc"], "", j["bid_due"][:10])
            store.update_project(rec["id"], address=j["address"], gc_email=j["gc_email"], project_number=j["number"],
                                 mail_refs=[r for r in (platforms.project_ref(u) for u in j.get("links") or []) if r])
            ids[e["id"]] = rec["id"]
        for h in e["world"]["history"]:
            if e["id"] not in ids:
                continue
            with inbox.connection() as conn:
                if h["kind"] == "outbound_rfi":
                    conn.execute("INSERT INTO outbound (id, mailbox_id, via, mode, rfc_message_id, thread_kind, project_id,"
                                 " ref_id, at) VALUES (?,?,?,?,?,?,?,?,?)", ("ob" + h["message_id"][1:12], "x", "gmail",
                                 "send", h["message_id"], "rfi", ids[e["id"]], h.get("ref", ""), time.time()))
                else:
                    conn.execute("INSERT INTO messages (id, provider_id, received_at, stored_at, from_addr, subject, body,"
                                 " project_id, files_json, rfc_message_id) VALUES (?,?,?,?,?,?,?,?,?,?)",
                                 ("msg_h" + h["message_id"][1:12], "h:" + h["message_id"], "2026-08-01T00:00:00Z",
                                  time.time(), "", h["subject"], "", ids[e["id"]], "[]", h["message_id"]))
    return ex, ids


def _outcome(ex: list[dict], ids: dict) -> dict:
    """Ledger states, wrong filings and silent losses against the labels."""
    with inbox.connection() as conn:
        rows = {r["message_id"]: r for r in conn.execute("SELECT * FROM ingest").fetchall()}
        by_rfc = {r["rfc_message_id"]: r["id"] for r in conn.execute("SELECT id, rfc_message_id FROM messages").fetchall()}
    states, wrong, lost = {}, [], []
    for e in ex:
        mid = by_rfc.get(e["msg"]["message_id"])
        lab = e["label"]
        if mid is None:
            if lab["kind"] != "other":
                lost.append(e["id"])
            continue
        st = pipeline.status(mid)
        states[st["state"]] = states.get(st["state"], 0) + 1
        if st["state"] == "filed":
            got = st["applied"]["project_id"]
            want = ids.get(e["id"]) if lab["job"] == "J1" else ("new" if lab["job"] == "new" else None)
            created = st["applied"].get("created")
            started_here = (store.get_project(got) or {}).get("from_inbox")      # a job an earlier message started
            if want is None and started_here and not created:
                continue        # e.g. a reminder for a job an invite earlier this month started: that job is right
            if (want == "new" and not created) or (want not in ("new", None) and got != want) or want is None:
                wrong.append((e["id"], e["scenario"]))
    return {"states": states, "wrong": wrong, "lost": lost, "rows": len(rows)}


# ── a month in Gmail, with everything going wrong at least once ─────────────

def test_a_gmail_month_with_outages_is_read_once_filed_right_and_billed_once(env):
    fake = env
    ex, ids = _month()
    row = _connect("gmail")
    days = [ex[i:i + 4] for i in range(0, len(ex), 4)]                 # four messages a day
    for d, batch in enumerate(days):
        for k, e in enumerate(batch):
            fake.add(e["msg"], f"g{d:02d}{k}")
        if d == 3:
            fake.fail_next.append((r"/messages/g03", 429))             # rate limited mid-pass
        if d == 6:
            fake.valid_tokens = set()                                  # the access token died before its expiry
        if d == 9:
            fake.deleted.add(f"g{d:02d}0")                            # deleted between listing and download
        if 12 <= d < 20:
            continue                                                   # offline for a week ...
        if d == 20:
            fake.history_floor = fake.history_id - 1                   # ... longer than Gmail keeps history
        sync.sync_mailbox(row["id"])
        if d == 3:
            sync.sync_mailbox(row["id"])                               # the next pass picks up what 429 stopped
        pipeline.resume()
        row = mstore.get(row["id"])
    sync.sync_mailbox(row["id"])
    pipeline.resume()
    out = _outcome(ex, ids)
    assert mstore.get(row["id"])["status"] == "connected"
    deleted = [e["id"] for d, b in enumerate(days) for k, e in enumerate(b) if f"g{d:02d}{k}" in fake.deleted]
    assert [x for x in out["lost"] if x not in deleted] == []          # nothing the mailbox still has was lost
    assert set(out["states"]) <= {"filed", "asked", "ignored"}         # nothing left pending or failed
    assert out["wrong"] == []                                          # never filed to the wrong job
    assert len(_reads()) == out["rows"]                                # one billable read per message read
    assert len({e["key"] for e in _reads()}) == len(_reads())
    assert fake.refreshes >= 1


def test_mail_the_filter_drops_is_never_stored_read_or_billed(env):
    fake = env
    personal = [e for e in generator.generate("dev") if e["scenario"] == "personal"][:4]
    row = _connect("gmail")
    for i, e in enumerate(personal):
        fake.add(e["msg"], f"p{i}")
    got = sync.sync_mailbox(row["id"])
    pipeline.resume()
    assert got["kept"] == 0 and got["skipped"] == len(personal)
    assert _reads() == []
    assert inbox.list_messages()["messages"] == []


def test_a_rate_limit_stops_the_pass_without_losing_or_repeating_a_message(env):
    fake = env
    ex, ids = _month(12, seed=7)
    row = _connect("gmail")
    for i, e in enumerate(ex):
        fake.add(e["msg"], f"r{i:02d}")
    fake.fail_next.append((r"/messages/r05", 429))
    first = sync.sync_mailbox(row["id"])
    assert first.get("error") and mstore.get(row["id"])["cursor"] == ""   # the position did not move
    sync.sync_mailbox(row["id"])
    sync.sync_mailbox(row["id"])
    pipeline.resume()
    with inbox.connection() as conn:
        n = conn.execute("SELECT COUNT(*) FROM messages WHERE mailbox_id=?", (row["id"],)).fetchone()[0]
        dup = conn.execute("SELECT rfc_message_id, COUNT(*) c FROM messages GROUP BY rfc_message_id HAVING c > 1 "
                           "AND rfc_message_id <> ''").fetchall()
    assert dup == [] and n == sum(1 for e in ex if sync_keeps(e))
    assert len(_reads()) == n


def sync_keeps(e) -> bool:
    from mailcorpus import newsys
    return newsys.relevance(e)[0]


def test_an_access_token_rejected_mid_pass_refreshes_instead_of_disconnecting(env):
    fake = env
    ex, _ids = _month(6, seed=3)
    row = _connect("gmail")
    for i, e in enumerate(ex):
        fake.add(e["msg"], f"t{i}")
    fake.valid_tokens = set()                     # Google revoked the access token early (password change elsewhere)
    got = sync.sync_mailbox(row["id"])
    assert "error" not in got, got
    assert mstore.get(row["id"])["status"] == "connected" and fake.refreshes == 1


def test_the_same_message_in_two_mailboxes_is_read_once(env):
    fake = env
    ex, _ids = _month(8, seed=5)
    a = _connect("gmail", "estimating@bluegrassfloor.test", shared=True)
    b = _connect("gmail", "terry@bluegrassfloor.test", shared=False)
    for i, e in enumerate(ex):
        fake.add(e["msg"], f"d{i}")
    sync.sync_mailbox(a["id"])
    sync.sync_mailbox(b["id"])
    pipeline.resume()
    with inbox.connection() as conn:
        dup = conn.execute("SELECT rfc_message_id, COUNT(*) c FROM messages GROUP BY rfc_message_id HAVING c > 1").fetchall()
        rows = conn.execute("SELECT COUNT(*) FROM ingest").fetchone()[0]
    assert dup == [] and len(_reads()) == rows


# ── Outlook (Graph delta) ───────────────────────────────────────────────────

def test_an_outlook_month_with_an_expired_delta_link_loses_nothing(env):
    fake = env
    ex, ids = _month(60, seed=11)
    row = _connect("outlook")
    for d in range(0, len(ex), 6):
        for k, e in enumerate(ex[d:d + 6]):
            fake.add(e["msg"], f"o{d:03d}{k}")
        if d == 30:
            fake.delta_gone = True              # Microsoft dropped our delta token (offline too long)
        sync.sync_mailbox(row["id"])
        fake.delta_gone = False
        pipeline.resume()
    out = _outcome(ex, ids)
    assert out["lost"] == [] and out["wrong"] == []
    assert set(out["states"]) <= {"filed", "asked", "ignored"}
    assert len(_reads()) == out["rows"]


def test_a_graph_delta_answer_spanning_pages_is_read_in_full(env):
    fake = env
    ex, ids = _month(70, seed=13)
    row = _connect("outlook")
    for i, e in enumerate(ex):
        fake.add(e["msg"], f"pg{i:03d}")
    sync.sync_mailbox(row["id"])                # 70 > one 50-message page
    pipeline.resume()
    assert _outcome(ex, ids)["lost"] == []


def test_offline_backfill_reads_back_to_the_last_good_pass():
    now = time.time()
    assert sync.backfill_days({"last_sync": now - 10 * 86400}) == 12
    assert sync.backfill_days({"last_sync": now - 3600}) == sync.RESTART_DAYS
    assert sync.backfill_days({"last_sync": now - 400 * 86400}) == sync.MAX_BACKFILL_DAYS
    assert sync.backfill_days({}) == sync.BACKFILL_DAYS
