"""Teams: keep a shared project in step with teammates' copies of the app through the Kentucky AI Teams relay.

Every person runs their own app; nothing about the project is hosted. For a project the company shared with its team:

* **out**: every save of the project's documents (the canvas ``annotations`` and the estimate ``model``) is turned into entity edits
  (``put`` a row with its data and order, or ``del`` it) by diffing the document before and after, with the same encoding the
  Postgres collaboration store uses (``collab.projection.encode``). The edits go to the relay, which numbers them.
* **in**: edits from the relay are applied in number order to the local documents and written straight to disk (not through the
  save seam, so they are not sent back). The document's local revision is bumped so open screens reload.

Conflicts resolve the same way everywhere: the later number wins, per row. An edit of ours the relay has not numbered yet keeps its
rows: a teammate's earlier-numbered edit to the same row is skipped here, and ours (numbered after it) then wins on every copy.

Presence (sheet, view, cursor, follow) is passed through the relay and never stored.

The relay accepts the company's Kentucky AI key only while the company pays for Teams (kentucky_ai), and holds it to its seats.
"""
from __future__ import annotations

import copy
import json
import logging
import os
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

log = logging.getLogger("teams_sync")

RELAY_URL = "wss://relay.kentucky-ai.com"
DOCS = ("annotations", "model")
BATCH = 400
BATCH_BYTES = 128 * 1024   # a batch is one WebSocket message; the relay refuses one over 256 KiB of JSON text (its envelope included)
MAX_OP_BYTES = 200 * 1024  # one edit of one row must fit a relay message (256 KiB with its envelope); a bigger one cannot be shared
RECEIVE_MAX = 2 ** 27     # the relay replays up to 200 batches of 256 KiB in one message
UNSYNCED = {"annotations": {"rev"}, "model": {"rev"}}   # each copy keeps its own revision counter
LOCAL_ONLY = {"annotations": {"session"}, "model": set()}   # the canvas stamps each save with this person's sitting: never shared, never in conflict


ORDERLESS = ("shape", "markup")   # drawing order only: sharing it let two canvases that each keep their own shape first swap keys for ever
ORDERLESS_LISTS = ("shapes", "markups")


def canonical_order(name: str, doc: dict | None) -> None:
    """Every copy lists shapes and markups by id (decode does), so a save puts them in that order before the document is written:
    the documents are identical on every copy and a canvas that re-saves its own arrangement changes nothing."""
    if name != "annotations" or not isinstance(doc, dict):
        return
    for key in ORDERLESS_LISTS:
        rows = doc.get(key)
        if isinstance(rows, list) and all(isinstance(r, dict) for r in rows):
            rows.sort(key=lambda r: str(r.get("id")))
SETTING_KINDS = ("annotation_setting", "model_setting")
DICT_ROW, KEY = "@dict", "v."   # a setting holding a mapping travels as one field per key, so two people editing different keys both keep theirs


def _explode(rows: dict) -> dict:
    """A mapping-valued setting ({"value": {...}}) as {"@dict": True, "v.<key>": ...}: the later number then wins per key, not for the whole mapping."""
    for (kind, _), row in rows.items():
        data = row["data"]
        if kind in SETTING_KINDS and set(data) == {"value"} and isinstance(data["value"], dict):
            row["data"] = {DICT_ROW: True, **{KEY + k: v for k, v in data["value"].items()}}
    return rows


def _implode(rows: dict) -> dict:
    for row in rows.values():
        data = row["data"]
        if data.get(DICT_ROW) is True:
            row["data"] = {"value": {k[len(KEY):]: v for k, v in data.items() if k.startswith(KEY)}}
    return rows


def _keep_local(name: str, doc: dict, current: dict | None) -> None:
    """Put this copy's own values of the never-shared keys back on a document rebuilt from the team's rows."""
    for key in LOCAL_ONLY[name]:
        if current and key in current:
            doc[key] = copy.deepcopy(current[key])
        else:
            doc.pop(key, None)


def relay_url() -> str:
    """The Teams relay (KENTUCKY_TEAMS_RELAY overrides it)."""
    return (os.getenv("KENTUCKY_TEAMS_RELAY") or RELAY_URL).rstrip("/")


# ------------------------------------------------------------------------------------------------ documents <-> rows
def _sort_key(row):
    return (row["order_key"] is None, row["order_key"] or "", row["id"])


