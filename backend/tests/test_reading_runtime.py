import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import main
from reading.launch import ReadingSidecarError, run_json, runtime_state
from reading.settings import DEFAULTS, ENGINE_VARIABLES, ReadingSettings, reading_mode

ROOT = Path(__file__).resolve().parents[2]


def test_release_modes_and_explicit_rollback_are_immutable():
    settings = ReadingSettings.from_env({})
    assert dict(settings.modes) == DEFAULTS["modes"]
    rolled_back = ReadingSettings.from_env({variable: "off" for variable in ENGINE_VARIABLES.values()})
    assert set(rolled_back.modes.values()) == {"off"}
    assert settings.python == sys.executable
    assert settings.workers == 2 and settings.memory_mb == 1536
    assert dict(settings.timeouts) == {"grid": 60, "ocr": 30, "visible": 20, "cad": 120}
    with pytest.raises(TypeError):
        settings.modes["ocr"] = "on"
    for value in ("off", "shadow", "on"):
        assert reading_mode(value.upper()) == value
    with pytest.raises(ValueError):
        reading_mode("yes")


@pytest.mark.parametrize("name,value", [
    ("OTP_VECTORGRID_WORKERS", "3"), ("OTP_VECTORGRID_WORKERS", "1.5"),
    ("OTP_READING_MEMORY_MB", "0"), ("OTP_READING_TIMEOUT_GRID_S", "nan"),
    ("OTP_READING_TIMEOUT_OCR_S", "inf"), ("OTP_READ_INK", "enabled"),
])
def test_invalid_configuration_fails_closed(name, value):
    with pytest.raises(ValueError):
        ReadingSettings.from_env({name: value})


def test_javascript_and_python_settings_agree():
    env = {variable: "shadow" for variable in ENGINE_VARIABLES.values()}
    env.update(OTP_READING_PYTHON=sys.executable, OTP_VECTORGRID_WORKERS="1",
               OTP_READING_TIMEOUT_GRID_S="0.25", OTP_READING_MEMORY_MB="256")
    result = subprocess.run(
        ["node", "--input-type=module", "-e",
         "import {readingSettings} from './frontend/src/lib/reading/settings.mjs';"
         "console.log(JSON.stringify(readingSettings(JSON.parse(process.argv[1]))));", json.dumps(env)],
        cwd=ROOT, capture_output=True, text=True, check=True,
    )
    node = json.loads(result.stdout)
    python = ReadingSettings.from_env(env)
    assert node["modes"] == dict(python.modes)
    assert node["timeouts"] == dict(python.timeouts)
    assert node["memoryMB"] == python.memory_mb and node["workers"] == python.workers


def test_sidecar_has_real_memory_limit():
    settings = ReadingSettings.from_env({"OTP_READING_MEMORY_MB": "128"})
    result = run_json("fixture-limit", "backend.reading.sidecar.selftest", settings=settings)
    if sys.platform == "darwin":  # macOS cannot set RLIMIT_AS; the RSS watchdog enforces the budget
        assert result["enforcement"] == "watchdog"
    else:
        assert result["enforcement"] == "rlimit" and result["memory_bytes"] == 128 * 1024 * 1024
    assert runtime_state()["fixture-limit"]["active"] == 0


def test_sidecar_is_killed_when_it_exceeds_the_memory_budget():
    settings = ReadingSettings.from_env({"OTP_READING_MEMORY_MB": "256"})
    with pytest.raises(ReadingSidecarError) as error:
        run_json("fixture-alloc", "backend.reading.sidecar.selftest", ("alloc",),
                 settings=settings, timeout_s=20)
    assert error.value.kind == "exit"


@pytest.mark.parametrize("mode,kind", [("crash", "exit"), ("invalid", "protocol"),
                                      ("timeout", "timeout"), ("nonfinite", "protocol")])
def test_sidecar_failure_rejects_and_is_recorded(mode, kind):
    with pytest.raises(ReadingSidecarError) as error:
        run_json(f"fixture-{mode}", "backend.reading.sidecar.selftest", (mode,), timeout_s=0.3)
    assert error.value.kind == kind
    state = runtime_state()[f"fixture-{mode}"]
    assert state["active"] == 0 and state["failures"] >= 1
    assert state["last_error"]["kind"] == kind


def test_missing_interpreter_is_recorded_without_exposing_details():
    settings = ReadingSettings.from_env({"OTP_READING_PYTHON": "/does/not/exist"})
    with pytest.raises(ReadingSidecarError) as error:
        run_json("fixture-missing", "backend.reading.sidecar.selftest", settings=settings)
    assert error.value.kind == "launch"
    assert "/does/not/exist" not in str(error.value)


