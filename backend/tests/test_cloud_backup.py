"""Cloud Backup (cloud_backup.py, the paid add-on) against the fake platform (tests/fake_ka_platform.py).

Pinned:
- offered, not hidden: locked or signed out says "Cloud Backup is a paid add-on", and NOTHING is read, spooled or sent (the
  platform sees no backup call at all, and the scheduler asks it nothing);
- with the add-on: "Back up now" uploads the "Download everything" zip in parts, each checked, and the platform's copy
  is byte-identical (sha256) and verifies against its own manifest; the status shows time, size and usage against the quota;
- resumable: a run that dies half way (the platform answers 500 after some parts) keeps its spool and, on the next run, sends
  ONLY the parts the platform lacks; the finished copy is identical to one that was never interrupted;
- a file over the limit and a refused payment are said in words, and waiting ones are retried tomorrow night; a platform that stores a file that does not match is not
  trusted; the nightly schedule is due once per night and an app closed at 02:00 catches up;
- restore from Cloud Backup: the same preview, never-overwrite, as-copy flow; a job comes back with its estimate to the cent,
  and a download that does not match its checksum is refused before anything is staged.
"""
import hashlib
import io
import json
import shutil
import time
import zipfile
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import cloud_backup
import config
import kentucky_ai
import store
import oss_fixtures as fx
from test_kentucky_ai import client, platform, _sign_in  # noqa: F401  (the fake platform + a signed-in local app)

FIX = Path(__file__).parent / "fixtures" / "oss_import"


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    monkeypatch.setattr(cloud_backup, "_sleep", lambda s: None)
    cloud_backup._last_seen.update(fingerprint=None)
    cloud_backup._remote_cache.update(at=0.0, value=None)
    cloud_backup._ext_cache.update(at=0.0, value=None)
    root = Path(config.WORKSPACE_DIR)
    monkeypatch.setattr(store, "PROJECTS_DIR", root / "projects")
    (root / "projects").mkdir(parents=True, exist_ok=True)
    (root / "company_settings.json").write_text(json.dumps({"company_name": "Fictional Floors"}))
    monkeypatch.setenv("OTP_CLOUD_BACKUP_SCHEDULER", "0")


def _accept_terms(client):
    """The account just signed in ticks the Terms box (each account accepts for itself: ka_terms)."""
    t = client.get("/api/account/terms").json()
    if t["needs_acceptance"]:
        client.post("/api/account/terms/accept", json={"terms_version": t["terms_version"], "privacy_version": t["privacy_version"]})


def _active(platform, client, user="olive", state="active", notice=True):
    platform.allowlist.add(user)
    platform.enable_backup(state)
    _sign_in(client, platform, user)
    _accept_terms(client)
    if notice:      # the one-time sync notice was shown (SyncNotice.jsx); before it, nothing is uploaded on a schedule
        assert client.post("/api/workspace/cloud-backup/sync/notice").status_code == 200


def _complete(platform):
    return [b for b in platform.backups.values() if b["state"] == "complete"]


def _import_job(client, name="northside-office.otk"):
    r = client.post("/api/project-import/preview", files={"files": (name, (FIX / name).read_bytes(), "application/octet-stream")})
    assert r.status_code == 200, r.text
    c = client.post("/api/project-import/commit", json={"token": r.json()["token"]})
    assert c.status_code == 200, c.text
    return c.json()["projects"][0]["project_id"]


def _total(client, pid):
    return client.get(f"/api/projects/{pid}/priced-estimate").json()["totals"]["bid_total"]


# ── locked and signed out: offered, nothing leaves ───────────────────────────

def test_signed_out_it_is_offered_and_nothing_is_sent(platform, client):
    s = client.get("/api/workspace/cloud-backup").json()
    assert s["available"] and s["active"] is False and s["locked"]["signed_in"] is False
    assert s["locked"]["code"] == "paid_feature_locked" and "Cloud Backup is a paid add-on" in s["locked"]["message"]
    assert client.post("/api/workspace/cloud-backup/run").status_code == 402
    assert cloud_backup.tick() == "signed_out"
    assert platform.backup_calls == [] and not (Path(config.WORKSPACE_DIR) / "cloud_backup" / "current.zip").exists()


def test_signed_in_without_the_add_on_history_is_locked_and_the_workspace_syncs_its_latest_copy(platform, client):
    platform.allowlist.add("olive")
    _sign_in(client, platform, "olive")
    s = client.get("/api/workspace/cloud-backup").json()
    assert s["active"] is False and s["locked"]["signed_in"] is True and s["locked"]["title"] == "Add Cloud Backup"
    assert s["locked"]["add_url"].endswith("/ka/extensions/cloud-backup/") and "$4" in s["price"]
    assert s["sync"]["available"] is True and s["latest"] is None, "free: syncs, nothing synced yet"
    assert cloud_backup.tick() == "awaiting_notice"
    assert [c for c in platform.sync_calls if c[0] in ("POST", "PUT")] == [], "nothing is uploaded before the notice"
    r = client.post("/api/workspace/cloud-backup/run")
    assert r.status_code == 202, r.text
    _wait_idle()
    assert platform.backup_calls == [], "nothing went to Cloud Backup's history"
    assert [m for m, _ in platform.sync_calls if m == "POST"] == ["POST"], "the latest copy went to the account's sync"
    # history is the paid add-on: a backup id is a 402; the latest sync copy is the account's own
    assert client.post("/api/workspace/restore/preview-cloud", json={"backup_id": "bk_x"}).status_code == 402


# ── back up now: the platform's copy is the workspace, to the byte ────────────