def encode(name: str, doc: dict, order: dict, *, share: bool = False) -> dict[tuple[str, str], dict]:
    """The document as rows, keeping the order keys this copy already gave its list rows (so an insert moves one row, not all).
    ``share``: the rows hold the document's own values, not copies (projection.encode)."""
    from collab import projection
    from collab.projection import keys_for_lists as _keys_for_lists

    doc = {k: v for k, v in doc.items() if k not in UNSYNCED[name] and k not in LOCAL_ONLY[name]}
    rows = _explode(projection.encode(name, doc, share=share))
    existing = {key: {"order_key": order.get(f"{key[0]}|{key[1]}"), "deleted": False} for key in rows if f"{key[0]}|{key[1]}" in order}
    try:
        _keys_for_lists(rows, existing, name)
    except Exception:  # noqa: BLE001 — keep the positional keys encode gave
        pass
    for (kind, _), row in rows.items():
        if kind in ORDERLESS:
            row["order_key"] = None   # every copy lists these by id
        elif kind.endswith("_meta") and isinstance(row["data"].get("fields"), list):
            row["data"] = {**row["data"], "fields": sorted(row["data"]["fields"])}   # the order of a document's keys is each copy's own
    return rows


def decode(name: str, rows: dict[tuple[str, str], dict], *, share: bool = False) -> dict | None:
    from collab import projection

    rows = _implode({k: {**r} for k, r in rows.items()})
    flat = sorted(({"kind": k, "id": i, "data": r["data"], "order_key": r["order_key"], "deleted": False} for (k, i), r in rows.items()),
                  key=_sort_key)
    # The meta row lists the document's top-level settings as one field, so two people each adding a setting at once leave only the
    # later list. Every live setting row is a setting of the document: the list is whatever rows exist (a removed one is deleted).
    setting_kind, meta_kind = ("model_setting", "model_meta") if name == "model" else ("annotation_setting", "annotation_meta")
    present = {r["id"] for r in flat if r["kind"] == setting_kind}
    for r in flat:
        if r["kind"] == meta_kind and r["id"] == "root" and isinstance(r["data"].get("fields"), list):
            r["data"] = {**r["data"], "fields": [*r["data"]["fields"], *sorted(present - set(r["data"]["fields"]))]}
    return projection.decode_document(flat, name, share=share)


ORDER = "@order"   # a row's position in its list is a field of the row too


def diff(name: str, old_rows: dict, new_rows: dict) -> list[dict]:
    """Row edits between two versions of a document. A row that existed before carries ``changed`` / ``removed`` (the top-level
    fields this save touched) next to the whole row in ``put``: a teammate who also edited the row applies the fields, and a copy
    (or an older app) that cannot uses the whole row."""
    ops = []
    for key, row in new_rows.items():
        was = old_rows.get(key)
        if was is not None and was["data"] == row["data"] and was["order_key"] == row["order_key"]:
            continue
        op = {"doc": name, "kind": key[0], "id": key[1], "put": {"data": row["data"], "order_key": row["order_key"]}}
        if was is not None and isinstance(was["data"], dict) and isinstance(row["data"], dict):
            changed = {k: v for k, v in row["data"].items() if k not in was["data"] or was["data"][k] != v}
            if was["order_key"] != row["order_key"]:
                changed[ORDER] = row["order_key"]
            op["changed"] = changed
            op["removed"] = [k for k in was["data"] if k not in row["data"]]
        ops.append(op)
    for key in old_rows.keys() - new_rows.keys():
        ops.append({"doc": name, "kind": key[0], "id": key[1], "del": True})
    return ops


def _fields(op: dict) -> list[str] | None:
    """The fields an op touches, or None when it replaces or removes the whole row."""
    if op.get("del") or "changed" not in op:
        return None
    return [*op["changed"].keys(), *op.get("removed", [])]


def _batches(ops: list[dict]) -> list[list[dict]]:
    """Edits split into messages of at most BATCH rows and about BATCH_BYTES (a row is never split)."""
    out, cur, size = [], [], 0
    for o in ops:
        n = len(json.dumps(o))
        if cur and (len(cur) >= BATCH or size + n > BATCH_BYTES):
            out.append(cur)
            cur, size = [], 0
        cur.append(o)
        size += n
    if cur:
        out.append(cur)
    return out


# ------------------------------------------------------------------------------------------------ one shared project on this copy
def _short(v) -> str:
    t = json.dumps(v, default=str) if not isinstance(v, str) else v
    return t if len(t) <= 60 else t[:57] + "…"


@dataclass
class DocIO:
    """How this copy reads and writes one document (main.py / pipeline.py register theirs; tests use dicts)."""
    read: Callable[[], dict | None]
    write_raw: Callable[[dict], None]
    lock: Callable[[], object]


