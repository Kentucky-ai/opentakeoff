"""The app's side of the opentakeoff MCP server: connect a person's own AI agent (Claude Code, Codex, Cursor, Claude
Desktop, ChatGPT) to this app.

The owner's rule: a person's own AI subscription is used only by connecting their own agent to OUR MCP server; the app
never takes their AI key, and we charge nothing for that LLM. The MCP server (``mcp/``, published as
``opentakeoff-mcp``) is a thin client of this module:

* ``GET /api/mcp/hello`` (no auth) answers "this is an OpenTakeoff app, MCP API v1" so the MCP server can find the
  running app's port. It names nothing about projects or people.
* ``POST /api/mcp/connect`` (a signed-in person, never an agent token) mints the per-install agent token: a personal
  agent token (``agent_tokens.mint``), so the MCP acts as the add-only agent principal FOR that person — pencil, not
  ink, and every exact-action approval still needs that person's own signed-in decision. In the local app it also
  writes the discovery file (``~/.opentakeoff/mcp.json``, mode 0600) with the app's URL and the token, so the install
  command carries no secret. ``GET`` reports whether one is connected and the exact install commands; ``DELETE``
  revokes it.
* ``GET /api/mcp/tools`` lists every agent tool (``agent_tools.TOOLS``, the same 188 the in-app Assistant has) with its
  schema, kind and workflow stage; ``POST /api/mcp/tools/{name}`` runs one through ``agent_tools.run_tool_v1``, so an
  MCP call gets exactly the guards an Assistant call gets: schema validation, the confirm-first ``require`` flag,
  sheet references checked, the wrong-sheet refusal (agent_core/guards.py), the scale gate and pencil-only proposals on the routes, and
  exact-action approvals (answered as ``awaiting_approval`` with the link where the person decides).
* ``/api/mcp/ka/*`` lets the MCP use the app's Kentucky AI sign-in: the platform's own tool catalogue (agent_core/catalogue.py,
  one tool per model in My models, the Plan Indexer, usage) listed and called by name, the token never leaving the app.
"""
from __future__ import annotations
import durable

import hashlib
import json
import os
import re
import secrets
import stat
import threading
import time
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from deps import current_user

router = APIRouter()

MCP_API_VERSION = 1
PACKAGE = "opentakeoff-mcp"
SERVER_NAME = "opentakeoff"
DISCOVERY_FILE = "mcp.json"
SESSION_HEADER = "x-otp-mcp-session"
MAX_SESSIONS = 64
SESSION_TTL_S = 12 * 3600

# The workflow stage of each tool (setup / measure / revise / handoff) is the registry's (agent_core.mcp.stage_of).


def stage_of(name: str) -> str:
    from agent_core import mcp as core_mcp
    return core_mcp.stage_of(name)


# ── discovery: where the MCP server finds this app ───────────────────────────────────────────────────────────────


def home_dir() -> Path:
    """``OPENTAKEOFF_HOME`` (tests, a portable install) or ``~/.opentakeoff``."""
    explicit = os.getenv("OPENTAKEOFF_HOME", "").strip()
    return Path(explicit) if explicit else Path.home() / ".opentakeoff"


def discovery_path() -> Path:
    return home_dir() / DISCOVERY_FILE