def test_back_up_now_uploads_a_checked_copy_the_platform_can_restore(platform, client, monkeypatch):
    platform.backup_chunk_size = 2048
    _active(platform, client)
    pid = _import_job(client)
    assert client.post("/api/workspace/cloud-backup/run").status_code == 202
    for _ in range(300):
        s = client.get("/api/workspace/cloud-backup").json()
        if not s["running"] and s["last_success"]:
            break
        time.sleep(0.1)
    assert s["last_success"] and s["error"] is None and s["phase"] == "idle"
    (stored,) = _complete(platform)
    assert platform.backup_part_puts > 1 and stored["state"] == "complete", "uploaded in ranges the platform named"
    assert hashlib.sha256(stored["data"]).hexdigest() == stored["sha256"] == s["last_success"]["sha256"]
    assert s["last_success"]["size"] == len(stored["data"]) == s["remote"]["backups"][0]["size"]
    assert s["remote"]["usage"]["used_bytes"] == len(stored["data"]) and s["remote"]["usage"]["quota_bytes"] == platform.backup_quota
    z = zipfile.ZipFile(io.BytesIO(stored["data"]))
    manifest = json.loads(z.read("manifest.json"))
    for item in manifest["files"]:
        assert hashlib.sha256(z.read("workspace/" + item["path"])).hexdigest() == item["sha256"]
    assert any(n.startswith(f"workspace/projects/{pid}/") for n in z.namelist())
    assert not any("cloud_backup" in n for n in z.namelist()), "the backup's own working files are not in it"
    assert not (Path(config.WORKSPACE_DIR) / "cloud_backup" / "current.zip").exists(), "the spool is removed once it is safe"
    # a second Back up now while one runs is refused politely
    cloud_backup._RUN_LOCK.acquire()
    try:
        assert client.post("/api/workspace/cloud-backup/run").status_code == 409
    finally:
        cloud_backup._RUN_LOCK.release()


def test_a_member_who_is_not_an_admin_cannot_back_up_or_restore(platform, client):
    import users
    _active(platform, client)
    other = TestClient(__import__("main").app, base_url="http://127.0.0.1:8765")
    other.cookies.set("spline_session", users.make_token("Sam Estimator"))
    assert other.post("/api/workspace/cloud-backup/run").status_code in (401, 403)
    assert other.get("/api/workspace/cloud-backup").status_code in (401, 403)


# ── resumable ────────────────────────────────────────────────────────────────

