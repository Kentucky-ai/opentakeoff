"""claude_desktop.py and its routes (mcp_api.py): connect Claude Desktop in one click, the desktop app only.

Pinned here: the config merge keeps every other server and setting, backs the file up, is idempotent, replaces an
outdated npx entry in place and never overwrites a file that is not JSON; status tells this app's server from npx, the
release bundle or nothing, in the config and in an unpacked extension; the generated .mcpb is a valid bundle whose
loader runs this app's server and holds no token; the paths are each OS's own (spaces kept); a hosted server refuses.
"""
import json
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import claude_desktop as cd
import config
import main
import mcp_api
import otp_users
import store
from conftest import TEST_ROSTER

NODE = "/Applications/Open Takeoff.app/Contents/Resources/node/bin/node"


@pytest.fixture
def home(tmp_path, monkeypatch):
    h = tmp_path / "home dir"            # a space, as in "Application Support"
    h.mkdir()
    monkeypatch.setenv("HOME", str(h))
    monkeypatch.setenv("USERPROFILE", str(h))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.setattr(cd, "_platform", lambda: "darwin")
    # Keep the host Mac's installed application out of this fictional home.
    real_is_dir = Path.is_dir
    monkeypatch.setattr(Path, "is_dir", lambda p: p != Path("/Applications/Claude.app") and real_is_dir(p))
    return h


@pytest.fixture(autouse=True)
def opened(monkeypatch):
    # never hand a file to the real OS in a test
    seen = []
    monkeypatch.setattr(cd, "open_with_os", lambda p, platform=None: seen.append(p) or True)
    return seen


@pytest.fixture
def entry(tmp_path):
    d = tmp_path / "Open Takeoff" / "mcp-server"
    d.mkdir(parents=True)
    (d / "index.js").write_text("// fictional")
    (d / "package.json").write_text(json.dumps({"name": "opentakeoff-mcp", "version": "1.0.3"}))
    return str(d / "index.js")


def _cfg_path(home: Path) -> Path:
    return home / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"


def _write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data if isinstance(data, str) else json.dumps(data, indent=2))


# ── paths ──────────────────────────────────────────────────────────────────────────────────────────────────────


def test_config_paths_per_os(home, monkeypatch, tmp_path):
    assert cd.config_path("darwin") == _cfg_path(home)
    appdata = tmp_path / "Users" / "Pat Smith" / "AppData" / "Roaming"
    local = tmp_path / "Users" / "Pat Smith" / "AppData" / "Local"
    monkeypatch.setenv("APPDATA", str(appdata))
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    assert cd.config_path("win32") == appdata / "Claude" / "claude_desktop_config.json"
    # the Microsoft Store install keeps its settings in a redirected folder: used when that is the one that exists
    msix = local / "Packages" / "Claude_pzs8sxrjxfjjc" / "LocalCache" / "Roaming" / "Claude"
    msix.mkdir(parents=True)
    assert cd.config_path("win32") == msix / "claude_desktop_config.json"
    assert cd.installed("win32")
    assert cd.config_path("linux") == home / ".config" / "Claude" / "claude_desktop_config.json"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    assert cd.config_path("linux") == tmp_path / "xdg" / "Claude" / "claude_desktop_config.json"


def test_installed_follows_the_settings_folder(home):
    assert not cd.installed("darwin") or Path("/Applications/Claude.app").is_dir()
    _cfg_path(home).parent.mkdir(parents=True)
    assert cd.installed("darwin")


# ── config merge ───────────────────────────────────────────────────────────────────────────────────────────────


def test_merge_keeps_other_servers_backs_up_and_is_idempotent(home, entry):
    path = _cfg_path(home)
    other = {"command": "uvx", "args": ["mcp-server-fetch"], "env": {"X": "1"}}
    _write(path, {"globalShortcut": "Ctrl+Space", "mcpServers": {"fetch": other}})
    r = cd.merge_config(path, NODE, entry)
    assert r["changed"] is True and r["backup"]
    backup = Path(r["backup"])
    assert backup.parent == path.parent and backup.name.startswith("claude_desktop_config.json.opentakeoff-backup-")
    assert json.loads(backup.read_text())["mcpServers"] == {"fetch": other}      # the original, byte for byte in JSON
    data = json.loads(path.read_text())
    assert data["globalShortcut"] == "Ctrl+Space"
    assert data["mcpServers"]["fetch"] == other
    assert data["mcpServers"]["opentakeoff"] == {"command": NODE, "args": [entry]}
    # nothing secret goes in: no token, no env of ours
    assert "token" not in path.read_text().lower()
    # again: no write, no second backup
    before = path.read_text()
    again = cd.merge_config(path, NODE, entry)
    assert again == {"changed": False, "backup": None, "config_file": str(path)}
    assert path.read_text() == before
    assert len(list(path.parent.glob("*.opentakeoff-backup-*"))) == 1


