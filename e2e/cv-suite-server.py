"""The real local server (backend/local_server.py) for the suite screen's screenshots (e2e/cv-suite-screens.mjs), with the
paid services' answers seeded in-process from e2e/cv-suite-set.py's seed.json, so the windows and walls suites show what
an account with Kentucky AI models and an indexed set sees:

  - the account has the company's Kentucky AI models (kentucky_ai.me), and the window / wall models read as added;
  - the Plan Indexer's sheet graph (the window schedule's cells and the tags on the plan) and the record's wall types
    are seed.json's (model_suites.indexed_graph, project_record.load);
  - the models' reads of A101 are seed.json's, written where the app keeps them (index/plan_models/<kind>.json) by the
    screenshot script after the upload; nothing calls a model.

The Doors suite is not seeded: it is free, read by the open-source readers on this computer (os_reading.door_docs /
door_sheet), as the app always reads it. Fictional set; no network, no key.

    python e2e/cv-suite-server.py <seed.json> --port 8791      (OTP_LOCAL=1, OTP_LOCAL_TOKEN, SPLINE_WORKSPACE, secrets set)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))


def seed(path: str) -> None:
    data = json.loads(Path(path).read_text())
    import kentucky_ai
    import plan_models
    import project_record
    from project_record import model_suites

    features = {name: name == "hosted_models" for name in kentucky_ai.FEATURES}
    account = {"email": "pat@example.test", "name": "Pat Example", "company": "Fictional Builders", "company_id": "co_demo",
               "can_add_features": False, "owner_name": "Dana Owner", "source": "account"}
    kentucky_ai.me = lambda force=False: {"signed_in": True, "account": account, "features": features, "teams": None, "error": None}
    kentucky_ai.has = lambda feature: bool(features.get(feature))
    plan_models.status = lambda kind, fresh=False: {"available": True, "model": plan_models.slug(kind)}
    model_suites.indexed_graph = lambda project_dir: data["graph"]
    project_record.load = lambda project_dir: data["record"]


if __name__ == "__main__":
    seed(sys.argv[1])
    import local_server
    local_server.main(sys.argv[2:])
