"""Connect Claude Desktop to this app's MCP server in one click (the desktop app only; mcp_api.py has the routes).

Two ways in, both pointing at the copy of the server inside this app (``OTP_MCP_BUNDLE_DIR``, run by the app's own
Node ``OTP_NODE``), never the public npm package, which has no premium tools:

* **Extension** (the default): a small Claude Desktop Extension (``.mcpb``, formerly ``.dxt``) is written to the app's
  folder (``~/.opentakeoff/claude-desktop/OpenTakeoff.mcpb``) and opened with the OS, so Claude Desktop shows its own
  install dialog. The bundle holds only a manifest and a loader that starts the server inside this app; the app's
  agent token is not in it (the server reads it from ``~/.opentakeoff/mcp.json`` itself).
* **Config file**: the server entry is merged into Claude Desktop's ``claude_desktop_config.json`` under
  ``mcpServers.opentakeoff``. The file is backed up first, every other server and setting is kept as it was, an entry
  that is already right is not rewritten, and a file that is not valid JSON is never overwritten. Claude Desktop reads
  the file at start, so the person restarts it.

``status()`` says whether Claude Desktop is installed and whether an OpenTakeoff entry (config or extension) runs this
app's server ("connected"), something else such as ``npx -y opentakeoff-mcp`` or the release bundle ("outdated"), or
is not there ("not_connected").
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

SERVER_NAME = "opentakeoff"
EXTENSION_NAME = "opentakeoff-mcp"         # the release .mcpb's name too, so ours replaces it in Claude Desktop
CONFIG_FILE = "claude_desktop_config.json"
DOWNLOAD_URL = "https://claude.ai/download"
SERVER_ENV = "OPENTAKEOFF_APP_SERVER"      # the loader inside the extension starts the server at this path


def _platform() -> str:
    return sys.platform


def _env(name: str) -> str:
    return os.environ.get(name, "").strip()


# ── where Claude Desktop keeps things ────────────────────────────────────────────────────────────────────────────


def claude_dirs(platform: str | None = None) -> list[Path]:
    """Claude Desktop's settings folders on this computer, the usual one first.

    macOS: ~/Library/Application Support/Claude. Windows: %APPDATA%\\Claude, and the Microsoft Store (MSIX) install's
    redirected copy under %LOCALAPPDATA%\\Packages\\Claude_*\\LocalCache\\Roaming\\Claude. Linux has no official build;
    community builds use $XDG_CONFIG_HOME/Claude (~/.config/Claude)."""
    platform = platform or _platform()
    home = Path.home()
    if platform == "darwin":
        return [home / "Library" / "Application Support" / "Claude"]
    if platform == "win32":
        out = []
        appdata = _env("APPDATA")
        out.append(Path(appdata) / "Claude" if appdata else home / "AppData" / "Roaming" / "Claude")
        local = _env("LOCALAPPDATA")
        packages = (Path(local) if local else home / "AppData" / "Local") / "Packages"
        try:
            out += sorted(p / "LocalCache" / "Roaming" / "Claude" for p in packages.glob("Claude_*") if p.is_dir())
        except OSError:
            pass
        return out
    xdg = _env("XDG_CONFIG_HOME")
    return [(Path(xdg) if xdg else home / ".config") / "Claude"]


def config_path(platform: str | None = None) -> Path:
    """The config file Claude Desktop reads: the first of claude_dirs() whose folder exists, else the usual one."""
    dirs = claude_dirs(platform)
    for d in dirs:
        if (d / CONFIG_FILE).is_file():
            return d / CONFIG_FILE
    for d in dirs:
        if d.is_dir():
            return d / CONFIG_FILE
    return dirs[0] / CONFIG_FILE


def installed(platform: str | None = None) -> bool:
    """Is Claude Desktop on this computer? Its settings folder, or the app itself where it usually lives."""
    platform = platform or _platform()
    if any(d.is_dir() for d in claude_dirs(platform)):
        return True
    home = Path.home()
    if platform == "darwin":
        return any(p.is_dir() for p in (Path("/Applications/Claude.app"), home / "Applications" / "Claude.app"))
    if platform == "win32":
        local = _env("LOCALAPPDATA")
        return (Path(local) if local else home / "AppData" / "Local").joinpath("AnthropicClaude").is_dir()
    return bool(shutil.which("claude-desktop"))


# ── what this app's entry is ─────────────────────────────────────────────────────────────────────────────────────


def server_entry(node: str, entry: str) -> dict:
    """The mcpServers entry that runs this app's server."""
    return {"command": node, "args": [entry]}


def _same_path(a: str, b: str) -> bool:
    if not a or not b:
        return False
    norm = (lambda p: os.path.normcase(os.path.normpath(p)))
    return norm(a) == norm(b)


