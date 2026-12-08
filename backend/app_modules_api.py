"""Modules the Kentucky AI platform serves to this app at runtime: ``GET /api/app/modules/{name}`` for the names in ``NAMES``.

Some of the app's parts are not in this repository: the platform serves them as scripts once the person is signed in to Kentucky AI, the
way it serves its other paid parts (kentucky_ai.py, the portal pane). ``analytics`` is the app's product analytics and session replay;
``guide`` is the platform's setup guide (mounted by the page through lib/platformModules.js; its API calls go to the platform through
app_modules_proxy.py). This route asks the platform for a module's manifest with the app's sign-in (``ka_account.authorized``:
``GET {api base}/app/modules/<name>/``), keeps the answer (memory, and ``ka_app_modules.json`` in the workspace so a later launch has it
before anyone asks), checks it, and tells the page:

    {"load": false, "reason": "signed_out" | "terms_not_accepted" | "not_offered" | "unavailable"}
    {"load": true, "ready": bool, "url", "integrity", "version", "config": {...}}
    analytics also: "consent": {"toggle": bool}, "base": {app_version, platform, channel}, "person": {email, name, company, company_id, role}

Who gets it is the platform's rule (it hands the module only to a signed-in person who has accepted its current Terms, which cover product
analytics and session recordings); the module checks again, with ``config`` (the platform's answer, passed through unread) and
``consent.toggle`` ("What OpenTakeoff sends", which decides where the platform says to ask first). Nothing here sends analytics. A name
that is not in ``NAMES`` is a 404: the platform cannot make this app load something it does not know of.

``ready`` is whether the hosts the module needs (its script origin and the hosts the manifest lists, ``csp``) were already in the
Content-Security-Policy of the last page this server served (security.csp() adds them from the kept answer): a page loaded before the
first answer arrived cannot run the module, so it keeps relaying (lib/track.js) and the next launch loads it.

Checks: the script URL must be on the platform's own origin (``ka_account.platform_url()``), the integrity an SRI hash, every CSP host an
``https://`` origin (no path, no wildcard). Never raises: a platform that is down, slow or older than this route means "no module".
"""
from __future__ import annotations

import json
import re
import sys
import tempfile
import threading
import time
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException

import durable
from deps import require_auth

router = APIRouter()

NAMES = ("analytics", "guide")
FRESH_S = 3600            # a module answer is trusted this long
NOT_OFFERED_FRESH_S = 600 # "not for you" is asked again after ten minutes (the Terms may have been accepted since)
FAILED_RETRY_S = 300      # after a failed ask, no new ask for five minutes
MAX_CONFIG_BYTES = 4096
_HOST = re.compile(r"^https://[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+(:\d{1,5})?$")
_SRI = re.compile(r"^sha(256|384|512)-[A-Za-z0-9+/]+={0,2}$")
_VERSION = re.compile(r"^[0-9A-Za-z.+-]{1,40}$")
_lock = threading.Lock()
_state = {"last_try": {}, "memo": None, "doc_sources": None}


def _path() -> Path:
    import config
    return Path(config.WORKSPACE_DIR) / "ka_app_modules.json"


def _platform_origin() -> str:
    try:
        import ka_account
        return ka_account._origin(ka_account.platform_url())
    except Exception:  # noqa: BLE001
        return ""


def _signed_in() -> bool:
    try:
        import ka_account
        return bool(ka_account.available() and ka_account.signed_in())
    except Exception:  # noqa: BLE001
        return False


def _profile() -> dict:
    try:
        import ka_account
        record = ka_account.token_store().load() or {}
        return record.get("profile") or {}
    except Exception:  # noqa: BLE001
        return {}


def _who() -> str:
    return str(_profile().get("user_id") or "")