def test_merge_creates_the_file_when_there_is_none(home, entry):
    path = _cfg_path(home)
    r = cd.merge_config(path, NODE, entry)
    assert r["changed"] and r["backup"] is None
    assert json.loads(path.read_text()) == {"mcpServers": {"opentakeoff": {"command": NODE, "args": [entry]}}}


def test_merge_replaces_an_outdated_npx_entry_in_place_keeping_its_env(home, entry):
    path = _cfg_path(home)
    _write(path, {"mcpServers": {"takeoff": {"command": "npx", "args": ["-y", "opentakeoff-mcp"],
                                             "env": {"OPENTAKEOFF_KA_KEY": "ka-fictional"}}}})
    assert cd.status(NODE, entry)["state"] == "outdated"
    cd.merge_config(path, NODE, entry)
    servers = json.loads(path.read_text())["mcpServers"]
    assert list(servers) == ["takeoff"]                                   # not duplicated under a second name
    assert servers["takeoff"] == {"command": NODE, "args": [entry], "env": {"OPENTAKEOFF_KA_KEY": "ka-fictional"}}
    assert cd.status(NODE, entry)["state"] == "connected"


def test_merge_never_overwrites_a_file_that_is_not_json(home, entry):
    path = _cfg_path(home)
    _write(path, '{"mcpServers": {"fetch": ')
    with pytest.raises(cd.ConfigError):
        cd.merge_config(path, NODE, entry)
    assert path.read_text() == '{"mcpServers": {"fetch": '
    assert cd.status(NODE, entry)["config_unreadable"] is True


# ── status ─────────────────────────────────────────────────────────────────────────────────────────────────────


def test_status_tells_this_apps_server_from_npx_and_from_nothing(home, entry):
    s = cd.status(NODE, entry)
    assert s["state"] == "not_connected" and s["via"] is None and s["installed"] is False and s["platform"] == "macos"
    path = _cfg_path(home)
    _write(path, {"mcpServers": {"opentakeoff": {"command": "npx", "args": ["-y", "opentakeoff-mcp"]}}})
    s = cd.status(NODE, entry)
    assert (s["state"], s["via"], s["installed"]) == ("outdated", "config", True)
    _write(path, {"mcpServers": {"opentakeoff": {"command": "node", "args": [entry]}}})
    assert cd.status(NODE, entry)["state"] == "connected"
    # another copy of the app (an old install somewhere else) is outdated too
    _write(path, {"mcpServers": {"opentakeoff": {"command": "node", "args": ["/old/place/index.js"]}}})
    assert cd.status(NODE, entry)["state"] == "outdated"


def test_status_reads_an_unpacked_extension(home, entry, tmp_path):
    ext = _cfg_path(home).parent / "Claude Extensions" / "local.mcpb.kentucky-ai.opentakeoff-mcp"
    ext.mkdir(parents=True)
    # the release bundle: its own copy of the npm server inside the extension
    (ext / "manifest.json").write_text(json.dumps({"name": "opentakeoff-mcp", "version": "1.0.0", "server": {
        "type": "node", "entry_point": "index.js", "mcp_config": {"command": "node", "args": ["${__dirname}/index.js"]}}}))
    s = cd.status(NODE, entry)
    assert (s["state"], s["via"]) == ("outdated", "extension")
    # the one this app makes: its loader runs this app's server
    (ext / "manifest.json").write_text(json.dumps(cd.manifest(NODE, entry)))
    s = cd.status(NODE, entry)
    assert (s["state"], s["via"]) == ("connected", "extension")


# ── the extension ──────────────────────────────────────────────────────────────────────────────────────────────


def test_the_generated_extension_runs_this_apps_server_and_holds_no_token(tmp_path, entry):
    out = cd.build_extension(tmp_path / "app data" / "claude-desktop", NODE, entry)
    assert out.name == "OpenTakeoff.mcpb" and out.is_file()
    with zipfile.ZipFile(out) as z:
        assert sorted(z.namelist()) == ["manifest.json", "server/index.js"]
        m = json.loads(z.read("manifest.json"))
        loader = z.read("server/index.js").decode()
    assert m["manifest_version"] == "0.2" and m["name"] == "opentakeoff-mcp" and m["version"] == "1.0.3"
    assert m["author"]["name"] == "Kentucky AI"                     # the release bundle's id: ours replaces it
    srv = m["server"]
    assert srv["type"] == "node" and srv["entry_point"] == "server/index.js"
    assert srv["mcp_config"] == {"command": NODE, "args": ["${__dirname}/server/index.js"],
                                 "env": {"OPENTAKEOFF_APP_SERVER": entry}}
    assert json.dumps(entry) in loader                              # quoted for JS, spaces and backslashes kept
    assert "token" not in json.dumps(m).lower() and "agent_token" not in loader


def test_windows_paths_are_quoted_for_the_loader(tmp_path):
    win = r"C:\Program Files\Open Takeoff\mcp-server\index.js"
    out = cd.build_extension(tmp_path, r"C:\Program Files\Open Takeoff\node\node.exe", win)
    with zipfile.ZipFile(out) as z:
        loader = z.read("server/index.js").decode()
    assert r'"C:\\Program Files\\Open Takeoff\\mcp-server\\index.js"' in loader
    assert cd.classify({"command": "node.exe", "args": [r"C:\Program Files\Open Takeoff\mcp-server\index.js"]}, win) \
        == "connected"