def classify(entry: dict | None, want_entry: str) -> str:
    """"connected" when an entry runs this app's server (index.js at want_entry, directly or through the extension's
    loader), "outdated" when it is an OpenTakeoff entry that runs something else (npx -y opentakeoff-mcp, another
    copy), "not_connected" when there is none."""
    if not isinstance(entry, dict):
        return "not_connected"
    args = [a for a in (entry.get("args") or []) if isinstance(a, str)]
    env = entry.get("env") if isinstance(entry.get("env"), dict) else {}
    if any(_same_path(a, want_entry) for a in args) or _same_path(str(env.get(SERVER_ENV) or ""), want_entry):
        return "connected"
    return "outdated"


def _read_config(path: Path) -> dict | None:
    """The config as a dict; {} when the file is missing or empty; None when it is not valid JSON (never overwritten)."""
    try:
        text = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return {}
    except OSError:
        return None
    if not text.strip():
        return {}
    try:
        data = json.loads(text)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _config_key(servers: dict, want_entry: str = "") -> str | None:
    """The name of the OpenTakeoff entry in mcpServers: "opentakeoff", else one added under another name by hand (it
    runs opentakeoff-mcp, or this app's server)."""
    if isinstance(servers.get(SERVER_NAME), dict):
        return SERVER_NAME
    for k, v in servers.items():
        if not isinstance(v, dict):
            continue
        args = [str(a) for a in (v.get("args") or [])]
        if any("opentakeoff-mcp" in a for a in args) or any(_same_path(a, want_entry) for a in args):
            return k
    return None


def _config_entry(data: dict, want_entry: str = "") -> dict | None:
    servers = data.get("mcpServers")
    if not isinstance(servers, dict):
        return None
    key = _config_key(servers, want_entry)
    return servers[key] if key else None


def _extensions(platform: str | None = None) -> list[dict]:
    """The OpenTakeoff extensions Claude Desktop has unpacked (Claude Extensions/<id>/manifest.json): their
    mcp_config, read from the manifest with ${__dirname} resolved."""
    out = []
    for d in claude_dirs(platform):
        root = d / "Claude Extensions"
        try:
            folders = [p for p in root.iterdir() if p.is_dir()]
        except OSError:
            continue
        for folder in folders:
            try:
                m = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if not isinstance(m, dict) or m.get("name") != EXTENSION_NAME:
                continue
            cfg = dict(((m.get("server") or {}).get("mcp_config")) or {})
            cfg["args"] = [str(a).replace("${__dirname}", str(folder)) for a in (cfg.get("args") or [])]
            out.append({"folder": str(folder), "version": m.get("version"), "mcp_config": cfg})
    return out


def status(node: str, entry: str | None, platform: str | None = None) -> dict:
    """What the page shows on the Claude Desktop card."""
    platform = platform or _platform()
    path = config_path(platform)
    data = _read_config(path)
    cfg_state = classify(_config_entry(data or {}, entry or ""), entry or "") if entry else "not_connected"
    if entry is None and data and _config_entry(data):
        cfg_state = "outdated"
    ext = _extensions(platform)
    ext_state = "not_connected"
    for e in ext:
        s = classify(e["mcp_config"], entry or "") if entry else "outdated"
        if s == "connected" or ext_state == "not_connected":
            ext_state = s
    # connected wins (either way works); else outdated (an entry to update); else none
    order = {"connected": 0, "outdated": 1, "not_connected": 2}
    state, via = min(((cfg_state, "config"), (ext_state, "extension")), key=lambda t: order[t[0]])
    return {
        "platform": {"darwin": "macos", "win32": "windows"}.get(platform, "linux"),
        "installed": installed(platform),
        "state": state,
        "via": via if state != "not_connected" else None,
        "config_file": str(path),
        "config_unreadable": data is None,
        "available": bool(entry),
        "download_url": DOWNLOAD_URL,
    }


# ── the config-file way ──────────────────────────────────────────────────────────────────────────────────────────


class ConfigError(Exception):
    pass