def clean(body) -> dict | None:
    """The platform's manifest as {url, integrity, version, csp, config}, or None when it does not offer the module or is malformed."""
    if not isinstance(body, dict) or body.get("eligible") is not True:
        return None
    url, integrity, version = body.get("url"), body.get("integrity"), str(body.get("version") or "")
    origin = _platform_origin()
    try:
        import ka_account
        url_origin = ka_account._origin(url) if isinstance(url, str) else ""
    except Exception:  # noqa: BLE001
        url_origin = ""
    if not origin or url_origin != origin or not isinstance(integrity, str) or not _SRI.match(integrity) or not _VERSION.match(version):
        return None
    csp = body.get("csp") if isinstance(body.get("csp"), dict) else {}
    hosts = {}
    for kind in ("script", "connect"):
        raw = csp.get(kind) or []
        if not isinstance(raw, list):
            return None
        good = []
        for h in raw:
            h = str(h).strip().rstrip("/").lower()
            if h == origin:   # the platform itself (http only for a local platform in development)
                good.append(h)
            elif _HOST.match(h):
                good.append(h)
            else:
                return None
        hosts[kind] = sorted(set(good))
    hosts["script"] = sorted(set(hosts["script"]) | {origin})
    cfg = body.get("config")
    if not isinstance(cfg, dict) or len(json.dumps(cfg)) > MAX_CONFIG_BYTES:
        return None
    return {"url": url, "integrity": integrity, "version": version, "csp": hosts, "config": cfg}


