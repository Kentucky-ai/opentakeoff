"""Combined #759, #760 and #761. Carry a sheet through a real addendum, run the Keep notice and dry-run Send."""

import json
import subprocess
from pathlib import Path

import pytest

import main
from test_revision_carry import ws, fx, key, upload, seed, shape, rect, a2, BID, ADD1, record, carry, ann  # noqa: F401


@pytest.mark.parametrize("agent", [True, False])
def test_carry_preserves_who_confirmed_on_keep_and_send(ws, agent):
    c, tmp, fx = ws
    before, after = key(BID, 3), key(ADD1, 2)
    upload(c, fx, BID, ADD1)
    doc = seed(tmp, [shape("r108", before, rect(a2, 88, 22, 100, 37))], [before])
    if agent:
        doc["sheets"][0]["scale_origin"] = {
            "confirmed": True,
            "actor": "agent",
            "via": "mcp/agent",
            "on_behalf_of": "Pat",
            "confirmed_by": "agent",
        }
        (tmp / "p1/takeoff_canvas/annotations.json").write_text(json.dumps(doc))
    record(c, ADD1, "1", {after: before})
    carry(c, [(before, after)])
    row = next(s for s in ann(tmp)["sheets"] if s["sheet_id"] == after)
    if not agent:
        out = main._agent_confirm_scale("p1", after, "1/4", 1 / 36, {}, source="seen_printed")
        assert out["kept"] and out["units_per_px"] == pytest.approx(1 / 18)
    js = """import {agentConfirmedSheets,agentConfirmedNote} from './frontend/src/lib/keepGate.js';
    const {sheet_id:k,scale_origin:o,units_per_px:u}=JSON.parse(process.argv[1]);
    console.log(agentConfirmedNote(agentConfirmedSheets([{sheet_id:k}],{[k]:u},{[k]:o}).length))"""
    note = subprocess.check_output(
        ["node", "--input-type=module", "-e", js, json.dumps(row)],
        cwd=Path(__file__).resolve().parents[2],
        text=True,
    ).strip()
    assert ("confirmed by an agent" in note) == agent
    r = c.post("/api/projects/p1/canvas/commit", json={"dry_run": True})
    assert r.status_code == 200, r.text[:350]
    assert r.json()["scale_confirmed_by"][after] == ("agent" if agent else "person")
