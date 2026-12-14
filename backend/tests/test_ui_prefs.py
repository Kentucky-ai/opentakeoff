"""The desktop app keeps its address between starts, and "Hide the tour and sample project" is kept on disk, so the
sample project does not come back when the browser storage of a new address starts empty."""
import importlib


def test_prefs_kept_per_person_and_only_allowed_keys(tmp_path, monkeypatch):
    import config
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path)
    ui_prefs = importlib.import_module("ui_prefs")
    assert ui_prefs.get("ann") == {}
    assert ui_prefs.set_many("ann", {"otp:hide-tour": "1", "spline_token": "secret"}) == {"otp:hide-tour": "1"}
    assert ui_prefs.sample_hidden("ann") and not ui_prefs.sample_hidden("bob")
    ui_prefs.set_many("ann", {"otp:hide-tour": None})
    assert not ui_prefs.sample_hidden("ann")


def test_desktop_port_is_reused_and_falls_back_when_taken(tmp_path):
    import local_server
    first = local_server._bind(0, tmp_path)
    port = first.getsockname()[1]
    first.close()
    again = local_server._bind(0, tmp_path)
    assert again.getsockname()[1] == port   # same address, same browser storage
    again.listen()
    other = local_server._bind(0, tmp_path)   # the old port is busy: any free one, remembered for next time
    assert other.getsockname()[1] != port
    assert (tmp_path / local_server.PORT_FILE).read_text() == str(other.getsockname()[1])
    again.close()
    other.close()
