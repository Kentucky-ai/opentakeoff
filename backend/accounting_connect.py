"""QuickBooks Online and Microsoft 365 connectors for the cost library drop (behind OTP_CONNECT_PIECES=1).

One allowed read per call runs in ``mcp/scripts/pieces_cli.mjs`` (Activepieces pieces, MIT) the way os_reading.py runs
its Node readers: JSON on stdin, JSON on stdout. The sidecar builds every URL itself and refuses other hosts.

Tokens: sealed on this computer with the workspace key (sealed_store), under ``secrets/connect/<provider>.enc``. The
OAuth sign-in itself runs on the Kentucky AI platform (it holds the client secrets) and is not built here: see
``authorize_url``. Nothing here refreshes a token; an expired one answers "connect again".
"""
from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

import config
from deps import require_auth

router = APIRouter()
_CLI = Path(__file__).resolve().parent.parent / "mcp" / "scripts" / "pieces_cli.mjs"
TIMEOUT_S = 60.0
PROVIDERS = {"quickbooks": "QuickBooks", "microsoft": "Microsoft 365"}
PAGE = 1000
MAX_PAGES = 50


class ConnectError(Exception):
    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.message, self.status = message, status


def enabled() -> bool:
    return os.environ.get("OTP_CONNECT_PIECES", "").strip() == "1"


# ── sidecar ───────────────────────────────────────────────────────────────────────────────────────────────────────
def run_piece(payload: dict) -> object:
    """One sidecar call; returns its ``data`` or raises ConnectError with its short message."""
    import platform_compat
    node = platform_compat.node_bin()
    if not node:
        raise ConnectError("Node.js is needed for the QuickBooks and Microsoft 365 connectors", 503)
    try:
        proc = subprocess.run([node, str(_CLI)], input=json.dumps(payload).encode(), capture_output=True,
                              timeout=TIMEOUT_S, check=False, env=_clean_env())
    except subprocess.TimeoutExpired as error:
        raise ConnectError("the connector timed out") from error
    try:
        out = json.loads(proc.stdout or b"{}")
    except ValueError:
        out = {}
    if not out.get("ok"):
        raise ConnectError(str(out.get("error") or "the connector call failed")[:300])
    return out.get("data")


def _clean_env() -> dict:
    keep = ("PATH", "HOME", "USERPROFILE", "SYSTEMROOT", "TEMP", "TMP", "TMPDIR", "NODE_EXTRA_CA_CERTS", "HTTPS_PROXY",
            "HTTP_PROXY", "NO_PROXY", "https_proxy", "http_proxy", "no_proxy", "SSL_CERT_FILE")
    return {k: v for k, v in os.environ.items() if k in keep}


# ── tokens ────────────────────────────────────────────────────────────────────────────────────────────────────────
def _path(provider: str) -> Path:
    if provider not in PROVIDERS:
        raise ValueError("unknown provider")
    return Path(config.WORKSPACE_DIR) / "secrets" / "connect" / f"{provider}.enc"


