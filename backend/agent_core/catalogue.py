"""Kentucky AI's per-company tool catalogue (``GET /api/ka/v1/tools``, schema ``kentucky.tools.v1``, platform 845ab63)
as agent tools, with no per-model code.

The answer is ``{schema, version, company_id, tools: [...]}`` with an ETag (``If-None-Match`` -> 304). Each tool has:

- ``name`` (``^[a-z0-9_]{1,64}$``), ``title`` and ``description`` (with the price per call);
- ``access`` "use" (in My models; the only ones listed by default) or "add", ``source`` "own" | "hosted" | "builtin";
- ``input_schema`` (JSON Schema 2020-12) and ``output`` ``{summary, schema?, shape?, classes?}``;
- ``model`` ``{slug, name, version, task, page_url, price_per_call_usd, provider_name?}`` (absent on platform tools such
  as ``usage`` and ``list_models``), plus ``slug`` and ``in_my_models``;
- ``http`` ``{method: GET|POST, path, path_params: [...], body: json|query|none}``: how to call it. The path params are
  substituted into the path, then the remaining arguments go as a JSON body, as query parameters or not at all, e.g.
  ``<slug>_predict`` -> ``POST /api/ka/v1/models/<slug>/predict``, ``usage`` -> ``GET /api/ka/v1/usage?period=month``.

Errors: 401 without credentials, 403 for a bad key or missing scope, 402 for a paid feature that is not on. The MCP
server's forwarder (``ka_tools.py`` / ``mcp/app/kentucky.js`` on the MCP branch) implements the same contract; the two
converge on one implementation (docs/AGENT_ARCHITECTURE.md). A detector's answer becomes canvas suggestions through
``adapter.py``.
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

log = logging.getLogger("spline.agent_core")

@dataclass
class Entry:
    name: str
    title: str
    description: str
    input_schema: dict
    kind: str = "model"                 # detector | graph | extension | model
    task: str = ""                      # detect | segment | trace | ... (what the output geometry is)
    classes: list = field(default_factory=list)
    price: dict = field(default_factory=dict)
    access: str = "use"                 # use | add
    output: str = ""
    http: dict = field(default_factory=dict)
    source: str = ""
    slug: str = ""

    @property
    def runnable(self) -> bool:
        return self.access == "use" and self.kind != "extension" and bool(self.http.get("path"))

    def price_text(self) -> str:
        p = self.price or {}
        if not p.get("usd"):
            return "no charge"
        usd = float(p["usd"])
        amount = f"{usd * 100:g}¢" if usd < 1 else f"${usd:,.2f}"
        return f"{amount} per {p.get('per') or 'call'}"

    def card(self) -> dict:
        """What the agent reads about the entry (search results, the models list)."""
        return {"name": self.name, "title": self.title, "kind": self.kind, "task": self.task,
                "description": self.description, "classes": self.classes, "price": self.price_text(),
                "access": self.access, "input_schema": self.input_schema, "output": self.output}


NAME = re.compile(r"^[a-z0-9_]{1,64}$")
# the Plan Indexer's job tools: the app runs indexing itself (plan_indexer_client); the agent reads the record instead
APP_RUN = ("plan_indexer_",)


def parse(body: dict) -> tuple[list[Entry], dict]:
    """(entries, meta) from a catalogue answer. Malformed entries are skipped, never fatal."""
    out = []
    for e in (body or {}).get("tools") or []:
        try:
            name = str(e["name"]).strip()
            if not NAME.match(name):
                continue
            schema = e.get("input_schema") if isinstance(e.get("input_schema"), dict) else {"type": "object"}
            schema.setdefault("type", "object")
            model = e.get("model") if isinstance(e.get("model"), dict) else {}
            output = e.get("output") if isinstance(e.get("output"), dict) else {"summary": str(e.get("output") or "")}
            usd = model.get("price_per_call_usd")
            price = {"usd": float(usd), "per": "call"} if usd is not None else dict(e.get("price") or {})
            in_mine = e.get("in_my_models")
            access = "add" if e.get("access") == "add" or in_mine is False else "use"
            out.append(Entry(name=name, title=str(e.get("title") or model.get("name") or name),
                             description=str(e.get("description") or "")[:600], input_schema=schema,
                             kind="extension" if name.startswith(APP_RUN) else ("model" if model else "platform"),
                             task=str(model.get("task") or e.get("task") or ""),
                             classes=[str(c) for c in (output.get("classes") or e.get("classes") or [])][:60],
                             price=price, access=access, output=str(output.get("summary") or "")[:300],
                             http=dict(e.get("http") or {}), source=str(e.get("source") or ""),
                             slug=str(e.get("slug") or model.get("slug") or "")))
        except (KeyError, TypeError, AttributeError, ValueError):
            continue
    meta = {"owner_name": (body or {}).get("owner_name") or "", "can_add_paid": bool((body or {}).get("can_add_paid")),
            "etag": (body or {}).get("etag") or (body or {}).get("version")}
    return out, meta


SCHEMA = "kentucky.tools.v1"
TIMEOUT_S = 15
CALL_TIMEOUT_S = 290       # a cold plan model takes ~2 min to start: the platform waits up to 240 s
_SEGMENT = re.compile(r"^[A-Za-z0-9_.:~-]{1,200}$")

_lock = threading.Lock()
_cache: dict = {}        # credential fingerprint -> {"etag", "body", "at"}


class ToolCallError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code


def _platform() -> str:
    import ka_account
    return ka_account.platform_url()


def _credential() -> tuple[str, str]:
    import kentucky_link
    return kentucky_link.credential()


def _fingerprint(key: str) -> str:
    import hashlib
    return hashlib.sha256(key.encode()).hexdigest()[:16]


def _request(method: str, url: str, key: str, *, body: bytes | None = None, headers: dict | None = None,
             timeout: float = TIMEOUT_S) -> tuple[int, dict, bytes]:
    req = urllib.request.Request(url, data=body, method=method, headers={
        "Authorization": f"Bearer {key}", "Accept": "application/json", "User-Agent": "opentakeoff-premium-mcp",
        **({"Content-Type": "application/json"} if body is not None else {}), **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        raw = e.read() or b""
        if e.code in (401, 403) and not getattr(_request, "_retrying", False):
            # an access token refused as expired (401, or 403 "unauthorized"): refresh once and send again
            try:
                import ka_account
                parsed = json.loads(raw or b"{}")
                fresh = ka_account.refreshed_token() if ka_account.expired_token(e.code, parsed) else ""
            except (ValueError, ImportError):
                fresh = ""
            if fresh:
                _request._retrying = True
                try:
                    return _request(method, url, fresh, body=body, headers=headers, timeout=timeout)
                finally:
                    _request._retrying = False
        return e.code, dict(e.headers or {}), raw
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise ToolCallError(503, "offline", f"Kentucky AI can't be reached right now ({type(e).__name__}).") from e


def catalogue(if_none_match: str | None = None) -> tuple[int, str, dict | None]:
    """(status, etag, body): 200 with the catalogue, 304 when ``if_none_match`` is still current. Kept by ETag, so an
    unchanged catalogue costs the platform a 304."""
    key, _source = _credential()
    if not key:
        raise ToolCallError(401, "signed_out", "The app is not signed in to Kentucky AI.")
    fp = _fingerprint(key)
    with _lock:
        held = dict(_cache.get(fp) or {})
    status, headers, raw = _request("GET", _platform() + "/api/ka/v1/tools", key,
                                    headers={"If-None-Match": held["etag"]} if held.get("etag") else None)
    if status == 304 and held.get("body"):
        body, etag = held["body"], held["etag"]
    elif status == 200:
        body = json.loads(raw or b"{}")
        if body.get("schema") != SCHEMA or not isinstance(body.get("tools"), list):
            raise ToolCallError(502, "bad_catalogue", f"Kentucky AI answered an unknown catalogue ({body.get('schema')!r}).")
        etag = headers.get("ETag") or headers.get("etag") or f'"{body.get("version", "")}"'
        with _lock:
            _cache[fp] = {"etag": etag, "body": body, "at": time.time()}
    else:
        raise _refusal(status, raw)
    if if_none_match and if_none_match == etag:
        return 304, etag, None
    return 200, etag, body


def owner_name() -> str:
    try:
        import ka_account
        return ((ka_account.status_view() or {}).get("profile") or {}).get("owner_name") or ""
    except Exception:  # noqa: BLE001 - the error still reads without a name
        return ""


def _refusal(status: int, raw: bytes) -> ToolCallError:
    try:
        data = json.loads(raw or b"{}")
    except ValueError:
        data = {}
    err = data.get("error") if isinstance(data.get("error"), dict) else {}
    code = str(err.get("code") or data.get("code") or "")
    message = str(err.get("message") or data.get("detail") or data.get("message") or f"Kentucky AI answered {status}")
    return billing_aware(status, code, message, owner_name)


def billing_aware(status: int, code: str, message: str, owner) -> ToolCallError:
    """A 402 / 403 names who can fix it: every member may use what the company added; the owner adds and pays."""
    if status in (402, 403) and code not in ("unauthorized", "insufficient_scope"):
        who = owner() if callable(owner) else owner
        ask = f"Ask {who} to add this" if who else "Ask whoever manages your company's Kentucky AI account to add this"
        fix = ("raise the spending limit" if code == "spend_limit" else "add it on the Marketplace")
        return ToolCallError(status, code or ("payment_required" if status == 402 else "forbidden"),
                             f"{message} {ask} ({fix}); every member can use it once it is added.")
    if status in (401, 403):
        return ToolCallError(status, code or "signed_out", f"{message} Sign in to Kentucky AI again in Settings → Account & AI.")
    return ToolCallError(status, code or "refused", message)


def build_request(tool, args: dict) -> tuple[str, str, dict | None]:
    """(method, path with query, json body or None) exactly as the catalogue entry describes the call."""
    if isinstance(tool, Entry):
        tool = {"name": tool.name, "http": tool.http}
    http = tool.get("http") or {}
    method = str(http.get("method") or "GET").upper()
    path = str(http.get("path") or "")
    if method not in ("GET", "POST") or not path.startswith("/api/ka/"):
        raise ToolCallError(400, "bad_tool", f"{tool.get('name')}: the catalogue entry has no callable route")
    rest = dict(args or {})
    for p in http.get("path_params") or []:
        value = rest.pop(p, None)
        if value is None or not _SEGMENT.match(str(value)):
            raise ToolCallError(400, "bad_argument", f"{tool.get('name')}: {p} is required (letters, digits, - _ . : ~)")
        path = path.replace("{" + p + "}", urllib.parse.quote(str(value), safe=""))
    if "{" in path:
        raise ToolCallError(400, "bad_tool", f"{tool.get('name')}: the route has a parameter the catalogue does not name")
    body_kind = http.get("body") or ("json" if method == "POST" else "query")
    if body_kind == "json":
        return method, path, rest
    if body_kind == "query" and rest:
        q = urllib.parse.urlencode({k: (json.dumps(v) if isinstance(v, (dict, list)) else
                                        str(v).lower() if isinstance(v, bool) else v) for k, v in rest.items()})
        return method, f"{path}?{q}", None
    return method, path, None


def call(name: str, args: dict) -> dict:
    """Run one catalogue tool with the app's credential -> {"tool", "status", "data"}. Unknown names are refused."""
    _status, _etag, body = catalogue()
    tool = next((t for t in body.get("tools") or [] if t.get("name") == name and t.get("access", "use") == "use"), None)
    if tool is None:
        raise ToolCallError(404, "unknown_tool", f"{name} is not in your company's Kentucky AI tools (list them again: "
                                                 "a model may have been removed).")
    method, path, payload = build_request(tool, args)
    key, _source = _credential()
    status, _headers, raw = _request(method, _platform() + path, key,
                                     body=json.dumps(payload).encode() if payload is not None else None,
                                     timeout=CALL_TIMEOUT_S)
    if status >= 400:
        raise _refusal(status, raw)
    try:
        data = json.loads(raw or b"null")
    except ValueError:
        data = {"text": raw[:4000].decode("utf-8", "replace")}
    return {"tool": name, "status": status, "data": data}


