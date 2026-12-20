"""Shared test guardrails.

Every test gets an isolated WORKSPACE_DIR. Without this, any test that walks a
project through accept-bid or a won/lost status writes a real row into the
developer's live workspace/outcomes.jsonl (modules that read config.WORKSPACE_DIR
at call time, like outcomes.py, hit the real path unless patched). Tests that
need their own workspace layout still monkeypatch config.WORKSPACE_DIR
themselves — their per-test patch simply overrides this one.
"""
import os as _os
_os.environ.setdefault("OTP_SHUTDOWN_RUN_WAIT_S", "0")   # app shutdown never waits on test run records
_os.environ.setdefault("OTP_FLOOR_AUTO", "0")
_os.environ.setdefault("OTP_CHAT_WARM", "0")   # nor the chat stack import at startup (chat_warm)
_os.environ.setdefault("OTP_TAKEOFF_WARM", "0")   # nor the background electrical / door takeoffs   # no background floor takeoff after each test's index pass
_os.environ.setdefault("OTP_THUMB_PREWARM", "0")   # no background thumbnail drawing after each index pass
_os.environ.setdefault("OTP_OS_READ_BACKGROUND", "0")   # no background read of the free open-source readers per summary
_os.environ.setdefault("OTP_SCALE_READ_BACKGROUND", "0")   # no child process reading a scale a turn or canvas missed
_os.environ.setdefault("OTP_RETRIEVAL_EMBED", "0")   # no embedding model loaded or run by the hand-off search
_os.environ.setdefault("OTP_RETRIEVAL_OCR", "0")   # no OCR of thin sheets by the hand-off search
_os.environ.setdefault("OTP_INDEX_CACHE", "off")   # no index output recalled across tests (each fakes its own reader)
_os.environ.setdefault("OTP_INDEX_PREWARM", "0")   # no background ink / coverage prewarm processes per index pass
_os.environ.setdefault("OTP_MARKETPLACE_OPEN", "1")   # paid-feature tests run with the Marketplace open; test_marketplace_closed.py closes it
_os.environ.setdefault("OTP_DOOR_DETECT", "off")   # no door model call in every doors test; test_door_detect turns it on
_os.environ.setdefault("OTP_REQUIRE_SIGN_IN", "0")   # tests of the app sign in where they need to; test_sign_in_required.py turns it on
_os.environ.setdefault("OTP_QUERY_REWRITE", "0")   # no model call to reword a question in tests
# Child processes the tests start themselves (python -c "from backend.reading import ...", -m backend.reading.sidecar.*)
# import top-level backend modules such as platform_compat, the way the app's own sidecar launcher (reading/sidecar/run.py)
# puts both the repo root and backend/ on sys.path. Without this they die on import and the test reads a crash.
_here = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
_os.environ["PYTHONPATH"] = _os.pathsep.join(p for p in (_os.path.dirname(_here), _here, _os.environ.get("PYTHONPATH", "")) if p)
import os

import pytest

import config


def private_fixture(path):
    """A fixture derived from a real third-party plan: kept in the private repository only (docs/STRIP_REPORT.md
    section 6). The public build has no such file and skips the test."""
    from pathlib import Path as _Path
    path = _Path(path)
    if not path.exists():
        pytest.skip(f"private fixture {path.name} (real third-party plan): private repository only")
    return path


def write_annotations_file(path, doc, project_id="p1"):
    """A test's own edit of a project's annotations.json, as the app writes it: whole (a temporary file swapped in) and
    under the project's write locks. A plain write_text truncates the file first; a floor-model watcher reading it then
    saw a damaged file and "repaired" it from the previous save (the file missing meanwhile, the test's edit undone):
    about one floor-suite run in three failed on it."""
    import json
    import os
    import main
    from pathlib import Path
    path = Path(path)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.test.tmp")
    with main.project_write_lock(project_id), main._ANN_LOCK:
        tmp.write_text(json.dumps(doc) if not isinstance(doc, str) else doc)
        os.replace(tmp, path)
    if hasattr(main, "_ANN_CACHE"):
        main._ANN_CACHE.clear()


