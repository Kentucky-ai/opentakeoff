// Real local app import of the public Northside Office takeoff, then stdio MCP
// takeoff_summary and export_report. Compact get_annotations must keep cuts_shape_id
// so the reconciled 24 SF hole is not deducted twice (847.96, not 823.96).
import { test } from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { ROOT, pythonBin, startLocalApp, mcpClient } from "./harness.mjs";

const TAKEOFF = join(ROOT, "backend/tests/fixtures/oss_import/northside-office.takeoff.json");
const PLAN = join(ROOT, "backend/tests/fixtures/os/sample-plan.pdf");
const ready = spawnSync(pythonBin(), ["-c", "import fastapi, uvicorn, pypdfium2"], { cwd: join(ROOT, "backend") }).status === 0;
const skip = ready ? false : `backend Python packages not importable with ${pythonBin()} (set OTP_PYTHON)`;

test("imported reconciled cutout is counted once in takeoff_summary and export_report", { skip, timeout: 180_000 }, async () => {
  const app = await startLocalApp({ env: { OTP_REQUIRE_SIGN_IN: "0" } });
  let m;
  try {
    await app.person("POST", "/api/mcp/connect");
    const form = new FormData();
    form.append("files", new Blob([readFileSync(TAKEOFF)]), "northside-office.takeoff.json");
    const previewRes = await fetch(app.url + "/api/project-import/preview", {
      method: "POST",
      headers: { "X-OTP-Local-Token": app.localToken },
      body: form,
    });
    const preview = await previewRes.json();
    assert.equal(previewRes.ok, true, JSON.stringify(preview).slice(0, 400));
    const commit = await app.person("POST", "/api/project-import/commit", { token: preview.token });
    const pid = commit.projects[0].project_id;
    assert.equal(commit.projects[0].ok, true);

    m = await mcpClient({ home: app.home, staged: false });
    const up = await m.call("upload_documents", { project_id: pid, paths: [PLAN] });
    assert.equal(up.isError, undefined, up.text);
    const restored = await app.person("POST", `/api/projects/${pid}/import/restore-held`);
    assert.equal(restored.waiting, 0);

    const full = await app.person("GET", `/api/projects/${pid}/canvas/annotations`);
    const linked = (full.shapes || []).find((s) => s.measure_role === "deduct" && s.cuts_shape_id);
    const standalone = (full.shapes || []).find((s) => s.measure_role === "deduct" && !s.cuts_shape_id);
    assert.ok(linked && standalone, "fixture still carries a reconciled hole and a standalone deduct");
    assert.equal(linked.computed.area_sf, 24);
    assert.equal(standalone.computed.area_sf, 4);

    const compact = await m.call("get_annotations", { project_id: pid, compact_shapes: true, condition: "CPT-1", limit: 100 });
    assert.equal(compact.isError, undefined, compact.text);
    const compactLinked = (compact.data.shapes || []).find((s) => s.id === linked.id);
    const compactStandalone = (compact.data.shapes || []).find((s) => s.id === standalone.id);
    assert.equal(compactLinked.cuts_shape_id, linked.cuts_shape_id);
    assert.equal(compactStandalone.cuts_shape_id, undefined);

    const summary = await m.call("takeoff_summary", { project_id: pid });
    assert.equal(summary.isError, undefined, summary.text);
    const cpt = summary.data.conditions.find((c) => c.finish_tag === "CPT-1");
    const vct = summary.data.conditions.find((c) => c.finish_tag === "VCT-1");
    assert.equal(cpt.accepted, 847.96);
    assert.equal(cpt.total, 847.96);
    assert.equal(cpt.shapes, 4);
    assert.equal(vct.accepted, 437.98);

    const report = await m.call("export_report", { project_id: pid });
    assert.equal(report.isError, undefined, report.text);
    const rcpt = report.data.conditions.find((c) => c.finish_tag === "CPT-1");
    const rvct = report.data.conditions.find((c) => c.finish_tag === "VCT-1");
    assert.equal(rcpt.total, 847.96);
    assert.equal(rcpt.total_net, 847.96);
    assert.equal(rvct.total, 437.98);
  } finally {
    if (m) await m.close();
    await app.stop();
  }
});
