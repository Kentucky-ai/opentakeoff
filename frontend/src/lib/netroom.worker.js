// Net engine worker — owns the built nets (they hold closures, so they never
// cross the thread boundary); the canvas sends geometry once per sheet and
// asks for rooms by point.
import { buildNet, netRoomAt, netRoomAtSealed, netFieldAt, setNetOptions, getNetOptions } from "./netroom.js";

const nets = new Map();
const geoms = new Map();   // what each net was built from: the sealed second try rebuilds it with bridges
self.onmessage = (ev) => {
  const m = ev.data;
  try {
    if (m.type === "build") {
      const t0 = performance.now();
      // WALLS mode builds without finish-transition seals; FINISH/FIELD with
      setNetOptions(m.opts || {});
      const net = buildNet({ segs: m.segs, meta: m.meta, subpaths: m.subpaths }, m.ftPx, m.texts);
      nets.set(m.key, net);
      geoms.set(m.key, { geometry: { segs: m.segs, meta: m.meta, subpaths: m.subpaths }, texts: m.texts, ftPx: m.ftPx, opts: getNetOptions() });
      self.postMessage({ type: "built", key: m.key, req: m.req, ms: Math.round(performance.now() - t0), faces: net.arr.faces.length, starved: !!net.starved });
    } else if (m.type === "room") {
      const net = nets.get(m.key);
      if (!net) { self.postMessage({ type: "room", req: m.req, error: "no net" }); return; }
      let r = m.mode === "field" ? netFieldAt(net, m.x, m.y, m.ftPx) : netRoomAt(net, m.x, m.y, m.ftPx);
      const gm = geoms.get(m.key);
      if (!r && m.mode !== "field" && gm) { setNetOptions(gm.opts); r = netRoomAtSealed(gm.geometry, gm.ftPx, gm.texts, net, m.x, m.y); }
      self.postMessage({ type: "room", req: m.req, room: r ? { ring: r.ring, holes: r.holes, areaPx: r.areaPx, faces: r.faces, starved: !!r.starved, field: !!r.field, sealed_gaps: r.sealed_gaps || 0, sealed_lf: r.sealed_lf || 0 } : null });
    } else if (m.type === "drop") {
      nets.delete(m.key); geoms.delete(m.key);
    }
  } catch (err) {
    self.postMessage({ type: m.type === "build" ? "built" : "room", key: m.key, req: m.req, error: String(err && err.message || err) });
  }
};