def reset_for_tests() -> None:
    with _lock:
        _cache.clear()
    forget()


# ── the agent's view: entries, a cached fetch and invoke ───────────────────────────────────────────────────────────
TTL_S = 60.0                 # an unchanged catalogue is re-validated (If-None-Match) at most once a minute
_SEEN: dict = {"at": 0.0, "parsed": None}


def fetch(force: bool = False) -> tuple[list[Entry], dict]:
    """(entries, meta) for the agent. Signed out, refused or unreachable: no catalogue tools, never an error."""
    if not force and _SEEN["parsed"] is not None and time.monotonic() - _SEEN["at"] < TTL_S:
        return _SEEN["parsed"]
    try:
        _status, etag, body = catalogue()
    except ToolCallError as error:
        log.info("tool catalogue unavailable: %s", error)
        return _SEEN["parsed"] or ([], {})
    entries, meta = parse(body or {})
    meta = {**meta, "etag": etag, "owner_name": meta.get("owner_name") or owner_name()}
    try:
        import kentucky_ai
        meta["can_add_paid"] = meta.get("can_add_paid") or kentucky_ai.can_add_paid()
    except Exception:   # noqa: BLE001
        pass
    _SEEN.update(at=time.monotonic(), parsed=(entries, meta))
    return entries, meta


def forget() -> None:
    _SEEN.update(at=0.0, parsed=None)


def invoke(entry: Entry, inputs: dict, project_id: str = "") -> dict:
    """Call one catalogue tool -> its answer, or ``{"error": {"code", "message"}}`` (402/403 name who can add it)."""
    try:
        return _as_dict(call(entry.name, inputs)["data"])
    except ToolCallError as error:
        return {"error": {"code": error.code, "message": str(error)}}


def _as_dict(data):
    return data if isinstance(data, dict) else {"result": data}