def put_ann(client, body, project_id="p1", **kw):
    """PUT the annotations doc the way a well-behaved client does (#93): read
    the current rev, declare it as base_rev, write. Tests whose subject is
    something else (capture, corrections, proposal lifecycle) use this so the
    concurrency contract stays in one place — the contract ITSELF is pinned in
    test_annotations_concurrency.py, which deliberately hand-rolls its PUTs."""
    url = f"/api/projects/{project_id}/canvas/annotations"
    if "base_rev" not in body:
        body = {**body, "base_rev": client.get(url, **kw).json().get("rev", 0)}
    return client.put(url, json=body, **kw)


@pytest.fixture(autouse=True)
def _isolated_workspace(tmp_path_factory, monkeypatch):
    monkeypatch.setattr(config, "WORKSPACE_DIR", tmp_path_factory.mktemp("ws"))


# Session-wide too, so module-scoped fixtures that read a plan before any test runs have the grant.
os.environ.setdefault("OTP_PLAN_READING_GRANTED", "1")


@pytest.fixture(autouse=True)
def _ka_signed_in_for_mcp(request, monkeypatch):
    # MCP needs a Kentucky AI sign-in (connectors.account_refusal). Agent-route tests act as a signed-in app; tests of the
    # sign-in check itself mark themselves ``ka_signed_out_mcp``.
    if not request.node.get_closest_marker("ka_signed_out_mcp"):
        import connectors
        monkeypatch.setattr(connectors, "account_refusal", lambda: None)


@pytest.fixture(autouse=True)
def _plan_reading_granted(request, monkeypatch):
    # Reading plan content is the Plan Indexer (plan_reading.py). The reader tests read plans as an account that has it
    # (the grant reader child processes get, so their children read too); tests of the locked app mark themselves
    # ``plan_reading_locked``.
    import plan_reading
    plan_reading.forget()
    if request.node.get_closest_marker("plan_reading_locked"):
        monkeypatch.delenv(plan_reading.GRANT_ENV, raising=False)
    else:
        monkeypatch.setenv(plan_reading.GRANT_ENV, "1")


@pytest.fixture(autouse=True)
def _document_reader_offline(monkeypatch):
    # Kentucky AI's hosted document reader (library_docparse.py) is never called from a test: a test that needs its
    # answer puts a recorded one in library_docparse.EXTRACT
    import library_docparse

    def offline(data, filename):
        raise library_docparse.Unreachable("no recorded answer")
    monkeypatch.setattr(library_docparse, "EXTRACT", offline)

    def offline_sheets(sheets, filename):
        raise library_docparse.Unreachable("no recorded answer")
    monkeypatch.setattr(library_docparse, "SHEETS_EXTRACT", offline_sheets)


@pytest.fixture(autouse=True)
def _isolated_mcp_home(tmp_path_factory, monkeypatch):
    # the local app writes ~/.opentakeoff/mcp.json for the MCP server (mcp_api.py): never the real home in a test
    monkeypatch.setenv("OPENTAKEOFF_HOME", str(tmp_path_factory.mktemp("otp-home")))


@pytest.fixture(autouse=True)
def _floor_background_ends_with_its_test(monkeypatch):
    # The floor model's background work (job watchers, the card's adds) ends with the test that started it, before its
    # project folder is put back: a watcher left polling went on storing its job in the next test's project (about one
    # floor-suite run in three failed in another test). Requesting monkeypatch tears this down before its undo.
    yield
    import sys
    main = sys.modules.get("main")
    if main is not None and hasattr(main, "stop_floor_background"):
        main.stop_floor_background()


@pytest.fixture(autouse=True)
def _floor_model_answers(monkeypatch):
    # A test that sets the floor model up (env or a faked gateway) means it to be running: no live health probe from
    # floor_model.available(). Tests of the probe itself delete the variable and reset floor_model._AVAILABLE.
    monkeypatch.setenv("OTP_FLOOR_MODEL_ASSUME_UP", "1")
    # "not on this account" (a 404 on the model's route) is per test, as it is per process in the app
    import floor_model
    monkeypatch.setattr(floor_model, "_ABSENT", {"until": 0.0, "logged": False})