def _read_discovery() -> dict:
    try:
        fd = os.open(discovery_path(), os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
        with os.fdopen(fd, "r") as stream:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or (os.name != "nt" and (info.st_uid != os.getuid() or info.st_mode & 0o077)):
                return {}
            data = json.load(stream)
            return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_discovery(data: dict) -> None:
    p = discovery_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(p.parent, 0o700)
    except OSError:
        pass
    tmp = p.with_name(f".{p.name}.{secrets.token_hex(4)}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as stream:
        stream.write(json.dumps(data, indent=2) + "\n")
    durable.replace(tmp, p)


def app_url(request: Request | None = None) -> str:
    # The ASGI server address comes from the bound socket. A Host header can name another port.
    import local_mode
    if not local_mode.enabled():
        import config
        from urllib.parse import urlsplit
        public = (os.getenv("OTP_PUBLIC_URL", "").strip() or config.PUBLIC_URL).rstrip("/")
        try:
            origin = urlsplit(public)
            if (origin.scheme == "https" and origin.hostname and not origin.username and not origin.password
                    and not origin.path and not origin.query and not origin.fragment and "\\" not in public):
                return public
        except ValueError:
            pass
        return ""
    import mcp_transport
    if mcp_transport.browser_port is None and request is not None:
        server = request.scope.get("server") or ()
        if len(server) == 2 and server[0] in ("127.0.0.1", "::1") and server[1]:
            mcp_transport.browser_port = int(server[1])
    port = mcp_transport.browser_port or os.getenv("OTP_LOCAL_PORT", "").strip() or 8765
    return f"http://127.0.0.1:{port}"


def _workspace_id() -> str:
    import config
    return hashlib.sha256(os.fsencode(os.path.normcase(str(Path(config.WORKSPACE_DIR).resolve())))).hexdigest()


def _registered(token, *, strict: bool = False) -> bool:
    import agent_tokens
    return (isinstance(token, str) and token.startswith(agent_tokens.TOKEN_PREFIX)
            and agent_tokens.lookup(token, strict=strict) is not None)


def publish_discovery(url: str, token: str | None = None) -> dict:
    """Bind Connect to this workspace's active token. Keep grants across port changes and port reuse."""
    import agent_tokens
    import mcp_transport
    from platform_compat import fcntl
    folder = home_dir()
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    workspace = _workspace_id()
    lock_fd = os.open(folder / ".mcp-discovery.lock", os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
    with os.fdopen(lock_fd, "r+b") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        old = _read_discovery()
        existing = old.get("apps")
        apps = dict(existing) if isinstance(existing, dict) else {}
        grants = old.get("grants")
        grants = dict(grants) if isinstance(grants, dict) else {}
        # Pre-upgrade records had no workspace identity. Connect once to bind the workspace explicitly.
        # The registry remains authoritative if a revoke or replacement races a publication.
        existing_grant = grants.get(workspace)
        try:
            if _registered(token, strict=True):
                grants[workspace] = token
            elif not _registered(existing_grant, strict=True):
                grants.pop(workspace, None)
        except agent_tokens.RegistryUnreadableError:
            # Connect publishes while holding the registry lock, immediately after a successful mint.
            # Startup has no new token and preserves the previous grant on a transient read error.
            if isinstance(token, str) and token.startswith(agent_tokens.TOKEN_PREFIX):
                grants[workspace] = token
        apps = {k: v for k, v in apps.items() if isinstance(v, dict) and v.get("workspace")
                and v["workspace"] != workspace}
        apps[url] = {"workspace": workspace, "tls": mcp_transport.endpoint}
        # Older clients understand agent_token and send it over HTTP. Keep the upgraded grant out of those fields.
        data = {"app": "opentakeoff", "mcp_api": MCP_API_VERSION, "url": url, "apps": apps, "grants": grants}
        _write_discovery(data)
        return data


def _discovered_token(url: str) -> str:
    import mcp_transport
    data = _read_discovery()
    workspace = _workspace_id()
    apps = data.get("apps")
    grants = data.get("grants")
    if not isinstance(apps, dict) or not isinstance(grants, dict):
        return ""
    entry = apps.get(url)
    token = grants.get(workspace)
    if not mcp_transport.endpoint or not isinstance(entry, dict) or entry.get("tls") != mcp_transport.endpoint:
        return ""
    return token if entry.get("workspace") == workspace and _registered(token) else ""


def publish_on_startup() -> None:
    import local_mode
    if local_mode.enabled() and (_read_discovery() or os.getenv("OTP_MCP_DISCOVERY", "1") == "1"):
        try:
            publish_discovery(app_url())
        except OSError:
            import logging
            logging.getLogger(__name__).warning("Unable to publish local MCP discovery")


# ── install instructions ─────────────────────────────────────────────────────────────────────────────────────────


def install_info(url: str, *, local: bool) -> dict:
    """The exact commands and config for each client. In the local app the token comes from the discovery file, so
    nothing secret is in a command; a hosted install names the URL and takes the token as an environment variable.

    The top-level claude_code / codex / json_config run the open-source npm package (`npx -y opentakeoff-mcp`): it has
    no premium tools. When the desktop app ships its own copy (`bundled`), that copy is the one to use: `bundled` then
    carries all three formats on the bundled Node + index.js, and the page shows the npm ones only as a secondary,
    open-source option. Claude Code commands add `--scope user` so the server is there in every folder, not only the
    one `claude mcp add` ran in."""
    env = {} if local else {"OPENTAKEOFF_URL": url or "https://your-workspace.example.invalid", "OPENTAKEOFF_AGENT_TOKEN": "<the token shown once>"}
    npm = _formats("npx", ["-y", PACKAGE], env)
    bundled = bundle_entry()
    extra = {}
    if bundled and local:
        # the copy shipped inside the desktop app (mcp/scripts/build-package.mjs --out ... --with-deps): it updates with
        # the app, runs with no network and has the premium tools. The shell ships its own Node as OTP_NODE: a person
        # need not have Node on PATH.
        node = os.getenv("OTP_NODE", "").strip() or "node"
        extra["bundled"] = {
            "entry": bundled,
            "node": node,
            **_formats(node, [bundled], {}),
            "note": "The copy inside this app: it updates with the app and needs no download.",
        }
    return {
        **extra,
        "package": PACKAGE,
        **npm,
        "claude_desktop_bundle": f"https://github.com/Kentucky-ai/opentakeoff/releases/latest/download/{PACKAGE}.mcpb",
        "clients": ["Claude Code", "Claude Desktop", "Codex", "Cursor"],
        "note": ("Runs on your own AI subscription; OpenTakeoff charges nothing for that LLM. Computer-vision models and "
                 "the Plan Indexer are billed per use to your Kentucky AI company, as in the app."),
    }


def _formats(command: str, args: list[str], env: dict) -> dict:
    """The same server (command + args + env) as a Claude Code command line, a Codex TOML table and a JSON config."""
    flags = "".join(f" -e {k}={_quoted(v)}" for k, v in env.items())
    cmd = " ".join(_quoted(a) for a in [command, *args])
    toml = (f"[mcp_servers.{SERVER_NAME}]\ncommand = {_toml_str(command)}\n"
            f"args = [{', '.join(_toml_str(a) for a in args)}]\n")
    if env:
        toml += f"\n[mcp_servers.{SERVER_NAME}.env]\n" + "".join(f"{k} = {_toml_str(v)}\n" for k, v in env.items())
    return {
        "claude_code": f"claude mcp add --scope user {SERVER_NAME}{flags} -- {cmd}",
        "codex": toml,
        "json_config": {"mcpServers": {SERVER_NAME: {"command": command, "args": list(args), **({"env": env} if env else {})}}},
    }


def _toml_str(v: str) -> str:
    """A TOML basic string. JSON's escaping is valid TOML (\\ \" \\uXXXX), so a Windows path's backslashes and a
    path with spaces or quotes read back exactly."""
    return json.dumps(v, ensure_ascii=False)


def _quoted(arg: str) -> str:
    """One argument for the claude command line, quoted when it has spaces or shell characters.

    A Windows path (C:\\Program Files\\...) gets double quotes, which cmd and PowerShell take, with its backslashes kept
    as they are. Any other path (macOS "/Applications/Open Takeoff.app/...") is for a POSIX shell, where double
    quotes still expand $ and `: single quotes there, with a ' closed, escaped and reopened."""
    if arg and not any(c in arg for c in ' \t"\'&|<>()^%!$`;*?[]#~{}'):
        return arg
    if _looks_windows(arg):
        return '"' + arg.replace('"', '\\"') + '"'
    return "'" + arg.replace("'", "'\\''") + "'"


def _looks_windows(arg: str) -> bool:
    return (len(arg) > 2 and arg[1] == ":" and arg[2] in "\\/") or arg.startswith("\\\\") or ("\\" in arg and "/" not in arg)


def bundle_entry() -> str | None:
    """index.js of the MCP server the desktop shell ships (OTP_MCP_BUNDLE_DIR), when it is there."""
    d = os.getenv("OTP_MCP_BUNDLE_DIR", "").strip()
    if d:
        entry = Path(d) / "index.js"
        return str(entry) if entry.is_file() else None
    # Run from source: the connector in this checkout (mcp/, with its packages installed) is the one that matches this
    # app. The npm package of the same name is the open-source release and cannot reach the app (test 2026-11-21
    # ISSUE-02), so the snippet that works is this one.
    src = Path(__file__).resolve().parent.parent / "mcp"
    entry = src / "index.js"
    return str(entry) if entry.is_file() and (src / "app").is_dir() and (src / "node_modules").is_dir() else None


# ── who may do what ─────────────────────────────────────────────────────────────────────────────────────────────


def _person(request: Request) -> dict:
    """A signed-in person (or the local seat), never an agent token: only a person connects an agent."""
    u = current_user(request)
    if u.get("role") in ("agent", "service"):
        raise HTTPException(403, "Only a signed-in person can connect an AI agent")
    return u


def _agent(request: Request) -> dict:
    u = current_user(request)
    if u.get("role") != "agent":
        raise HTTPException(403, "This route is for the opentakeoff MCP server's agent token; connect one in "
                                 "Settings → Account & AI → Connect your own AI agent")
    import connectors
    need = connectors.account_refusal()
    if need:   # no valid Kentucky AI account token, no MCP access (owner 2026-11-21)
        raise HTTPException(403, {"code": "kentucky_ai_sign_in", "message": need})
    why = connectors.refusal(request.headers.get(connectors.HEADER))
    if why:   # the official connector, or one approved once the Marketplace opens
        raise HTTPException(403, {"code": "connector_not_approved", "message": why})
    return u


@router.get("/api/mcp/hello")
def hello(request: Request) -> dict:
    import local_mode
    if local_mode.enabled():
        app_url(request)
    return {"app": "opentakeoff", "mcp_api": MCP_API_VERSION, "local": local_mode.enabled()}


@router.get("/api/mcp/connect")
def connect_status(request: Request) -> dict:
    import agent_tokens
    import local_mode
    u = _person(request)
    held = next((h for h in agent_tokens.holders() if h["name"] == u["name"]), None)
    url = app_url(request)
    local = local_mode.enabled()
    found = bool(_discovered_token(url)) if local else False
    return {"connected": bool(held) and (found or not local), "created": (held or {}).get("created", ""), "local": local,
            "discovery_file": str(discovery_path()) if local else None,
            "discovery_has_token": found, "install": install_info(url, local=local)}


def _mint_connection(name: str, local_url: str | None) -> str:
    import agent_tokens
    import mcp_transport
    if local_url and not mcp_transport.endpoint:
        raise HTTPException(503, "The local MCP connector is unavailable. Restart OpenTakeoff and try again.")
    try:
        publish = (lambda token: publish_discovery(local_url, token)) if local_url else None
        return agent_tokens.mint(name, publish=publish)
    except ValueError as e:
        raise HTTPException(409, str(e)) from e
    except agent_tokens.RegistryUnreadableError as e:
        raise HTTPException(503, "Couldn't read the agent token registry. Try Connect again.") from e
    except OSError as e:
        raise HTTPException(503, "Couldn't save the MCP connection. Try Connect again.") from e


@router.post("/api/mcp/connect")
def connect(request: Request) -> dict:
    """Mint (or replace) this person's agent token for the MCP server. The token is in this answer once."""
    import local_mode
    u = _person(request)
    local = local_mode.enabled()
    url = app_url(request)
    out = {"connected": True, "local": local, "install": install_info(url, local=local)}
    out["token"] = _mint_connection(u["name"], url if local else None)
    if local:
        out["discovery_file"] = str(discovery_path())
    return out


@router.delete("/api/mcp/connect")
def disconnect(request: Request) -> dict:
    import agent_tokens
    import local_mode
    u = _person(request)
    try:
        revoked = agent_tokens.revoke(u["name"])
    except (agent_tokens.RegistryUnreadableError, OSError) as e:
        raise HTTPException(503, "Couldn't update the agent token registry. Try Disconnect again.") from e
    if local_mode.enabled():
        publish_discovery(app_url(request))
    return {"connected": False, "revoked": revoked}


# ── one click: Claude Desktop (the desktop app only) ─────────────────────────────────────────────────────────────


def _desktop_only(request: Request) -> dict:
    """A signed-in person on the local app: these routes write into this computer's Claude Desktop, which a hosted
    server has no business touching (and could not reach)."""
    import local_mode
    u = _person(request)
    if not local_mode.enabled():
        raise HTTPException(403, {"code": "desktop_only",
                                  "message": "Connecting Claude Desktop in one click works only in the OpenTakeoff "
                                             "desktop app. Use the setup under Advanced instead."})
    return u


def _desktop_node() -> str:
    """The Node that runs the server for Claude Desktop: the app's own (OTP_NODE) as an absolute path, since Claude
    Desktop started from the Dock or Start menu has no shell PATH; else node from PATH."""
    import platform_compat
    return platform_compat.node_bin() or "node"


class ClaudeDesktopBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # auto: update a config-file entry in place when there is one, else install the extension
    method: str = Field("auto", pattern="^(auto|extension|config)$")


@router.get("/api/mcp/connect/claude-desktop")
def claude_desktop_status(request: Request) -> dict:
    import claude_desktop
    _desktop_only(request)
    return claude_desktop.status(_desktop_node(), bundle_entry())


@router.post("/api/mcp/connect/claude-desktop")
def claude_desktop_connect(request: Request, body: ClaudeDesktopBody | None = None) -> dict:
    """Connect (or update) Claude Desktop: make sure this person has an agent token in the discovery file, then either
    open a generated .mcpb with the OS (Claude Desktop shows its install dialog) or merge the entry into Claude
    Desktop's config file (backed up first). Nothing secret goes into either: the server reads the token itself."""
    import agent_tokens
    import claude_desktop
    u = _desktop_only(request)
    entry = bundle_entry()
    if not entry:
        raise HTTPException(409, {"code": "no_bundled_server",
                                  "message": "This copy of OpenTakeoff has no built-in connector. Use the setup under "
                                             "Advanced instead."})
    node = _desktop_node()
    before = claude_desktop.status(node, entry)
    if not before["installed"]:
        raise HTTPException(409, {"code": "claude_desktop_missing", "download_url": claude_desktop.DOWNLOAD_URL,
                                  "message": "Claude Desktop is not installed on this computer. Download it, sign in "
                                             "once, then click Connect Claude Desktop again."})
    url = app_url(request)
    if not any(h["name"] == u["name"] for h in agent_tokens.holders()) or not _discovered_token(url):
        _mint_connection(u["name"], url)
    method = (body.method if body else "auto")
    if method == "auto":
        method = "config" if before["via"] == "config" else "extension"
    out: dict[str, Any] = {"method": method, "connected": True}
    if method == "config":
        try:
            out.update(claude_desktop.merge_config(Path(before["config_file"]), node, entry))
        except (claude_desktop.ConfigError, OSError) as e:
            raise HTTPException(409, {"code": "config_unwritable", "message": str(e)}) from e
        out["restart_needed"] = True
    else:
        mcpb = claude_desktop.build_extension(home_dir() / "claude-desktop", node, entry)
        out["extension_file"] = str(mcpb)
        out["opened"] = claude_desktop.open_with_os(mcpb)
    out["status"] = claude_desktop.status(node, entry)
    return out


@router.get("/api/mcp/whoami")
def whoami(request: Request) -> dict:
    u = _agent(request)
    return {"acting_for": u.get("on_behalf_of") or "", "role": u.get("person_role") or "agent",
            "personal": bool(u.get("on_behalf_of")), "mcp_api": MCP_API_VERSION}


# ── the agent tools ─────────────────────────────────────────────────────────────────────────────────────────────


def catalog(project_id: str | None = None) -> list[dict]:
    """Every agent tool as the shared registry lists it for outside agents (agent_core.mcp.catalog: the in-app agent's
    descriptions and schemas, with each tool's stage), plus what the MCP server needs to stage and guard it: kind,
    project scope, confirm-first flag, suite/service and whether it is available here now. Every tool is listed, also
    one this install cannot run right now (a call says why); Kentucky AI tools come from /api/mcp/ka/tools instead."""
    import agent_tools
    from agent_core import mcp as core_mcp
    every = agent_tools.schemas(True, include_legacy_geometry=True, include_unavailable=True)
    available_now: set | None = None
    try:
        available_now = {s["name"] for s in agent_tools.schemas(True, include_legacy_geometry=True, project_id=project_id)}
    except Exception:  # noqa: BLE001 - a service probe that fails reports nothing as unavailable; a call says why
        pass
    rows = {r["name"]: r for r in core_mcp.catalog(project_id, local_schemas=every, catalogue_source=lambda: ([], {}))
            if r.get("source") == "app"}
    out = []
    for t in agent_tools.TOOLS:
        row = rows.get(t["name"])
        if row is None:
            continue
        out.append({**row, "kind": t.get("kind", "read"), "scoped": t.get("scoped", True),
                    "require": t.get("require") or None, "suite": t.get("suite") or None,
                    "service": t.get("service") or None,
                    "available": available_now is None or t["name"] in available_now})
    return out


@router.get("/api/mcp/tools")
def list_tools(request: Request, project_id: str | None = None) -> dict:
    _agent(request)
    tools = catalog(project_id)
    return {"tools": tools, "total": len(tools), "mcp_api": MCP_API_VERSION}


class RunBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project_id: str | None = Field(default=None, max_length=200)
    arguments: dict[str, Any] = Field(default_factory=dict)


# estimate revisions read, per MCP session (agent_tools.run_tool_v1 ``revisions``): an estimate write is sent with the
# revision this session last read, so a person's edit in between still conflicts instead of being overwritten
_sessions: dict[tuple[str, str], tuple[float, dict]] = {}
_sessions_lock = threading.Lock()


def _revisions(person: str, session: str) -> dict:
    now = time.monotonic()
    with _sessions_lock:
        for k in [k for k, (at, _) in _sessions.items() if now - at > SESSION_TTL_S]:
            _sessions.pop(k, None)
        if len(_sessions) >= MAX_SESSIONS and (person, session) not in _sessions:
            oldest = min(_sessions, key=lambda k: _sessions[k][0])
            _sessions.pop(oldest, None)
        at, rev = _sessions.get((person, session), (now, {}))
        _sessions[(person, session)] = (now, rev)
        return rev


# proposals that carry their own geometry: checked for a scale note in reach that disagrees (scale_warn.py, OSS #153)
SCALE_CHECKED = frozenset({"propose_takeoff", "revise_proposal"})


def _scale_warnings(project_id: str, args: dict) -> list[dict]:
    import scale_warn
    import main as app_main
    shapes = args.get("shapes") or ([args] if args.get("verts_norm") else [])
    sheets = (app_main._read_annotations(project_id) or {}).get("sheets") or []
    return scale_warn.shapes_warnings(project_id, shapes, sheets)   # nothing swallowed: off = [], a failure raises


def approval_url(request: Request, project_id: str, approval_id: str) -> str:
    from urllib.parse import quote
    return f"{app_url(request)}/approvals/{quote(project_id, safe='')}/{quote(approval_id, safe='')}"


def _NO_CATALOGUE():
    # app tools only on this route: Kentucky AI tools come through /api/mcp/ka/* (no catalogue read per app call)
    return [], {}


def _every_schema() -> list[dict]:
    """Every app tool the MCP lists (also the legacy geometry tools and ones this install cannot run right now: a call
    then says why), so the registry runs exactly what GET /api/mcp/tools offered."""
    import agent_tools
    return agent_tools.schemas(True, include_legacy_geometry=True, include_unavailable=True)


# ── who is working on the canvas right now (demo 2026-11-21: the estimator could not tell an agent's changes from their
# own): the last writing MCP call per project, shown as "Claude is working: placing … on <sheet>" on the canvas.
_ACTIVITY: dict = {}
ACTIVITY_LIVE_S = 20.0
_VERBS = {"propose_takeoff": "placing shapes", "count_takeoff": "counting", "find_doors": "finding doors",
          "derive_base": "deriving base", "derive_transitions": "deriving transitions", "annotate": "adding notes",
          "add_condition": "adding conditions", "set_scale": "setting scales", "correct_accepted_shapes": "correcting shapes",
          "doors_windows_takeoff": "counting doors and windows", "trace_line": "tracing lines"}


def _connector_label(header: str) -> str:
    name = (header or "").split("/", 1)[0].strip().lower()
    return {"opentakeoff-mcp": "Your AI agent"}.get(name, name or "An AI agent")


def _note_activity(project_id: str, tool: str, args: dict, request: Request) -> None:
    import connectors
    sheet = args.get("sheet_id") or next((s.get("sheet_id") for s in args.get("shapes") or [] if isinstance(s, dict)), "") or ""
    client = (request.headers.get("x-otp-mcp-client") or "").strip()[:40]
    _ACTIVITY[project_id] = {"tool": tool, "doing": _VERBS.get(tool, tool.replace("_", " ")), "sheet_id": str(sheet)[:200],
                             "connector": _connector_label(request.headers.get(connectors.HEADER, "")),
                             **({"client": client} if client else {}), "at": time.time()}


@router.get("/api/projects/{project_id}/agent-activity")
def agent_activity(project_id: str, request: Request) -> dict:
    current_user(request)
    a = _ACTIVITY.get(project_id)
    if not a or time.time() - a["at"] > ACTIVITY_LIVE_S:
        return {"active": False}
    return {"active": True, **{k: v for k, v in a.items() if k != "at"}, "seconds_ago": round(time.time() - a["at"], 1)}


@router.post("/api/mcp/tools/{name}")
def run(name: str, body: RunBody, request: Request) -> dict:
    import agent_tools
    u = _agent(request)
    spec = agent_tools.BY_NAME.get(name)
    if spec is None:
        raise HTTPException(404, f"unknown tool {name!r}; GET /api/mcp/tools lists them")
    # Only authorized calls to registered writing tools. Never forward request data,
    # clients, tool arguments, project IDs, result contents or exception messages.
    kind = spec.get("kind")
    if kind not in ("pencil", "write", "estimate"):
        return _run_registered(name, body, request, u, spec)
    outcome = "error"
    try:
        result = _run_registered(name, body, request, u, spec)
        if result.get("state") == "awaiting_approval":
            outcome = "awaiting_approval"
        elif result.get("guard") or result.get("gated"):
            outcome = "blocked"
        elif "conflict" in result:
            outcome = "conflict"
        elif not result.get("is_error"):
            # Count only explicit receipts. A transport success alone says
            # nothing about how many shapes (if any) reached the sheet.
            outcome = "returned"
            data = result.get("json")
            if name in ("propose_takeoff", "propose_candidates") and isinstance(data, dict):
                if data.get("replayed") is True:
                    outcome = "replayed"
                elif type(data.get("proposed")) is int and data["proposed"] >= 0:
                    outcome = "proposed" if data["proposed"] else "no_new_shapes"
        return result
    finally:
        try:
            import app_events
            action = name if name in app_events.MCP_ACTIONS else "other"
            app_events.activity("mcp_write_result", {"action": action, "kind": kind, "outcome": outcome})
        except Exception:
            pass  # analytics must never affect the tool response


def _run_registered(name, body, request, u, spec):
    import agent_tokens
    import agent_tools
    if name in agent_tools.GATED_TOOLS and agent_tools.gate_up():
        return {"is_error": True, "error": agent_tools.GATE_MESSAGE, "gated": True}
    project_id = body.project_id or ""
    if spec.get("scoped", True) and not project_id:
        return {"is_error": True, "error": f"{name} works on a project: pass project_id (list_projects names them)."}
    args = dict(body.arguments or {})
    if project_id and spec.get("kind") in ("pencil", "write", "estimate"):
        _note_activity(project_id, name, args, request)
    from agent_core import guards
    wrong = guards.check(project_id, name, args)          # the in-app agent's own pre-call guards
    if wrong:
        return {"is_error": True, "error": wrong, "guard": "wrong_sheet"}
    person = u.get("on_behalf_of") or ""
    presented = request.headers.get(agent_tools.AGENT_TOKEN_HEADER, "")
    token = presented
    if person:
        # one call = one short turn token for the person, revoked after: the routes authorize exactly as they do for
        # an Assistant turn (pencil writes, sheet scope, approvals that only the person can decide)
        try:
            token = agent_tokens.mint_turn(person, user_id=u.get("on_behalf_of_id") or "")
        except ValueError as e:
            raise HTTPException(403, str(e)) from e
    session = (request.headers.get(SESSION_HEADER) or "default")[:80]
    try:
        # the shared registry runs it, exactly as for the in-app agent (argument repair, the pre-call guards, then
        # agent_tools.run_tool_v1); this session's estimate revisions go with it, and approvals and conflicts come back
        # here as exceptions for the review link and the 409 mapping
        from agent_core import mcp as core_mcp
        result = core_mcp.run(name, args, project_id or None, token=token, base_url=agent_tools.self_base_url(request),
                              revisions=_revisions(person or "agent:mcp", session),
                              passthrough=(agent_tools.ApprovalRequired, agent_tools.ModelConflict),
                              local_schemas=_every_schema(), catalogue_source=_NO_CATALOGUE)
    except agent_tools.ApprovalRequired as e:
        approval = e.payload.get("approval") or {}
        aid = approval.get("approval_id", "")
        return {"is_error": False, "state": "awaiting_approval", "approval": approval,
                "review_url": approval_url(request, project_id, aid) if aid else None,
                "message": (f"{name}: nothing ran yet. This exact change needs the person's own decision in the app: "
                            f"ask them to open the review link and approve it, then call {name} again with the same "
                            f"arguments and approval_id {aid!r}. Never claim it was done before that.")}
    except agent_tools.ModelConflict as e:
        return {"is_error": True, "error": str(e), "conflict": e.payload}
    except agent_tools.ToolError as e:
        return {"is_error": True, "error": str(e)}
    finally:
        if person and token and token != presented:
            agent_tokens.revoke_turn(token)
    out = {"is_error": bool(result.get("is_error")), "json": result.get("json")}
    if out["is_error"] and isinstance(out["json"], dict) and out["json"].get("error"):
        out["error"] = str(out["json"]["error"])
    if name in SCALE_CHECKED and not out["is_error"] and project_id:
        warnings = _scale_warnings(project_id, args)
        if warnings:
            out["scale_warnings"] = warnings
    for key in ("image", "media_type", "project_id", "text"):
        if result.get(key) is not None:
            out[key] = result[key]
    return out


# ── Kentucky AI through the app's sign-in ────────────────────────────────────────────────────────────────────────
# The platform's own tool catalogue (agent_core/catalogue.py, the in-app agent's too; GET /api/ka/v1/tools): the MCP server lists what the company has and
# calls a tool by NAME; the route comes from the catalogue, never from the caller, and the credential never leaves the app.


class KaCall(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(pattern=r"^[a-z0-9_]{1,64}$")
    arguments: dict[str, Any] = Field(default_factory=dict)


def _ka_error(e) -> HTTPException:
    return HTTPException(e.status if 400 <= e.status < 600 else 502, {"code": e.code, "message": str(e)})


@router.get("/api/mcp/ka/status")
def ka_status(request: Request) -> dict:
    import kentucky_link
    _agent(request)
    key, source = kentucky_link.credential()
    return {"connected": bool(key), "source": source or None}


@router.get("/api/mcp/ka/tools")
def ka_tools_list(request: Request):
    """The company's Kentucky AI tool catalogue; 304 while the caller's If-None-Match is current."""
    from fastapi.responses import JSONResponse, Response

    from agent_core import catalogue
    _agent(request)
    try:
        # re-validated with the platform on every poll (a 304 there costs nothing): the MCP server's own poll interval
        # (OPENTAKEOFF_KA_POLL_S) is the cadence, not the in-app agent's cache window
        status, etag, body = catalogue.catalogue(request.headers.get("if-none-match"))
    except catalogue.ToolCallError as e:
        raise _ka_error(e) from e
    headers = {"ETag": etag, "Cache-Control": "private, no-cache"}
    if status == 304:
        return Response(status_code=304, headers=headers)
    return JSONResponse(body, headers=headers)


@router.post("/api/mcp/ka/call")
def ka_call(body: KaCall, request: Request) -> dict:
    """Run one catalogue tool with the app's sign-in. Billed per use to the company, as in the app.

    The owner's spend control applies however a model is called: a call priced above the company's
    ``auto_approve_usd_per_call`` per unit (agent_core.settings, default $5; the monthly spend limit caps the total) answers ``needs_confirmation`` with the quote and
    runs only when called again with ``confirmed: true`` — after the agent asked the person, exactly as the in-app agent
    does. A call at or below the setting runs straight away."""
    from agent_core import catalogue
    _agent(request)
    args = dict(body.arguments or {})
    confirmed = args.pop("confirmed", False) is True
    try:
        quote = _ka_quote(body.name, args)
        if quote and not confirmed and quote["unit_usd"] > quote["auto_approve_usd_per_call"]:
            return {"tool": body.name, "status": "needs_confirmation", "quote": quote}
        out = catalogue.call(body.name, args)
    except catalogue.ToolCallError as e:
        raise _ka_error(e) from e
    if quote:
        out["charged_estimate_usd"] = quote["estimate_usd"]
    return out


def _ka_quote(name: str, args: dict) -> dict | None:
    """What one call costs (the registry's own price and unit rules), or None for a tool without a price."""
    from agent_core import catalogue, settings
    from agent_core.registry import _units
    _status, _etag, cat = catalogue.catalogue()
    entry = next((e for e in catalogue.parse(cat or {})[0] if e.name == name), None)
    usd = float(((entry.price if entry else None) or {}).get("usd") or 0)
    if entry is None or usd <= 0:
        return None
    units = _units(entry, args)
    auto = settings.auto_approve_usd()
    estimate = round(usd * units, 4)
    return {"model": entry.title, "price": entry.price_text(), "units": units, "unit_usd": usd, "estimate_usd": estimate,
            "auto_approve_usd_per_call": auto,
            "message": (f"Running {entry.title} costs {entry.price_text()} (about ${estimate:.2f} for this request), "
                        f"billed to your company. That is over the ${auto:.2f} your company's owner lets an agent spend "
                        "without asking. Ask the person to confirm; if they agree, call this tool again with the same "
                        "arguments and confirmed: true. Do not retry without their yes.")}