def save_connection(provider: str, data: dict) -> None:
    """Seal a connection ({access_token, expires_at, realm_id?, refresh_token?}); the platform sign-in calls this."""
    import sealed_store
    p = _path(provider)
    p.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(p.parent, 0o700)
    sealed = sealed_store._fernet().encrypt(json.dumps(data).encode())
    fd, tmp = tempfile.mkstemp(prefix="conn-", dir=p.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(sealed)
        os.replace(tmp, p)
    finally:
        Path(tmp).unlink(missing_ok=True)


def load_connection(provider: str) -> dict:
    """The sealed connection, {} when none or unreadable (a rotated workspace key reads as not connected)."""
    import sealed_store
    p = _path(provider)
    try:
        return json.loads(sealed_store._fernet().decrypt(p.read_bytes())) if p.exists() else {}
    except Exception:  # noqa: BLE001
        return {}


def disconnect(provider: str) -> None:
    _path(provider).unlink(missing_ok=True)


def connected(provider: str) -> bool:
    return bool(load_connection(provider).get("access_token"))


def authorize_url(provider: str) -> str:
    """Where the person signs in. The sign-in runs on the Kentucky AI platform like the mailbox one (mailboxes/oauth.py);
    until the owner registers the app and sets OTP_CONNECT_BROKER, there is no sign-in to send anyone to."""
    if provider not in PROVIDERS:
        raise ConnectError("unknown provider", 404)
    broker = os.environ.get("OTP_CONNECT_BROKER", "").strip().rstrip("/")
    if not broker:
        raise ConnectError(f"The owner has not registered the {PROVIDERS[provider]} app yet", 501)
    return f"{broker}/connect/{provider}/start"


def _token(provider: str) -> tuple[str, dict]:
    conn = load_connection(provider)
    token = conn.get("access_token") or ""
    if not token:
        raise ConnectError(f"{PROVIDERS[provider]} is not connected", 409)
    if float(conn.get("expires_at") or 0) and float(conn["expires_at"]) < time.time():
        raise ConnectError(f"The {PROVIDERS[provider]} sign-in expired; connect again", 409)
    return token, conn


# ── QuickBooks ────────────────────────────────────────────────────────────────────────────────────────────────────
def _rows(token: str, realm: str, entity: str, where: str = "", sandbox: bool = False) -> list[dict]:
    out: list[dict] = []
    for page in range(MAX_PAGES):
        query = f"select * from {entity}{where} startposition {1 + page * PAGE} maxresults {PAGE}"
        data = run_piece({"action": "qb_query", "token": token, "realm_id": realm, "query": query, "sandbox": sandbox}) or {}
        batch = ((data.get("QueryResponse") or {}).get(entity)) or []
        out.extend(batch)
        if len(batch) < PAGE:
            break
    return out


def _number(v) -> float | None:
    try:
        return float(v) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None


def qb_items(token: str, realm: str, sandbox: bool = False) -> list[dict]:
    """Active items as cost library rows: unit_cost is the item's purchase cost, else its sales price."""
    rows = []
    for item in _rows(token, realm, "Item", " where Active = true", sandbox):
        if item.get("Type") == "Category":
            continue
        cost = _number(item.get("PurchaseCost"))
        if not cost:
            cost = _number(item.get("UnitPrice"))
        stamp = str((item.get("MetaData") or {}).get("LastUpdatedTime") or "")
        rows.append({"name": item.get("FullyQualifiedName") or item.get("Name") or "", "code": item.get("Sku") or "",
                     "unit_cost": cost, "type": item.get("Type") or "",
                     "description": item.get("PurchaseDesc") or item.get("Description") or "", "as_of": stamp[:10]})
    return [r for r in rows if r["name"]]


def qb_bills(token: str, realm: str, since: str, sandbox: bool = False) -> list[dict]:
    """What was actually paid: the item lines of bills dated ``since`` (YYYY-MM-DD) or later."""
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", since or ""):
        raise ConnectError("since must be a date like 2026-01-01", 400)
    paid = []
    for bill in _rows(token, realm, "Bill", f" where TxnDate >= '{since}'", sandbox):
        vendor = (bill.get("VendorRef") or {}).get("name") or ""
        ref = bill.get("DocNumber") or bill.get("Id") or ""
        for line in bill.get("Line") or []:
            detail = line.get("ItemBasedExpenseLineDetail")
            if not detail:
                continue   # account-based lines carry no item or quantity
            price = _number(detail.get("UnitPrice"))
            qty = _number(detail.get("Qty"))
            if price is None and qty and _number(line.get("Amount")) is not None:
                price = round(float(line["Amount"]) / qty, 4)
            if price is None:
                continue
            paid.append({"name": (detail.get("ItemRef") or {}).get("name") or line.get("Description") or "",
                         "vendor": vendor, "date": bill.get("TxnDate") or "", "qty": qty, "unit_price": price,
                         "ref": str(ref)})
    return [p for p in paid if p["name"]]


# ── Microsoft 365 ─────────────────────────────────────────────────────────────────────────────────────────────────
def excel_workbooks(token: str, drive: str = "") -> list[dict]:
    data = run_piece({"action": "excel_list_workbooks", "token": token, **({"drive": drive} if drive else {})})
    return [{"id": w.get("id"), "name": w.get("name"), "webUrl": w.get("webUrl")} for w in (data or []) if w.get("id")]


def excel_download(token: str, workbook_id: str, drive: str = "") -> bytes:
    data = run_piece({"action": "excel_download", "token": token, "workbook_id": workbook_id,
                      **({"drive": drive} if drive else {})}) or {}
    try:
        return base64.b64decode(data.get("data_b64") or "", validate=True)
    except ValueError as error:
        raise ConnectError("the file could not be read") from error


# ── routes ────────────────────────────────────────────────────────────────────────────────────────────────────────
def _guard() -> None:
    if not enabled():
        raise HTTPException(status_code=404, detail="The QuickBooks and Microsoft 365 connectors are not turned on")


def _fail(error: ConnectError) -> HTTPException:
    return HTTPException(status_code=error.status if error.status in (400, 404, 409, 501, 503) else 502, detail=error.message)


class QuickBooksImport(BaseModel):
    since: str = ""


class Download(BaseModel):
    id: str
    name: str = "workbook.xlsx"


@router.get("/api/library/connect")
def connect_status(_: None = Depends(require_auth)) -> dict:
    on = enabled()
    return {"enabled": on, "quickbooks": {"connected": on and connected("quickbooks")},
            "microsoft": {"connected": on and connected("microsoft")}}


@router.post("/api/library/connect/quickbooks/import")
def quickbooks_import(body: QuickBooksImport, request: Request, _: None = Depends(require_auth)) -> dict:
    _guard()
    import library_api
    library_api._admin(request)
    try:
        token, conn = _token("quickbooks")
        realm = str(conn.get("realm_id") or "")
        if not realm:
            raise ConnectError("QuickBooks is connected without a company; connect again", 409)
        sandbox = bool(conn.get("sandbox"))
        since = body.since or time.strftime("%Y-%m-%d", time.gmtime(time.time() - 365 * 86400))
        return {"rows": qb_items(token, realm, sandbox), "paid": qb_bills(token, realm, since, sandbox)}
    except ConnectError as e:
        raise _fail(e) from e


@router.get("/api/library/connect/microsoft/workbooks")
def microsoft_workbooks(_: None = Depends(require_auth)) -> dict:
    _guard()
    try:
        return {"workbooks": excel_workbooks(_token("microsoft")[0])}
    except ConnectError as e:
        raise _fail(e) from e


@router.post("/api/library/connect/microsoft/download")
def microsoft_download(body: Download, request: Request, _: None = Depends(require_auth)) -> dict:
    _guard()
    import library_api
    library_api._admin(request)
    try:
        data = excel_download(_token("microsoft")[0], body.id)
    except ConnectError as e:
        raise _fail(e) from e
    name = re.sub(r"[^\w .-]", "_", body.name)[:120] or "workbook.xlsx"
    return {"filename": name if name.lower().endswith(".xlsx") else name + ".xlsx", "data_b64": base64.b64encode(data).decode()}
