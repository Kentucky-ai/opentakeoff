"""Dry run of the automatic floor takeoff (backend/floor_auto.py) on a LOCAL copy of a workspace.

    cd backend && SPLINE_WORKSPACE=<copy of a workspace dir> python ../scripts/floor_auto_dryrun.py <project id> [...]

Every write lands in the copy. Each project runs twice (the second as a re-index) through the same in-process loopback
the server uses, as the project's owner, and the script prints per run: the record (sheets, schedule check,
transitions, base, build-ups, needs_you, timings per step) plus what each run added to the canvas. Model calls are
patched to fail, so a run that needed one would show it. A copy without the floor-model service reports that step as
'failed' and the later steps run on the floor shapes already in the copy.

A copy downloaded from a hosted workspace keeps that host's reading-suffix cache names; --relink copies its newest
index files to this host's names first. --flooring treats the Flooring suite as on, as it is on a flooring company's
workspace.
"""
import json
import os
import shutil
import sys
import time

sys.path.insert(0, os.getcwd())
os.environ["OTP_FLOOR_AUTO"] = "1"

import claude  # noqa: E402
import config  # noqa: E402
import floor_auto  # noqa: E402
import llm  # noqa: E402
import main  # noqa: E402
import otp_users  # noqa: E402
import plan_index  # noqa: E402
import store  # noqa: E402
import suites  # noqa: E402
from agent_runtime.transport import backend_transport  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

args = [a for a in sys.argv[1:] if not a.startswith("--")]
CALLS = []


def _no_model(*a, **k):
    CALLS.append(1)
    raise AssertionError("model call")


for mod, name in ((claude, "create_message"), (claude, "get_client"), (llm, "complete"), (llm, "assistant_client")):
    setattr(mod, name, _no_model)
if "--flooring" in sys.argv:
    _avail = suites.is_available
    suites.is_available = lambda name, project_id=None: True if name == "flooring" else _avail(name, project_id)


def _relink(pid):
    d = store.PROJECTS_DIR / pid
    gs = sorted((d / "index").glob("graph.v1*.json.gz"), key=lambda p: p.stat().st_mtime)
    if gs and gs[-1] != plan_index._graph_path(d):
        shutil.copyfile(gs[-1], plan_index._graph_path(d))
    for f in plan_index.plan_files(d, store.get_project(pid)):
        ps = sorted((d / "index" / "pages").glob(f["sha256"] + ".v1*.json.gz"), key=lambda p: p.stat().st_mtime)
        if ps and ps[-1] != plan_index._pages_path(d, f["sha256"]):
            shutil.copyfile(ps[-1], plan_index._pages_path(d, f["sha256"]))


def _client(**kw):
    c = TestClient(main.app, follow_redirects=kw.get("follow_redirects", False))
    c.cookies.clear()
    return c


out = {}
for pid in args:
    if "--relink" in sys.argv:
        _relink(pid)
    person = store.get_project(pid)["owner"]
    otp_users.roster = lambda person=person: {person: "precon_manager"}
    config.ROSTER.clear()
    config.ROSTER.update({person: "precon_manager"})
    key = plan_index.state(store.PROJECTS_DIR / pid)["graph_key"]
    runs = []
    for attempt in (key, key + "-reindex"):
        before = main._read_annotations(pid)
        scope = sorted({s["sheet_id"] for s in before.get("sheets", [])} | {s.get("sheet_id") for s in before.get("shapes", [])})
        with backend_transport(_client):
            caller = floor_auto.Loopback(pid, person, scope, base_url="http://testserver")
            t0 = time.monotonic()
            rec = floor_auto.run(pid, attempt, caller=caller)
            caller.close()
        after = main._read_annotations(pid)
        runs.append({"wall_s": round(time.monotonic() - t0, 2),
                     "shapes_added": len(after["shapes"]) - len(before["shapes"]),
                     "conditions_added": len(after["conditions"]) - len(before["conditions"]),
                     "buildup_rows_added": sum(len(c.get("buildup") or []) for c in after["conditions"])
                     - sum(len(c.get("buildup") or []) for c in before["conditions"]),
                     "record": rec})
    out[pid] = runs
print(json.dumps({"model_calls": len(CALLS), "projects": out}, default=str))