# ── routes ─────────────────────────────────────────────────────────────────────────────────────────────────────


@pytest.fixture
def ws(tmp_path, monkeypatch, home, entry):
    # TestClient here runs without lifespan startup. Stand in for the local listener.
    import mcp_transport
    monkeypatch.setattr(mcp_transport, "endpoint", {"port": 9124, "certificate": "test-certificate"})
    projects = tmp_path / "projects"
    projects.mkdir()
    monkeypatch.setattr(store, "PROJECTS_DIR", projects)
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    monkeypatch.setattr(otp_users, "ROLES", tuple(set(TEST_ROSTER.values())))
    otp_users.save([{"email": f"{n.split()[0].lower()}@acme.test", "name": n, "role": r, "pw": ""}
                    for n, r in TEST_ROSTER.items()])
    monkeypatch.setattr(mcp_api, "bundle_entry", lambda: entry)
    monkeypatch.setattr(mcp_api, "_desktop_node", lambda: NODE)
    return TestClient(main.app)


def test_hosted_server_refuses(ws, monkeypatch):
    monkeypatch.delenv("OTP_LOCAL", raising=False)
    for r in (ws.get("/api/mcp/connect/claude-desktop"), ws.post("/api/mcp/connect/claude-desktop", json={})):
        assert r.status_code == 403 and r.json()["detail"]["code"] == "desktop_only"


def test_claude_desktop_missing_is_said_with_the_download_link(ws, monkeypatch):
    monkeypatch.setenv("OTP_LOCAL", "1")
    monkeypatch.setattr(cd, "installed", lambda platform=None: False)
    r = ws.post("/api/mcp/connect/claude-desktop", json={})
    assert r.status_code == 409
    d = r.json()["detail"]
    assert d["code"] == "claude_desktop_missing" and d["download_url"] == "https://claude.ai/download"


def test_connect_opens_the_extension_and_mints_the_token(ws, monkeypatch, home, entry, opened):
    monkeypatch.setenv("OTP_LOCAL", "1")
    _cfg_path(home).parent.mkdir(parents=True)                   # Claude Desktop has run once
    assert ws.get("/api/mcp/connect/claude-desktop").json()["state"] == "not_connected"
    r = ws.post("/api/mcp/connect/claude-desktop", json={})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["method"] == "extension" and body["opened"] is True
    mcpb = Path(body["extension_file"])
    assert opened == [mcpb] and mcpb.parent == mcp_api.home_dir() / "claude-desktop"
    # the server will find a token: Connect ran for this person
    assert mcp_api._discovered_token(mcp_api.app_url())
    assert "token" not in body
    assert not _cfg_path(home).exists()                         # the extension way leaves the config alone


def test_connect_updates_an_outdated_config_entry_in_place(ws, monkeypatch, home, entry, opened):
    monkeypatch.setenv("OTP_LOCAL", "1")
    _write(_cfg_path(home), {"mcpServers": {"opentakeoff": {"command": "npx", "args": ["-y", "opentakeoff-mcp"]},
                                            "fetch": {"command": "uvx", "args": ["mcp-server-fetch"]}}})
    s = ws.get("/api/mcp/connect/claude-desktop").json()
    assert (s["state"], s["via"]) == ("outdated", "config")
    body = ws.post("/api/mcp/connect/claude-desktop", json={"method": "auto"}).json()
    assert body["method"] == "config" and body["changed"] and body["restart_needed"] and body["backup"]
    assert body["status"]["state"] == "connected"
    assert opened == []
    servers = json.loads(_cfg_path(home).read_text())["mcpServers"]
    assert servers["fetch"] == {"command": "uvx", "args": ["mcp-server-fetch"]}
    assert servers["opentakeoff"] == {"command": NODE, "args": [entry]}


def test_an_agent_token_cannot_connect_claude_desktop(ws, monkeypatch):
    import agent_tokens
    monkeypatch.setenv("OTP_LOCAL", "1")
    token = agent_tokens.mint("Sam Estimator")
    ws.cookies.clear()
    r = ws.post("/api/mcp/connect/claude-desktop", json={},
                headers={"X-Spline-Agent-Token": token, "X-OTP-Connector": "opentakeoff-mcp/test"})
    assert r.status_code in (401, 403)


def test_unavailable_local_listener_does_not_install_or_mint(ws, monkeypatch, home, opened):
    import mcp_transport
    import agent_tokens
    monkeypatch.setenv("OTP_LOCAL", "1")
    monkeypatch.setattr(mcp_transport, "endpoint", None)
    _cfg_path(home).parent.mkdir(parents=True)
    assert ws.post("/api/mcp/connect/claude-desktop", json={}).status_code == 503
    assert not opened and not agent_tokens.holders()