@pytest.fixture(autouse=True)
def _no_held_refusals(monkeypatch):
    # A money refusal is held for a minute and a page the job did not index is remembered for the app's run
    # (kentucky_ai._REFUSED, served_reading._NOT_INDEXED): per test, as they are per process in the app
    import sys
    for name, attr in (("kentucky_ai", "_REFUSED"), ("served_reading", "_NOT_INDEXED")):
        mod = sys.modules.get(name)          # never imported here: a test checks the free path loads no Plan Indexer code
        if mod is not None:
            monkeypatch.setattr(mod, attr, {})


@pytest.fixture(autouse=True)
def _no_capture_mirror(monkeypatch):
    # config loads .env into os.environ at import — without this, a test run on
    # a host whose .env points SPLINE_CAPTURE_MIRROR_DIR at the real OneDrive
    # share would mirror tmp test projects into the business share. Tests that
    # exercise the mirror set the var themselves (their setenv overrides this).
    monkeypatch.delenv("SPLINE_CAPTURE_MIRROR_DIR", raising=False)
    monkeypatch.delenv("SPLINE_CAPTURE_JOB_MIRROR_ROOT", raising=False)


# ── Signed-in by default ───────────────────────────────────────────────────────
# OpenTakeoff always requires sign-in, so an anonymous TestClient is refused (401)
# everywhere. Most tests are about something other than auth: they get a client that
# arrives signed in as a manager seat. A test about the gate itself opts out with
# ``@pytest.mark.anonymous`` (or clears the cookie), and tests that sign in as a
# particular person still do — their own cookie replaces this one.
TEST_ROSTER = {
    "Pat Manager": "precon_manager",
    "Sam Estimator": "estimator",
    "Lee Lead": "lead",
    "Olive Owner": "owner",
}
TEST_MANAGER = "Pat Manager"


@pytest.fixture
def persisted_test_seats():
    import otp_users
    otp_users.save([{"name": name, "role": role, "email": f"{name.split()[0].lower()}@example.invalid", "pw": ""}
                    for name, role in TEST_ROSTER.items()])


def pytest_configure(config):
    config.addinivalue_line("markers", "slow: concurrency soak and release checks; included in CI")
    config.addinivalue_line("markers", "anonymous: the TestClient starts signed out")
    config.addinivalue_line("markers", "plan_reading_locked: the account has no Plan Indexer; nothing may read plans")
    config.addinivalue_line("markers", "workspace_git: the version freeze's real git commit runs (into the test's workspace)")
    config.addinivalue_line("markers", "ka_signed_out_mcp: the MCP sign-in check runs for real (not patched to signed in)")


# ── the version freeze's git commit (modules/estimator_guide/export._git_commit) ─────────────────────────────────────
# It runs `git add -A` and `git commit` in the workspace. A test whose workspace resolved into this checkout committed
# the developer's pending changes as author "OpenTakeoff" (sweep 15, 2026-11-20). Off in every test unless the test opts
# in with @pytest.mark.workspace_git; and the session fails if the source repository's HEAD moved while it ran.
_SOURCE_ROOT = __import__("pathlib").Path(__file__).resolve().parents[2]


