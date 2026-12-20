// lib/capture.js friction signals: undo bursts, quick deletes, tool thrash and the first finished measurement per project.
// Counts and tool names only. Run through Vite (lib/track.js uses import.meta.glob); the calls go to a recording sink.
import assert from "node:assert/strict";
import path from "node:path";
import { fileURLToPath } from "node:url";

const fe = path.join(path.dirname(fileURLToPath(import.meta.url)), "..", "frontend");
const { createServer } = await import(path.join(fe, "node_modules/vite/dist/node/index.js"));
const vite = await createServer({ root: fe, configFile: false, logLevel: "silent", appType: "custom",
  server: { middlewareMode: true, hmr: false }, optimizeDeps: { noDiscovery: true, include: [] } });
try {
  const { createCapture } = await vite.ssrLoadModule("/src/lib/capture.js");
  const make = () => {
    const w = { t: 1_000_000, timers: [], sent: [] };
    const rec = (name, props) => { w.sent.push([name, props]); };
    const c = createCapture({
      now: () => w.t,
      setTimeout: (fn, ms) => w.timers.push([w.t + ms, fn]),
      sink: { track: rec, trackOnce: (k, n, p) => rec(n, p), trackOncePersistent: (k, n, p) => { if (!w.once?.has(k)) { (w.once ||= new Set()).add(k); rec(n, p); } } },
    });
    w.advance = (ms) => { w.t += ms; const due = w.timers.filter(([at]) => at <= w.t); w.timers = w.timers.filter(([at]) => at > w.t); due.forEach(([, fn]) => fn()); };
    w.names = (n) => w.sent.filter(([name]) => name === n);
    return [c, w];
  };

  { // undo burst: 4 undos in 10 s is one event, with the count, once the burst is over; 2 undos are nothing; redo does not count
    const [c, w] = make();
    c.emit("tool_select", { tool: "linear" });
    for (let i = 0; i < 4; i++) { c.emit("undo", { kind: i % 2 ? "vertex_backspace" : "command_undo" }); w.advance(2000); }
    c.emit("undo", { kind: "command_redo" });
    assert.equal(w.names("takeoff_undo_burst").length, 0);
    w.advance(5000);
    assert.deepEqual(w.names("takeoff_undo_burst"), [["takeoff_undo_burst", { tool: "linear", count: 4 }]]);
    c.emit("undo", { kind: "command_undo" }); c.emit("undo", { kind: "command_undo" }); w.advance(11_000);
    assert.equal(w.names("takeoff_undo_burst").length, 1);
  }
  { // quick delete: within 15 s of being drawn, not after; the gid is never sent
    const [c, w] = make();
    c.emit("tool_select", { tool: "area" });
    c.endEpisode("draw", { gid: "g1", vertex_count: 4 });
    c.endEpisode("draw", { gid: "g2", vertex_count: 4 });
    w.advance(10_000); c.emit("shape_delete", { gids: ["g1"] });
    w.advance(10_000); c.emit("shape_delete", { gids: ["g2"] });
    assert.deepEqual(w.names("takeoff_quick_delete"), [["takeoff_quick_delete", { tool: "area" }]]);
    assert.ok(!JSON.stringify(w.sent).includes("g1"));
  }
  { // tool thrash: 5 switches in 20 s with nothing finished; a finished measurement starts the count again
    const [c, w] = make();
    for (const tool of ["area", "linear", "count", "area"]) { c.emit("tool_select", { tool }); w.advance(1000); }
    c.emit("draw_start", { tool: "area" }); c.endEpisode("draw", { gid: "a" });
    for (const tool of ["linear", "count", "area", "linear"]) { c.emit("tool_select", { tool }); w.advance(1000); }
    assert.equal(w.names("takeoff_tool_thrash").length, 0);
    c.emit("tool_select", { tool: "count" });
    assert.deepEqual(w.names("takeoff_tool_thrash"), [["takeoff_tool_thrash", { tool: "count", switches: 5 }]]);
    for (const tool of ["a", "b", "c", "d"]) { c.emit("tool_select", { tool }); w.advance(6000); }   // slow switching: never
    assert.equal(w.names("takeoff_tool_thrash").length, 1);
  }
  { // first finished measurement: once per project, seconds since the project opened
    const [c, w] = make();
    c.setProject("p1", "2026-01-01T00:00:00Z");
    w.advance(42_000);
    c.emit("tool_select", { tool: "count" }); c.endEpisode("draw", { gid: "x" }); c.endEpisode("draw", { gid: "y" });
    c.endEpisode("draw", { gid: "z", cancelled: true });
    assert.deepEqual(w.names("first_measurement_completed"), [["first_measurement_completed", { tool: "count", seconds_since_project_open: 42 }]]);
  }
  { // never throws into the canvas, whatever it is given
    const c = createCapture({ sink: { track: () => { throw new Error("down"); } } });
    assert.doesNotThrow(() => { c.emit("undo", null); c.emit("shape_delete", { gids: null }); c.emit("tool_select", { tool: "area" }); c.endEpisode("draw", null); });
  }
  {
    const [c, w] = make();
    const start = () => c.emit("draw_start", {tool: "area", sheet: "private"});
    start();
    c.noteVertex({angle_px: 20});
    c.endEpisode("draw", {cancelled:true});
    start();
    c.noteVertex({angle_px: 18});
    c.abortEpisode("draw");
    assert.equal(w.names("canvas_draw_completed").length, 0);
    start();
    c.noteVertex({angle_px: 3, secret: "private"});
    c.noteVertex({angle_px: 20, forced: true});
    c.noteVertex({limited: true});
    c.noteVertex({snap_dist_px: 0});
    c.endEpisode("draw", {vertex_count: 4, gid: "private", area_sf: 8492, verts_norm: [[1,2]]});
    assert.deepEqual(w.names("canvas_draw_completed"), [["canvas_draw_completed", {
      tool:"area", corners:"2-5", guided:"1", forced:"1", limited:"1", vector_snaps:"1", max_auto_px:"1_to_4"
    }]]);
    assert.ok(!JSON.stringify(w.sent).includes("private"));
    c.emit("draw_start", {tool: "rect"});
    c.endEpisode("draw", {vertex_count:4});
    assert.equal(w.names("canvas_draw_completed")[1][1].max_auto_px, "none");
  }
} finally {
  await vite.close();
}
console.log("capture behaviour: ok");
