"""Purchase orders to vendors: one numbered record per vendor, made from the awarded bid, sent on a person's click.

owner 2026-10-21: contractors "receive quotes back from vendors" and handle "purchase orders etc." through the mail
connection. ``po.py`` already groups the awarded bid's buy lines by vendor (the PO CSV/XLSX export); here each group
becomes a purchase order with its own life:

  draft → sent → acknowledged → partially_received → received        (cancelled from any open state)

A PO number is the company's ``po_prefix`` + a running number from ``po_start_number`` (Settings → Mail), allocated under
a file lock so two people creating POs at once never get the same number, and never reused. POs exist only on an
awarded (won) project and come from the bid as awarded (bid_freeze), never from a live estimate that moved since.

Sending is ``main.purchase_order_send``: a person's click, through mail_transport (a draft in their own mailbox by
default). A vendor's acknowledgement in the Inbox is offered as a one-click status update (inbox_actions,
``acknowledge_po``). Nothing here sends mail or changes an estimate.
"""
from __future__ import annotations
import durable

import copy
from platform_compat import fcntl
import html
import json
import os
import re
import tempfile
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

from fastapi import HTTPException

import store
from money import ZERO, decimal, text
from project_lock import project_write_lock

STATUSES = ("draft", "sent", "acknowledged", "partially_received", "received", "cancelled")
TRANSITIONS = {"draft": {"sent", "cancelled"},
               "sent": {"acknowledged", "partially_received", "received", "cancelled"},
               "acknowledged": {"partially_received", "received", "cancelled"},
               "partially_received": {"received", "cancelled"},
               "received": set(), "cancelled": set()}
OPEN = ("draft", "sent", "acknowledged", "partially_received")
LINE_FIELDS = ("item", "finish_tag", "category", "cost_code", "qty", "unit", "unit_cost")
_ID = re.compile(r"po_[0-9a-f]{12}")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
_NUMBER_LOCK = threading.Lock()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _dir(project_id: str) -> Path:
    if not store.is_safe_id(project_id) or store.get_project(project_id) is None:
        raise HTTPException(404, "project not found")
    return store.PROJECTS_DIR / project_id / "purchase_orders"


def _path(project_id: str, po_id: str) -> Path:
    if not _ID.fullmatch(po_id or ""):
        raise HTTPException(404, "purchase order not found")
    return _dir(project_id) / f"{po_id}.json"


