"""Tasks on a real indexed plan set: the project is seeded from a ``kentucky.indexer.result.v1`` answer (what the Plan
Indexer returns for the set) and every tool call runs the app's own route in-process, so the agent reads the real
project record's shapes, not the fictional world's approximation.

A fixture is a directory ``<AGENT_EVAL_INDEXED_DIR or agent_eval/fixtures/indexed>/<name>/`` with:

- ``result.json``: the indexer's answer for the set (``kentucky.indexer.result.v1``);
- ``project.json`` (optional): ``{"name", "gc", "bid_due_date"}`` for the project card;
- ``sources/`` (optional): the source PDFs the result's page hashes name (needed only by image and vector tools);
- ``tasks.json``: ``[{"id", "trade", "kind", "turns": [...], "answer": [regex], "forbid": [...], "calls_any": [...]}]``.

``python -m agent_eval.run --agents core --tasks indexed:<name>`` runs them. Nothing here calls a model; the live
scoring belongs to the sweep's own budget.
"""
from __future__ import annotations

import hashlib
import json
import shutil
from contextlib import ExitStack, contextmanager
from pathlib import Path
from unittest.mock import patch

import os as _os

# Real customer sets never go in the repository (AGENTS.md: fictional fixtures only): point AGENT_EVAL_INDEXED_DIR at a
# private directory holding them; the repository ships only the fictional ``sample``.
FIXTURES = Path(_os.environ.get("AGENT_EVAL_INDEXED_DIR") or Path(__file__).with_name("fixtures") / "indexed")
BASE_URL = "http://testserver"


def fixture_dir(name: str) -> Path:
    d = FIXTURES / name
    if not d.exists() and name == "sample":
        d = Path(__file__).with_name("fixtures") / "indexed" / "sample"
    return d


def fixture_tasks(name: str) -> list:
    from agent_eval.tasks import Task
    rows = json.loads((fixture_dir(name) / "tasks.json").read_text())
    return [Task(id=f"{name}:{r['id']}", trade=r.get("trade", "general"), kind=r.get("kind", "record"),
                 turns=list(r["turns"]), env=f"indexed:{name}", answer=list(r.get("answer") or []),
                 forbid=list(r.get("forbid") or []), calls_any=list(r.get("calls_any") or []),
                 no_calls=list(r.get("no_calls") or [])) for r in rows]


def seed(name: str, user: str) -> str:
    """A new project holding the fixture's sources and its indexer result, in the current workspace."""
    import config
    import plan_indexer_client as pic
    import plan_index
    import store
    d = fixture_dir(name)
    meta = json.loads((d / "project.json").read_text()) if (d / "project.json").exists() else {}
    config.ROSTER[user] = "precon_manager"
    p = store.create_project(meta.get("name") or name, gc=meta.get("gc", ""), bid_due_date=meta.get("bid_due_date", ""))
    pid = p["id"]
    pdir = store.PROJECTS_DIR / pid
    files = []
    for src in sorted((d / "sources").glob("*.pdf")) if (d / "sources").exists() else []:
        shutil.copy(src, pdir / "source" / src.name)
        files.append({"name": src.name, "sha256": hashlib.sha256(src.read_bytes()).hexdigest()})
    if files:
        store.update_project(pid, source_files=files)
    body = json.loads((d / "result.json").read_text())
    pic.store_result(pid, pdir, body, graph_path=plan_index._graph_path(pdir))
    return pid


@contextmanager
def real_tools(project_id: str, user: str, run_tool_v1=None):
    """A runner (name, args) -> result that sends every tool call through the app's own routes in-process."""
    import os

    import agent_tokens
    import agent_tools
    import kentucky_ai
    import main
    from agent_runtime.transport import backend_transport
    from fastapi.testclient import TestClient

    class _Client:
        def __init__(self, timeout=None, follow_redirects=False, **kw):
            self.c = TestClient(main.app, base_url=BASE_URL, raise_server_exceptions=False)

        def __enter__(self):
            return self.c

        def __exit__(self, *a):
            return False

    with ExitStack() as stack:
        stack.enter_context(patch.dict(os.environ, {"OTP_PLAN_READING_GRANTED": "1"}))
        stack.enter_context(patch.object(kentucky_ai, "has", lambda f: f in ("hosted_models", "plan_indexer")))
        stack.enter_context(patch.object(kentucky_ai, "require", lambda f: None))
        stack.enter_context(backend_transport(_Client))
        token = agent_tokens.mint_turn(user)

        execute = run_tool_v1 or agent_tools.run_tool_v1

        def run(name, args):
            return execute(project_id, name, args, BASE_URL, token)
        yield run