def merge_config(path: Path, node: str, entry: str) -> dict:
    """Put this app's server under mcpServers.opentakeoff, keeping everything else. Backs the file up first (next to
    it, ``claude_desktop_config.json.opentakeoff-backup-<time>``); an entry already right is left alone (no write, no
    backup). An outdated OpenTakeoff entry added under another name is replaced in place, not duplicated."""
    data = _read_config(path)
    if data is None:
        raise ConfigError(f"Claude Desktop's settings file is not valid JSON, so it was left as it is: {path}")
    servers = data.get("mcpServers")
    if servers is not None and not isinstance(servers, dict):
        raise ConfigError(f"Claude Desktop's settings file has an unexpected mcpServers value, so it was left as it is: {path}")
    servers = dict(servers or {})
    want = server_entry(node, entry)
    key = _config_key(servers, entry) or SERVER_NAME
    old = servers.get(key)
    if isinstance(old, dict) and old.get("command") == want["command"] and old.get("args") == want["args"]:
        return {"changed": False, "backup": None, "config_file": str(path)}
    # keep anything the person added to the entry (env such as OPENTAKEOFF_KA_KEY), replace how it runs
    merged = {**(old if isinstance(old, dict) else {}), **want}
    servers[key] = merged
    data["mcpServers"] = servers
    backup = None
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        backup = path.with_name(f"{path.name}.opentakeoff-backup-{time.strftime('%Y%m%d-%H%M%S')}")
        n = 1
        while backup.exists():
            backup = backup.with_name(f"{path.name}.opentakeoff-backup-{time.strftime('%Y%m%d-%H%M%S')}-{n}")
            n += 1
        shutil.copy2(path, backup)
    tmp = path.with_name(f".{path.name}.opentakeoff.tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return {"changed": True, "backup": str(backup) if backup else None, "config_file": str(path)}


# ── the extension way ────────────────────────────────────────────────────────────────────────────────────────────

_LOADER = """\
// OpenTakeoff for Claude Desktop: starts the MCP server that ships inside the OpenTakeoff app on this computer, so it
// updates with the app. Made by the app (Settings > Account & AI > Connect Claude Desktop); holds no token.
const { existsSync } = require("node:fs");
const { pathToFileURL } = require("node:url");
const entry = process.env.%(env)s || %(entry)s;
if (!existsSync(entry)) {
  process.stderr.write("OpenTakeoff's server is not at " + entry + ". Open OpenTakeoff > Settings > Account & AI and " +
    "click Connect Claude Desktop again.\\n");
  process.exit(1);
}
import(pathToFileURL(entry).href).catch((e) => { process.stderr.write(String((e && e.stack) || e) + "\\n"); process.exit(1); });
"""


def _version(entry: str) -> str:
    try:
        v = json.loads((Path(entry).parent / "package.json").read_text(encoding="utf-8")).get("version")
        return v if isinstance(v, str) and v else "1.0.0"
    except (OSError, ValueError):
        return "1.0.0"


def manifest(node: str, entry: str) -> dict:
    """The MCPB manifest (0.2, as mcp/scripts/build-mcpb.mjs) of a bundle whose loader runs this app's server with the
    app's Node. Same name and author as the release bundle, so Claude Desktop treats it as the same extension."""
    return {
        "manifest_version": "0.2",
        "name": EXTENSION_NAME,
        "display_name": "OpenTakeoff",
        "version": _version(entry),
        "description": "Work on your OpenTakeoff plans, takeoffs and estimates from Claude Desktop.",
        "long_description": ("Connects Claude Desktop to the OpenTakeoff app on this computer. It runs the server inside "
                             "the app, so it updates with the app. What Claude draws lands as pencil for you to "
                             "review, and estimate changes wait for your approval in the app. Runs on your own Claude "
                             "plan; OpenTakeoff charges nothing for it."),
        "author": {"name": "Kentucky AI", "url": "https://github.com/Kentucky-ai"},
        "homepage": "https://opentakeoff.kentucky-ai.com",
        "license": "AGPL-3.0-only",
        "keywords": ["construction", "takeoff", "estimating", "blueprints"],
        "server": {
            "type": "node",
            "entry_point": "server/index.js",
            "mcp_config": {"command": node, "args": ["${__dirname}/server/index.js"], "env": {SERVER_ENV: entry}},
        },
        "compatibility": {"platforms": ["darwin", "win32", "linux"], "runtimes": {"node": ">=20"}},
    }


def build_extension(out_dir: Path, node: str, entry: str) -> Path:
    """Write OpenTakeoff.mcpb (a zip: manifest.json + server/index.js) into out_dir and return its path."""
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / "OpenTakeoff.mcpb"
    tmp = out_dir / ".OpenTakeoff.mcpb.tmp"
    loader = _LOADER % {"env": SERVER_ENV, "entry": json.dumps(entry)}
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", json.dumps(manifest(node, entry), indent=2) + "\n")
        z.writestr("server/index.js", loader)
    os.replace(tmp, target)
    return target


def open_with_os(path: Path, platform: str | None = None) -> bool:
    """Open a file with the app the OS has for it (Claude Desktop for .mcpb). False when nothing opens it."""
    platform = platform or _platform()
    try:
        if platform == "win32":
            os.startfile(str(path))     # type: ignore[attr-defined]  # raises OSError when no app is registered
            return True
        if platform == "darwin":
            cmd = ["open", str(path)]
        else:
            cmd = ["xdg-open", str(path)]
        r = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20)
        if r.returncode != 0 and platform == "darwin":
            # the file type not registered yet (Claude Desktop never opened): hand it to the app by name
            r = subprocess.run(["open", "-a", "Claude", str(path)], stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=20)
        return r.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False