class Project:
    def __init__(self, project_id: str, state_dir: Path, docs: dict[str, DocIO]):
        self.project_id = project_id
        self.dir = Path(state_dir)
        self.docs = docs
        self.lock = threading.RLock()          # this project's sync state: never held while waiting for a document's lock
        self.remote_mu = threading.Lock()      # one teammate edit is applied at a time (taken before any document lock)
        self.state = self._load()
        self.send: Callable[[dict], bool] | None = None   # set while connected
        self.gap = False   # a numbered edit arrived with earlier numbers still missing: ask the relay to resend from last_seq
        self.ahead = 0     # the highest number held back that way: until last_seq reaches it, this copy is not caught up
        self.gen = uuid.uuid4().hex   # this connection's id: a batch is "sent" only on the connection that carried it
        self.on_extra: Callable[[dict], None] | None = None   # a teammate's non-document op (a plan file added)
        self.peers: dict[str, dict] = {}                  # conn -> {email, name, presence}
        self.status = "offline"
        self.rejoin: Callable[[], None] | None = None   # fetch the team's snapshot and adopt_snapshot() it (teams_api supplies it)
        self.me = ("", "")   # (email, name) of the person on this copy: stamped on every edit, so conflicts name who did what

    # state: last applied number, edits not numbered yet, each row's order key
    def _load(self) -> dict:
        p = self.dir / "state.json"
        try:
            # a damaged file is replaced by the save before it (and said so) rather than starting over: a fresh state drops
            # the edits not yet sent to teammates and re-reads the team's history from the start
            import store
            return store.read_record(p, self.dir.name, label="Teams sync state", scope="workspace")
        except (OSError, ValueError, store.ProjectUnreadable):
            return {"last_seq": 0, "pending": [], "order": {d: {} for d in DOCS}}

    # ---- field history: who set each field of each row, and at which number (to tell a true conflict from a sequence of edits)
    def _fkey(self, doc, kind, rid, field) -> str:
        return f"{doc}|{kind}|{rid}|{field}"

    def _note_fields(self, ops: list[dict], seq: int, author: str) -> None:
        """Called with ``self.lock`` held: numbered edits set these fields at ``seq``."""
        fseq = self.state.setdefault("fseq", {})
        for o in ops:
            if o.get("doc") not in DOCS:
                continue
            fields = _fields(o)
            if fields is None and not o.get("del"):
                data = (o.get("put") or {}).get("data")
                fields = [*data.keys(), ORDER] if isinstance(data, dict) else []
            for f in fields or []:
                fseq[self._fkey(o["doc"], o["kind"], o["id"], f)] = [seq, o.get("by") or author]
        if len(fseq) > 40000:   # only recent history can matter: an edit read at an older number than this is old news anyway
            floor = seq - 20000
            for k in [k for k, v in fseq.items() if v[0] < floor]:
                del fseq[k]

    def _seen_id(self, bid) -> None:
        """Called with ``self.lock`` held: the batch ids the relay has numbered recently (a snapshot carries them: see adopt_snapshot)."""
        if bid:
            ids = self.state.setdefault("seen_ids", [])
            ids.append(bid)
            del ids[:-2000]

    def add_notice(self, nid: str, text: str, **extra) -> None:
        """A message for the person on this copy, shown once (a plan file that is no longer on the relay, a conflict)."""
        with self.lock:
            notices = self.state.setdefault("notices", [])
            if any(n["id"] == nid for n in notices):
                return
            notices.append({"id": nid, "text": text, "seen": False, **extra})
            del notices[:-100]
            self._save()

    def _notice(self, doc, kind, rid, field, row_data, kept, lost, by_name, seq) -> None:
        """Called with ``self.lock`` held. Our number-earlier value was replaced by a teammate who had not seen it."""
        if kind == "model_setting" and rid in ("updated_at", "updated_by"):
            return   # whoever saved last: a stamp the app writes on every save, not something anyone chose
        if kind.endswith("_meta") and field == "fields":
            return   # the list of the document's settings is derived from the setting rows (decode): nobody chose it
        nid = f"{seq}:{doc}:{kind}:{rid}:{field}"
        notices = self.state.setdefault("notices", [])
        if any(n["id"] == nid for n in notices):
            return
        if kind in SETTING_KINDS:   # a setting is named for the person, not for the table it is stored in
            label = f"the {rid.replace('_', ' ')} setting"
            field = field[len(KEY):] if field.startswith(KEY) else field
        else:
            label = (row_data or {}).get("name") or (row_data or {}).get("label") or f"{kind} {rid}"
        notices.append({"id": nid, "doc": doc, "kind": kind, "row": rid, "field": field, "by": by_name, "kept": kept, "lost": lost,
                        "seq": seq, "seen": False,
                        "text": f"{by_name} also changed {field} on {label}; their value was kept (yours, {_short(lost)}, was replaced)"
                        if not isinstance(lost, (list, dict)) else f"{by_name} also changed {field} on {label}; their version was kept (yours was replaced)"})
        del notices[:-100]

    def _save(self):
        import store
        from collab.workspace import atomic_write   # flushed to disk before it replaces the old file; the old one kept as .bak
        atomic_write(self.dir / "state.json", json.dumps(self.state).encode(), before_replace=store.keep_previous_save)

    def _remember_order(self, name, rows):
        self.state["order"][name] = {f"{k}|{i}": r["order_key"] for (k, i), r in rows.items() if r["order_key"] is not None}

    # ---- out
    def local_write(self, name: str, old: dict | None, new: dict) -> int:
        """A save on this copy: queue its edits (call before the document is written). Returns how many rows changed."""
        canonical_order(name, new)   # in place: this is the document the app writes next
        with self.lock:
            order = self.state["order"].get(name, {})
            old_rows = encode(name, old, order) if old else {}
            new_rows = encode(name, new, order)
            ops = diff(name, old_rows, new_rows)
            fseq = self.state.get("fseq", {})
            big = []
            for o in ops:
                if len(json.dumps(o)) > BATCH_BYTES and "changed" in o:
                    o["put"] = {"data": None, "order_key": o["put"].get("order_key")}   # a row this big travels as its field changes only
                if len(json.dumps(o)) > MAX_OP_BYTES:
                    big.append(o)
            if big:   # cannot fit a relay message: stays on this computer, and the person is told (it must not hold up everything else)
                ops = [o for o in ops if all(o is not b for b in big)]
                for o in big:
                    kb = len(json.dumps(o)) // 1024
                    self.add_notice(f"big:{o['doc']}:{o['kind']}:{o['id']}",
                                    f"A {o['kind']} ({o['id']}) is too large to share with your team ({kb} KB; the limit is {MAX_OP_BYTES // 1024} KB). "
                                    f"It stays on this computer. Simplify it (fewer points) to share it.", kind="too_large")
            for o in ops:
                o["by"], o["by_name"] = self.me
                fields = _fields(o)
                if fields is not None:   # the number each field was last set at, as this copy knew it when it changed it
                    o["base"] = {f: (fseq.get(self._fkey(name, o["kind"], o["id"], f)) or [0])[0] for f in fields}
            self._remember_order(name, new_rows)
            for chunk in _batches(ops):
                self.state["pending"].append({"id": uuid.uuid4().hex, "ops": chunk})
            self._save()
        self.flush()
        return len(ops)

    def send_extra(self, ops: list[dict]) -> None:
        """Ops that are not document rows (a plan file added): numbered and delivered like edits, never applied to documents."""
        with self.lock:
            self.state["pending"].append({"id": uuid.uuid4().hex, "ops": ops})
            self._save()
        self.flush()

    def connected(self, send: Callable[[dict], bool]) -> None:
        """The link is live and caught up: everything not acknowledged goes out again on this new connection."""
        with self.lock:
            self.gen = uuid.uuid4().hex
            self.send = send
        self.flush()

    def disconnected(self) -> None:
        """The link dropped. A batch handed to the old socket may never have arrived: its mark no longer counts."""
        with self.lock:
            self.send = None
            self.gen = uuid.uuid4().hex

    def flush(self):
        with self.lock:
            gen, send = self.gen, self.send
            pending = [dict(p) for p in self.state["pending"] if p.get("sent") != gen]
        for p in pending:
            if not send or not send({"t": "ops", "id": p["id"], "ops": p["ops"]}):
                return
            with self.lock:
                if self.gen != gen:   # the connection changed while sending: the next one sends it again (the relay numbers a batch id once)
                    return
                for q in self.state["pending"]:
                    if q["id"] == p["id"]:
                        q["sent"] = gen

    # ---- in
    def _mine(self) -> dict:
        """Rows we have unnumbered edits to: row -> the fields (None: the whole row, or its removal). A teammate's earlier-numbered
        edit to one of those fields is skipped here; ours, numbered later, wins on every copy. Other fields of the row merge."""
        out: dict = {}
        for p in self.state["pending"]:
            for o in p["ops"]:
                if "kind" not in o:
                    continue   # a decision record or a plan file (send_extra): no row of a document, nothing of it to protect
                key = (o["doc"], o["kind"], o["id"])
                fields = _fields(o)
                if fields is None or out.get(key, ()) is None:
                    out[key] = None
                else:
                    out[key] = set(out.get(key, set())) | set(fields)
        return out

    RUN_ITEMS = 100   # teammates' consecutive edits applied in one pass over a document (a replay can hold hundreds)

    def remote(self, items: list[dict], strict: bool = True) -> int:
        """Numbered edits from the relay, in order. Ours are acknowledged; teammates' are applied. Returns rows applied.

        Lock order matters: a save on this copy takes the document's lock and then ``self.lock`` (local_write), so applying a
        teammate's edit must never hold ``self.lock`` while it waits for the document's lock (that deadlocked both the save and the
        link whenever the two met). Consecutive teammate edits are applied together, one read and one write of each document per run
        instead of per edit: catching up on hundreds of edits to a big takeoff would otherwise rewrite it hundreds of times."""
        applied = 0
        run: list[tuple[int, str, dict]] = []
        with self.remote_mu:
            with self.lock:
                cursor = self.state["last_seq"]
                seen = set(self.state.get("seen_ids", []))
            for item in items:
                seq = int(item["seq"])
                bid = item.get("id") or ""
                if seq <= cursor:
                    # A number we already passed, shown again (a resend the relay numbered once and announces again): it still
                    # acknowledges our batch if that is what it carries, or the batch waits in the outbox forever.
                    if run:
                        applied += self._flush_run(run)
                    with self.lock:
                        again = next((p for p in self.state["pending"] if bid and p["id"] == bid), None)
                        if again is not None:
                            self._note_fields(again["ops"], seq, self.me[0])
                            self.state["pending"].remove(again)
                            self._seen_id(bid)
                            self._save()
                    continue
                if strict and seq > cursor + 1:
                    # A live edit overtook the catch-up (a teammate reconnected at the same moment): taking it now would skip
                    # every number in between for good. Leave it; the relay sends it again after the missing ones.
                    self.gap = True
                    self.ahead = max(self.ahead, max(int(i["seq"]) for i in items))
                    break
                dup = bool(bid) and bid in seen
                with self.lock:
                    ours = next((p for p in self.state["pending"] if bid and p["id"] == bid), None)
                if ours is not None or dup:
                    # ours, or a batch the relay numbered twice (it does not de-duplicate resends): never applied again, or an older
                    # value would be put back over a newer one on some copies and not others
                    if run:
                        applied += self._flush_run(run)
                    with self.lock:
                        if ours is not None:
                            self._note_fields(ours["ops"], seq, self.me[0])
                            self.state["pending"].remove(ours)
                        self._seen_id(bid)
                        self.state["last_seq"] = seq
                        self._save()
                    seen.add(bid)
                    cursor = seq
                    continue
                run.append((seq, item.get("by") or item.get("email") or "", item))
                seen.add(bid)
                cursor = seq
                if len(run) >= self.RUN_ITEMS:
                    applied += self._flush_run(run)
            if run:
                applied += self._flush_run(run)
        return applied

    def _flush_run(self, run: list) -> int:
        """Apply consecutive teammate edits (each a numbered item), then record them as applied."""
        entries = [(seq, author, item) for seq, author, item in run]
        run.clear()
        n = self._apply_run(entries)
        for seq, author, item in entries:
            for o in item["ops"]:
                if o.get("doc") in ("_files", "_decisions") and self.on_extra:
                    try:
                        self.on_extra(o)
                    except Exception:  # noqa: BLE001 — a file that cannot be fetched now is fetched on the next join
                        log.exception("teams: a teammate's plan file could not be added")
        with self.lock:
            for seq, author, item in entries:
                self._seen_id(item.get("id"))
            self.state["last_seq"] = entries[-1][0]
            self._save()
        return n

    def _apply_run(self, entries: list) -> int:
        n = 0
        for name in DOCS:
            io = self.docs.get(name)
            if io is None or not any(o.get("doc") == name for _, _, item in entries for o in item["ops"]):
                continue
            with io.lock():
                with self.lock:
                    mine = self._mine()   # read under the document's lock: our unsent edits keep their fields
                    order = dict(self.state["order"].get(name, {}))
                current = io.read() or {}
                # The read is this run's own (a fresh parse), the edits replace rows and fields rather than change them in
                # place, and the result is written out at once: the rows share its values instead of copying the whole
                # document twice per batch (a 500-shape import spent 19 s of a teammate's 25 s in those copies).
                rows = encode(name, current, order, share=True) if current else {}
                for seq, author, item in entries:
                    mine_ops = [o for o in item["ops"] if o.get("doc") == name]
                    for o in mine_ops:
                        n += self._apply_one(o, rows, mine, seq, author)
                    with self.lock:
                        self._note_fields(mine_ops, seq, author)   # later edits in this run are judged against what this one set
                doc = decode(name, rows, share=True)
                if doc is None:
                    continue
                for key in UNSYNCED[name]:
                    doc[key] = int((current or {}).get(key) or 0) + 1   # open screens see a new revision and reload
                _keep_local(name, doc, current)
                with self.lock:
                    self._remember_order(name, rows)
                io.write_raw(doc)
        return n

    def _apply_one(self, o: dict, rows: dict, mine: dict, seq: int, author: str) -> int:
        name, key = o["doc"], (o["kind"], o["id"])
        held = mine.get((name, o["kind"], o["id"]), False)   # False: nothing of ours pending; None: all of it; set: those fields
        if held is None:
            return 0   # our own replacement or removal of this row is on its way and will be numbered after this edit
        if o.get("del"):
            if held:   # we have edits to some fields: the row stays and our edits, numbered later, bring it back everywhere
                return 0
            rows.pop(key, None)
            return 1
        local = rows.get(key)
        put = o.get("put") or {}
        fields = _fields(o)
        if put.get("data") is None and fields is not None and local is not None:
            put = {**put, "data": local["data"]}   # a big row sent as its field changes only: merged into our copy below
        if local is None or not isinstance(local["data"], dict) or not isinstance(put.get("data"), dict):
            if put.get("data") is None:
                return 0   # a field change to a row we do not have, sent without the whole row (it was too big): nothing to apply it to
            rows[key] = {"data": copy.deepcopy(put.get("data")), "order_key": put.get("order_key")}
            return 1
        data, order_key = dict(local["data"]), local["order_key"]
        incoming = ({f: o["changed"][f] for f in o["changed"]} if fields is not None
                    else {**put["data"], ORDER: put.get("order_key")})
        gone = set(o.get("removed") or []) if fields is not None else {k for k in data if k not in put["data"]}
        base = o.get("base") or {}
        who = o.get("by_name") or o.get("by") or author or "A teammate"
        with self.lock:
            fseq = self.state.get("fseq", {})
            for f in [*incoming.keys(), *gone]:
                if held and f in held:
                    continue   # ours is numbered after this one and wins; the teammate gets the notice when it arrives
                cur = fseq.get(self._fkey(name, key[0], key[1], f))
                if (fields is not None and f != ORDER and cur and cur[1] == self.me[0] and self.me[0]
                        and (o.get("by") or author) != self.me[0] and cur[0] > int(base.get(f, 0))
                        and incoming.get(f) != data.get(f)):   # the same value on both sides (a default both copies filled in) is no conflict
                    # we set this field, the teammate had not seen that when they changed it, and their edit is numbered later:
                    # theirs is kept on every copy and ours is replaced: tell the person whose value was replaced
                    self._notice(name, key[0], key[1], f, put.get("data"), incoming.get(f), data.get(f), who, seq)
                if f in gone and f not in incoming:
                    if f == ORDER:
                        continue
                    data.pop(f, None)
                elif f == ORDER:
                    order_key = incoming[f]
                else:
                    data[f] = copy.deepcopy(incoming[f])
        rows[key] = {"data": data, "order_key": order_key}
        return 1

    def adopt_snapshot(self, docs: dict[str, dict | None], seq: int, batch_ids=()) -> None:
        """Start again from the team's snapshot taken at number ``seq`` (we were offline past the relay's backlog).

        Our held edits (numbered by nobody yet) are put back on top of the snapshot as the field changes they are, keeping their
        bases: they are sent again and win their fields, and a teammate whose newer value they replace gets the normal notice. Nothing
        we hold is dropped. Afterwards the link continues live from ``seq``."""
        with self.remote_mu:
            done = set(batch_ids or ())
            with self.lock:   # a held batch the relay already numbered (it is inside the snapshot) must not be numbered a second time
                self.state["pending"] = [q for q in self.state["pending"] if q["id"] not in done]
            for name in DOCS:
                snap, io = docs.get(name), self.docs.get(name)
                if not snap or io is None:
                    continue
                with io.lock():
                    with self.lock:
                        held = [o for p in self.state["pending"] for o in p["ops"] if o.get("doc") == name]
                    current = io.read() or {}
                    rows = encode(name, snap, {})
                    for o in held:
                        _replay(rows, o)
                    doc = decode(name, rows)
                    if doc is None:
                        continue
                    for key in UNSYNCED[name]:
                        doc[key] = int(current.get(key) or 0) + 1
                    _keep_local(name, doc, current)
                    with self.lock:
                        self._remember_order(name, rows)
                    io.write_raw(doc)
            with self.lock:
                self.state["last_seq"] = int(seq)
                self.state["fseq"] = {}
                self.gap = False
                self.gen = uuid.uuid4().hex   # everything still held is sent again
                self._save()

    def resync_needed(self) -> None:
        """The relay no longer holds the edits we missed: the link rejoins from the snapshot (Link._rejoin)."""
        with self.lock:
            self.status = "catching_up"


