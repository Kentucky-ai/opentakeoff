"""Independently hand-measure a saved agent run using the actual canvas UI.

This replays a recorded live run's source/state/history, not a new model call.
The original proposal stays pending; a separate manual condition records the
evaluator's wall-face rectangle, picked from the PDF before inspecting the agent.
"""
import argparse
from contextlib import ExitStack
import copy
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
import config
import main
import otp_users
import store
import users
import uvicorn
import assistant_history as history
from agent_runtime import provider_settings


def main_cli():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--pdf", type=Path, required=True)
    parser.add_argument("--reference", type=Path, required=True, help="Independent normalized wall-face corner JSON, before looking at agent geometry")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = json.loads(args.report.read_text())
    if hashlib.sha256(args.pdf.read_bytes()).hexdigest() != report["source_sha256"]:
        parser.error("PDF does not match the recorded live run")
    reference = json.loads(args.reference.read_text())
    args.output.mkdir(parents=True, exist_ok=True)
    ann = copy.deepcopy(report["room_state"]["annotations"])
    original = [s for s in ann["shapes"] if s.get("origin", {}).get("reviewed") is False]
    if len(original) != 1 or len(reference["corners_norm"]) != 4:
        parser.error("this hand-check adapter expects one pending room and four independently supplied rectangle corners")
    original_id = original[0]["id"]
    ann["conditions"][0]["color"] = "#2563eb"
    ann["conditions"].append({"id": "manual-hand-check", "finish_tag": "Hand check", "trade": "flooring", "measure_kind": "area",
                              "color": "#dc2626", "fill": "#fff0f0", "buildup": []})
    user = "Evaluation Estimator"
    roster = {user: "precon_manager"}
    with tempfile.TemporaryDirectory(prefix="agent-hand-check-") as directory, ExitStack() as stack:
        root = Path(directory)
        for module, key, value in ((config, "WORKSPACE_DIR", root), (store, "PROJECTS_DIR", root / "projects"),
            (config, "ROSTER", dict(roster)), (otp_users, "roster", lambda: dict(roster)),
            (provider_settings, "status", lambda: {"provider": "cerebras", "model": "gpt-oss-120b", "configured": True, "supports_images": False})):
            stack.enter_context(patch.object(module, key, value))
        stack.enter_context(patch.dict(os.environ, {"OTP_COLLAB_STORE": "files"}))
        seats = [{"email": "evaluation@example.invalid", "name": user, "role": roster[user], "pw": ""}]
        stack.enter_context(patch.object(otp_users, "load", return_value=seats))
        project = store.create_project("Recorded real-plan room trace — manual check")
        pid = project["id"]
        source = store.PROJECTS_DIR / pid / "source" / "plan.pdf"
        source.write_bytes(args.pdf.read_bytes())
        store.update_project(pid, source_files=[{"name": "plan.pdf", "sha256": report["source_sha256"], "pages": report["reference"]["pages"]}])
        ann["project_id"] = pid
        main._write_annotations(pid, ann, server_state=True)
        saved = copy.deepcopy(report["ui_evidence"]["saved_conversation"])
        saved["project_id"], saved["user"] = pid, user
        history._write(history._path(pid, saved["id"]), saved)
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0)); port = listener.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(main.app, host="127.0.0.1", port=port, lifespan="off", log_level="error"))
        worker = threading.Thread(target=server.run, daemon=True); worker.start()
        private = root / "private-browser-config.json"
        try:
            deadline = time.monotonic() + 10
            while not server.started and time.monotonic() < deadline:
                time.sleep(.05)
            private.write_text(json.dumps({"base": f"http://127.0.0.1:{port}", "project": pid, "user": user,
                "cookie": users.make_token(user), "sheet": original[0]["sheet_id"], "reference": reference["corners_norm"],
                "output": str(args.output.resolve())})); private.chmod(0o600)
            subprocess.run(["node", str(Path(__file__).with_name("agent_chat_manual_check.mjs")), str(private)], check=True, timeout=90)
        finally:
            private.unlink(missing_ok=True); server.should_exit = True; worker.join(timeout=10)
    after = json.loads((args.output / "manual-state.json").read_text())
    manual = [s for s in after["shapes"] if s["condition_id"] == "manual-hand-check"]
    if len(manual) != 1:
        raise RuntimeError("manual tool did not save exactly one check polygon")
    agent = next(s for s in after["shapes"] if s["id"] == original_id)
    from shapely.geometry import Polygon
    ap, mp = Polygon(agent["verts_norm"]), Polygon(manual[0]["verts_norm"])
    a, m = agent["computed"]["area_sf"], manual[0]["computed"]["area_sf"]
    result = {"mode": "independent_manual_ui_check_of_recorded_live_run", "new_model_calls": 0,
              "source_sha256": report["source_sha256"], "reference_method": reference["method"],
              "manual_tool": "canvas Rectangle", "agent_area_sf": a, "manual_area_sf": m,
              "difference_sf": round(a-m, 4), "relative_difference_percent": round(abs(a-m)/m*100, 4),
              "boundary_iou": round(ap.intersection(mp).area / ap.union(mp).area, 6),
              "agent_still_pending": agent["origin"]["reviewed"] is False,
              "manual_vertices": manual[0]["verts_norm"], "reference_vertices": reference["corners_norm"],
              "contractor_holdout_claim": False}
    (args.output / "comparison.json").write_text(json.dumps(result, indent=2)+"\n")
    print(json.dumps(result))


if __name__ == "__main__":
    main_cli()
