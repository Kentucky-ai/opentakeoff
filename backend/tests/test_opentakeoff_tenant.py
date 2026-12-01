"""A fresh tenant (empty workspace) must start blank and neutral: no people, vendors,
rates, playbook, prompts or API docs it did not put there itself.

Runs the app in a SUBPROCESS with the tenant env set, because product.py / config.py read
the environment at import time and the rest of the suite patches them per test.
The subprocess prints one JSON blob; the assertions are made here.
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parent.parent

def _leak_patterns() -> list[str]:
    """The repo leak gate's own pattern list (scripts/leak_scan.sh, plus the untracked local list it reads), so the
    runtime check and the source check can never drift apart."""
    src = (BACKEND.parent / "scripts" / "leak_scan.sh").read_text()
    block = src.split("patterns=(", 1)[1].split("\n)", 1)[0]
    out = [ln.strip()[1:-1] for ln in block.splitlines()
           if ln.strip().startswith("'") and ln.strip().endswith("'")]
    local = Path(os.environ.get("LEAK_SCAN_PATTERNS") or BACKEND.parent / "scripts" / "leak_patterns.local")
    if local.is_file():
        out += [ln.strip() for ln in local.read_text().splitlines() if ln.strip() and not ln.startswith("#")]
    return out


# Anything the leak gate forbids in source, plus the product's former name (capitalized,
# so the geometry term "spline" in a tool schema stays legal).
LEAK = re.compile("|".join(_leak_patterns() + [r"(?-i:\bSpline\b)"]), re.I)

_RUNNER = r'''
import json, os, sys
sys.path.insert(0, os.getcwd())
import config, otp_users
otp_users.save([{"email": "pat@acme.test", "name": "Pat Doe", "role": "precon_manager",
                 "pw": otp_users.hash_password("correct horse battery")}])
config.ROSTER.clear(); config.ROSTER.update(otp_users.roster())
import main
from fastapi.testclient import TestClient
c = TestClient(main.app)
out = {"get": {}, "status": {}}
out["anon_projects"] = c.get("/api/projects").status_code
out["product"] = c.get("/api/product").json()
out["roster_anon"] = c.get("/api/roster").json()
r = c.post("/api/login", json={"name": "pat@acme.test", "password": "correct horse battery", "accept_terms": True})
out["login"] = r.status_code
for path in ["/api/roster", "/api/vendors", "/api/sourcebook", "/api/condition-plays",
             "/api/settings", "/api/health", "/api/me", "/api/projects", "/api/modules",
             "/api/recipe-defaults/lvt", "/api/recipe-defaults/porcelain",
             "/api/docs", "/api/openapi.json"]:
    r = c.get(path)
    out["status"][path] = r.status_code
    out["get"][path] = r.text
# Surfaces that were removed from the product answer like any unknown route.
out["gone"] = {
    "GET /api/bid-feed": c.get("/api/bid-feed").status_code,
    "GET /api/bid-intel/corpus": c.get("/api/bid-intel/corpus").status_code,
    "POST /api/purchase-order": c.post("/api/purchase-order", json={"items": []}).status_code,
    "POST /api/projects/x/purchase-orders": c.post("/api/projects/x/purchase-orders").status_code,
    "POST /api/projects/x/comparables": c.post("/api/projects/x/comparables", json={}).status_code,
    "POST /api/bid-intel/import/history": c.post("/api/bid-intel/import/history").status_code,
    "POST /api/projects/from-bid": c.post("/api/projects/from-bid", json={"bid_id": 1}).status_code,
}
out["bidsheet"] = c.get("/api/projects/nope/bidsheet").status_code
# every string the model is told, and the fallbacks a customer's documents print
import json as _j
texts = {}
import agent_tools, transcribe, settings, bidsheet_export
from agent_core import loop as agent_loop, registry as agent_registry
from modules.estimator_guide import prompts, pipeline
from modules.estimator_guide.engines import risk, rfq, rfi_doc, takeoff
texts["assistant"] = agent_loop.SYSTEM + _j.dumps([agent_registry.FIND_TOOLS, agent_registry.RUN_MODEL])
texts["walk"] = transcribe._WALK_SYSTEM + _j.dumps(transcribe._WALK_TOOL)
texts["tools"] = _j.dumps(agent_tools.TOOLS)
texts["prompts"] = prompts.EXTRACT_SYSTEM + prompts.EXTRACT_INSTRUCTION + prompts.CROSSREF_INSTRUCTION
texts["risk"] = risk.RISK_SYSTEM
texts["extract_tool"] = _j.dumps(pipeline.EXTRACTION_TOOL)
texts["settings"] = _j.dumps(settings.get_settings())
texts["rfq_consts"] = _j.dumps([rfq._DEFAULT_SUNDRIES, rfq._DEFAULT_REP])
texts["recipes"] = _j.dumps(takeoff.load_recipes())
out["texts"] = texts
out["settings"] = settings.get_settings()
# the built-in bid sheet and document templates every tenant starts with
import io, openpyxl, company_library, library_render
_wb = openpyxl.load_workbook(io.BytesIO(bidsheet_export.builtin_workbook_bytes()))
texts["builtin_bidsheet"] = " ".join(str(c.value) for ws in _wb for row in ws.iter_rows() for c in row if c.value)
texts["builtin_templates"] = _j.dumps([company_library.builtin_template(k) for k in company_library.KINDS])
out["library"] = c.get("/api/library").json()
import waste_rules
out["seed_prefs"] = waste_rules.SEED_PREFS
out["lists"] = [config.MANAGERS, config.ESTIMATORS, config.OWNERS, config.LEADS, dict(config.ROSTER)]
import tenant_text
out["rfi_sig"] = tenant_text.COMPANY
print("@@JSON@@" + json.dumps(out))
'''


@pytest.fixture(scope="module")
def tenant(tmp_path_factory):
    ws = tmp_path_factory.mktemp("otws")
    env = {**os.environ, "OTP_TENANT_NAME": "Acme Flooring",
           "SPLINE_WORKSPACE": str(ws), "SPLINE_AUTH_TOKEN": ""}
    p = subprocess.run([sys.executable, "-c", _RUNNER], cwd=BACKEND, env=env,
                       capture_output=True, text=True, timeout=240)
    assert p.returncode == 0, p.stderr[-3000:]
    blob = p.stdout.split("@@JSON@@", 1)[1]
    return json.loads(blob)


def test_identity_and_auth(tenant):
    assert tenant["product"]["product"] == "opentakeoff"
    assert tenant["anon_projects"] == 401
    assert tenant["login"] == 200
    assert tenant["roster_anon"].get("users") == [] or "Pat" not in json.dumps(tenant["roster_anon"])


def test_roster_has_no_names(tenant):
    # signed in as the tenant's own seat: only that seat, never a default name
    assert not LEAK.search(tenant["get"]["/api/roster"])
    assert tenant["lists"][:4] == [[], [], [], []]
    assert tenant["lists"][4] == {"Pat Doe": "precon_manager"}


def test_no_foreign_strings_in_api_responses(tenant):
    for path, body in tenant["get"].items():
        assert not LEAK.search(body), f"{path} leaks: {LEAK.search(body).group(0)}"


def test_docs_and_removed_surfaces_are_gone(tenant):
    assert tenant["status"]["/api/docs"] == 404
    assert tenant["status"]["/api/openapi.json"] == 404
    for route, status in tenant["gone"].items():
        assert status in (404, 405), f"{route} answered {status}"
    assert tenant["bidsheet"] == 404


def test_health_is_trimmed(tenant):
    h = json.loads(tenant["get"]["/api/health"])
    assert set(h) == {"app", "version", "ui", "commit", "claude_configured", "product", "components"}
    assert h["product"] == "opentakeoff" and h["app"] == "OpenTakeoff"


def test_workspace_is_empty(tenant):
    assert json.loads(tenant["get"]["/api/projects"]) == []
    assert json.loads(tenant["get"]["/api/condition-plays"]).get("plays", []) == []
    sb = json.loads(tenant["get"]["/api/sourcebook"])
    assert not sb.get("vendors") and not (sb.get("ladders") or {})
    v = json.loads(tenant["get"]["/api/vendors"])
    assert not v.get("vendors")


def test_company_defaults_are_neutral(tenant):
    s = tenant["settings"]
    assert s["company_name"] == "Acme Flooring"
    assert s["warranty_text"] == "" and s["standard_exclusions"] == []
    assert s["mileage_rate"] == 0.0 and s["sqft_per_crew_day"] == 0.0 and s["default_waste_pct"] == 0.0
    assert tenant["seed_prefs"] == {}
    # the library starts with only the built-in, neutral items
    lib = tenant["library"]
    assert [b["id"] for b in lib["bidsheets"]] == ["builtin"]
    # (proposals also carry the built-in letterhead format beside the submittal form, 2026-11-05)
    assert all([t["id"] for t in rows] == (["builtin", "letterhead"] if kind == "proposal" else ["builtin"])
               for kind, rows in lib["templates"].items())
    assert lib["letterhead"] == {"logo": False}


def test_prompts_and_tool_schemas_are_neutral(tenant):
    for name, text in tenant["texts"].items():
        assert not LEAK.search(text), f"{name}: {LEAK.search(text).group(0)}"


def test_recipes_ship_labor_only(tenant):
    recipes = json.loads(tenant["texts"]["recipes"])
    for ft, r in recipes.items():
        comps = list(r.get("components") or [])
        for v in (r.get("variants") or {}).values():
            comps += list((v or {}).get("components") or [])
        assert comps and all(c.get("role") == "labor" for c in comps), ft