def _source_head():
    import subprocess
    try:
        out = subprocess.run(["git", "-C", str(_SOURCE_ROOT), "rev-parse", "HEAD"], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() if out.returncode == 0 else None


_SOURCE_HEAD_AT_START = _source_head()


@pytest.fixture(autouse=True)
def _no_workspace_git(request, monkeypatch):
    if request.node.get_closest_marker("workspace_git"):
        return
    from modules.estimator_guide import export
    monkeypatch.setattr(export, "_git_commit", lambda message: "")


@pytest.fixture(autouse=True)
def _signed_in_client(request, monkeypatch):
    import config as _config
    from fastapi.testclient import TestClient

    import users

    roster = dict(TEST_ROSTER)
    monkeypatch.setattr(_config, "ROSTER", _config.ROSTER)   # restored after the test
    saved = dict(_config.ROSTER)
    _config.ROSTER.clear()
    _config.ROSTER.update(roster)
    request.addfinalizer(lambda: (_config.ROSTER.clear(), _config.ROSTER.update(saved)))
    if request.node.get_closest_marker("anonymous"):
        return
    # Most API fixtures have only an in-memory roster. Give those cookies the
    # same seat lookup as a tenant, while fixtures with real seats exercise disk.
    import otp_users
    from collab.config import enabled
    session_seat = otp_users.session_seat

    def fixture_seat(name, user_id=""):
        if enabled() or otp_users.users_path().exists():
            return session_seat(name, user_id)
        if name in _config.ROSTER:
            return {"name": name, "role": _config.ROSTER[name], "email": user_id, "pw": ""}

    monkeypatch.setattr(otp_users, "session_seat", fixture_seat)
    orig = TestClient.__init__

    def _init(self, *a, **kw):
        orig(self, *a, **kw)
        self.cookies.set("spline_session", users.make_token(TEST_MANAGER))

    monkeypatch.setattr(TestClient, "__init__", _init)


def _account(monkeypatch, on):
    import kentucky_ai
    value = {"signed_in": True, "account": {"email": "pat@example.test", "name": "Pat", "company": "Fictional Floors",
                                            "company_id": "co_1", "can_add_features": True},
             "features": {name: name in on for name in kentucky_ai.FEATURES}, "teams": None, "error": None}
    monkeypatch.setattr(kentucky_ai, "me", lambda force=False: value)


def hosted_models_on(monkeypatch):
    """A Kentucky AI account with hosted models, for tests whose app or browser asks GET /api/ka/account."""
    _account(monkeypatch, {"hosted_models"})


@pytest.fixture
def paid(monkeypatch):
    """A signed-in Kentucky AI account with the given paid features: ``paid("mail_ingestion", ...)``."""
    import kentucky_ai

    def grant(*features):
        on = set(features)
        _account(monkeypatch, on)
        monkeypatch.setattr(kentucky_ai, "has", lambda feature: feature in on)

        def require(feature):
            if feature not in on:
                raise kentucky_ai.PaidFeatureLocked(feature, signed_in=True)
        monkeypatch.setattr(kentucky_ai, "require", require)
        return on
    return grant


def fake_job_mail(monkeypatch):
    """The Kentucky AI job-mail filter (mailboxes.relevance), decided here from the subject, preview and attachment
    names the way a test needs: estimating words, a known project or a drawing attachment keep a message."""
    import re
    from mailboxes import relevance
    words = re.compile(r"\b(bid|itb|addend|rfi|rfq|quote|proposal|plans?|specs?|po|purchase order|subcontract)", re.I)
    real = relevance.is_job_mail

    def decide(meta, ctx, *, mode="job", label=""):
        if mode == "label" and label:
            return real(meta, ctx, mode=mode, label=label)
        from email.utils import getaddresses
        sender = (getaddresses([meta.get("from") or ""]) or [("", "")])[0][1].strip().lower()
        if ctx.get("own") and sender == ctx["own"]:
            return False, "sent by this mailbox"
        text = f"{meta.get('subject') or ''} {meta.get('snippet') or ''} {' '.join(meta.get('attachment_names') or [])}"
        if any(t in text.lower() for t in ctx.get("terms") or []) or words.search(text):
            return True, "job signal"
        return False, "no job signal"
    monkeypatch.setattr(relevance, "is_job_mail", decide)


# ── route goldens (tests/route_goldens.py): the ten text-reading takeoffs answer as they did before the swap ──
import route_goldens as _route_goldens

_route_goldens.install()


@pytest.fixture(autouse=True)
def _route_golden(request):
    _route_goldens.RECORDER.start(request.node.nodeid)
    yield
    failures = list(_route_goldens.RECORDER.failures)
    _route_goldens.RECORDER.test = ""
    assert not failures, "\n".join(failures)


def pytest_sessionfinish(session, exitstatus):
    if _route_goldens.MODE == "record":
        _route_goldens.RECORDER.save()
    # only the controller checks (an xdist worker shares the checkout; the controller sees every worker's commits)
    if not hasattr(session.config, "workerinput") and _SOURCE_HEAD_AT_START and _source_head() != _SOURCE_HEAD_AT_START:
        import subprocess
        new = subprocess.run(["git", "-C", str(_SOURCE_ROOT), "log", "--format=%h %an %s",
                              f"{_SOURCE_HEAD_AT_START}..HEAD"], capture_output=True, text=True).stdout.strip()
        if "OpenTakeoff" in new:
            session.config.get_terminal_writer().line(
                f"\nThe test run committed into the source repository {_SOURCE_ROOT}:\n{new}", red=True)
            session.exitstatus = 1


# ── the Plan Indexer's page answers (tests/served_answers.py): the private stand-in's readers, or their recordings in
# the public build ──
# a child process (bounded analysis) answers through the same module
os.environ["OTP_TEST_INDEXER_STANDIN"] = str(__import__("pathlib").Path(__file__).with_name("served_answers.py"))
try:   # reportlab fixtures: no creation date or random /ID, so a fixture PDF hashes the same in every run and process
    from reportlab import rl_config as _rl_config      # (the recorded Plan Indexer answers are keyed by that hash)
    _rl_config.invariant = 1
except ImportError:
    pass
import served_answers as _served_answers
import served_reading as _served_reading

os.environ.setdefault("OTP_STANDIN_MODE", _served_answers.MODE)
_served_reading.STANDIN = _served_answers.answer
_served_reading.JOB_STANDIN = _served_answers.job_answer
import plan_indexer_client as _plan_indexer_client

_plan_indexer_client.STANDIN = _served_answers.drawings_result      # the drawings job: the former local index pass
_plan_indexer_client.REFRESH_STANDIN = _served_answers.refresh_result   # the job's record refresh


@pytest.fixture(autouse=True)
def _no_background_usage_flush(monkeypatch):
    """A recorded message read starts a flush to the platform on a thread; tests flush explicitly."""
    import kentucky_ai
    monkeypatch.setattr(kentucky_ai, "flush_usage_soon", lambda: None)


# ── background work ends with the test that started it ───────────────────────────────────────────────────────────
# An upload queues an index pass, and a finished pass queues the automatic floor takeoff and the takeoff warm-up; each
# finds its project by id through the module globals a test monkeypatches (store.PROJECTS_DIR, config.WORKSPACE_DIR).
# Most tests call their project "p1", so a pass still running when its test ended worked on the NEXT test's "p1" under
# xdist load (integration 2026-11-20: test_slip_sheet lost the sheet it had just carried, with an "ADD1-2.pdf" in its
# log that no test of its own uploads). Each test waits here for the work it started.
_BACKGROUND_THREADS = ("durable-pdf-", "prewarm-", "thumbs-")
_BACKGROUND_WAIT_S = 120


def _background_busy():
    import threading
    import plan_index
    import floor_auto
    import takeoff_warm
    me = threading.current_thread()
    return [t.name for t in threading.enumerate() if t is not me and t.is_alive() and t.name.startswith(_BACKGROUND_THREADS)] + \
        [f"plan_index:{p}" for p in list(plan_index._RUNNING)] + [f"floor_auto:{p}" for p in list(floor_auto._QUEUED)] + \
        [f"takeoff_warm:{p}" for p in list(takeoff_warm._QUEUED)]


@pytest.fixture(autouse=True)
def _background_work_ends_with_its_test():
    yield
    import time
    deadline = time.monotonic() + _BACKGROUND_WAIT_S
    while _background_busy() and time.monotonic() < deadline:
        time.sleep(0.05)
    busy = _background_busy()
    if busy:   # a pass that hangs is its own test's failure; say so rather than leak it into the next test silently
        import warnings
        warnings.warn(f"background work still running {_BACKGROUND_WAIT_S} s after the test ended: {busy}")
