"""What a chat turn loads once per process, loaded when the server starts, and what it reads once per project, read when
the project is opened: the first question then answers at the model's pace, not the code's.

Live 2026-10-29 (County demo, DeepSeek answering in ~1.5 s): a new session's first question spent ~5 s in our
code before the first model call: importing the model clients (openai, anthropic: ~1.1 s), compiling the record's
question vocabulary (project_record.concepts: ~1,500 regexes, 1.4 s on count_facts' first call; 41 ms after) and
assembling the project block from cold files (0.8-1.7 s; 17 ms after). Never raises; every step is optional.
"""
from __future__ import annotations

import importlib
import logging
import os
import threading
import time

log = logging.getLogger("spline")

# the modules a turn imports lazily (agent_core, agent_runtime, procedures, project_record answers)
MODULES = (
    "openai", "anthropic", "llm", "claude", "agent_core.loop", "agent_core.registry", "assistant_events", "assistant_history", "agent_tools",
    "agent_tokens", "agent_runtime.candidates", "agent_runtime.tool_catalog", "agent_runtime.tool_retrieval",
    "agent_runtime.tool_effects", "agent_runtime.turn_context", "agent_runtime.receipts", "agent_runtime.validation",
    "agent_runtime.request_policy", "agent_runtime.project_notes", "agent_runtime.calibration", "agent_v2.record",
    "procedures", "project_record", "project_record.answers", "project_record.concepts", "project_record.specs",
    "project_record.sheets", "project_record.callouts", "suites", "suites.flooring", "suites.drywall",
    "suites.plumbing", "suites.electrical", "suites.doors_windows", "specifications",
    "modules.estimator_guide", "modules.estimator_guide.doc_locate", "sheet_image", "legend_index", "title_block",
    "scale_reads", "pricing", "rank_bm25", "shapely", "shapely.geometry",
    "shapely.ops",
)

_STARTED = threading.Event()


def warm_process() -> dict:
    """Import the chat stack and build its process-wide tables; seconds spent per step (logged)."""
    t0 = time.monotonic()
    failed = []
    for name in MODULES:
        try:
            importlib.import_module(name)
        except Exception:   # noqa: BLE001 - an optional module missing here is imported (or not) by the turn as before
            failed.append(name)
    t1 = time.monotonic()
    try:
        from project_record import concepts
        concepts._index()
    except Exception:   # noqa: BLE001
        log.warning("chat warm-up: question vocabulary not built", exc_info=True)
    try:
        import llm
        llm.assistant_client()          # the model client and its HTTP pool, built once
    except Exception:   # noqa: BLE001 - no key configured, or a provider down: the turn reports it, as before
        pass
    out = {"imports_s": round(t1 - t0, 2), "tables_s": round(time.monotonic() - t1, 2), "missing": failed}
    log.warning("chat warm-up: process ready in %.1f s %s", time.monotonic() - t0, out)
    return out


def enabled() -> bool:
    """Tests and scripts set OTP_CHAT_WARM=0."""
    return os.environ.get("OTP_CHAT_WARM", "1") != "0"


def start() -> bool:
    """warm_process() on a background thread, once per process. Never waits."""
    if _STARTED.is_set() or not enabled():
        return False
    _STARTED.set()
    threading.Thread(target=warm_process, name="chat-warm", daemon=True).start()
    return True


_PROJECT_GUARD = threading.Lock()
_PROJECT_AT: dict[str, float] = {}
PROJECT_EVERY_S = 300.0


def _warm_project(project_id: str) -> None:
    t0 = time.monotonic()
    try:
        import store
        from project_record import storage
        storage.load(store.PROJECTS_DIR / project_id)
        import agent_tools
        agent_tools.schemas(True, project_id=project_id)     # the project's offered tools (suites, services)
    except Exception:   # noqa: BLE001 - the turn reads it itself, as before
        log.warning("chat warm-up of project %s failed", project_id, exc_info=True)
        return
    log.info("chat warm-up: project %s ready in %.2f s", project_id, time.monotonic() - t0)


def warm_project(project_id: str) -> bool:
    """Read the project's record and turn context in the background (the canvas or a new demo copy opened it). At most
    once per PROJECT_EVERY_S per project. Never raises, never waits."""
    try:
        import store
        if not enabled() or not project_id or not store.is_safe_id(project_id):
            return False
        now = time.monotonic()
        with _PROJECT_GUARD:
            if now - _PROJECT_AT.get(project_id, -1e9) < PROJECT_EVERY_S:
                return False
            _PROJECT_AT[project_id] = now
            if len(_PROJECT_AT) > 512:
                _PROJECT_AT.pop(next(iter(_PROJECT_AT)))
        threading.Thread(target=_warm_project, args=(project_id,), name="chat-warm-project", daemon=True).start()
        return True
    except Exception:   # noqa: BLE001
        return False