@pytest.mark.anonymous
def test_reading_health_refuses_anonymous_callers():
    assert TestClient(main.app).get("/api/reading/health").status_code == 401


def test_reading_health_reports_modes_and_missing_engines(monkeypatch):
    from reading import health
    monkeypatch.setattr(health, "run_json", lambda *a, **kw: {
        "python": sys.executable, "libraries": {}, "ocr_models": {"status": "not_installed"},
    })
    result = TestClient(main.app).get("/api/reading/health")
    assert result.status_code == 200
    body = result.json()
    assert body["modes"] == dict(health.SETTINGS.modes)
    assert body["mode_sources"] == dict(health.SETTINGS.mode_sources)
    assert body["worker_pool"]["configured_limit"] == 2
    assert "configured_python" in body and "limits" in body


@pytest.mark.plan_reading_locked
def test_reading_health_without_the_plan_indexer_gives_the_modes_not_a_402(monkeypatch):
    """The canvas asks this on every open for the reading modes the free tools use (One-click on a scan, line trace).
    With no account / no Plan Indexer it answered 402, so the free tools ran on defaults that differ from the signed-in
    ones. Modes are settings: they are served, the sidecar probe (the Plan Indexer's) is not run."""
    import kentucky_ai
    import plan_reading
    from reading import health
    monkeypatch.setattr(kentucky_ai, "me", lambda force=False: {
        "signed_in": False, "account": None, "features": {n: False for n in kentucky_ai.FEATURES}, "teams": None,
        "error": None})
    plan_reading.forget()
    def no_probe(*a, **kw):
        raise AssertionError("the reading sidecar must not run for a locked account")
    monkeypatch.setattr(health, "run_json", no_probe)
    main._READING_HEALTH.clear()
    result = TestClient(main.app).get("/api/reading/health")
    assert result.status_code == 200
    body = result.json()
    assert body["modes"] == dict(health.SETTINGS.modes) and body["locked"] is True and body["feature"] == "plan_indexer"
    plan_reading.forget()


@pytest.mark.parametrize("missing", ["document_dependency", "configured_templates"])
def test_startup_probe_checks_the_lazy_ink_dependencies(missing, tmp_path):
    import os
    env = dict(os.environ, OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1")
    setup = ""
    if missing == "document_dependency":
        setup = "import sys; sys.modules['reportlab'] = None; "
    else:
        env["OTP_INK_TEMPLATES"] = str(tmp_path / "absent.json")
    run = subprocess.run([sys.executable, "-c", setup +
                          "from backend.reading.sidecar.health_probe import main; main()"],
                         cwd=ROOT, env=env, capture_output=True, text=True, check=True, timeout=30)
    assert json.loads(run.stdout)["readers"]["ink"] is False


def _guard():
    spec = importlib.util.spec_from_file_location("check_provenance", ROOT / "scripts/check_provenance.py")
    guard = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(guard)
    return guard


def test_guard_preserves_literals_and_removes_only_comments():
    guard = _guard()
    assert guard.normalized_lines('Const URL = "https://example.test"; // comment\n/* block */ const Foo=1;', '.js') == [
        'consturl="https://example.test";', 'constfoo=1;',
    ]
    assert guard.normalized_lines('Value = "#literal" # comment\nOther = Value', '.py') == [
        'value="#literal"', 'other=value',
    ]


def test_guard_checks_five_distinct_windows_and_tags_without_exempting_other_docs(tmp_path):
    guard = _guard()
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    source = "\n".join(f"const Name{i} = {i};" for i in range(10))
    assert len(guard.fingerprints(source, '.js')) == 5
    database = tmp_path / "hashes.json"
    database.write_text(json.dumps([sorted(guard.fingerprints(source, '.js'))]))
    target = tmp_path / "copy.js"
    target.write_text(source)
    assert any('5 distinct' in reason for reason in guard.check(tmp_path, database))
    target.write_text("\n".join(source.splitlines()[:9]))
    assert guard.check(tmp_path, database) == []
    (tmp_path / "note.md").write_text(guard.MARKERS[0].decode())
    assert any('note.md: prohibited' in reason for reason in guard.check(tmp_path, database))


def test_guard_fails_closed_without_fingerprint_database(tmp_path):
    with pytest.raises(OSError):
        _guard().load_fingerprints(tmp_path / "missing.json")
