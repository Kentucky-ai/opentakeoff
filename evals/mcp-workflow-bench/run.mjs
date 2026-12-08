// MCP workflow bench (ported from the open-source repo's evals/mcp-workflow-bench, adapted to the local app).
//
// Drives known-answer plan sets over stdio through opentakeoff-mcp against a REAL local OpenTakeoff app
// (OTP_LOCAL=1, its own temp workspace), the whole workflow a connected agent uses, plus the person's half:
//
//   person: connect the agent (Settings → Connect your own AI agent = POST /api/mcp/connect)
//   agent:  create_project → upload_documents (the PDF from disk) → open_sheet
//   person: confirm the sheet's scale (the agent cannot: a scale is the person's)
//   agent:  [staged: a measure tool is refused until open_tool_stage] → add_condition → propose_takeoff (pencil)
//           → get_sheet_image overlay (evidence) → verify_takeoff (the app's ruler) → propose_shape_review keep
//   app:    awaiting_approval with a review link — nothing ran
//   person: approve in the app (POST …/agent-approvals/{id}/decision)
//   agent:  export_dxf + export_marked_set saved with save_to; a foreign file at the path is refused (safewrite)
//
// Each run happens twice — staged and flat tool exposure — and both must score identically.
// The rings are SUPPLIED from the reference, so this scores the pipeline (frames, page rotation, scale, quantities,
// guards, exports), not a model's tracing. It is not an agent-performance claim.
//
//   node evals/mcp-workflow-bench/run.mjs --out /tmp/otp-mcp-bench [--sets control,stcloud,roseburg,porterville]
//   Accuracy against the estimator references (0.75%) gates by default; --report-accuracy-only only reports it.
//   OTP_PYTHON=<backend venv python> selects the backend interpreter.
import { createHash } from "node:crypto";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { frameOf, scoreSet, toNorm } from "./score.mjs";

const here = dirname(fileURLToPath(import.meta.url));
const root = resolve(here, "../..");
const harness = await import(new URL("../../mcp/test/harness.mjs", import.meta.url));

export const SETS = {
  control: { sheet: "sample-plan.pdf#1", scale: { label: "1/4\" = 1'-0\"" } },
  stcloud: { sheet: "sample-finish-plan.pdf#1", scale: { label: "1/8\" = 1'-0\"" } },
  // NTS sheet: the reference derives its scale from a 3'-0" door leaf, so the person sets that custom scale
  roseburg: { sheet: "va-roseburg-a03a.pdf#1", scale: { upp: null } },
  porterville: { sheet: "porterville-adu-a1-101.pdf#1", scale: { label: "1/4\" = 1'-0\"" } },
};

function args(argv) {
  const out = {};
  for (let i = 0; i < argv.length; i++) if (argv[i].startsWith("--")) out[argv[i].slice(2)] = argv[i + 1];
  return out;
}

function reference(set) {
  const ref = JSON.parse(readFileSync(join(here, "plan-set", set, "reference.json"), "utf8"));
  const pdf = join(root, ref.source.path);
  const sha = createHash("sha256").update(readFileSync(pdf)).digest("hex");
  if (sha !== ref.source.sha256) throw new Error(`${set}: fixture hash changed (expected ${ref.source.sha256}, got ${sha})`);
  return { ref, pdf };
}

const must = (r, what) => {
  if (r.isError) throw new Error(`${what} failed: ${r.text.slice(0, 800)}`);
  return r.data;
};