def _load_all() -> dict:
    """{name: {"module", "reason", "user", "origin", "at"}} from the workspace file (an older file kept only the analytics answer)."""
    try:
        data = json.loads(_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    if "modules" not in data:
        return {"analytics": data} if "at" in data else {}
    mods = data.get("modules")
    return {k: v for k, v in mods.items() if k in NAMES and isinstance(v, dict)} if isinstance(mods, dict) else {}


def _load(name: str = "analytics") -> dict:
    return _load_all().get(name) or {}


def _save(name: str, module: dict | None, reason: str) -> None:
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    every = _load_all()
    every[name] = {"module": module, "reason": reason, "user": _who(), "origin": _platform_origin(), "at": time.time()}
    fd, tmp = tempfile.mkstemp(prefix="ka-modules-", dir=p.parent)
    try:
        with open(fd, "w", encoding="utf-8") as stream:
            json.dump({"modules": every}, stream)
        durable.replace(tmp, p)
    finally:
        Path(tmp).unlink(missing_ok=True)
    _state["memo"] = None


def forget() -> None:
    """Drop the kept answers (sign-out, tests)."""
    _state.update(last_try={}, memo=None, doc_sources=None)
    try:
        _path().unlink(missing_ok=True)
    except OSError:
        pass


def _ask(name: str) -> tuple[bool, dict | None, str]:
    """(answered, module, reason) from the platform."""
    try:
        import ka_account
        status, body = ka_account.authorized("GET", f"app/modules/{name}/")
    except Exception:  # noqa: BLE001 - signed out, offline: keep what we have
        return False, None, "unavailable"
    if status == 403 and isinstance(body, dict) and (body.get("error") or {}).get("code") == "terms_not_accepted":
        return True, None, "terms_not_accepted"
    if status != 200 or not isinstance(body, dict):
        return False, None, "unavailable"
    if body.get("eligible") is not True:
        return True, None, "terms_not_accepted" if body.get("reason") == "terms_not_accepted" else "not_offered"
    module = clean(body)
    return True, module, "" if module else "not_offered"


def kept(name: str = "analytics", allow_fetch: bool = True) -> tuple[dict | None, str]:
    """(module, reason) for whoever is signed in now; asks the platform when the kept answer is stale (or another person's)."""
    if name not in NAMES:
        return None, "not_offered"
    if not _signed_in():
        return None, "signed_out"
    with _lock:
        data = _load(name)
        mine = str(data.get("user") or "") == _who() and data.get("origin") == _platform_origin() and "at" in data
        module = clean_kept(data.get("module")) if mine else None
        reason = str(data.get("reason") or "") if mine else "unavailable"
        age = time.time() - float(data.get("at") or 0)
        fresh = mine and age < (FRESH_S if module else NOT_OFFERED_FRESH_S)
        if allow_fetch and not fresh and time.time() - _state["last_try"].get(name, 0.0) > FAILED_RETRY_S:
            _state["last_try"][name] = time.time()
            answered, got, why = _ask(name)
            if answered:
                try:
                    _save(name, got, why)
                except OSError:
                    pass
                return got, why
    return module, (reason or ("" if module else "unavailable"))


def clean_kept(module) -> dict | None:
    """A kept module answer, checked again as it is read (the platform origin may have changed)."""
    if not isinstance(module, dict):
        return None
    return clean({**module, "eligible": True, "csp": module.get("csp")})


def csp_sources() -> dict:
    """{"script": [...], "connect": [...]}: the hosts the kept modules need together (security.csp() adds them), {} without one. Read
    from the small file at most every 30 s; never asks the platform."""
    memo = _state["memo"]
    if memo and time.monotonic() - memo[0] < 30:
        return memo[1]
    out: dict = {}
    for name in NAMES:
        try:
            module, _ = kept(name, allow_fetch=False)
        except Exception:  # noqa: BLE001 - headers must never fail a request
            module = None
        for kind, hosts in (module["csp"] if module else {}).items():
            out[kind] = sorted(set(out.get(kind) or []) | set(hosts))
    _state["memo"] = (time.monotonic(), out)
    return out


def note_document_policy(sources: dict) -> None:
    """security.py: the module hosts that were in the policy of the page (not an API call or an asset) it just served."""
    _state["doc_sources"] = {k: set(v) for k, v in (sources or {}).items()}


def _ready(module: dict) -> bool:
    served = _state["doc_sources"] or {}
    return all(set(module["csp"].get(k) or []) <= served.get(k, set()) for k in ("script", "connect"))


def _toggle() -> bool:
    try:
        import desktop_usage_api
        usage = desktop_usage_api.view()
        return bool(usage.get("available") and usage.get("send_install_id"))
    except Exception:  # noqa: BLE001
        return False


def _base() -> dict:
    """Facts every event carries; the update channel is the desktop shell's choice (desktop.json: beta_updates), "web" outside it."""
    import os

    import config
    channel = "web"
    try:
        value = os.getenv("OTP_DESKTOP_SETTINGS", "").strip()
        if value:
            data = json.loads(Path(value).read_text(encoding="utf-8"))
            channel = "beta" if isinstance(data, dict) and data.get("beta_updates") else "stable"
    except (OSError, ValueError):
        channel = "stable"
    plat = {"win32": "windows", "darwin": "macos"}.get(sys.platform, "linux" if sys.platform.startswith("linux") else sys.platform)
    return {"app_version": str(config.VERSION), "platform": plat, "channel": channel}


def view(name: str = "analytics") -> dict:
    try:
        module, reason = kept(name)
    except Exception:  # noqa: BLE001
        module, reason = None, "unavailable"
    if not module:
        return {"load": False, "reason": reason or "unavailable"}
    out = {"load": True, "ready": _ready(module), "url": module["url"], "integrity": module["integrity"], "version": module["version"],
           "config": module["config"]}
    if name == "analytics":
        p = _profile()
        person = {k: str(p.get(k) or "")[:200] for k in ("email", "name", "company", "company_id", "role") if p.get(k)}
        out.update(consent={"toggle": _toggle()}, base=_base(), person=person)
    return out


@router.get("/api/app/modules/{name}")
def app_module(name: str, _: None = Depends(require_auth)) -> dict:
    """A module the platform serves, for this page, when the platform offers it to the signed-in person (module docstring)."""
    if name not in NAMES:
        raise HTTPException(status_code=404, detail="No such module.")
    return view(name)