def test_a_run_that_dies_resumes_and_sends_only_the_missing_parts(platform, client, monkeypatch):
    platform.backup_chunk_size = 1024
    _active(platform, client)
    _import_job(client)
    platform.backup_fail_after_parts = 3                         # the platform (or the network) goes away after 3 parts
    state = cloud_backup.run_blocking("manual")
    assert state["phase"] == "failed" and state["error"]["code"] == "unreachable" and "carry on where it stopped" in state["error"]["message"]
    assert state["retry_at"] and state["upload"]["id"] and (Path(config.WORKSPACE_DIR) / "cloud_backup" / "current.zip").is_file()
    assert platform.backup_part_puts == 3
    spooled = (Path(config.WORKSPACE_DIR) / "cloud_backup" / "current.zip").read_bytes()
    total_parts = -(-len(spooled) // 1024)
    assert total_parts > 4
    platform.backup_fail_after_parts = None
    before = platform.backup_part_puts
    state = cloud_backup.run_blocking("resume")
    assert state["phase"] == "idle" and state["error"] is None and state["last_success"]["size"] == len(spooled)
    assert platform.backup_part_puts - before == total_parts - 3, "only the ranges the platform lacked were sent"
    (stored,) = _complete(platform)
    assert stored["data"] == spooled, "the finished copy is the spooled file, byte for byte"
    assert len(platform.backups) == 1, "the platform resumed the unfinished upload: no second one was opened"


def test_a_killed_app_picks_up_the_spool_on_the_next_tick(platform, client, monkeypatch):
    platform.backup_chunk_size = 1024
    _active(platform, client)
    _import_job(client)
    platform.backup_fail_after_parts = 2
    cloud_backup.run_blocking("manual")
    platform.backup_fail_after_parts = None
    # the app was killed mid-upload: the state still says uploading and there is no thread
    cloud_backup._update(phase="uploading", retry_at=None)
    assert cloud_backup.tick() == "resumed"
    for _ in range(300):
        if not cloud_backup.running() and cloud_backup._load().get("last_success"):
            break
        time.sleep(0.1)
    assert cloud_backup._load()["phase"] == "idle" and len(_complete(platform)) == 1


# ── failures in words ────────────────────────────────────────────────────────

def _fake_backup(platform, size, name):
    platform.backups[name] = {"id": name, "filename": name + ".zip", "size": size, "sha256": "0" * 64, "state": "complete", "kind": "monthly",
                              "created_at": "2026-10-01T02:00:00Z", "completed_at": "2026-10-01T02:30:00Z", "data": b""}


def test_there_is_no_full_account_over_the_included_space_it_uploads_and_the_screen_says_what_it_adds(platform, client):
    """The platform does not refuse a backup for space: over 50 GB is billed ($1 per started 25 GB). So the upload goes, and the
    usage says by how much it is over and what that adds."""
    _active(platform, client)
    _import_job(client)
    gb = 10 ** 9
    _fake_backup(platform, 62 * gb, "bk_old1")              # 62 GB already kept: 12 GB over the included 50
    state = cloud_backup.run_blocking("manual")
    assert state["phase"] == "idle" and state["error"] is None and state["last_success"], "not refused"
    u = cloud_backup.status()["remote"]["usage"]
    assert u["quota_bytes"] == 50 * gb and u["over_bytes"] == u["used_bytes"] - 50 * gb and 12 * gb < u["over_bytes"] < 13 * gb
    assert u["extra_usd"] == 1, "12 GB over is one started 25 GB: $1"
    _fake_backup(platform, 40 * gb, "bk_old2")              # 102 GB: 52 over = three started 25 GB blocks
    cloud_backup._remote_cache["value"] = None
    assert cloud_backup.status()["remote"]["usage"]["extra_usd"] == 3
    _fake_backup(platform, 0, "bk_zero")
    platform.backups.pop("bk_old1"); platform.backups.pop("bk_old2")
    cloud_backup._remote_cache["value"] = None
    u = cloud_backup.status()["remote"]["usage"]
    assert u["over_bytes"] == 0 and u["extra_usd"] == 0, "under the included space nothing is added"


def test_storage_is_in_decimal_gb_as_the_platform_states_it(platform, client):
    """The platform's "50 GB included" is 50 * 10^9 bytes: the price says "50 GB" (binary math made it "46.5661 GB"), and
    the $1 blocks are 25 * 10^9 bytes (app e2e 2026-11-25)."""
    _active(platform, client)
    s = cloud_backup.status()
    assert s["price"] == "$4 per company per month for 50 GB", s["price"]
    assert cloud_backup.fmt_bytes(50 * 10 ** 9) == "50.0 GB"
    _fake_backup(platform, 76 * 10 ** 9, "bk_full")         # 26 GB over: two started 25 GB blocks
    cloud_backup._remote_cache["value"] = None
    assert cloud_backup.status()["remote"]["usage"]["extra_usd"] == 2


def test_a_file_over_the_per_file_limit_is_said_in_words(platform, client):
    _active(platform, client)
    _import_job(client)
    platform.backup_max_file = 1024
    state = cloud_backup.run_blocking("manual")
    err = state["error"]
    assert err["code"] == "too_large" and "over the 50 GB one Cloud Backup file can be" in err["message"]
    assert platform.backup_part_puts == 0 and not (Path(config.WORKSPACE_DIR) / "cloud_backup" / "current.zip").exists()
    assert state["retry_at"] > time.time() + 3600 * 12


def test_a_checksum_the_platform_rejects_is_not_kept_and_a_fresh_copy_is_sent_next_time(platform, client, monkeypatch):
    _active(platform, client)
    real = platform.backup_route

    def corrupting(method, path, headers, body):
        out = real(method, path, headers, body)
        if method == "PUT" and out[0] == 200 and out[1].get("state") == "complete":
            return platform._err(422, "sha256_mismatch", "The bytes do not match the sha256; the upload was discarded.")
        return out
    monkeypatch.setattr(platform, "backup_route", corrupting)
    state = cloud_backup.run_blocking("manual")
    assert state["error"]["code"] == "checksum" and "did not match" in state["error"]["message"] and not state.get("last_success")
    assert not (Path(config.WORKSPACE_DIR) / "cloud_backup" / "current.zip").exists(), "the bad copy is discarded"
    assert state["upload"] is None


def test_a_wrong_offset_resumes_where_the_platform_says(platform, client, monkeypatch):
    platform.backup_chunk_size = 1024
    _active(platform, client)
    _import_job(client)
    real, hits = platform.backup_route, []

    def lagging(method, path, headers, body):
        if method == "PUT" and not hits and headers.get("Content-Range", "").startswith("bytes 1024-"):
            hits.append(1)             # the platform lost a chunk it had acknowledged: it says where it really is
            return platform._err(409, "wrong_offset", "resume", received=0)
        return real(method, path, headers, body)
    monkeypatch.setattr(platform, "backup_route", lagging)
    state = cloud_backup.run_blocking("manual")
    assert hits and state["phase"] == "idle" and state["last_success"]
    (stored,) = _complete(platform)
    assert hashlib.sha256(stored["data"]).hexdigest() == stored["sha256"]


def test_a_refused_payment_waits_until_tomorrow_but_back_up_now_tries_at_once(platform, client):
    _import_job_later = None
    _active(platform, client)
    _import_job(client)
    platform.backup_refuse = "spend_limit"
    state = cloud_backup.run_blocking("nightly")
    assert state["error"]["code"] == "spend_limit" and "monthly spend limit" in state["error"]["message"]
    assert state["retry_at"] > time.time() + 3600 * 12, "tomorrow night, not in fifteen minutes"
    assert cloud_backup.tick(datetime.now().replace(hour=23)) in ("idle", "not_added"), "the scheduler waits"
    platform.backup_refuse = "payment_required"
    assert "card" in cloud_backup.run_blocking("manual")["error"]["message"]
    platform.backup_refuse = ""
    assert cloud_backup.start_run("manual")["started"] is True, "Back up now beats the wait"
    for _ in range(300):
        if not cloud_backup.running():
            break
        time.sleep(0.1)
    assert cloud_backup._load()["phase"] == "idle" and len(_complete(platform)) == 1


def test_back_up_now_after_a_refused_payment_sends_the_workspace_as_it_is_now(platform, client):
    """Local e2e 2026-11-25: refused at the monthly limit (nothing sent), the zip made then was kept; the next Back up now uploaded
    that old zip, so a project made in between was not in the backup the card called "Last backup <now>"."""
    _active(platform, client)
    _import_job(client)
    platform.backup_refuse = "spend_limit"
    assert cloud_backup.run_blocking("manual")["error"]["code"] == "spend_limit"
    platform.backup_refuse = ""
    later = client.post("/api/projects", json={"name": "Made after the refusal"}).json()["id"]
    assert cloud_backup.run_blocking("manual")["phase"] == "idle"
    (stored,) = _complete(platform)
    names = zipfile.ZipFile(io.BytesIO(stored["data"])).namelist()
    assert any(f"/{later}/" in n or n.startswith(f"{later}/") for n in names), "the backup has the project made after the refusal"


def test_a_member_uploads_but_only_admins_see_and_restore_backups(platform, client):
    _active(platform, client, user="pat")                       # pat is a member of the company on the platform
    _import_job(client)
    assert cloud_backup.run_blocking("manual")["phase"] == "idle", "any member's app may upload"
    s = cloud_backup.status()
    assert s["managed_by_admins"] is True and "remote" not in s and s["last_success"]
    r = client.post("/api/workspace/restore/preview-cloud", json={"backup_id": _complete(platform)[0]["id"]})
    assert r.status_code == 403 and "managed by your company admins" in r.json()["detail"]


def test_a_cancelled_cloud_backup_lists_and_downloads_but_uploads_nothing(platform, client):
    _active(platform, client)
    _import_job(client)
    bk = _back_up(platform, client)
    platform.enable_backup("read_only")
    platform.backup_deletes_at = "2026-12-20T00:00:00Z"
    client.get("/api/kentucky/refresh") if False else None
    import kentucky_ai
    kentucky_ai.forget()
    cloud_backup._ext_cache["value"] = None
    s = client.get("/api/workspace/cloud-backup").json()
    assert s["mode"] == "read_only" and s["active"] is False
    assert "Your Cloud Backup was cancelled" in s["read_only_message"] and "before 2026-12-20" in s["read_only_message"]
    assert [b["id"] for b in s["remote"]["backups"]] == [bk["id"]], "the list still works"
    before = [c for c in platform.backup_calls if c[0] in ("POST", "PUT")]
    assert client.post("/api/workspace/cloud-backup/run").status_code == 202, "the workspace still syncs its latest copy"
    _wait_idle()
    assert [c for c in platform.backup_calls if c[0] in ("POST", "PUT")] == before, "no new uploads to the cancelled history"
    assert platform.sync_latest.get("olive"), "it went to the account's sync copy instead"
    # download to the browser, and restore from it, still work
    r = client.get(f"/api/workspace/cloud-backup/{bk['id']}/download")
    assert r.status_code == 200 and r.content == bk["data"] and "attachment" in r.headers["content-disposition"]
    prev = client.post("/api/workspace/restore/preview-cloud", json={"backup_id": bk["id"]})
    assert prev.status_code == 200 and prev.json()["source"]["sha256"] == bk["sha256"]


def test_back_up_now_refuses_at_once_after_the_add_on_is_removed(platform, client):
    """Removed in the Marketplace, Cloud Backup is read-only on the platform at once; the app learns of it when it asks afresh
    (the Marketplace and window focus call /api/kentucky/refresh). "Back up now" must then refuse with the read-only answer the
    screen shows, not be accepted (202) on a minute-old "active" and fail later as read-only (app e2e 2026-11-25)."""
    _active(platform, client)
    assert client.get("/api/workspace/cloud-backup").json()["mode"] == "active"      # cached: the add-on is on
    platform.enable_backup("read_only")                         # removed in the Marketplace pane
    assert client.post("/api/kentucky/refresh").status_code == 200
    r = client.post("/api/workspace/cloud-backup/run")
    assert r.status_code == 202, r.text                         # the workspace still syncs: its latest copy
    _wait_idle()
    assert not [c for c in platform.backup_calls if c[0] == "POST"], "nothing was started in the removed history"
    assert [m for m, _ in platform.sync_calls if m == "POST"] == ["POST"]


def test_a_deleted_cloud_backup_is_offered_again_in_words(platform, client):
    platform.allowlist.add("olive")
    platform.backup_state = "deleted"
    _sign_in(client, platform, "olive")
    s = client.get("/api/workspace/cloud-backup").json()
    assert s["active"] is False and s["mode"] == "deleted" and "backups were deleted" in s["locked"]["message"]


def test_a_busy_export_waits_and_the_error_is_in_words(platform, client, monkeypatch):
    import workspace_export
    _active(platform, client)
    monkeypatch.setattr(workspace_export, "take_snapshot", lambda **_: (_ for _ in ()).throw(workspace_export.ExportBusy("busy")))
    state = cloud_backup.run_blocking("manual")
    assert state["error"]["code"] == "busy" and "workspace download is running" in state["error"]["message"]
    assert state["failures"] == 1 and state["retry_at"] > time.time()


def test_retry_waits_grow_and_reset_after_a_success(platform, client):
    _active(platform, client)
    platform.backup_fail_after_parts = 0
    waits = []
    for _ in range(4):
        st = cloud_backup.run_blocking("manual")
        waits.append(round(st["retry_at"] - time.time()))
        cloud_backup._update(retry_at=None)
    # an upload that could not get through is queued and tried again: the wait grows, but never past OFFLINE_RETRY_MAX_S
    # (and the next look after the account is back online sends it at once: test_offline_upload_is_queued_...)
    assert waits[0] <= cloud_backup.RETRY_FIRST_S and waits[1] > waits[0] and waits[3] <= cloud_backup.OFFLINE_RETRY_MAX_S
    assert waits[3] >= waits[1]
    platform.backup_fail_after_parts = None
    assert cloud_backup.run_blocking("manual")["failures"] == 0


# ── nightly ──────────────────────────────────────────────────────────────────

def test_nightly_is_due_once_per_night_and_an_app_closed_at_two_catches_up():
    at = lambda *a: datetime(*a)           # noqa: E731
    never = {}
    assert cloud_backup.is_due(never, at(2026, 11, 20, 1, 0)), "never backed up: due (last night's 02:00 has passed)"
    done_last_night = {"last_success": {"at": at(2026, 11, 20, 2, 5).timestamp()}}
    assert not cloud_backup.is_due(done_last_night, at(2026, 11, 20, 23, 0))
    assert not cloud_backup.is_due(done_last_night, at(2026, 11, 21, 1, 59)), "not before tonight's 02:00"
    assert cloud_backup.is_due(done_last_night, at(2026, 11, 21, 2, 0))
    assert cloud_backup.is_due(done_last_night, at(2026, 11, 23, 9, 0)), "closed for days: it runs when the app is open"
    waiting = {**never, "retry_at": time.time() + 600}
    assert not cloud_backup.is_due(waiting, at(2026, 11, 20, 3, 0)), "a failed night waits for its retry time"


def test_the_next_run_shown_is_the_schedulers_real_one_never_a_time_already_past(platform, client, monkeypatch):
    """App e2e 2026-11-25: before the first backup the card said "next <today 02:00>", already past, while the scheduler ran
    it within ten minutes. The status names the scheduler's next look and says it is minutes away."""
    _active(platform, client)
    at = lambda *a: datetime(*a)           # noqa: E731
    monkeypatch.setattr(cloud_backup, "_last_tick", at(2026, 11, 25, 16, 0).timestamp())
    nxt, soon = cloud_backup.next_run_at({}, at(2026, 11, 25, 16, 4))
    assert nxt == at(2026, 11, 25, 16, 10) and soon, "never backed up: the scheduler's next look, minutes away"
    done = {"last_success": {"at": at(2026, 11, 25, 2, 5).timestamp()}}
    assert cloud_backup.next_run_at(done, at(2026, 11, 25, 16, 4)) == (at(2026, 11, 26, 2, 0), False)
    waiting = {"retry_at": at(2026, 11, 25, 18, 0).timestamp()}
    assert cloud_backup.next_run_at(waiting, at(2026, 11, 25, 16, 4)) == (at(2026, 11, 25, 18, 0), False), "a failed run waits"
    monkeypatch.setattr(cloud_backup, "_last_tick", None)
    st = client.get("/api/workspace/cloud-backup").json()
    assert st["next_run_soon"] is True and st["last_success"] is None
    assert datetime.fromisoformat(st["next_run"]) >= datetime.now().replace(microsecond=0)


def test_tick_runs_a_due_backup_in_the_background_and_not_a_done_one(platform, client):
    _active(platform, client)
    assert cloud_backup.tick() == "started"
    for _ in range(300):
        if not cloud_backup.running():
            break
        time.sleep(0.1)
    assert cloud_backup._load()["phase"] == "idle"
    assert cloud_backup.tick() == "idle"


# ── restore from Cloud Backup ────────────────────────────────────────────────

def _back_up(platform, client):
    st = cloud_backup.run_blocking("manual")
    assert st["phase"] == "idle", st
    (bk,) = _complete(platform)
    return bk


def test_restore_from_cloud_brings_the_job_back_to_the_cent_and_never_overwrites(platform, client):
    _active(platform, client)
    pid = _import_job(client)
    assert _total(client, pid) == 12761.67
    bk = _back_up(platform, client)
    listing = client.get("/api/workspace/cloud-backup").json()["remote"]["backups"]
    assert [b["id"] for b in listing] == [bk["id"]]
    # the job still exists: it is flagged, skipped by default, and restoring it "as restore" keeps yours
    prev = client.post("/api/workspace/restore/preview-cloud", json={"backup_id": bk["id"]}).json()
    row = next(p for p in prev["projects"] if p["id"] == pid)
    assert row["exists_here"] and prev["source"]["kind"] == "cloud" and prev["source"]["sha256"] == bk["sha256"]
    kept = client.post("/api/workspace/restore/commit", json={"token": prev["token"], "projects": {pid: "restore"}}).json()
    assert kept["projects"][0]["action"] == "kept yours"
    # as a copy: a second job, the estimate to the cent, the original untouched
    prev = client.post("/api/workspace/restore/preview-cloud", json={"backup_id": bk["id"]}).json()
    out = client.post("/api/workspace/restore/commit", json={"token": prev["token"], "projects": {pid: "copy"}}).json()
    copy = out["projects"][0]
    assert copy["action"] == "copied" and copy["name"].endswith("(restored copy)")
    assert _total(client, copy["project_id"]) == 12761.67 and _total(client, pid) == 12761.67
    # lost the job: it comes back as itself
    shutil.rmtree(Path(config.WORKSPACE_DIR) / "projects" / pid)
    prev = client.post("/api/workspace/restore/preview-cloud", json={"backup_id": bk["id"]}).json()
    assert next(p for p in prev["projects"] if p["id"] == pid)["exists_here"] is False
    back = client.post("/api/workspace/restore/commit", json={"token": prev["token"], "projects": {pid: "restore"}}).json()
    assert back["projects"][0]["action"] == "restored" and _total(client, pid) == 12761.67


def test_a_download_that_does_not_match_its_checksum_is_refused_before_anything_is_staged(platform, client):
    _active(platform, client)
    _import_job(client)
    bk = _back_up(platform, client)
    bk["data"] = bk["data"][:-1] + bytes([bk["data"][-1] ^ 1])          # the platform's copy rots
    r = client.post("/api/workspace/restore/preview-cloud", json={"backup_id": bk["id"]})
    assert r.status_code == 400 and "does not match its checksum" in r.json()["detail"]
    staging = Path(config.WORKSPACE_DIR) / "restore_staging"
    assert not staging.exists() or not any(staging.iterdir())
    assert client.post("/api/workspace/restore/preview-cloud", json={"backup_id": "bk_nope"}).status_code == 404
    assert client.post("/api/workspace/restore/preview-cloud", json={"backup_id": "../x"}).status_code == 404


def test_a_download_whose_header_checksum_disagrees_is_refused(platform, client):
    _active(platform, client)
    _import_job(client)
    bk = _back_up(platform, client)
    platform.backup_lie_about_sha = True
    r = client.post("/api/workspace/restore/preview-cloud", json={"backup_id": bk["id"]})
    assert r.status_code == 400 and "does not match its checksum" in r.json()["detail"]


def test_the_free_app_makes_no_backup_call_even_with_a_job_and_a_tick(platform, client):
    _import_job(client)
    assert cloud_backup.tick() == "signed_out"
    assert platform.backup_calls == []


def test_a_hosted_workspace_is_not_offered_it_here(platform, client, monkeypatch):
    import collab.config
    monkeypatch.setattr(collab.config, "enabled", lambda: True)
    s = cloud_backup.status()
    assert s == {"available": False, "reason": "hosted", "message": s["message"]}
    assert cloud_backup.tick() == "skipped"


def test_deleting_a_project_survives_a_background_writer_adding_a_file_mid_removal(monkeypatch):
    """The plan indexer finishing in the background made rmtree fail with "Directory not empty" (a 500 on delete)."""
    import errno
    rec = store.create_project("Racy", "g", "m", "")
    real, calls = shutil.rmtree, []

    def flaky(path, *a, **kw):
        calls.append(1)
        if len(calls) < 3:
            raise OSError(errno.ENOTEMPTY, "Directory not empty")
        return real(path, *a, **kw)
    monkeypatch.setattr(store.shutil, "rmtree", flaky)
    monkeypatch.setattr("time.sleep", lambda s: None)
    assert store.delete_project(rec["id"]) is True and len(calls) == 3
    assert store.get_project(rec["id"]) is None
    # a real failure still raises
    rec2 = store.create_project("Stuck", "g", "m", "")
    monkeypatch.setattr(store.shutil, "rmtree", lambda *a, **k: (_ for _ in ()).throw(OSError(errno.EACCES, "denied")))
    with pytest.raises(OSError):
        store.delete_project(rec2["id"])


def test_back_up_now_is_listed_as_manual_not_nightly(platform, client):
    """Platform e2e 2026-11-24 (O9): a backup the person started with Back up now was listed as "nightly". The list says
    what started each backup this app sent; "kind" stays the platform's retention class (none until it sets one)."""
    _active(platform, client)
    _import_job(client)
    state = cloud_backup.run_blocking("manual")
    assert state["phase"] == "idle" and state["last_success"]["trigger"] == "manual"
    (stored,) = _complete(platform)
    stored["kind"] = None                                     # not yet classified by the platform's retention
    cloud_backup._remote_cache["value"] = None
    row = next(b for b in client.get("/api/workspace/cloud-backup").json()["remote"]["backups"] if b["id"] == stored["id"])
    assert row["trigger"] == "manual" and row["kind"] != "nightly"


def test_the_restore_list_says_whose_each_backup_is(platform, client):
    """App e2e 2026-11-25: the platform keeps each person's backups, so the owner's restore list holds teammates' backups too, but it
    did not say whose each is. Each row names its uploader ("you" for one's own); an older backup the platform names no one for
    still lists, with no name."""
    _active(platform, client, user="pat")
    _import_job(client)
    assert cloud_backup.run_blocking("manual")["phase"] == "idle"
    _active(platform, client, user="olive")
    assert cloud_backup.run_blocking("manual")["phase"] == "idle"
    pats, olives = sorted(_complete(platform), key=lambda b: b["uploaded_by"]["name"] != "Pat Estimator")
    older = {**{k: v for k, v in olives.items() if k != "uploaded_by"}, "id": "bk_older"}      # from before uploaders were kept
    platform.backups["bk_older"] = older
    cloud_backup._remote_cache["value"] = None
    rows = {b["id"]: b for b in client.get("/api/workspace/cloud-backup").json()["remote"]["backups"]}
    assert rows[pats["id"]]["by"] == {"name": "Pat Estimator", "you": False}
    assert rows[olives["id"]]["by"] == {"name": "Olive Owner", "you": True}
    assert rows["bk_older"]["by"] is None and rows["bk_older"]["size"] == olives["size"]


# ── workspace sync: on by default, announced once, can be turned off ─────────

def _wait_idle():
    for _ in range(300):
        if not cloud_backup.running():
            return
        time.sleep(0.1)


def _uploads(platform):
    return [c for c in platform.backup_calls if c[0] in ("POST", "PUT")]


def test_sync_is_on_by_default_for_an_account_and_waits_for_the_one_time_notice(platform, client):
    _active(platform, client, notice=False)
    v = client.get("/api/workspace/cloud-backup/sync").json()
    assert v == {"available": True, "active": True, "enabled": True, "notice": True, "training": True}, "on by default; the notice is due"
    assert cloud_backup.tick() == "awaiting_notice" and _uploads(platform) == [], "nothing is uploaded before the notice"
    v = client.post("/api/workspace/cloud-backup/sync/notice").json()
    assert v["notice"] is False and v["enabled"] is True, "shown once"
    assert cloud_backup.tick() == "started"
    _wait_idle()
    assert len(_complete(platform)) == 1
    assert client.get("/api/workspace/cloud-backup").json()["sync"] == {"available": True, "enabled": True, "notice_shown": True,
                                                                        "training": True, "training_pending": False}


def test_signed_out_there_is_no_sync_and_no_notice(platform, client):
    v = client.get("/api/workspace/cloud-backup/sync").json()
    assert v["active"] is False and v["notice"] is False
    assert cloud_backup.tick() == "signed_out" and platform.backup_calls == []


def test_sync_turned_off_in_settings_uploads_nothing_on_a_schedule(platform, client):
    _active(platform, client)
    v = client.post("/api/workspace/cloud-backup/sync", json={"enabled": False}).json()
    assert v["enabled"] is False and v["notice"] is False
    assert cloud_backup.tick() == "off" and _uploads(platform) == []
    assert client.post("/api/workspace/cloud-backup/run").status_code == 202, "Back up now still works when asked"
    _wait_idle()
    assert len(_complete(platform)) == 1
    assert client.post("/api/workspace/cloud-backup/sync", json={"enabled": True}).json()["enabled"] is True


def test_unchanged_content_is_not_uploaded_again(platform, client):
    # no job import here: it starts a background plan index whose files would (rightly) count as a change
    _active(platform, client)
    (Path(config.WORKSPACE_DIR) / "projects" / "notes.json").write_text(json.dumps({"note": "fictional"}))
    first = cloud_backup.run_blocking("nightly")
    assert first["last_success"]["content"] and len(_complete(platform)) == 1
    puts = platform.backup_part_puts
    again = cloud_backup.run_blocking("nightly")
    assert again["last_attempt"]["unchanged"] is True and again["error"] is None
    assert len(_complete(platform)) == 1 and platform.backup_part_puts == puts, "the same content is not sent twice"
    assert not (Path(config.WORKSPACE_DIR) / "cloud_backup" / "current.zip").exists()
    assert cloud_backup.next_due(again) > datetime.now(), "a run that found nothing new counts for tonight"
    (Path(config.WORKSPACE_DIR) / "projects" / "notes.json").write_text(json.dumps({"note": "fictional, edited"}))
    cloud_backup.run_blocking("changes")                # the workspace changed: the next run sends it
    assert len(_complete(platform)) == 2


def test_changes_sync_once_the_workspace_is_quiet(platform, client, monkeypatch):
    _active(platform, client)
    cloud_backup.run_blocking("nightly")
    assert len(_complete(platform)) == 1
    monkeypatch.setattr(cloud_backup, "CHANGE_GAP_S", 0)
    assert cloud_backup.tick() == "idle", "nothing changed since the last backup"
    (Path(config.WORKSPACE_DIR) / "company_settings.json").write_text(json.dumps({"company_name": "Fictional Floors Two"}))
    assert cloud_backup.tick() == "idle", "changed since the last look: wait for it to settle"
    assert cloud_backup.tick() == "changes", "changed and quiet for a look: sync"
    _wait_idle()
    assert len(_complete(platform)) == 2


def test_an_upload_that_cannot_get_through_is_queued_and_sent_when_back_online(platform, client, monkeypatch):
    platform.backup_chunk_size = 1024
    _active(platform, client)
    _import_job(client)
    platform.backup_fail_after_parts = 1             # Kentucky AI goes away part way
    state = cloud_backup.run_blocking("nightly")
    assert state["error"]["code"] == "unreachable" and state["retry_at"] > time.time()
    assert state["retry_at"] <= time.time() + cloud_backup.OFFLINE_RETRY_MAX_S
    assert (Path(config.WORKSPACE_DIR) / "cloud_backup" / "current.zip").exists(), "the upload is queued, not dropped"
    monkeypatch.setattr(cloud_backup, "_online", lambda: False)
    assert cloud_backup.tick() == "idle", "still offline: it waits"
    platform.backup_fail_after_parts = None
    monkeypatch.setattr(cloud_backup, "_online", lambda: True)
    assert cloud_backup.tick() == "started", "back online: the queued upload goes at once"
    _wait_idle()
    assert cloud_backup._load()["error"] is None and len(_complete(platform)) == 1
    assert len(platform.backups) == 1, "the unfinished upload was resumed, not started again"


# ── free accounts: the workspace syncs its latest copy, which they can restore ──

def _free(platform, client, user="olive"):
    platform.allowlist.add(user)
    _sign_in(client, platform, user)
    _accept_terms(client)
    assert client.post("/api/workspace/cloud-backup/sync/notice").status_code == 200


def test_a_free_account_syncs_by_default_and_can_restore_its_latest_copy(platform, client):
    _free(platform, client)
    pid = _import_job(client)
    total = _total(client, pid)
    assert client.get("/api/workspace/cloud-backup/sync").json() == {"available": True, "active": True, "enabled": True,
                                                                     "notice": False, "training": True}
    assert cloud_backup.tick() == "started"
    _wait_idle()
    st = cloud_backup._load()
    assert st["error"] is None and st["last_success"]["kind"] == "sync"
    assert platform.backup_calls == [], "no Cloud Backup history without the add-on"
    s = client.get("/api/workspace/cloud-backup").json()
    latest = s["latest"]
    assert latest["id"] == "latest" and latest["sha256"] == st["last_success"]["sha256"] and latest["size"] == st["last_success"]["size"]
    r = client.get("/api/workspace/cloud-backup/latest/download")
    assert r.status_code == 200 and hashlib.sha256(r.content).hexdigest() == latest["sha256"], "the person can take it out"
    prev = client.post("/api/workspace/restore/preview-cloud", json={"backup_id": "latest"})
    assert prev.status_code == 200, prev.text
    assert prev.json()["source"]["sha256"] == latest["sha256"] and [p["id"] for p in prev.json()["projects"]] == [pid]
    assert _total(client, pid) == total


def test_a_newer_sync_replaces_the_latest_copy(platform, client):
    _free(platform, client)
    (Path(config.WORKSPACE_DIR) / "projects" / "notes.json").write_text(json.dumps({"note": "fictional"}))
    first = cloud_backup.run_blocking("nightly")["last_success"]
    (Path(config.WORKSPACE_DIR) / "projects" / "notes.json").write_text(json.dumps({"note": "fictional, edited"}))
    second = cloud_backup.run_blocking("changes")["last_success"]
    assert first["sha256"] != second["sha256"]
    assert client.get("/api/workspace/cloud-backup").json()["latest"]["sha256"] == second["sha256"]
    assert len(platform.syncs) == 1, "one copy per person"


def test_sync_waits_for_the_terms_box(platform, client):
    import ka_account
    _free(platform, client)
    ka_account.set_prefs(terms_required={"terms_version": "2099-01-v1", "privacy_version": "2099-01-v1", "checked_at": time.time()})
    assert client.get("/api/workspace/cloud-backup/sync").json()["active"] is False
    assert cloud_backup.tick() == "terms" and platform.sync_calls == []
    r = client.post("/api/workspace/cloud-backup/run")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "terms_required"
    assert platform.sync_calls == [], "nothing is sent before the box is ticked"


@pytest.mark.parametrize("code", ["terms_not_accepted", "terms_required"])
def test_the_platform_refusing_for_terms_is_said_in_words_and_shows_the_box(platform, client, code):
    import ka_terms
    _free(platform, client)
    platform.sync_terms_required, platform.sync_terms_code = True, code
    st = cloud_backup.run_blocking("nightly")
    assert st["error"]["code"] == "terms_required" and "Terms of Service" in st["error"]["message"]
    assert st["retry_at"] > time.time() + 3600 * 12
    assert ka_terms.needs_acceptance() is True, "the platform's word wins: the box shows again"
    assert client.get("/api/account").json()["terms"]["needs_acceptance"] is True


def test_a_platform_without_sync_yet_waits_until_tomorrow(platform, client):
    _free(platform, client)
    platform.sync_on = False                                     # the route answers 404
    st = cloud_backup.run_blocking("nightly")
    assert st["error"]["code"] == "not_available" and "isn't available on Kentucky AI yet" in st["error"]["message"]
    assert st["retry_at"] > time.time() + 3600 * 12
    s = client.get("/api/workspace/cloud-backup").json()
    assert s["latest"] is None


# ── "Help improve Kentucky AI models": its own switch, on by default, said plainly, independent of sync ──

def test_training_is_its_own_switch_sent_with_every_upload_and_at_once(platform, client):
    _free(platform, client)
    cloud_backup.run_blocking("nightly")
    assert platform.training["olive"] is True, "on by default: the upload says so"
    v = client.post("/api/workspace/cloud-backup/training", json={"enabled": False}).json()
    assert v["training"] is False and v["enabled"] is True, "sync stays on"
    assert platform.training_posts[-1] == {"training": False, "user": "olive"}, "sent at once, not at the next upload"
    assert cloud_backup._load()["training_pending"] is False
    (Path(config.WORKSPACE_DIR) / "projects" / "notes.json").write_text(json.dumps({"note": "fictional"}))
    st = cloud_backup.run_blocking("changes")
    assert st["error"] is None and platform.training["olive"] is False, "sync works with training off; the upload carries it"


def test_a_training_change_that_cannot_go_is_queued(platform, client):
    _free(platform, client)
    platform.prefs_on = False                                  # the platform does not serve the route yet
    assert client.post("/api/workspace/cloud-backup/training", json={"enabled": False}).json()["training"] is False
    assert cloud_backup._load()["training_pending"] is True and platform.training_posts == []
    platform.prefs_on = True
    cloud_backup.tick()                                        # the next look sends it (and may start tonight's sync)
    _wait_idle()
    assert platform.training_posts[-1]["training"] is False and cloud_backup._load()["training_pending"] is False


def test_a_cloud_backup_upload_carries_the_training_choice_too(platform, client):
    _active(platform, client)
    client.post("/api/workspace/cloud-backup/training", json={"enabled": False})
    cloud_backup.run_blocking("manual")
    assert platform.training["olive"] is False, "the Cloud Backup upload carries the choice"
    assert [p for m, p in platform.sync_calls if m in ("POST", "PUT") and "preferences" not in p] == [], "never uploaded twice"


def test_too_soon_waits_as_long_as_the_platform_says(platform, client):
    _free(platform, client)
    platform.sync_too_soon = 600
    st = cloud_backup.run_blocking("changes")
    assert st["error"]["code"] == "too_soon" and 590 <= st["retry_at"] - time.time() <= 610


def test_a_workspace_over_the_free_copys_size_is_said_in_words(platform, client):
    _free(platform, client)
    platform.sync_max_bytes = 10                               # bytes: any workspace is over it
    st = cloud_backup.run_blocking("nightly")
    assert st["error"]["code"] == "too_large" and "larger than a synced copy can be" in st["error"]["message"]


def test_a_training_choice_made_on_the_website_is_read_back(platform, client):
    _free(platform, client)
    platform.training["olive"] = False                          # turned off on kentucky-ai.com
    cloud_backup.send_training_preference()
    assert cloud_backup.training_enabled() is False
    assert client.get("/api/workspace/cloud-backup/sync").json()["training"] is False


def test_a_deleted_project_reaches_the_platform_as_a_deletion(platform, client):
    _free(platform, client)
    pid = _import_job(client)
    cloud_backup.run_blocking("nightly")
    assert platform.sync_posts[-1]["deleted_projects"] == [] and cloud_backup._load()["last_success"]["project_ids"] == [pid]
    assert client.delete(f"/api/projects/{pid}").status_code == 200
    cloud_backup.run_blocking("changes")
    assert platform.sync_posts[-1]["deleted_projects"] == [pid], "said explicitly"
    data = platform.syncs[platform.sync_latest["olive"]]["data"]
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        assert not [n for n in z.namelist() if pid in n or pid.encode() in z.read(n)], "and nothing of it is in the copy"
    (Path(config.WORKSPACE_DIR) / "projects" / "notes.json").write_text(json.dumps({"note": "fictional"}))
    cloud_backup.run_blocking("changes")
    assert platform.sync_posts[-1]["deleted_projects"] == [], "said once, after the platform had it"


def test_mail_contacts_purchase_orders_and_people_are_never_uploaded(platform, client):
    """They stay on this computer: not in the uploaded zip, and a change to them alone is not a change to sync."""
    _active(platform, client)
    root = Path(config.WORKSPACE_DIR)
    (root / "projects" / "notes.json").write_text(json.dumps({"note": "fictional"}))
    (root / "inbox").mkdir(exist_ok=True)
    (root / "inbox" / "inbox.sqlite3").write_bytes(b"fictional mail store")
    (root / "contacts.sqlite3").write_bytes(b"fictional contacts")
    (root / "purchase_orders").mkdir(exist_ok=True)
    (root / "purchase_orders" / "po-1.json").write_text(json.dumps({"id": "po-1", "total": 1250}))
    (root / "otp_users.json").write_text(json.dumps([{"email": "pat@example.invalid", "name": "Pat Manager", "role": "admin"}]))
    before = cloud_backup.fingerprint()
    first = cloud_backup.run_blocking("nightly")
    assert first["error"] is None
    (stored,) = _complete(platform)
    z = zipfile.ZipFile(io.BytesIO(stored["data"]))
    names = z.namelist()
    assert "workspace/projects/notes.json" in names
    assert not any(n.startswith(("workspace/inbox/", "workspace/purchase_orders/")) or n in ("workspace/contacts.sqlite3", "workspace/otp_users.json")
                   for n in names), names
    for name in names:
        assert b"fictional mail store" not in z.read(name) and b"pat@example.invalid" not in z.read(name), name
    left_out = {item["path"] for item in json.loads(z.read("manifest.json"))["excluded"] if item["reason"].startswith("not uploaded")}
    assert {"inbox/", "contacts.sqlite3", "purchase_orders/", "otp_users.json"} <= left_out
    # new mail, a new contact or a new purchase order alone is nothing to send
    (root / "inbox" / "inbox.sqlite3").write_bytes(b"fictional mail store, one more message")
    (root / "purchase_orders" / "po-2.json").write_text(json.dumps({"id": "po-2"}))
    assert cloud_backup.fingerprint() == before
    again = cloud_backup.run_blocking("nightly")
    assert again["last_attempt"]["unchanged"] is True and len(_complete(platform)) == 1
    # and they are all still here
    assert (root / "inbox" / "inbox.sqlite3").is_file() and (root / "contacts.sqlite3").is_file() and (root / "purchase_orders" / "po-2.json").is_file()