async function setScale(app, pid, sheet, scale, ref) {
  if (scale.label) return app.person("POST", `/api/projects/${pid}/canvas/confirm-scale`, { sheet_id: sheet, label: scale.label });
  const ann = await app.person("GET", `/api/projects/${pid}/canvas/annotations`);
  const row = ann.sheets.find((s) => s.sheet_id === sheet || s.sheet_id === sheet.replace(/#1$/, ""));   // a one-page document's sheet is "x.pdf", not "x.pdf#1"
  if (!row) throw new Error(`${sheet} is not on the canvas`);
  row.units_per_px = scale.upp ?? ref.scale.feet_per_image_px;
  row.scale_origin = { actor: "Local estimator", confirmed: true, selected_label: "custom", via: "bench" };
  return app.person("PUT", `/api/projects/${pid}/canvas/annotations`, { ...ann, base_rev: ann.rev });
}

async function runSet(app, m, set, { staged, out }) {
  const { ref, pdf } = reference(set);
  const cfg = SETS[set];
  const dir = join(out, set);
  mkdirSync(dir, { recursive: true });
  const record = { set, staged, refusals: [] };
  const pid = must(await m.call("create_project", { name: `Bench ${set} ${staged ? "staged" : "flat"}` }), "create_project").project.id;
  must(await m.call("upload_documents", { project_id: pid, paths: [pdf] }), "upload_documents");
  must(await m.call("open_sheet", { project_id: pid, sheet_id: cfg.sheet }), "open_sheet");
  await setScale(app, pid, cfg.sheet, cfg.scale, ref);

  const frame = frameOf(ref);
  const finishes = [...new Set(ref.rooms.map((r) => r.finish || "FLOOR"))];
  const shapes = (cid) => ref.rooms.map((r) => ({ sheet_id: cfg.sheet, condition_id: cid[r.finish || "FLOOR"],
    measure_role: "floor_area", label: r.label, verts_norm: toNorm(r.verts_px, frame) }));
  if (staged && !m.stagesOpened) {
    m.stagesOpened = true;
    const refused = await m.call("propose_takeoff", { project_id: pid, shapes: [] });
    if (!refused.isError || !/open_tool_stage/.test(refused.text)) throw new Error(`staged: propose_takeoff was not refused before its stage opened: ${refused.text}`);
    record.refusals.push({ tool: "propose_takeoff", message: refused.text });
    for (const stage of ["measure", "revise", "handoff"]) must(await m.call("open_tool_stage", { stage }), "open_tool_stage");
  }
  const cid = {};
  for (const f of finishes) {
    cid[f] = must(await m.call("add_condition", { project_id: pid, trade: "flooring", measure_kind: "area", tag: f }), "add_condition").condition_id;
  }
  const proposed = must(await m.call("propose_takeoff", { project_id: pid, shapes: shapes(cid) }), "propose_takeoff");
  const ids = proposed.shape_ids;
  record.straightened = proposed.straightened || [];
  if (ids?.length !== ref.rooms.length) throw new Error(`${set}: ${ids?.length} shapes proposed, ${ref.rooms.length} expected`);

  // evidence: the overlay over the rooms' bounding box
  const xs = ref.rooms.flatMap((r) => r.verts_px.map((v) => v[0] / frame.w));
  const ys = ref.rooms.flatMap((r) => r.verts_px.map((v) => v[1] / frame.h));
  const pad = 0.02;
  const crop = [Math.max(0, Math.min(...xs) - pad), Math.max(0, Math.min(...ys) - pad), Math.min(1, Math.max(...xs) + pad), Math.min(1, Math.max(...ys) + pad)];
  const img = await m.call("get_sheet_image", { project_id: pid, sheet_id: cfg.sheet, crop, overlay: true, px: 1600 });
  const png = img.content?.find((c) => c.type === "image");
  if (png) writeFileSync(join(dir, `overlay-${staged ? "staged" : "flat"}.png`), Buffer.from(png.data, "base64"));

  const verify = must(await m.call("verify_takeoff", { project_id: pid, shape_ids: ids }), "verify_takeoff");
  const checks = new Map(verify.shape_checks.map((c) => [c.shape_id, c]));
  const ann = must(await m.call("get_annotations", { project_id: pid, shape_ids: ids }), "get_annotations");
  const stored = new Map((ann.shapes || []).map((s) => [s.id, s]));
  const changed = new Map(record.straightened.map((r) => [r.index, r.sf]));
  const rows = ids.map((id, i) => ({ label: stored.get(id)?.label, area_sf: checks.get(id)?.quantities?.area_sf,
    verts_norm: stored.get(id)?.verts_norm, straightened_sf: changed.get(i) ?? 0 }));
  const dep = verify.shape_checks[0]?.dependencies || {};
  record.score = scoreSet(ref, rows, dep.dims, dep.upp);
  record.pending_before_review = verify.pending_review === true;

  // exact-action approval: the agent asks, nothing runs, the person decides
  const review = must(await m.call("propose_shape_review", { project_id: pid, op: "keep", shape_ids: ids, reason: "bench: reference rings" }), "propose_shape_review");
  if (review.state !== "awaiting_approval" || !review.review_url) throw new Error(`${set}: keep did not wait for approval: ${JSON.stringify(review).slice(0, 400)}`);
  const decided = await app.person("POST", `/api/projects/${pid}/agent-approvals/${encodeURIComponent(review.approval.approval_id)}/decision`, { approve: true, execute: true });
  record.approval = { state: decided?.state, review_url_path: new URL(review.review_url).pathname.replace(pid, "<project>").replace(review.approval.approval_id, "<approval>") };
  const after = must(await m.call("verify_takeoff", { project_id: pid, shape_ids: ids }), "verify_takeoff (after)");
  record.pending_after_review = after.pending_review === true;
  if (record.pending_after_review) throw new Error(`${set}: shapes still pending after the person approved`);

  // handoff: exports saved into the "job folder", never over a file this server did not write
  const dxf = join(dir, `takeoff-${staged ? "staged" : "flat"}.dxf`);
  const savedDxf = must(await m.call("export_dxf", { project_id: pid, sheet: cfg.sheet, save_to: dxf }), "export_dxf");
  record.dxf = savedDxf.saved_bytes ?? savedDxf.bytes;   // the OS-shaped export_dxf names it "bytes"
  must(await m.call("export_dxf", { project_id: pid, sheet: cfg.sheet, save_to: dxf }), "export_dxf over its own file");
  const foreign = join(dir, `foreign-${staged ? "staged" : "flat"}.dxf`);
  writeFileSync(foreign, "not ours\n");
  const clobber = await m.call("export_dxf", { project_id: pid, sheet: cfg.sheet, save_to: foreign });
  if (!clobber.isError || !/not an OpenTakeoff export/.test(clobber.text)) throw new Error(`${set}: a foreign file was overwritten`);
  if (readFileSync(foreign, "utf8") !== "not ours\n") throw new Error(`${set}: the foreign file changed`);
  record.refusals.push({ tool: "export_dxf", message: clobber.text.slice(0, 200) });
  const marked = join(dir, `marked-${staged ? "staged" : "flat"}.pdf`);
  record.marked_pdf = must(await m.call("export_marked_set", { project_id: pid, save_to: marked }), "export_marked_set").saved_bytes;
  return record;
}

export async function runBench({ out, sets = Object.keys(SETS), strict = true }) {
  // the client plan sets are private (scripts/private_paths.txt): a public checkout runs the sets it has
  const missing = sets.filter((set) => !existsSync(join(here, "plan-set", set, "reference.json")));
  if (missing.length) console.log(`skipped (plan set not in this checkout): ${missing.join(", ")}`);
  sets = sets.filter((set) => !missing.includes(set));
  if (existsSync(out)) throw new Error(`${out} already exists; choose a new --out directory`);
  mkdirSync(out, { recursive: true });
  const started = Date.now();
  const app = await harness.startLocalApp({ env: { OTP_REQUIRE_SIGN_IN: "0" } });   // a developer checkout, as the stdio e2e: no Kentucky AI account asked for
  const summary = { bench: "opentakeoff-premium mcp-workflow-bench", sets, modes: {}, pass: true, failures: [], accuracy_notes: [], strict };
  try {
    await app.person("POST", "/api/mcp/connect");
    for (const staged of [true, false]) {
      const mode = staged ? "staged" : "flat";
      const m = await harness.mcpClient({ home: app.home, staged });
      const listed = (await m.client.listTools()).tools.length;
      const results = [];
      try {
        for (const set of sets) {
          try {
            results.push(await runSet(app, m, set, { staged, out }));
          } catch (e) {
            results.push({ set, staged, error: e.message });
            summary.failures.push(`${mode}/${set}: ${e.message}`);
          }
        }
      } finally {
        await m.close();
      }
      const all = (await (async () => { const c = await harness.mcpClient({ home: app.home, staged: false }); const n = (await c.client.listTools()).tools.length; await c.close(); return n; })());
      summary.modes[mode] = { tools_listed_at_start: listed, tools_flat: all, calls: m.calls.length,
        tool_errors_expected: results.reduce((s, r) => s + (r.refusals?.length || 0), 0), results };
    }
    for (const set of sets) {
      const a = summary.modes.staged.results.find((r) => r.set === set)?.score;
      const b = summary.modes.flat.results.find((r) => r.set === set)?.score;
      for (const s of [a, b]) if (s && !s.pass) summary.failures.push(...s.failures.map((f) => `${set}: ${f}`));
      if (a && !a.accuracy_pass) {
        summary.accuracy_notes.push(...a.accuracy.map((f) => `${set}: ${f}`));
        if (strict) summary.failures.push(...a.accuracy.map((f) => `${set} (strict): ${f}`));
      }
      const same = a && b && JSON.stringify(a.rooms.map((r) => r.measured_sf)) === JSON.stringify(b.rooms.map((r) => r.measured_sf));
      if (!same) summary.failures.push(`${set}: staged and flat runs measured differently`);
    }
  } finally {
    await app.stop();
  }
  summary.pass = summary.failures.length === 0;
  summary.seconds = Math.round((Date.now() - started) / 1000);
  writeFileSync(join(out, "summary.json"), JSON.stringify(summary, null, 1) + "\n");
  return summary;
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const a = args(process.argv.slice(2));
  const out = resolve(a.out || join(here, "out", new Date().toISOString().replace(/[:.]/g, "-")));
  const summary = await runBench({ out, sets: a.sets ? a.sets.split(",") : undefined, strict: !process.argv.includes("--report-accuracy-only") });
  for (const mode of Object.keys(summary.modes)) {
    for (const r of summary.modes[mode].results) {
      console.log(`${mode.padEnd(6)} ${r.set.padEnd(12)} ${r.error ? `ERROR ${r.error}` : `${r.score.pass ? "pass" : "FAIL"}  ${r.score.total_measured_sf} SF measured, ${r.score.total_answer_sf} SF reference (${r.straightened.length} ring(s) straightened by the app)  approval:${r.approval.state}  dxf:${r.dxf}B pdf:${r.marked_pdf}B`}`);
    }
  }
  if (summary.accuracy_notes.length) console.log(`\nAgainst the estimator references (reported${summary.strict ? ", gating" : ""}):\n  ${summary.accuracy_notes.join("\n  ")}`);
  console.log(summary.pass ? `\nPASS (${summary.seconds}s) → ${out}/summary.json` : `\nFAIL:\n  ${summary.failures.join("\n  ")}`);
  process.exit(summary.pass ? 0 : 1);
}