def _replay(rows: dict, o: dict) -> None:
    """One of our held edits applied over rows (it wins: it is numbered after everything in the snapshot)."""
    key = (o["kind"], o["id"])
    put = o.get("put") or {}
    local = rows.get(key)
    if o.get("del"):
        rows.pop(key, None)
    elif "changed" in o and local is not None and isinstance(local["data"], dict) and isinstance(put.get("data"), dict):
        data, order_key = dict(local["data"]), local["order_key"]
        for f, v in o["changed"].items():
            if f == ORDER:
                order_key = v
            else:
                data[f] = copy.deepcopy(v)
        for f in o.get("removed") or []:
            data.pop(f, None)
        rows[key] = {"data": data, "order_key": order_key}
    elif put.get("data") is not None:
        rows[key] = {"data": copy.deepcopy(put.get("data")), "order_key": put.get("order_key")}


# ------------------------------------------------------------------------------------------------ the connection
class Link:
    """One WebSocket to the relay for one shared project, reconnecting with backoff, on its own thread."""

    REJOIN_WAIT = 20.0    # seconds before trying the snapshot again when it could not be fetched or is still too old
    REFUSED_WAIT = 60.0   # seconds before asking again after "not paid" / "no seat" (tests shorten it)

    def __init__(self, project: Project, key, member: str, name: str, url: str | None = None, refresh_key=None):
        """``key`` is the sign-in token, or a function that returns the *current* one ('' while Teams is not available to this
        person). Tokens last minutes: every (re)connect asks again, so a reconnect an hour later does not present a dead one.
        ``refresh_key``: () -> a new token, called when the relay refuses the current one as "unauthorized" (it expired before
        the app's own clock said so): the link reconnects at once with it, and waits only when that is refused too."""
        self.p, self.key, self.member, self.name = project, key, member, name
        self.refresh_key, self.refreshed = refresh_key, False
        project.me = (member, name)
        self.url = (url or relay_url()) + f"/v1/live?project={project.project_id}"
        self.stop_event = threading.Event()
        self.ws = None
        self.send_lock = threading.Lock()
        self.error: dict | None = None
        self.gap_rounds, self.gap_open, self.hello_out = 0, False, False
        self.last_rejoin = 0.0
        self.thread = threading.Thread(target=self._run, name=f"teams-{project.project_id}", daemon=True)

    def start(self):
        self.thread.start()
        return self

    def stop(self):
        self.stop_event.set()
        try:
            if self.ws:
                self.ws.close()
        except Exception:  # noqa: BLE001
            pass

    def _send(self, msg: dict) -> bool:
        ws = self.ws
        if ws is None:
            return False
        try:
            with self.send_lock:
                ws.send(json.dumps(msg))
            return True
        except Exception:  # noqa: BLE001
            return False

    def _rejoin(self) -> None:
        """Too far behind to replay: take the team's latest snapshot (``p.rejoin``, which the app supplies), put our held edits back
        on top, and ask the relay for everything after the snapshot's number. A relay that still answers resync (the snapshot is
        itself too old) is asked again after a pause, when a newer snapshot may exist; held edits are never dropped meanwhile."""
        def work():
            gap = self.REJOIN_WAIT - (time.time() - self.last_rejoin)
            if gap > 0 and self.stop_event.wait(gap):   # asked again right after a rejoin: the snapshot is too old; give a newer one time
                return
            self.last_rejoin = time.time()
            try:
                if self.p.rejoin is None:
                    raise RuntimeError("no rejoin handler")
                self.p.rejoin()
            except Exception:  # noqa: BLE001 — the relay or the snapshot is not reachable now: try again shortly
                log.exception("teams: rejoining from the snapshot failed")
                if not self.stop_event.wait(self.REJOIN_WAIT):
                    self._rejoin()
                return
            self.hello_out = True
            self._send({"t": "hello", "since": self.p.state["last_seq"]})
        threading.Thread(target=work, name=f"teams-rejoin-{self.p.project_id}", daemon=True).start()

    def presence(self, state: dict) -> bool:
        return self._send({"t": "presence", "state": state})

    def signal(self, data: dict) -> bool:
        return self._send({"t": "signal", "data": data})

    def _run(self):
        from websockets.sync.client import connect

        backoff = 1.0
        while not self.stop_event.is_set():
            try:
                key = self.key() if callable(self.key) else self.key
                if not key:
                    # signed out, or the company does not pay for Teams right now: edits wait in the outbox; look again shortly
                    self.p.status = "teams_required"
                    self.error = {"t": "error", "code": "teams_required", "message": "Teams is not available on this account right now."}
                    self.stop_event.wait(min(self.REFUSED_WAIT, 15))
                    continue
                import ka_terms
                try:
                    ka_terms.require_accepted("teams relay", has_account=True)
                except ka_terms.TermsRequired as e:
                    # the Terms come first: edits wait in the outbox, nothing is sent until the account accepts them
                    self.p.status = "terms_required"
                    self.error = {"t": "error", "code": "terms_required", "message": str(e)}
                    self.stop_event.wait(min(self.REFUSED_WAIT, 15))
                    continue
                headers = {"Authorization": f"Bearer {key}", "X-KA-Member": self.member, "X-KA-Member-Name": self.name}
                with connect(self.url, additional_headers=headers, open_timeout=10, max_size=RECEIVE_MAX) as ws:
                    self.ws = ws
                    for raw in ws:
                        m = json.loads(raw)
                        t = m.get("t")
                        if t == "error":
                            self.error = m
                            self.p.status = m.get("code", "error")
                            if m.get("code") == "unauthorized" and self.refresh_key is not None and not self.refreshed:
                                self.refreshed = True
                                if self.refresh_key():
                                    break                 # the token expired: reconnect now with the fresh one
                            if m.get("code") in ("teams_required", "seats_full", "unauthorized", "member_required"):
                                self.stop_event.wait(self.REFUSED_WAIT)   # not paid / no seat: ask again in a minute, not in a loop
                            break
                        if t == "welcome":
                            self.error = None
                            self.refreshed = False
                            self.p.peers = {x["conn"]: x for x in m.get("here", [])}
                            self.p.status = "catching_up"
                            self.p.gap = False
                            self.gap_rounds, self.gap_open, self.hello_out = 0, False, True   # this hello is the one in flight
                            self._send({"t": "hello", "since": self.p.state["last_seq"]})
                        elif t == "ops":
                            before = self.p.state["last_seq"]
                            self.p.remote(m.get("items") or [], strict=self.gap_rounds < 3)
                            if self.p.state["last_seq"] > before:
                                self.gap_open = False
                                self.gap_rounds = 0   # moving forward: only a relay that never fills a gap is given up on
                            if self.p.gap:
                                self.p.gap = False
                                self.gap_open = True
                                if not self.hello_out:   # one request at a time: the answer will bring everything that was held back
                                    self.hello_out = True
                                    self._send({"t": "hello", "since": self.p.state["last_seq"]})
                        elif t == "synced":
                            self.hello_out = False
                            if self.gap_open:   # the relay answered and the gap is still there
                                self.gap_open = False
                                self.gap_rounds += 1
                            if self.p.state["last_seq"] < self.p.ahead and self.gap_rounds < 3:
                                # Edits numbered after the relay cut this catch-up arrived live first and were held back; the
                                # catch-up moved us forward but not up to them. Ask again now: waiting for another edit to reopen
                                # the gap left this copy "live" and behind (integration 2026-11-20: 3 of 18 runs never converged).
                                self.gap_rounds += 1
                                self.hello_out = True
                                self._send({"t": "hello", "since": self.p.state["last_seq"]})
                                continue
                            self.p.ahead = 0
                            self.p.status = "live"
                            if not self.p.send:
                                self.p.connected(self._send)
                            backoff = 1.0
                        elif t == "ping":
                            self._send({"t": "pong"})   # the relay's own keep-alive: answered, or it may drop a quiet connection
                        elif t == "resync":
                            self.p.resync_needed()
                            self._rejoin()
                        elif t == "joined":
                            self.p.peers[m["conn"]] = {k: m.get(k) for k in ("conn", "email", "name")}
                        elif t == "left":
                            self.p.peers.pop(m.get("conn"), None)
                        elif t == "presence":
                            peer = self.p.peers.setdefault(m["conn"], {k: m.get(k) for k in ("conn", "email", "name")})
                            peer["presence"], peer["at"] = m.get("state"), time.time()
                        elif t == "signal":
                            peer = self.p.peers.setdefault(m["conn"], {k: m.get(k) for k in ("conn", "email", "name")})
                            peer["signal"], peer["signal_at"] = m.get("data"), time.time()
            except Exception as e:  # noqa: BLE001 — offline, relay restarting: edits wait in the outbox
                log.info("teams relay link for %s: %s", self.p.project_id, type(e).__name__)
            finally:
                self.ws = None
                self.p.disconnected()   # whatever was not numbered yet is sent again on the next connection
                if self.p.status in ("live", "catching_up"):
                    self.p.status = "offline"
            self.stop_event.wait(backoff)
            backoff = min(backoff * 2, 30.0)