def _write(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as output:
            json.dump(value, output, indent=2, allow_nan=False)
            output.flush()
            os.fsync(output.fileno())
        durable.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


# ── numbering ─────────────────────────────────────────────────────────────────

def _counter_path() -> Path:
    import config
    return Path(config.WORKSPACE_DIR) / "purchase_orders" / "counter.json"


def next_number() -> str:
    """The company's next PO number, allocated once: a thread lock for this process and an exclusive file lock across
    processes, read-increment-write while holding both. A number is never handed out twice, cancelled or not."""
    import settings
    conf = settings.get_settings()
    prefix = str(conf.get("po_prefix") if conf.get("po_prefix") is not None else "PO-")
    start = max(1, int(conf.get("po_start_number") or 1001))
    path = _counter_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with _NUMBER_LOCK, open(path.with_suffix(".lock"), "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            try:
                last = int(json.loads(path.read_text()).get("last") or 0)
            except (OSError, ValueError, AttributeError):
                last = 0
            number = max(last + 1, start)
            _write(path, {"last": number})
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)
    return f"{prefix}{number}"


# ── records ───────────────────────────────────────────────────────────────────

def _lines(raw, prior: list | None = None) -> list[dict]:
    if not isinstance(raw, list) or len(raw) > 500:
        raise HTTPException(422, "A purchase order may contain at most 500 lines")
    previous = {line["id"]: line for line in (prior or [])}
    out, seen = [], set()
    for entry in raw:
        if not isinstance(entry, dict):
            raise HTTPException(422, "Each purchase-order line must be an object")
        lid = str(entry.get("id") or f"pol-{uuid.uuid4().hex[:10]}")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", lid) or lid in seen:
            raise HTTPException(422, "Purchase-order line IDs must be unique and valid")
        seen.add(lid)
        line = {**previous.get(lid, {}), **{k: entry[k] for k in LINE_FIELDS if k in entry}, "id": lid}
        line["item"] = str(line.get("item") or "").strip()[:300]
        if not line["item"]:
            raise HTTPException(422, "Each purchase-order line needs an item")
        for key, n in (("finish_tag", 60), ("category", 40), ("cost_code", 120), ("unit", 20)):
            line[key] = str(line.get(key) or "")[:n]
        try:
            line["qty"] = None if line.get("qty") in (None, "") else format(decimal(line["qty"]), "f")
            line["unit_cost"] = None if line.get("unit_cost") in (None, "") else format(decimal(line["unit_cost"]), "f")
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        line["extended"] = (text(decimal(line["qty"]) * decimal(line["unit_cost"]))
                            if line["qty"] is not None and line["unit_cost"] is not None else None)
        line["warning"] = str(line.get("warning") or "")[:200]
        out.append(line)
    return out


def _totals(lines: list[dict]) -> dict:
    known = sum((decimal(line["extended"]) for line in lines if line["extended"] is not None), ZERO)
    missing = sum(1 for line in lines if line["extended"] is None)
    return {"known_cost": text(known), "total": text(known) if lines and not missing else None, "unpriced": missing}


def read(project_id: str, po_id: str) -> dict:
    path = _path(project_id, po_id)
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        raise HTTPException(404, "purchase order not found") from None


def list_orders(project_id: str) -> list[dict]:
    directory = _dir(project_id)
    orders = []
    for p in directory.glob("po_*.json") if directory.exists() else []:
        try:
            orders.append(json.loads(p.read_text()))
        except (OSError, ValueError):
            continue
    return sorted(orders, key=lambda o: o.get("created_at") or "")


def _save(project_id: str, value: dict) -> dict:
    value["totals"] = _totals(value["lines"])
    value["revision"] = int(value.get("revision") or 0) + 1
    value["updated_at"] = _now()
    _write(_path(project_id, value["id"]), value)
    return value


def awarded(rec: dict | None) -> bool:
    return bool(rec) and (rec.get("status") == "won" or bool(rec.get("award")))


def vendor_email(project_id: str, vendor: str) -> str:
    """Where this vendor's PO goes: the email on the project's RFQ draft for that vendor, else the first person at a
    company of that name in the contacts directory. Empty when neither knows one."""
    want = re.sub(r"[^a-z0-9]+", " ", (vendor or "").lower()).strip()
    if not want:
        return ""
    try:
        from modules.estimator_guide import pipeline
        model = pipeline.load_model(project_id)
        for d in (getattr(getattr(model, "vendor_rfq", None), "drafts", None) or []) if model else []:
            name = re.sub(r"[^a-z0-9]+", " ", str(d.get("vendor_name") or "").lower()).strip()
            if name == want and _EMAIL.fullmatch(str(d.get("vendor_email") or "")):
                return str(d["vendor_email"])
    except Exception:  # noqa: BLE001 - no RFQ data: try the directory
        pass
    try:
        import contacts
        for company in contacts.directory().get("companies") or []:
            name = re.sub(r"[^a-z0-9]+", " ", str(company.get("name") or "").lower()).strip()
            if name == want:
                for person in company.get("people") or []:
                    if _EMAIL.fullmatch(str(person.get("email") or "")):
                        return str(person["email"])
    except Exception:  # noqa: BLE001 - no directory yet
        pass
    return ""


def create_from_bid(project_id: str, *, actor: str, vendor: str = "") -> dict:
    """Draft POs from the awarded bid, one per vendor that has no open PO on this project yet (``vendor``: only that
    one). Nothing is sent. Refused before the project is won: a PO buys for an awarded job, at the bid's frozen prices."""
    import bid_freeze
    import po
    with project_write_lock(project_id):
        rec = store.get_project(project_id)
        if rec is None:
            raise HTTPException(404, "project not found")
        if not awarded(rec):
            raise HTTPException(409, "Purchase orders come from an awarded bid: mark the project won first.")
        data = po.build_pos(project_id)
        frozen = bid_freeze.latest(project_id)
        open_vendors = {o["vendor"].lower() for o in list_orders(project_id) if o.get("status") in OPEN}
        created, skipped = [], []
        for order in data["orders"]:
            name = order["vendor"]
            if vendor and name.lower() != vendor.lower():
                continue
            if name.lower() in open_vendors:
                skipped.append({"vendor": name, "reason": "an open purchase order for this vendor already exists"})
                continue
            if not order["lines"]:
                continue
            lines = _lines([{**{k: line.get(k) for k in LINE_FIELDS}, "warning": line.get("warning") or ""}
                            for line in order["lines"]])
            value = {"id": "po_" + uuid.uuid4().hex[:12], "number": next_number(), "project_id": project_id,
                     "vendor": name, "vendor_email": vendor_email(project_id, name), "status": "draft",
                     "lines": lines, "currency": data.get("currency") or "USD",
                     "ship_to": str(rec.get("address") or ""), "required_date": "", "expected_date": "", "notes": "",
                     "bid_number": (frozen or {}).get("number"), "created_at": _now(), "created_by": actor,
                     "history": [{"at": _now(), "by": actor, "status": "draft", "note": "made from the awarded bid"}],
                     "sent": [], "acknowledgements": [], "revision": 0}
            created.append(_save(project_id, value))
        if vendor and not created and not skipped:
            raise HTTPException(404, f"The awarded bid has no buy lines for {vendor}.")
        return {"created": created, "skipped": skipped}


EDITABLE_ANY = ("required_date", "expected_date", "notes")
EDITABLE_DRAFT = ("lines", "vendor_email", "ship_to", "vendor")


def update(project_id: str, po_id: str, body: dict, *, actor: str) -> dict:
    if not isinstance(body, dict):
        raise HTTPException(422, "body must be an object")
    unknown = set(body) - set(EDITABLE_ANY) - set(EDITABLE_DRAFT) - {"revision"}
    if unknown:
        raise HTTPException(422, f"not editable: {', '.join(sorted(unknown))}")
    with project_write_lock(project_id):
        value = read(project_id, po_id)
        if "revision" in body and body["revision"] != value.get("revision"):
            raise HTTPException(409, "This purchase order changed since you opened it; reload it.")
        if value["status"] not in OPEN:
            raise HTTPException(409, f"A {value['status']} purchase order is closed.")
        if value["status"] != "draft" and any(k in body for k in EDITABLE_DRAFT):
            raise HTTPException(409, "Lines, vendor and ship-to change only while the purchase order is a draft.")
        for key in ("required_date", "expected_date"):
            if key in body:
                v = str(body[key] or "")
                if v and not _DATE.fullmatch(v):
                    raise HTTPException(422, f"{key} must be YYYY-MM-DD")
                value[key] = v
        if "notes" in body:
            value["notes"] = str(body["notes"] or "")[:4000]
        if "vendor_email" in body:
            v = str(body["vendor_email"] or "").strip()
            if v and not _EMAIL.fullmatch(v):
                raise HTTPException(422, "vendor_email is not an email address")
            value["vendor_email"] = v
        if "ship_to" in body:
            value["ship_to"] = str(body["ship_to"] or "")[:400]
        if "vendor" in body:
            name = str(body["vendor"] or "").strip()[:200]
            if not name:
                raise HTTPException(422, "vendor needs a name")
            value["vendor"] = name
        if "lines" in body:
            value["lines"] = _lines(body["lines"], value["lines"])
        value["history"].append({"at": _now(), "by": actor, "status": value["status"], "note": "edited"})
        return _save(project_id, value)


def transition(project_id: str, po_id: str, status: str, *, actor: str, note: str = "", expected_date: str = "",
               revision: int | None = None) -> dict:
    if status not in STATUSES:
        raise HTTPException(422, f"status must be one of {', '.join(STATUSES)}")
    if expected_date and not _DATE.fullmatch(expected_date):
        raise HTTPException(422, "expected_date must be YYYY-MM-DD")
    with project_write_lock(project_id):
        value = read(project_id, po_id)
        if revision is not None and revision != value.get("revision"):
            raise HTTPException(409, "This purchase order changed since you opened it; reload it.")
        if status not in TRANSITIONS[value["status"]]:
            raise HTTPException(409, f"A {value['status'].replace('_', ' ')} purchase order cannot become "
                                     f"{status.replace('_', ' ')}.")
        if status == "sent" and not value["lines"]:
            raise HTTPException(409, "An empty purchase order cannot be sent.")
        value["status"] = status
        if expected_date:
            value["expected_date"] = expected_date
        value["history"].append({"at": _now(), "by": actor, "status": status, "note": str(note or "")[:500]})
        return _save(project_id, value)


def record_sent(project_id: str, po_id: str, *, actor: str, to: list[str], via: str, drafted: bool) -> dict:
    """The send route's bookkeeping: the email (or the draft in the person's mailbox) is logged, and a draft PO becomes
    sent. A PO already sent (a re-send) keeps its status."""
    with project_write_lock(project_id):
        value = read(project_id, po_id)
        value["sent"].append({"at": _now(), "by": actor, "to": to, "via": via, "drafted": drafted})
        if value["status"] == "draft":
            value["status"] = "sent"
            value["history"].append({"at": _now(), "by": actor, "status": "sent",
                                     "note": "drafted in the sender's mailbox" if drafted else f"emailed via {via}"})
        return _save(project_id, value)


def acknowledge(project_id: str, po_id: str, *, actor: str, message_id: str, ship_date: str = "",
                backorders: list[str] | None = None, note: str = "") -> dict:
    """A vendor's acknowledgement (Inbox, on a person's click): a sent PO becomes acknowledged with the ship date it
    states; one already acknowledged or receiving just logs it."""
    with project_write_lock(project_id):
        value = read(project_id, po_id)
        if value["status"] in ("received", "cancelled"):
            raise HTTPException(409, f"{value['number']} is {value['status']}; nothing to acknowledge.")
        entry = {"at": _now(), "by": actor, "message_id": message_id, "ship_date": ship_date if _DATE.fullmatch(ship_date or "") else "",
                 "backorders": [str(b)[:300] for b in (backorders or [])][:40], "note": str(note or "")[:800]}
        value["acknowledgements"].append(entry)
        if entry["ship_date"]:
            value["expected_date"] = entry["ship_date"]
        if value["status"] in ("draft", "sent"):
            value["status"] = "acknowledged"
            value["history"].append({"at": _now(), "by": actor, "status": "acknowledged",
                                     "note": "the vendor's acknowledgement" + (f", ships {entry['ship_date']}" if entry["ship_date"] else "")})
        return _save(project_id, value)


def _key(number: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(number or "").upper())


def find_by_number(number: str) -> tuple[str, dict] | None:
    """The project and PO a number names (spaces, dashes and case ignored), across every project. None when no PO
    has it or when two do (the person picks)."""
    want = _key(number)
    if not want:
        return None
    hits = []
    for rec in store.list_projects():
        pid = rec.get("id")
        if not pid or not store.is_safe_id(pid):
            continue
        directory = store.PROJECTS_DIR / pid / "purchase_orders"
        for p in directory.glob("po_*.json") if directory.exists() else []:
            try:
                value = json.loads(p.read_text())
            except (OSError, ValueError):
                continue
            if _key(value.get("number")) == want:
                hits.append((pid, value))
    return hits[0] if len(hits) == 1 else None


def numbers_in(text_: str) -> list[str]:
    """PO-looking numbers a message mentions: the company prefix + digits, or 'PO' / 'P.O.' / 'purchase order' followed
    by a number."""
    import settings
    prefix = re.escape(str(settings.get_settings().get("po_prefix") or "PO-").strip())
    found = re.findall(rf"(?i)\b{prefix}\s?\d{{2,}}\b", text_ or "") if prefix else []
    found += [f"{m}" for m in re.findall(r"(?i)\b(?:P\.?O\.?|purchase\s+order)\s*(?:#|no\.?|number)?\s*:?\s*([A-Z]{0,4}-?\d{3,})\b", text_ or "")]
    return list(dict.fromkeys(found))


# ── the document ──────────────────────────────────────────────────────────────

def document_html(project_id: str, value: dict) -> str:
    import bid_freeze
    import company_library
    esc = lambda v: html.escape(str(v if v not in (None, "") else "—"))
    rec = store.get_project(project_id) or {}
    conf = bid_freeze.settings_for(project_id)
    logo = company_library.letterhead_data_uri()
    rows = "".join("<tr>" + "".join(f"<td>{esc(line.get(k))}</td>" for k in
                                  ("item", "finish_tag", "qty", "unit", "unit_cost", "extended")) + "</tr>"
                   for line in value["lines"])
    totals = value.get("totals") or _totals(value["lines"])
    total = (f"<tr><th>Total ({esc(value['currency'])})</th><th>{esc(totals['total'])}</th></tr>" if totals.get("total") is not None
             else f"<tr><th>Known cost ({esc(value['currency'])}) — {totals['unpriced']} line(s) unpriced</th><th>{esc(totals['known_cost'])}</th></tr>")
    company = " · ".join(x for x in (conf.get("company_name"), conf.get("company_address"), conf.get("company_phone"),
                                     conf.get("company_email")) if x)
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>{esc(value['number'])}</title>
<style>@page{{size:Letter;margin:16mm}}body{{font:11px sans-serif;color:#182233}}h1{{font-size:22px;margin:6px 0}}table{{width:100%;border-collapse:collapse;margin:14px 0}}th,td{{padding:6px;border-bottom:1px solid #ddd;text-align:left}}.grid td{{border:0;padding:2px 12px 2px 0;vertical-align:top}}.logo{{max-height:64px;max-width:240px}}thead{{display:table-header-group}}tr{{break-inside:avoid}}</style></head>
<body>{f'<img class="logo" src="{esc(logo)}">' if logo else ''}<p>{esc(company)}</p>
<h1>Purchase order {esc(value['number'])}</h1>
<table class="grid"><tr><td><b>Vendor</b><br>{esc(value['vendor'])}<br>{esc(value.get('vendor_email'))}</td>
<td><b>Ship to</b><br>{esc(value.get('ship_to'))}</td>
<td><b>Project</b><br>{esc(rec.get('name') or project_id)}</td>
<td><b>Date</b><br>{esc((value.get('created_at') or '')[:10])}<br><b>Required by</b><br>{esc(value.get('required_date'))}</td></tr></table>
<table><thead><tr><th>Item</th><th>Tag</th><th>Qty</th><th>Unit</th><th>Unit cost</th><th>Extended</th></tr></thead><tbody>{rows}</tbody></table>
<table>{total}</table>
<p>{esc(value.get('notes')) if value.get('notes') else ''}</p>
<p>Please confirm this order, the ship date and any backorders by reply, quoting {esc(value['number'])}.</p></body></html>"""


def document_pdf(project_id: str, value: dict) -> bytes:
    from pdf_render import html_to_pdf
    with tempfile.TemporaryDirectory() as folder:
        src, dst = Path(folder) / "po.html", Path(folder) / "po.pdf"
        src.write_text(document_html(project_id, value), encoding="utf-8")
        if not html_to_pdf(src, dst):
            raise HTTPException(503, "PDF renderer unavailable — use the HTML copy")
        return dst.read_bytes()


def public(value: dict) -> dict:
    return copy.deepcopy(value)
