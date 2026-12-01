// Right-docked WALL ELEVATIONS panel: every tiled wall on the job as a developed elevation (the
// shared wall model, lib/wallModel.js), its trim profiles with LF / sticks / corner pieces, and
// what the documents leave open. Edits here are the estimator's: an opening, a niche, a bench, a
// curb, the top of the tile, an end, a face flip (shape.wall, one undo entry each), and a profile
// pick per edge kind (condition.wall_profiles) — the answer a Decision would carry.
import { useMemo, useState } from "react";
import { wallElevationSvg, wallElevationSheetHtml, PROFILE_COLORS } from "../lib/wallElevationSvg.js";
import { EDGE_KINDS, PICKABLE_FAMILIES, familyLabel, STICK_LABEL } from "../lib/wallProfiles.js";
import { faceToRunU } from "../lib/wallModel.js";
import { dimLabel, parseLenInput } from "../../../lib/units.js";
import { isLayoutOn } from "../tile/tileJob.js";
import { surroundParts } from "../lib/showerParts.js";
import { tx, appLocale } from "../../../i18n/index.js";
import { Tx } from "../../../i18n/Tx.jsx";

const n1 = (v) => (Math.round((Number(v) || 0) * 10) / 10).toLocaleString(appLocale());
const btn = (on) => ({ height: 26, padding: "0 9px", border: `1px solid ${on ? "var(--cobalt)" : "var(--ink-faint)"}`, background: on ? "var(--cobalt)" : "transparent", color: on ? "#fff" : "var(--ink)", cursor: "pointer", fontSize: 11.5 });
const inp = { width: 64, height: 24, fontSize: 11.5, fontFamily: "var(--f-mono,monospace)", border: "1px solid var(--ink-faint)", padding: "0 4px", background: "var(--paper-bright)", color: "var(--ink)" };
const sel = { height: 24, fontSize: 11.5, border: "1px solid var(--ink-faint)", background: "var(--paper-bright)", color: "var(--ink)" };
const mono = { fontFamily: "var(--f-mono,monospace)" };
let _uid = 0;
const uid = (p) => `${p}-${Date.now().toString(36)}${(_uid++).toString(36)}`;

