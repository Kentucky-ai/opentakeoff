"""Runs one corpus example through the app's real ingestion code in a throwaway workspace.

The workspace holds the example's existing jobs (store.list_projects / get_project answer them), the mail already
filed from them, and what we sent (the outbound RFI a reply answers). The message arrives as a connected mailbox
delivers it: relevance filter on the provider's metadata view, then the MIME stored by mailboxes.sync.store_message.
"""
from __future__ import annotations

import contextlib
import json
import tempfile
import time
import uuid
from pathlib import Path
from unittest import mock

from . import mime

MAILBOX = {"id": "mb_eval", "provider": "gmail", "address": "estimating@bluegrassfloor.test", "owner": "id:1",
           "owner_name": "Terry Ballard", "shared": 1, "filter_mode": "job", "filter_label": "", "status": "connected",
           "cursor": "", "kept": 0, "skipped": 0}


def projects(example: dict) -> dict:
    out = {}
    for j in example["world"]["jobs"]:
        pid = f"p_{j['key']}"
        out[pid] = {"id": pid, "name": j["name"], "project_number": j["number"], "gc": j["gc"], "gc_email": j["gc_email"],
                    "address": j["address"], "bid_due_date": j["bid_due"][:10], "bid_due": j["bid_due"],
                    "archived": False, "status": "bidding", "links": j.get("links") or [],
                    "bid": {"gcs": [{"gc": g} for g in j.get("gcs") or []]}, "source_files": []}
    return out


def key_of(project_id: str) -> str | None:
    return project_id[2:] if project_id and project_id.startswith("p_") else None


@contextlib.contextmanager
def workspace(example: dict, *, paid: bool = True):
    import config
    import inbox
    import kentucky_ai
    import store
    recs = projects(example)
    created: dict = {}
    with tempfile.TemporaryDirectory(prefix="mail-eval-") as tmp, contextlib.ExitStack() as stack:
        stack.enter_context(mock.patch.object(config, "WORKSPACE_DIR", Path(tmp)))
        stack.enter_context(mock.patch.object(store, "list_projects", lambda: list(recs.values()) + list(created.values())))
        stack.enter_context(mock.patch.object(store, "get_project", lambda pid: recs.get(pid) or created.get(pid)))
        stack.enter_context(mock.patch.object(kentucky_ai, "has", lambda f: paid))
        if paid:
            stack.enter_context(mock.patch.object(kentucky_ai, "require", lambda f: None))
        with inbox.connection() as conn:
            for h in example["world"]["history"]:
                j = next((x for x in example["world"]["jobs"] if x["key"] == h["job"]), None)
                if h["kind"] == "outbound_rfi":
                    conn.execute("INSERT INTO outbound (id, mailbox_id, via, mode, rfc_message_id, thread_kind, project_id,"
                                 " ref_id, to_json, subject, at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                                 ("ob_" + uuid.uuid4().hex[:8], MAILBOX["id"], "gmail", "send", h["message_id"], "rfi",
                                  f"p_{h['job']}", h.get("ref", ""), json.dumps([j["gc_email"]] if j else []),
                                  h["subject"], time.time() - 86400))
                else:
                    conn.execute("INSERT INTO messages (id, provider_id, received_at, stored_at, from_addr, subject, body,"
                                 " project_id, files_json, authenticated, source, mailbox_id, rfc_message_id,"
                                 " action_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                                 ("msg_h" + uuid.uuid4().hex[:10], "hist:" + uuid.uuid4().hex, "2026-08-01T00:00:00Z",
                                  time.time() - 86400, (j or {}).get("gc_email", ""), h["subject"], "", f"p_{h['job']}",
                                  "[]", 1, "gmail", MAILBOX["id"], h["message_id"],
                                  json.dumps({"kind": "start_project", "result": {"project_id": f"p_{h['job']}"}})))
        yield {"projects": recs, "created": created, "dir": Path(tmp)}


def deliver(example: dict, *, provider_id: str = "") -> str | None:
    """Store the message as a connected mailbox does; the stored id."""
    from mailboxes import sync
    meta = mime.meta(example["msg"], provider_id or example["id"])
    return sync.store_message(MAILBOX, meta, mime.to_mime(example["msg"]))


def relevance_keep(example: dict) -> tuple[bool, str]:
    """The baseline's pre-filter: the relevance filter as it stood before (relevance_before.py)."""
    from mailboxes import relevance
    from . import relevance_before
    ctx = relevance.context(MAILBOX["address"])
    return relevance_before.is_job_mail(mime.meta(example["msg"], example["id"]), ctx, mode="job")