// the add-a-feature form: every field a feet-inches string
const FORMS = {
  opening: { label: tx("Opening"), fields: [["at", "from face start", "0"], ["width", "width", "3'"], ["sill", "sill", "0"], ["head", "head", "7'"]], kinds: ["door", "window", "opening"] },
  niche: { label: tx("Niche"), fields: [["at", "from face start", "1'"], ["sill", "bottom", "4'"], ["width", "width", "1'"], ["height", "height", "2'"], ["depth", "depth", "3.5\""]] },
  bench: { label: tx("Bench"), fields: [["at", "from face start", "0"], ["width", "length", "4'"], ["depth", "depth", "1'4\""], ["height", "height", "1'6\""]] },
  curb: { label: tx("Curb"), fields: [["length", "length (blank = the opening)", ""], ["height", "height", "4\""], ["depth", "width", "4.5\""]] },
};
const ft = (s) => {
  const t = String(s ?? "").trim();
  if (!t) return NaN;
  if (/^\d+(?:\.\d+)?\s*(?:"|″|in)$/i.test(t)) return parseFloat(t) / 12;
  return parseLenInput(t);
};

export default function WallElevationPanel({ model, conditions, projectName, membraneByCond, tilesByWall = {}, onClose, onPatchWall, onPatchCondition, onFocusRun, onBuildSurround, onStackEdit, mentions = [] }) {
  const cById = useMemo(() => Object.fromEntries((conditions || []).map((c) => [c.id, c])), [conditions]);
  const tagOf = (id) => cById[id]?.finish_tag || id;
  const condColor = (id) => cById[id]?.color || "#8a8f98";
  const walls = useMemo(() => model?.walls || [], [model?.walls]);
  // every tub / shower surround on the job: the Schluter parts list (lib/showerParts.js)
  const parts = useMemo(() => (model ? surroundParts({ model, conditions, mentions }) : null), [model, conditions, mentions]);
  const [wi, setWi] = useState(0);
  const [faceIdx, setFaceIdx] = useState(0);
  const [form, setForm] = useState(null);         // { type, kind, values }
  const [err, setErr] = useState("");
  const w = walls[Math.min(wi, walls.length - 1)] || null;
  const face = w ? w.faces[Math.min(faceIdx, w.faces.length - 1)] : null;
  const wTiles = w ? tilesByWall[w.id] || [] : [];
  const stackWalls = useMemo(() => (w?.stack ? walls.filter((x) => w.stack.walls.includes(x.id)) : null), [w, walls]);
  const svg = useMemo(() => (w ? wallElevationSvg(w, { maxWidthPx: 600, tagOf, condColor, tiles: wTiles.filter((t) => t.part === "field"), stackWalls, stackTiles: tilesByWall }) : ""), [w, cById, wTiles, stackWalls, tilesByWall]); // eslint-disable-line react-hooks/exhaustive-deps
  const [split, setSplit] = useState({});        // runId → the split height being typed
  const [addTag, setAddTag] = useState("");      // the finish of a band added on top
  // the bands on this wall line, bottom-up: the stack's, else this wall's own runs (a stack of one)
  const bands = w ? (w.stack?.bands || [...new Set(w.faces.map((f) => f.run))].map((r) => ({ wallId: w.id, wallName: w.name, runId: r.id, condId: r.condId, tag: tagOf(r.condId),
    fromFt: Math.round((r.baseAff || 0) * 100) / 100, toFt: Math.round(((r.baseAff || 0) + r.heightFt) * 100) / 100, heightFt: r.heightFt, sf: Math.round(r.areaSf * 100) / 100 }))) : [];

  const runWall = (shapeId) => {
    for (const wl of walls) for (const f of wl.faces) if (f.run.id === shapeId) return { ...(f.run.wall || {}) };
    return {};
  };
  const patch = (shapeId, fn) => { const cur = runWall(shapeId); const next = fn(cur); onPatchWall(shapeId, Object.keys(next).length ? next : null); };

  const submit = () => {
    if (!form || !face) return;
    const v = Object.fromEntries(Object.entries(form.values).map(([k, s]) => [k, ft(s)]));
    const need = FORMS[form.type].fields.map(([k]) => k).filter((k) => !(form.type === "curb" && k === "length"));
    const bad = need.find((k) => !(v[k] >= 0) || Number.isNaN(v[k]));
    if (bad) { setErr(tx("{{bad}}: type feet-inches (3'6\") or inches (3.5\")", { bad })); return; }
    setErr("");
    if (form.type === "curb") {
      patch(face.run.id, (b) => ({ ...b, curbs: [...(b.curbs || []), { id: uid("curb"), ...(v.length > 0 ? { length_ft: v.length } : {}), height_ft: v.height, depth_ft: v.depth }] }));
    } else {
      const width = v.width || 0;
      const { shapeId, u_ft } = faceToRunU(face, v.at || 0, width);
      const item = form.type === "opening" ? { id: uid("op"), kind: form.kind || "door", u_ft, width_ft: width, sill_ft: v.sill, head_ft: v.head }
        : form.type === "niche" ? { id: uid("niche"), u_ft, sill_ft: v.sill, width_ft: width, height_ft: v.height, depth_ft: v.depth }
          : { id: uid("bench"), u_ft, width_ft: width, depth_ft: v.depth, height_ft: v.height };
      const key = form.type === "opening" ? "openings" : form.type === "niche" ? "niches" : "benches";
      patch(shapeId, (b) => ({ ...b, [key]: [...(b[key] || []), item] }));
    }
    setForm(null);
  };
  const removeFeature = (shapeId, key, id) => patch(shapeId, (b) => {
    const list = (b[key] || []).filter((x) => x.id !== id);
    const next = { ...b, [key]: list };
    if (!list.length) delete next[key];
    return next;
  });
  const setRunKey = (shapeId, key, value) => patch(shapeId, (b) => { const next = { ...b }; if (value == null || value === "") delete next[key]; else next[key] = value; return next; });
  const setEnd = (which, value) => {
    // the chain end → its run and which of the run's own ends it is
    const seg = which === "start" ? w.faces[0].segs[0] : w.faces[w.faces.length - 1].segs.slice(-1)[0];
    const forward = seg.runU1 >= seg.runU0;
    const idx = which === "start" ? (forward ? 0 : 1) : (forward ? 1 : 0);
    patch(seg.run.id, (b) => { const ends = Array.isArray(b.ends) ? b.ends.slice() : [null, null]; ends[idx] = value || null; const next = { ...b, ends }; if (!ends.some(Boolean)) delete next.ends; return next; });
  };
  const pickProfile = (condIds, kind, fam) => {
    for (const cid of condIds) {
      const c = cById[cid]; if (!c) continue;
      const cur = { ...(c.wall_profiles || {}) };
      if (fam) cur[kind] = fam; else delete cur[kind];
      onPatchCondition(cid, { wall_profiles: Object.keys(cur).length ? cur : undefined });
    }
  };
  const pickTop = (condIds, top) => { for (const cid of condIds) onPatchCondition(cid, { wall_top: top || undefined }); };
  const print = () => {
    const html = wallElevationSheetHtml(model, { project: projectName || "", tagOf, condColor, tilesByWall });
    const url = URL.createObjectURL(new Blob([html], { type: "text/html" }));
    const win = window.open(url, "_blank");
    if (win) win.addEventListener("load", () => setTimeout(() => win.print(), 300));
  };

  const features = face ? [
    ...(face.openings || []).filter((o) => !o.inferred).map((o) => ({ key: "openings", id: o.id, text: `${o.kind} ${dimLabel(o.u1 - o.u0)} × ${dimLabel(o.head - o.sill)}${o.sill > 0 ? ` @ ${dimLabel(o.sill)}` : ""}` })),
    ...(face.openings || []).filter((o) => o.inferred).map((o) => ({ key: null, id: o.id, text: tx("{{kind}} {{dimLabel}} × {{dimLabel2}} — read from the header run", { kind: o.kind, dimLabel: dimLabel(o.u1 - o.u0), dimLabel2: dimLabel(o.head - o.sill) }) })),
    ...(face.niches || []).map((x) => ({ key: "niches", id: x.id, text: tx("niche {{dimLabel}} × {{dimLabel2}} × {{dimLabel3}} @ {{dimLabel4}}", { dimLabel: dimLabel(x.w || 0), dimLabel2: dimLabel(x.h || 0), dimLabel3: dimLabel(x.d || 0), dimLabel4: dimLabel(x.sill || 0) }) })),
    ...(face.benches || []).map((x) => ({ key: "benches", id: x.id, text: tx("bench {{dimLabel}} × {{dimLabel2}} × {{dimLabel3}} (ends {{endL}}/{{endR}})", { dimLabel: dimLabel(x.w || 0), dimLabel2: dimLabel(x.d || 0), dimLabel3: dimLabel(x.h || 0), endL: x.endL, endR: x.endR }) })),
    ...(w.curbs || []).filter((c) => c.run?.id === face.run.id).map((c) => ({ key: "curbs", id: c.id, text: tx("curb {{dimLabel}} × {{dimLabel2}} × {{dimLabel3}} — {{n1}} SF", { dimLabel: dimLabel(c.lengthFt), dimLabel2: dimLabel(c.heightFt), dimLabel3: dimLabel(c.depthFt), n1: n1(c.sf) }) })),
  ] : [];

  return (
    <div data-wall-panel style={{ position: "fixed", top: 0, right: 0, bottom: 0, width: 660, maxWidth: "96vw", zIndex: 400, background: "var(--paper-bright)", borderLeft: "1px solid var(--ink-faint)", boxShadow: "-6px 0 28px rgba(0,0,0,.20)", display: "flex", flexDirection: "column" }}>
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", padding: "12px 14px", borderBottom: "1px solid var(--ink-faint)", flexShrink: 0 }}>
        <div>
          <div className="t-label">{tx("Wall elevations")}</div>
          <div style={{ ...mono, fontSize: 10.5, color: "var(--ink-muted)" }}>{walls.length} {" "}<Tx k={"wall<0/> · tiled <1/> SF · trim"} c={[walls.length === 1 ? "" : "s", n1(model?.totals?.tiledSf)]} />{" "} {n1(model?.totals?.trimLf)} LF</div>
        </div>
        <div style={{ display: "flex", gap: 8 }}>
          <button name="wall-print" onClick={print} disabled={!walls.length} title={tx("Printable installer sheet — one page per wall + the profile table (Save as PDF from the print dialog)")} style={btn(false)}>{tx("Print")}</button>
          <button onClick={onClose} title={tx("Close")} style={{ ...btn(false), width: 28, padding: 0 }}>✕</button>
        </div>
      </div>
      <div style={{ flex: 1, overflowY: "auto", padding: 12 }}>
        {model?.unsized?.length > 0 && <p style={{ color: "var(--c-warning,#9a5b00)", fontSize: 11.5, margin: "0 0 8px" }}><Tx k={"⚑ waiting on <0/> sheet<1/> (no scale or page size yet) — <2/>: those runs are left out, not guessed."} c={[model.unsized.length, model.unsized.length === 1 ? "" : "s", model.unsized.join(", ")]} /></p>}
        {!walls.length && <p style={{ color: "var(--ink-soft)", fontSize: 13 }}>{tx("No wall runs yet — trace a Surface run (a wall × a height) under a wall-tile condition. Runs whose ends meet are read as one wall; a floor on the sheet says which side is the room.")}</p>}

        {/* profiles */}
        {model?.profiles?.length > 0 && (
          <div data-wall-profiles style={{ border: "1px solid var(--ink-faint)", background: "var(--paper-cream)", padding: 8, marginBottom: 10 }}>
            <div style={{ fontWeight: 700, fontSize: 12.5, marginBottom: 4 }}><Tx k={"Trim profiles <0>· sticks of <1/>, cut plan</0>"} c={[<span style={{ fontWeight: 400, color: "var(--ink-muted)", fontSize: 11 }} />, STICK_LABEL]} /></div>
            <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 11.5, ...mono }}>
              <thead><tr style={{ color: "var(--ink-muted)", textAlign: "right" }}><th style={{ textAlign: "left" }}>{tx("profile")}</th><th>LF</th><th>{tx("pcs")}</th><th>{tx("sticks")}</th><th>{tx("corner / end pieces")}</th><th style={{ textAlign: "left", paddingLeft: 6 }}>{tx("from")}</th></tr></thead>
              <tbody>{model.profiles.map((p) => (
                <tr key={p.family} style={{ textAlign: "right", borderTop: "1px solid var(--ink-faint)" }}>
                  <td style={{ textAlign: "left" }}><span style={{ display: "inline-block", width: 14, height: 4, background: PROFILE_COLORS[p.family] || "#c2410c", marginRight: 6, verticalAlign: "middle" }} />{p.label}</td>
                  <td><b>{n1(p.lf)}</b></td><td>{p.pieces}</td>
                  <td title={p.sticks != null ? tx("ceil(LF ÷ stick) = {{naiveSticks}}; drop {{dropLf}} LF{{v1}}", { naiveSticks: p.naiveSticks, dropLf: p.dropLf, v1: p.spliced ? tx("; {{spliced}} splice{{v1}}", { spliced: p.spliced, v1: p.spliced === 1 ? "" : "s" }) : "" }) : tx("not bought in sticks")}><b>{p.sticks ?? "—"}</b></td>
                  <td style={{ fontSize: 10.5 }}>{Object.entries(p.pieceCounts).map(([k, v]) => `${v} × ${k.replace(/ \(.*\)/, "")}`).join("; ") || (p.fieldJoints ? `${p.fieldJoints} field-mitred` : "—")}</td>
                  <td style={{ textAlign: "left", paddingLeft: 6, color: p.carried ? "var(--c-warning,#9a5b00)" : "var(--ink-muted)" }}>{p.carried ? tx("carried ⚑") : p.sources.join("/")}</td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        )}

        {/* what the documents leave open */}
        {model?.decisions?.length > 0 && (
          <details data-wall-decisions open={model.decisions.length <= 3} style={{ border: "1px solid #d4a64a", background: "rgba(212,166,74,.10)", color: "var(--ink)", padding: 8, marginBottom: 10, fontSize: 11.5 }}>
            <summary style={{ fontWeight: 700, marginBottom: 4, cursor: "pointer" }}><Tx k={"Needs a decision (<0/>) <1>· option A is carried until you pick</1>"} c={[model.decisions.length, <span style={{ fontWeight: 400, color: "var(--ink-muted)" }} />]} /></summary>
            {model.decisions.map((d) => (
              <div key={d.id} data-wall-decision={d.edge_kind} style={{ borderTop: "1px solid rgba(212,166,74,.45)", padding: "5px 0" }}>
                <div style={{ fontWeight: 600 }}>{d.body.title}</div>
                <div style={{ color: "var(--ink-muted)", fontSize: 11 }}>{d.body.context}</div>
                <div style={{ marginTop: 3 }}>
                  {d.edge_kind === "top"
                    ? <select aria-label={tx("top of tile")} style={sel} value={cById[d.conditions[0]]?.wall_top || ""} onChange={(e) => pickTop(d.conditions, e.target.value)}>
                      <option value="">{tx("A · exposed (carried)")}</option><option value="exposed">{tx("exposed — trim it")}</option><option value="ceiling">{tx("meets the ceiling — no trim")}</option>
                    </select>
                    : <select aria-label={tx("profile")} style={sel} value={cById[d.conditions[0]]?.wall_profiles?.[d.edge_kind] || ""} onChange={(e) => pickProfile(d.conditions, d.edge_kind, e.target.value)}>
                      <option value="">{`A · ${d.body.options[0].label} (carried)`}</option>
                      {PICKABLE_FAMILIES.map((f) => <option key={f} value={f}>{familyLabel(f)}</option>)}
                    </select>}
                  {d.body.options.some((o) => o.citations.length) && <span style={{ marginLeft: 6, color: "var(--ink-muted)", fontSize: 10.5 }}>{d.body.options.filter((o) => o.citations.length).map((o) => `${o.key}: ${o.citations.map((c) => c.ref).join("; ")}`).join(" · ")}</span>}
                </div>
              </div>
            ))}
          </details>
        )}

        {parts?.surrounds?.length > 0 && (
          <details data-wall-surround-parts style={{ border: "1px solid var(--ink-faint)", background: "var(--paper-cream)", padding: 8, marginBottom: 10, fontSize: 11.5 }}>
            <summary style={{ fontWeight: 700, cursor: "pointer" }}><Tx k={"Surround parts — <0/> surround<1/> · <2/> SF tile"} c={[parts.totals.surrounds, parts.totals.surrounds === 1 ? "" : "s", n1(parts.totals.tiledSf)]} />{parts.totals.bandLf > 0 ? " " + tx("· band {{n1}} LF", { n1: n1(parts.totals.bandLf) }) : ""}{parts.totals.liquidGal ? " " + tx("· liquid membrane {{n1}} gal", { n1: n1(parts.totals.liquidGal) }) : ""}{parts.decisions.length ? " " + tx("· {{length}} decision{{v1}} ⚑", { length: parts.decisions.length, v1: parts.decisions.length === 1 ? "" : "s" }) : ""}</summary>
            <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 11, ...mono, marginTop: 4 }}>
              <tbody>{parts.order.map((l, i) => (
                <tr key={i} style={{ borderTop: "1px solid var(--ink-faint)" }} title={l.need || l.note || ""}>
                  <td>{l.group}</td><td>{l.code || <span style={{ fontFamily: "inherit" }}>{l.desc}</span>}</td><td style={{ textAlign: "right" }}><b>{l.qty}</b></td><td>{l.unit}</td>
                  <td style={{ color: l.carried ? "var(--c-warning,#9a5b00)" : "var(--ink-muted)" }}>{l.source === "project" ? tx("the bid's rows") : l.source}{l.carried ? " ⚑" : ""}</td>
                </tr>
              ))}</tbody>
            </table>
            {/* where the waterproofing came from (the parts follow what the bid carries) */}
            {[...new Set(parts.surrounds.flatMap((x) => (x.systemCites || []).map((c) => c.ref || c.text)).filter(Boolean))].slice(0, 2).map((t) => <div key={t} data-surround-system-cite style={{ marginTop: 3, color: "var(--ink-muted)" }}>{tx("waterproofing ←")}{" "}{t}</div>)}
            {parts.order.filter((l) => l.need && l.unit === "gal").map((l, i) => <div key={`g${i}`} style={{ marginTop: 3, color: "var(--ink-muted)", fontSize: 10.5 }}>{l.desc}: {l.need}</div>)}
            {parts.decisions.map((d) => <div key={d.id} style={{ marginTop: 4, color: "var(--ink-muted)" }}>⚑ {d.body.title}{" "}{tx("— carried")}{" "}{d.body.options[0].label}</div>)}
          </details>
        )}

        {walls.length > 0 && (
          <div style={{ display: "flex", flexWrap: "wrap", gap: 4, marginBottom: 8 }}>
            {walls.map((x, i) => (
              <button key={x.id} data-wall-tab={x.name} onClick={() => { setWi(i); setFaceIdx(0); setForm(null); }} title={`${x.label || x.id} · ${x.sheet_id}`} style={btn(i === wi)}>
                {x.name}{x.pending ? " ·p" : ""}{x.warnings.length ? " ⚑" : ""}
              </button>
            ))}
          </div>
        )}

        {w && (
          <div style={{ border: "1px solid var(--ink-faint)", padding: 8 }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", gap: 8 }}>
              <div style={{ fontWeight: 700, fontSize: 13 }}>{w.name} {w.label ? `— ${w.label}` : ""}</div>
              <div style={{ display: "flex", gap: 6 }}>
                {onBuildSurround && <button name="wall-build-surround" onClick={() => onBuildSurround((face || w.faces[0]).run.id)} style={btn(!!w.surround)} title={tx("Open this run in the shower / tub surround builder (fixture, returns, datums, niches, benches, curb, trim and membrane parts)")}>{w.surround ? tx("Edit surround") : tx("Shower / tub builder")}</button>}
                {onFocusRun && <button onClick={() => onFocusRun(w.sheet_id, w.runIds)} style={btn(false)} title={tx("Show this wall's runs on the plan")}>{tx("on the plan")}</button>}
              </div>
            </div>
            <div style={{ ...mono, fontSize: 10.5, color: "var(--ink-muted)", margin: "2px 0 6px" }}>{w.sheet_id} · {n1(w.lengthFt)} {" "}<Tx k={"LF · measured <0/> SF · tiled"} c={[n1(w.measuredSf)]} />{" "} {n1(w.faces.reduce((m, f) => m + f.tiledSf, 0))} SF{w.bandLf ? " " + tx("· band {{n1}} LF", { n1: n1(w.bandLf) }) : ""}</div>
            <div data-wall-svg style={{ overflowX: "auto", border: "1px solid var(--ink-faint)", background: "#fafbfb" }} dangerouslySetInnerHTML={{ __html: svg }} />
            {w.warnings.map((x, i) => <div key={i} style={{ color: "var(--c-warning,#9a5b00)", fontSize: 11, marginTop: 4 }}>⚑ {x.message}</div>)}
            {wTiles.length > 0 && (
              <div data-wall-tiles style={{ ...mono, fontSize: 10.5, marginTop: 4, color: "var(--ink)" }}>
                <Tx k={"tile laid: <0/><1> (full = light, cut = amber, cut at a corner = orange)</1>"} c={[wTiles.map((t) => tx("{{v1}} {{full}} full · {{cut}} cut · {{corner}} corner → {{v2}} tiles{{v3}}", { v1: t.part === "field" ? "field" : t.part, full: t.counts.full, cut: t.counts.cut, corner: t.counts.corner, v2: t.whole ?? t.counts.safe, v3: t.copies > 1 ? ` ×${t.copies}` : "" })).join(" · "), <span style={{ color: "var(--ink-muted)" }} />]} />
              </div>
            )}
            {w.faces.some((f) => f.membrane.length) && (
              <div style={{ fontSize: 11, marginTop: 4, color: "#1d4ed8" }}>
                {tx("membrane (hatched):")}{" "}{[...new Set(w.faces.flatMap((f) => f.membrane))].join(", ")}
                {Object.values(membraneByCond || {}).length > 0 && [...new Set(w.faces.map((f) => f.run.condId))].map((cid) => Object.values(membraneByCond?.[cid] || {}).map((pl, i) => <div key={`${cid}${i}`} style={{ ...mono, color: "var(--ink-muted)" }}>{tagOf(cid)}: {pl.summary}</div>))}
              </div>
            )}

            {/* WALL STACK: the bands on this wall line, each its own finish from / to AFF */}
            {onStackEdit && bands.length > 0 && (
              <div data-wall-stack style={{ marginTop: 8, border: "1px solid var(--ink-faint)", padding: 6, fontSize: 11.5 }}>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline" }}>
                  <span style={{ fontWeight: 700 }}>{tx("Wall stack")}{w.stack ? " " + tx("· {{length}} bands", { length: bands.length }) : ""}</span>
                  <span style={{ color: "var(--ink-muted)", fontSize: 10.5 }}>{tx("each band: its finish, from → to AFF. A start height never moves SF; a new end does.")}</span>
                </div>
                <table style={{ width: "100%", borderCollapse: "collapse", ...mono, fontSize: 11, marginTop: 4 }}>
                  <thead><tr style={{ color: "var(--ink-muted)", textAlign: "right" }}><th style={{ textAlign: "left" }}>{tx("band")}</th><th style={{ textAlign: "left" }}>{tx("finish")}</th><th>{tx("from AFF")}</th><th>{tx("to AFF")}</th><th>SF</th><th /></tr></thead>
                  <tbody>{bands.slice().reverse().map((b) => (
                    <tr key={b.runId} data-stack-row={b.tag} style={{ textAlign: "right", borderTop: "1px solid var(--ink-faint)", background: b.wallId === w.id ? "rgba(37,99,235,.08)" : "transparent" }}>
                      <td style={{ textAlign: "left" }}>{b.wallName}</td>
                      <td style={{ textAlign: "left" }}>{b.tag}</td>
                      <td><input aria-label={`${b.tag} from`} name="stack-from" style={{ ...inp, width: 58 }} key={`f${b.runId}${b.fromFt}`} defaultValue={dimLabel(b.fromFt)}
                        onBlur={(e) => { const v = ft(e.target.value); if (v >= 0 && Math.abs(v - b.fromFt) > 1e-3) onStackEdit({ type: "set", runId: b.runId, fromFt: v, toFt: v + (b.toFt - b.fromFt) }); }}
                        onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); }} title={tx("Move the band: its height (and SF) stays")} /></td>
                      <td><input aria-label={`${b.tag} to`} name="stack-to" style={{ ...inp, width: 58 }} key={`t${b.runId}${b.toFt}`} defaultValue={dimLabel(b.toFt)}
                        onBlur={(e) => { const v = ft(e.target.value); if (v > b.fromFt && Math.abs(v - b.toFt) > 1e-3) onStackEdit({ type: "set", runId: b.runId, fromFt: b.fromFt, toFt: v }); }}
                        onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); }} title={tx("Where the band ends: its height (and SF) follows")} /></td>
                      <td>{n1(b.sf)}</td>
                      <td style={{ whiteSpace: "nowrap" }}>
                        <input aria-label={tx("{{tag}} split at", { tag: b.tag })} name="stack-split-at" placeholder={tx("split at")} style={{ ...inp, width: 56 }} value={split[b.runId] ?? ""} onChange={(e) => setSplit((m) => ({ ...m, [b.runId]: e.target.value }))}
                          onKeyDown={(e) => { if (e.key === "Enter") { const v = ft(split[b.runId]); if (v > 0) { onStackEdit({ type: "split", runId: b.runId, atFt: v }); setSplit((m) => ({ ...m, [b.runId]: "" })); } } }} title={tx("Split this band into two at a height (AFF) — the same total SF; then move the upper one")} />
                        <button name="stack-split" onClick={() => { const v = ft(split[b.runId]); if (v > 0) { onStackEdit({ type: "split", runId: b.runId, atFt: v }); setSplit((m) => ({ ...m, [b.runId]: "" })); } }} style={{ ...btn(false), height: 22, marginLeft: 2 }}>{tx("split")}</button>
                      </td>
                    </tr>
                  ))}</tbody>
                </table>
                <div style={{ display: "flex", gap: 6, alignItems: "center", marginTop: 5 }}>
                  <span>{tx("+ band on top")}</span>
                  <select aria-label={tx("finish of the new band")} name="stack-add-finish" style={sel} value={addTag} onChange={(e) => setAddTag(e.target.value)}>
                    <option value="">{tagOf(bands[bands.length - 1].condId)}{" "}{tx("(same finish)")}</option>
                    {(conditions || []).filter((c) => c.finish_tag && c.id !== bands[bands.length - 1].condId && (c.labor_class === "wall" || c.labor_class === "wall_tile" || /ceramic|porcelain|stone|tile|mosaic|glass/.test(c.flooring_type || ""))).map((c) => <option key={c.id} value={c.id}>{c.finish_tag}</option>)}
                  </select>
                  <button name="stack-add" onClick={() => { const top = bands[bands.length - 1]; onStackEdit({ type: "copy", runId: top.runId, fromFt: top.toFt, heightFt: 0.5, condId: addTag || undefined }); }} style={btn(false)} title={tx("Add a 6\" band on top of this wall line (the run copied under that finish) — then set its from / to")}>{tx("add 6\"")}</button>
                </div>
              </div>
            )}

            {/* the wall's own settings */}
            <div style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center", marginTop: 8, fontSize: 11.5 }}>
              {!w.closed && ["start", "end"].map((which) => (
                <label key={which}>{which}{" "}{tx("end")}{" "}
                  <select aria-label={`${which} end`} style={sel} value={w.ends[which]} onChange={(e) => setEnd(which, e.target.value)}>
                    <option value="exposed">{tx("exposed (trim)")}</option><option value="jamb">{tx("door jamb (frame)")}</option><option value="butt">{tx("butts a wall")}</option>
                  </select>
                </label>
              ))}
              {w.joints.some((j) => j.kind !== "flat") && w.faces.some((f) => isLayoutOn(cById[f.run.condId])) && (() => {
                // the run's own tile-corner option overrides its condition's (lib/tile/tileJob.js)
                const runs = [...new Set(w.faces.map((f) => f.run))];
                const vals = [...new Set(runs.map((r) => r.wall?.tile_corners || ""))];
                const cur = vals.length === 1 ? vals[0] : "mixed";
                const condMode = cById[w.faces[0].run.condId]?.tile_setup?.wall_corner_mode === "reset" ? "each wall on its own" : "wrap";
                return (
                  <label title={tx("Tile layout at this wall's corners: the condition's option, or this wall's own. The ⊞ Tile layout panel shows both wastes.")}>{tx("tile corners")}{" "}
                    <select aria-label={tx("tile corners")} name="wall-tile-corners" style={sel} value={cur} onChange={(e) => { for (const r of runs) setRunKey(r.id, "tile_corners", e.target.value || null); }}>
                      {cur === "mixed" && <option value="mixed" disabled>{tx("mixed runs")}</option>}
                      <option value="">{tx("the condition's (")}{condMode})</option><option value="wrap">{tx("wrap the pattern around corners")}</option><option value="reset">{tx("lay each wall on its own")}</option>
                    </select>
                  </label>
                );
              })()}
              <label title={tx("Every corner flips inside ↔ outside — use when the elevation's IN/OUT labels are backwards")}>
                <input type="checkbox" checked={w.faces.some((f) => f.run.wall?.flip_face)} onChange={(e) => setRunKey(w.faces[0].run.id, "flip_face", e.target.checked || null)} />{" "}{tx("flip corners")}
              </label>
            </div>

            {/* faces */}
            <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 11.5, ...mono, marginTop: 8 }}>
              <thead><tr style={{ color: "var(--ink-muted)", textAlign: "right" }}><th style={{ textAlign: "left" }}>{tx("face")}</th><th style={{ textAlign: "left" }}>{tx("finish")}</th><th>{tx("W × H")}</th><th>{tx("top")}</th><th>{tx("bottom")}</th><th>{tx("tiled SF")}</th></tr></thead>
              <tbody>{w.faces.map((f, i) => (
                <tr key={f.id} onClick={() => { setFaceIdx(i); setForm(null); }} style={{ textAlign: "right", cursor: "pointer", borderTop: "1px solid var(--ink-faint)", background: i === faceIdx ? "rgba(37,99,235,.08)" : "transparent" }}>
                  <td style={{ textAlign: "left" }}>{tx("F")}{i + 1}{f.header ? " hdr" : ""}</td>
                  <td style={{ textAlign: "left" }}>{tagOf(f.run.condId)}{f.copies > 1 ? ` ×${f.copies}` : ""}</td>
                  <td>{dimLabel(f.len)} × {dimLabel(f.h)}</td>
                  <td onClick={(e) => e.stopPropagation()}>
                    <select aria-label={tx("F{{v1}} top", { v1: i + 1 })} style={sel} value={f.run.wall?.top || ""} onChange={(e) => setRunKey(f.run.id, "top", e.target.value || null)}>
                      <option value="">{f.topFrom === "unknown" ? tx("exposed?") : `${f.top} (${f.topFrom})`}</option><option value="exposed">{tx("exposed")}</option><option value="ceiling">{tx("ceiling")}</option>
                    </select>
                  </td>
                  <td onClick={(e) => e.stopPropagation()}>
                    <select aria-label={tx("F{{v1}} bottom", { v1: i + 1 })} style={sel} value={f.run.wall?.bottom || ""} onChange={(e) => setRunKey(f.run.id, "bottom", e.target.value || null)}>
                      <option value="">{f.bottom}</option><option value="floor">{tx("floor")}</option><option value="tub">{tx("tub")}</option><option value="none">{tx("none")}</option>
                    </select>
                  </td>
                  <td><b>{n1(f.tiledSf)}</b></td>
                </tr>
              ))}</tbody>
            </table>

            {/* features on the selected face */}
            {face && (
              <div style={{ marginTop: 8, fontSize: 11.5 }}>
                <div style={{ display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap" }}>
                  <span style={{ fontWeight: 700 }}>{tx("F")}{faceIdx + 1}</span>
                  {Object.entries(FORMS).map(([k, def]) => (
                    <button key={k} name={`wall-add-${k}`} disabled={face.header && k !== "curb"} onClick={() => setForm({ type: k, kind: def.kinds?.[0], values: Object.fromEntries(def.fields.map(([f, , d]) => [f, d])) })} style={btn(form?.type === k)}>+ {def.label}</button>
                  ))}
                </div>
                {form && (
                  <div data-wall-form={form.type} style={{ display: "flex", flexWrap: "wrap", gap: 6, alignItems: "flex-end", marginTop: 6, padding: 6, border: "1px dashed var(--ink-faint)" }}>
                    {FORMS[form.type].kinds && (
                      <label style={{ display: "flex", flexDirection: "column", fontSize: 10.5 }}>{tx("kind")}
                        <select style={sel} value={form.kind} onChange={(e) => setForm({ ...form, kind: e.target.value })}>{FORMS[form.type].kinds.map((k) => <option key={k}>{k}</option>)}</select>
                      </label>
                    )}
                    {FORMS[form.type].fields.map(([k, lab]) => (
                      <label key={k} style={{ display: "flex", flexDirection: "column", fontSize: 10.5 }}>{lab}
                        <input name={`wall-${form.type}-${k}`} style={inp} value={form.values[k]} onChange={(e) => setForm({ ...form, values: { ...form.values, [k]: e.target.value } })} onKeyDown={(e) => { if (e.key === "Enter") submit(); }} />
                      </label>
                    ))}
                    <button name="wall-add-ok" onClick={submit} style={btn(true)}>{tx("Add")}</button>
                    <button onClick={() => { setForm(null); setErr(""); }} style={btn(false)}>{tx("Cancel")}</button>
                    {err && <div style={{ color: "#b03a26", width: "100%" }}>{err}</div>}
                  </div>
                )}
                {features.map((x) => (
                  <div key={x.id} style={{ display: "flex", justifyContent: "space-between", borderBottom: "1px solid var(--ink-faint)", padding: "3px 0", ...mono }}>
                    <span>{x.text}</span>
                    {x.key ? <button onClick={() => removeFeature(face.run.id, x.key, x.id)} style={{ ...btn(false), height: 20 }}>{tx("remove")}</button>
                      : <select aria-label={tx("inferred opening kind")} style={sel} value={face.run.wall?.opening_kind || "door"} onChange={(e) => setRunKey(face.run.id, "opening_kind", e.target.value === "door" ? null : e.target.value)}>
                        <option value="door">{tx("door")}</option><option value="window">{tx("window")}</option><option value="opening">{tx("opening")}</option></select>}
                  </div>
                ))}
              </div>
            )}

            {/* edges on this wall */}
            <details style={{ marginTop: 8, fontSize: 11 }}>
              <summary style={{ cursor: "pointer" }}>{tx("Edges on")}{" "}{w.name}</summary>
              <table style={{ width: "100%", borderCollapse: "collapse", ...mono, fontSize: 10.5 }}>
                <tbody>{Object.entries(w.edges.reduce((m, e) => { const k = `${e.kind}|${e.profile || ""}`; m[k] = (m[k] || 0) + e.lengthFt; return m; }, {})).map(([k, lf]) => {
                  const [kind, prof] = k.split("|");
                  return <tr key={k} style={{ borderTop: "1px solid var(--ink-faint)" }}><td>{EDGE_KINDS[kind]?.label || kind.replace("_", " ")}</td><td style={{ textAlign: "right" }}>{n1(lf)} LF</td><td style={{ paddingLeft: 6, color: prof && prof !== "SEALANT" ? PROFILE_COLORS[prof] || "#c2410c" : "var(--ink-muted)" }}>{prof ? familyLabel(prof) : "—"}</td></tr>;
                })}</tbody>
              </table>
            </details>
          </div>
        )}
      </div>
    </div>
  );
}
