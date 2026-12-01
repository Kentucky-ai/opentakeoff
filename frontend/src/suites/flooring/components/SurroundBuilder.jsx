// SHOWER / TUB SURROUND BUILDER — a guided editor for ONE Surface run, writing into the shared
// wall model. Based on the Tread SurfaceWizard (Kentucky-ai/tread @8fc808c): the
// same steps — what it is, its walls and heights, niches, benches / curb / pony walls, the
// Schluter system — but every step previews the REAL result live: the developed elevation the
// installer sheet prints (lib/wallElevationSvg.js), the tiled SF and trim the wall model counts,
// and the parts list (lib/showerParts.js). Apply writes the run's returns, height and
// `shape.wall` as one undo entry (the `surround` shape command). Nothing here prices anything.
import { useMemo, useState } from "react";
import {computeShapeMetrics} from "../../../lib/shapeMetrics.js";
import { compileSurround, surroundFromRun, SURROUND_KINDS, DRAIN_TYPES, PONY_END_STATES, newId } from "../lib/surround.js";
import { buildWallModel, wallRunsFromShapes } from "../lib/wallModel.js";
import { surroundParts, KERDI_BENCH, SYSTEMS, SYSTEM_SOURCE_LABEL, classifyPartMention } from "../lib/showerParts.js";
import { wallElevationSvg } from "../lib/wallElevationSvg.js";
import { dimLabel, parseLenInput } from "../../../lib/units.js";
import { tx, appLocale } from "../../../i18n/index.js";
import { Tx } from "../../../i18n/Tx.jsx";

const mono = { fontFamily: "var(--f-mono,monospace)" };
const btn = (on) => ({ height: 28, padding: "0 11px", border: `1px solid ${on ? "var(--cobalt)" : "var(--ink-faint)"}`, background: on ? "var(--cobalt)" : "transparent", color: on ? "#fff" : "var(--ink)", cursor: "pointer", fontSize: 12 });
const inp = { width: 74, height: 26, fontSize: 12, ...mono, border: "1px solid var(--ink-faint)", padding: "0 5px", background: "var(--paper-bright)", color: "var(--ink)" };
const sel = { height: 26, fontSize: 12, border: "1px solid var(--ink-faint)", background: "var(--paper-bright)", color: "var(--ink)" };
const lab = { display: "flex", flexDirection: "column", gap: 2, fontSize: 10.5, color: "var(--ink-muted)", textTransform: "uppercase", letterSpacing: ".04em" };
const n1 = (v) => (Math.round((Number(v) || 0) * 10) / 10).toLocaleString(appLocale());
const STEPS = ["Fixture", "Walls & heights", "Niches", "Benches · curb · pony", "Waterproofing & parts"];

// feet-inches in, feet out: 7'4", 7-4, 88", 88in, 7.333
const toFt = (s) => {
  const t = String(s ?? "").trim();
  if (!t) return NaN;
  if (/^\d+(?:\.\d+)?\s*(?:"|″|in)$/i.test(t)) return parseFloat(t) / 12;
  return parseLenInput(t);
};

// a length field that shows 7'-4" and takes any of the forms above
function Len({ value, onChange, name, width }) {
  const [text, setText] = useState(null);
  const shown = text != null ? text : Number.isFinite(value) ? dimLabel(value) : "";
  const commit = () => { if (text == null) return; const v = toFt(text); if (v >= 0) onChange(v); setText(null); };
  return <input name={name} style={{ ...inp, ...(width ? { width } : {}) }} value={shown} onChange={(e) => setText(e.target.value)} onBlur={commit} onKeyDown={(e) => { if (e.key === "Enter") commit(); }} />;
}
const Num = ({ value, onChange, name, step = 1 }) => <input name={name} type="number" step={step} style={{ ...inp, width: 58 }} value={value ?? ""} onChange={(e) => onChange(e.target.value === "" ? null : Number(e.target.value))} />;

export default function SurroundBuilder({ shape, cond, conditions, geo, mentions = [], onApply, onClose, onPrint }) {
  const start = useMemo(() => surroundFromRun(shape, geo, cond), [shape, geo, cond]);
  const [spec, setSpec] = useState(() => ({ ...start.spec }));
  const [step, setStep] = useState(0);
  const set = (patch) => setSpec((s) => ({ ...s, ...patch }));
  const anchor = start.anchor;

  // the live result: compile → a wall model of this one run → elevation + parts
  const live = useMemo(() => {
    if (!anchor) return null;
    const c = compileSurround(spec, anchor, geo, shape.wall || {});
    const draft = { ...shape, verts_norm: c.verts_norm, height_ft: c.height_ft, height_override: true, wall: c.wall, computed: { area_sf: c.areaSf, perimeter_lf: Math.round(c.lengthFt * 100) / 100 } };
    draft.computed=computeShapeMetrics(draft,geo,geo.upp,cond);
    const model = buildWallModel({ runs: wallRunsFromShapes([draft], conditions, { [shape.sheet_id]: geo }), conditions, mentions });
    const wall = model.walls[0] || null;
    const parts = wall ? surroundParts({ model, conditions, mentions }) : null;
    const svg = wall ? wallElevationSvg(wall, { maxWidthPx: 700, tagOf: (id) => conditions.find((x) => x.id === id)?.finish_tag || id, condColor: (id) => conditions.find((x) => x.id === id)?.color || "#8a8f98", title: `${SURROUND_KINDS[spec.kind]?.label || "Surround"} — ${cond?.finish_tag || ""}` }) : "";
    return { c, draft, model, wall, parts, svg };
  }, [spec, anchor, geo, shape, conditions, mentions, cond]);

  // what the documents name, one row per distinct sentence (an accessory schedule repeated on
  // seven unit sheets is one mention with seven citations)
  const docParts = useMemo(() => {
    const by = new Map();
    for (const m of mentions) {
      const parts = classifyPartMention(`${m.text || ""} ${m.row_text || ""}`);
      if (!parts.length) continue;
      const k = String(m.text || "").toUpperCase().replace(/\s+/g, " ").trim();
      if (!by.has(k)) by.set(k, { ...m, parts, refs: [] });
      by.get(k).refs.push(m.ref);
    }
    return [...by.values()];
  }, [mentions]);
  const listEdit = (key, id, patch) => set({ [key]: (spec[key] || []).map((x) => (x.id === id ? { ...x, ...patch } : x)) });
  const listDel = (key, id) => set({ [key]: (spec[key] || []).filter((x) => x.id !== id) });
  const walls = SURROUND_KINDS[spec.kind]?.returns === false ? ["back"] : ["left", "back", "right"].filter((w) => w === "back" || (w === "left" ? spec.left_ft > 0 : spec.right_ft > 0));
  const copies = Math.max(1, Math.round(Number(cond?.multiplier) || 1));
  const s0 = live?.parts?.surrounds?.[0];

  const apply = () => {
    if (!live) return;
    onApply({ verts_norm: live.c.verts_norm, height_ft: live.c.height_ft, height_override: true, wall: live.c.wall, computed: live.draft.computed });
  };

  return (
    <div data-surround-builder style={{ position: "fixed", inset: 0, zIndex: 450, background: "rgba(17,24,39,.42)", display: "flex", alignItems: "center", justifyContent: "center" }} onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div style={{ width: 1240, maxWidth: "97vw", height: "90vh", background: "var(--paper-bright)", border: "1px solid var(--ink-faint)", boxShadow: "0 18px 60px rgba(0,0,0,.35)", display: "flex", flexDirection: "column" }}>
        {/* header */}
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", padding: "12px 16px", borderBottom: "2px solid #1b2a41" }}>
          <div>
            <div className="t-label" style={{ fontSize: 13 }}>{tx("Shower / tub surround builder")}</div>
            <div style={{ ...mono, fontSize: 11, color: "var(--ink-muted)" }}>
              {cond?.finish_tag || "—"}{copies > 1 ? ` ×${copies}` : ""} · {shape.sheet_id}{" "}{tx("· run")}{" "}{shape.label || shape.id}
            </div>
          </div>
          <div style={{ display: "flex", gap: 8 }}>
            {onPrint && <button name="surround-print" onClick={() => onPrint(live)} disabled={!live?.wall} style={btn(false)}>{tx("Print sheet")}</button>}
            <button onClick={onClose} style={btn(false)}>{tx("Cancel")}</button>
            <button name="surround-apply" onClick={apply} disabled={!live || live.c.warnings.some((w) => w.code === "height")} style={btn(true)}>{tx("Apply to run")}</button>
          </div>
        </div>
        {!anchor && <div style={{ padding: 16, color: "var(--c-danger)" }}>{start.warnings.map((w) => w.message).join(" · ")}</div>}
        {anchor && (
          <div style={{ flex: 1, display: "grid", gridTemplateColumns: "430px 1fr", minHeight: 0 }}>
            {/* left: the guided steps */}
            <div style={{ borderRight: "1px solid var(--ink-faint)", display: "flex", flexDirection: "column", minHeight: 0 }}>
              <div style={{ display: "flex", flexWrap: "wrap", gap: 4, padding: "10px 12px", borderBottom: "1px solid var(--ink-faint)" }}>
                {STEPS.map((t, i) => <button key={t} name={`surround-step-${i + 1}`} onClick={() => setStep(i)} style={{ ...btn(step === i), height: 26, fontSize: 11.5 }}>{i + 1} · {t}</button>)}
              </div>
              <div style={{ flex: 1, overflowY: "auto", padding: 14, display: "flex", flexDirection: "column", gap: 12, fontSize: 12.5 }}>
                {step === 0 && (<>
                  <div style={{ display: "flex", gap: 6 }}>
                    {Object.entries(SURROUND_KINDS).map(([k, v]) => (
                      <button key={k} name={`surround-kind-${k}`} onClick={() => set({ kind: k, base_aff_ft: spec.kind === k ? spec.base_aff_ft : v.base_aff_ft, top_aff_ft: spec.kind === k ? spec.top_aff_ft : v.top_aff_ft, pan: k === "shower" ? (spec.pan || { kind: "tile", height_ft: 0 }) : null, drain: k === "shower" ? spec.drain || "center" : null })} style={btn(spec.kind === k)}>{v.label}</button>
                    ))}
                  </div>
                  <p style={{ margin: 0, color: "var(--ink-soft)", fontSize: 12 }}>{tx("The fixture is what the tile sits on and what sets the returns. Name it as the documents do (the plumbing / accessory schedule) and cite where — nothing is assumed from a catalog.")}</p>
                  <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
                    <label style={{ ...lab, gridColumn: "1 / -1" }}>{tx("fixture (as scheduled)")}
                      <input name="surround-fixture-label" style={{ ...inp, width: "100%" }} value={spec.fixture?.label || ""} placeholder={spec.kind === "shower" ? tx("e.g. 60 × 32 shower base") : "e.g. 60 × 32 bathtub"} onChange={(e) => set({ fixture: { ...(spec.fixture || {}), label: e.target.value } })} />
                    </label>
                    <label style={lab}>{tx("length")}<Len name="surround-fixture-length" value={spec.fixture?.length_ft} onChange={(v) => set({ fixture: { ...(spec.fixture || {}), length_ft: v } })} /></label>
                    <label style={lab}>{tx("depth (sets the returns)")}<Len name="surround-fixture-depth" value={spec.fixture?.depth_ft} onChange={(v) => set({ fixture: { ...(spec.fixture || {}), depth_ft: v }, left_ft: spec.left_ft || v, right_ft: spec.right_ft || v })} /></label>
                    <label style={{ ...lab, gridColumn: "1 / -1" }}>{tx("source (sheet · schedule · mark)")}
                      <input name="surround-fixture-source" style={{ ...inp, width: "100%" }} value={spec.fixture?.source || ""} placeholder={tx("e.g. A3.10 bathroom accessory schedule, mark 5")} onChange={(e) => set({ fixture: { ...(spec.fixture || {}), source: e.target.value } })} />
                    </label>
                  </div>
                  {spec.kind === "shower" && (
                    <div style={{ display: "flex", gap: 10, alignItems: "flex-end", flexWrap: "wrap" }}>
                      <label style={lab}>{tx("pan")}
                        <select name="surround-pan" style={sel} value={spec.pan?.kind || "tile"} onChange={(e) => set({ pan: { ...(spec.pan || {}), kind: e.target.value } })}>
                          <option value="tile">{tx("tiled floor (tray + drain)")}</option><option value="prefab">{tx("prefab base (by plumbing)")}</option>
                        </select>
                      </label>
                      {spec.pan?.kind === "tile" && <label style={lab}>{tx("drain")}<select style={sel} value={spec.drain || "center"} onChange={(e) => set({ drain: e.target.value })}>{DRAIN_TYPES.map((d) => <option key={d.id} value={d.id}>{d.label}</option>)}</select></label>}
                    </div>
                  )}
                </>)}

                {step === 1 && (<>
                  <p style={{ margin: 0, color: "var(--ink-soft)", fontSize: 12 }}><Tx k={"The back wall is the run you traced (<0/>). The returns grow off its ends toward the room; a neo-angle return is just another angle."} c={[dimLabel(spec.back_ft)]} /></p>
                  <div style={{ display: "grid", gridTemplateColumns: "repeat(3, 1fr)", gap: 8 }}>
                    <label style={lab}>{tx("back wall")}<Len name="surround-back" value={spec.back_ft} onChange={(v) => set({ back_ft: v })} /></label>
                    <label style={lab}>{tx("left return")}<Len name="surround-left" value={spec.left_ft} onChange={(v) => set({ left_ft: v })} /></label>
                    <label style={lab}>{tx("right return")}<Len name="surround-right" value={spec.right_ft} onChange={(v) => set({ right_ft: v })} /></label>
                    <span />
                    <label style={lab}>{tx("left angle °")}<Num name="surround-left-deg" value={spec.left_deg} onChange={(v) => set({ left_deg: v ?? 90 })} /></label>
                    <label style={lab}>{tx("right angle °")}<Num name="surround-right-deg" value={spec.right_deg} onChange={(v) => set({ right_deg: v ?? 90 })} /></label>
                  </div>
                  <div style={{ display: "grid", gridTemplateColumns: "repeat(3, 1fr)", gap: 8 }}>
                    <label style={lab}>{spec.kind === "tub" ? tx("tile from (tub rim) AFF") : spec.kind === "backsplash" ? tx("counter top AFF") : tx("tile from AFF")}<Len name="surround-base" value={spec.base_aff_ft} onChange={(v) => set(spec.kind === "backsplash" ? { base_aff_ft: v, top_aff_ft: v + Math.max(0, spec.top_aff_ft - spec.base_aff_ft) } : { base_aff_ft: v })} /></label>
                    {spec.kind === "backsplash" && <label style={lab}>{tx("backsplash height")}<Len name="surround-height" value={Math.max(0, spec.top_aff_ft - spec.base_aff_ft)} onChange={(v) => set({ top_aff_ft: spec.base_aff_ft + v })} /></label>}
                    <label style={lab}>{tx("tile to AFF")}<Len name="surround-top" value={spec.top_aff_ft} onChange={(v) => set({ top_aff_ft: v })} /></label>
                    <label style={lab}>{tx("top of tile")}
                      <select name="surround-topkind" style={sel} value={spec.top} onChange={(e) => set({ top: e.target.value })}><option value="exposed">{tx("exposed edge")}</option><option value="ceiling">{tx("meets ceiling")}</option></select>
                    </label>
                  </div>
                  <div style={{ display: "flex", gap: 10 }}>
                    {["left", "right"].map((w, i) => (
                      <label key={w} style={lab}>{w}{" "}{tx("return front")}
                        <select style={sel} value={spec.ends?.[i] || "exposed"} onChange={(e) => { const ends = [...(spec.ends || ["exposed", "exposed"])]; ends[i] = e.target.value; set({ ends }); }}>
                          <option value="exposed">{tx("exposed (trim)")}</option><option value="butt">{tx("butts a wall")}</option><option value="jamb">{tx("at a frame")}</option>
                        </select>
                      </label>
                    ))}
                  </div>
                  <div style={{ ...mono, fontSize: 11.5, background: "var(--paper-cream)", padding: 8, border: "1px solid var(--ink-faint)" }}>
                    {dimLabel(spec.left_ft)} + {dimLabel(spec.back_ft)} + {dimLabel(spec.right_ft)} = {dimLabel(spec.left_ft + spec.back_ft + spec.right_ft)} {" "}<Tx k={"run × <0/> tile"} c={[dimLabel(Math.max(0, spec.top_aff_ft - spec.base_aff_ft))]} />
                  </div>
                </>)}

                {step === 2 && (<>
                  <p style={{ margin: 0, color: "var(--ink-soft)", fontSize: 12 }}>{tx("A niche adds its four returns (perimeter × depth); its back re-tiles the hole. Its frame is trimmed by the niche-edge profile. Set the sill off the FLOOR, as the elevations dimension it.")}</p>
                  <button name="surround-add-niche" onClick={() => set({ niches: [...(spec.niches || []), { id: newId("niche"), wall: "back", at_ft: 1, sill_aff_ft: Math.max(spec.base_aff_ft + 2, 4), width_ft: 14 / 12, height_ft: 2, depth_ft: 3.5 / 12 }] })} style={btn(false)}>{tx("+ Niche")}</button>
                  {(spec.niches || []).map((x) => (
                    <div key={x.id} data-niche-row style={{ display: "flex", flexWrap: "wrap", gap: 6, alignItems: "flex-end", padding: 8, border: "1px dashed var(--ink-faint)" }}>
                      <label style={lab}>{tx("wall")}<select style={sel} value={x.wall} onChange={(e) => listEdit("niches", x.id, { wall: e.target.value })}>{walls.map((w) => <option key={w}>{w}</option>)}</select></label>
                      <label style={lab}>{tx("from wall start")}<Len value={x.at_ft} onChange={(v) => listEdit("niches", x.id, { at_ft: v })} /></label>
                      <label style={lab}>{tx("sill AFF")}<Len value={x.sill_aff_ft} onChange={(v) => listEdit("niches", x.id, { sill_aff_ft: v })} /></label>
                      <label style={lab}>{tx("width")}<Len value={x.width_ft} onChange={(v) => listEdit("niches", x.id, { width_ft: v })} /></label>
                      <label style={lab}>{tx("height")}<Len value={x.height_ft} onChange={(v) => listEdit("niches", x.id, { height_ft: v })} /></label>
                      <label style={lab}>{tx("depth")}<Len value={x.depth_ft} onChange={(v) => listEdit("niches", x.id, { depth_ft: v })} /></label>
                      <label style={lab}>{tx("insert (if named)")}<input style={{ ...inp, width: 120 }} value={x.product || ""} placeholder={tx("niche insert…")} onChange={(e) => listEdit("niches", x.id, { product: e.target.value || undefined })} /></label>
                      <button onClick={() => listDel("niches", x.id)} style={{ ...btn(false), height: 24 }}>{tx("remove")}</button>
                    </div>
                  ))}
                  {!(spec.niches || []).length && <div style={{ color: "var(--ink-muted)" }}>{tx("No niches.")}</div>}
                </>)}

                {step === 3 && (<>
                  <p style={{ margin: 0, color: "var(--ink-soft)", fontSize: 12 }}>{tx("A bench tiles its top, front and every end that stands free (an end against a wall is an inside corner). A corner bench tiles its top triangle and its front. The curb spans the opening between the returns.")}</p>
                  <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                    <button name="surround-add-bench" onClick={() => set({ benches: [...(spec.benches || []), { id: newId("bench"), wall: "back", at_ft: 0, width_ft: 4, depth_ft: 16 / 12, height_ft: 18 / 12 }] })} style={btn(false)}>{tx("+ Bench")}</button>
                    <button name="surround-add-corner-bench" onClick={() => set({ benches: [...(spec.benches || []), { id: newId("bench"), wall: "back", at_ft: 0, shape: "corner", width_ft: 2, depth_ft: 2, height_ft: 20 / 12 }] })} style={btn(false)}>{tx("+ Corner bench")}</button>
                    {spec.kind === "shower" && !spec.curb && <button name="surround-add-curb" onClick={() => set({ curb: { height_ft: 4.5 / 12, depth_ft: 6 / 12 } })} style={btn(false)}>{tx("+ Curb")}</button>}
                    {spec.kind === "shower" && <button name="surround-add-pony" onClick={() => set({ ponies: [...(spec.ponies || []), { id: newId("pony"), side: "front", at_ft: 0, length_ft: 0, height_ft: 3.5, thickness_ft: 4 / 12, dry_face: true, cap: true }] })} style={btn(false)}>{tx("+ Pony wall")}</button>}
                  </div>
                  {(spec.benches || []).map((x) => (
                    <div key={x.id} style={{ display: "flex", flexWrap: "wrap", gap: 6, alignItems: "flex-end", padding: 8, border: "1px dashed var(--ink-faint)" }}>
                      <b style={{ width: "100%", fontSize: 11 }}>{x.shape === "corner" ? tx("Corner bench") : tx("Bench")}</b>
                      <label style={lab}>{tx("wall")}<select style={sel} value={x.wall} onChange={(e) => listEdit("benches", x.id, { wall: e.target.value })}>{walls.map((w) => <option key={w}>{w}</option>)}</select></label>
                      <label style={lab}>{tx("from wall start")}<Len value={x.at_ft} onChange={(v) => listEdit("benches", x.id, { at_ft: v })} /></label>
                      <label style={lab}>{x.shape === "corner" ? "leg" : "length"}<Len value={x.width_ft} onChange={(v) => listEdit("benches", x.id, { width_ft: v })} /></label>
                      <label style={lab}>{x.shape === "corner" ? "leg" : "depth"}<Len value={x.depth_ft} onChange={(v) => listEdit("benches", x.id, { depth_ft: v })} /></label>
                      <label style={lab}>{tx("seat AFF")}<Len value={x.height_ft} onChange={(v) => listEdit("benches", x.id, { height_ft: v })} /></label>
                      <label style={lab}>{tx("prefab (if named)")}
                        <select style={sel} value={x.product || ""} onChange={(e) => {
                          const p = KERDI_BENCH.find((b) => b.code === e.target.value);
                          listEdit("benches", x.id, p ? { product: p.code, shape: p.shape === "corner" ? "corner" : undefined, width_ft: p.w_in / 12, depth_ft: p.d_in / 12, height_ft: p.h_in / 12 } : { product: undefined });
                        }}><option value="">{tx("— built on site")}</option>{KERDI_BENCH.map((b) => <option key={b.code} value={b.code}>{b.desc}</option>)}</select>
                      </label>
                      <button onClick={() => listDel("benches", x.id)} style={{ ...btn(false), height: 24 }}>{tx("remove")}</button>
                    </div>
                  ))}
                  {spec.curb && (
                    <div style={{ display: "flex", flexWrap: "wrap", gap: 6, alignItems: "flex-end", padding: 8, border: "1px dashed var(--ink-faint)" }}>
                      <b style={{ width: "100%", fontSize: 11 }}>{tx("Curb (across the opening)")}</b>
                      <label style={lab}>{tx("height")}<Len value={spec.curb.height_ft} onChange={(v) => set({ curb: { ...spec.curb, height_ft: v } })} /></label>
                      <label style={lab}>{tx("width")}<Len value={spec.curb.depth_ft} onChange={(v) => set({ curb: { ...spec.curb, depth_ft: v } })} /></label>
                      <label style={lab}>{tx("length (blank = opening)")}<Len value={spec.curb.length_ft} onChange={(v) => set({ curb: { ...spec.curb, length_ft: v } })} /></label>
                      <label style={lab}>{tx("prefab (if named)")}<input style={{ ...inp, width: 120 }} value={spec.curb.product || ""} placeholder={tx("prefab curb…")} onChange={(e) => set({ curb: { ...spec.curb, product: e.target.value || undefined } })} /></label>
                      <button onClick={() => set({ curb: null })} style={{ ...btn(false), height: 24 }}>{tx("remove")}</button>
                    </div>
                  )}
                  {(spec.ponies || []).map((x) => (
                    <div key={x.id} style={{ display: "flex", flexWrap: "wrap", gap: 6, alignItems: "flex-end", padding: 8, border: "1px dashed var(--ink-faint)" }}>
                      <b style={{ width: "100%", fontSize: 11 }}>{tx("Pony wall — wet face always tiled; each end is butt / open / tiled (Tread's rule)")}</b>
                      <label style={lab}>{tx("side")}<select style={sel} value={x.side} onChange={(e) => listEdit("ponies", x.id, { side: e.target.value })}><option>{tx("front")}</option><option>{tx("left")}</option><option>{tx("right")}</option></select></label>
                      <label style={lab}>{tx("from start")}<Len value={x.at_ft} onChange={(v) => listEdit("ponies", x.id, { at_ft: v })} /></label>
                      <label style={lab}>{tx("length (0 = full)")}<Len value={x.length_ft} onChange={(v) => listEdit("ponies", x.id, { length_ft: v })} /></label>
                      <label style={lab}>{tx("top AFF")}<Len value={x.height_ft} onChange={(v) => listEdit("ponies", x.id, { height_ft: v })} /></label>
                      <label style={lab}>{tx("thickness")}<Len value={x.thickness_ft} onChange={(v) => listEdit("ponies", x.id, { thickness_ft: v })} /></label>
                      <label style={{ fontSize: 11.5 }}><input type="checkbox" checked={x.dry_face ?? true} onChange={(e) => listEdit("ponies", x.id, { dry_face: e.target.checked })} />{" "}{tx("dry face tiled")}</label>
                      <label style={{ fontSize: 11.5 }}><input type="checkbox" checked={x.cap ?? true} onChange={(e) => listEdit("ponies", x.id, { cap: e.target.checked })} />{" "}{tx("cap tiled")}</label>
                      {[0, 1].map((i) => (
                        <label key={i} style={lab}>{i ? tx("far end") : tx("start end")}
                          <select style={sel} value={x.ends?.[i] || ""} onChange={(e) => { const ends = [...(x.ends || [null, null])]; ends[i] = e.target.value || null; listEdit("ponies", x.id, { ends }); }}>
                            <option value="">{tx("auto")}</option>{PONY_END_STATES.map((st) => <option key={st.id} value={st.id} title={st.hint}>{st.label}</option>)}
                          </select>
                        </label>
                      ))}
                      <button onClick={() => listDel("ponies", x.id)} style={{ ...btn(false), height: 24 }}>{tx("remove")}</button>
                    </div>
                  ))}
                </>)}

                {step === 4 && (<>
                  <label style={lab}>{tx("waterproofing system")}
                    <select name="surround-wp" style={{ ...sel, width: "100%" }} value={spec.waterproofing || ""} onChange={(e) => set({ waterproofing: e.target.value || null })}>
                      <option value="">{tx("from the documents / build-up, else a decision")}</option>
                      {Object.entries(SYSTEMS).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
                    </select>
                  </label>
                  {s0 && <div style={{ ...mono, fontSize: 11.5, padding: 8, border: "1px solid var(--ink-faint)", background: s0.carried ? "rgba(212,166,74,.12)" : "var(--paper-cream)" }}>
                    <Tx k={"system: <0/> · from"} c={[<b data-surround-system={s0.system}>{s0.liquid?.product || SYSTEMS[s0.system]?.label || "—"}</b>]} />{" "} {SYSTEM_SOURCE_LABEL[s0.systemSource] || s0.systemSource}{s0.carried ? " " + tx("— carried until the decision is answered") : ""}
                    {(s0.systemCites || []).slice(0, 2).map((c, i) => <div key={i} style={{ color: "var(--ink-muted)", fontSize: 10.5 }}>↳ {c.ref || c.text}</div>)}
                    {s0.liquid && <div style={{ color: "var(--ink-muted)", fontSize: 10.5 }}>{s0.liquid.gal != null ? tx("{{gal}} gal (one) = ({{n1}} SF + {{n12}} SF pre-treat) ÷ {{coverageFrom}}", { gal: s0.liquid.gal, n1: n1(s0.tiledSf), n12: n1(s0.liquid.pretreatSf), coverageFrom: s0.liquid.coverageFrom }) : tx("coverage not stated — gallons wait on the product data sheet")}</div>}
                  </div>}
                  <div style={{ display: "flex", gap: 10 }}>
                    <label style={lab}>{tx("valve seals")}<Num value={spec.valves} onChange={(v) => set({ valves: v })} /></label>
                    <label style={lab}>{tx("pipe seals")}<Num value={spec.pipes} onChange={(v) => set({ pipes: v })} /></label>
                    <span style={{ fontSize: 11, color: "var(--ink-muted)", alignSelf: "flex-end" }}>{tx("blank = derived (tub: valve + arm + spout)")}</span>
                  </div>
                  <div>
                    <div style={{ fontWeight: 700, fontSize: 12, marginBottom: 4 }}>{tx("Named in the documents")}</div>
                    {!docParts.length && <div style={{ color: "var(--ink-muted)", fontSize: 11.5 }}>{tx("Nothing on this job names a shower-system part.")}</div>}
                    {docParts.slice(0, 12).map((m) => (
                      <div key={m.id} style={{ display: "flex", justifyContent: "space-between", gap: 8, padding: "4px 0", borderTop: "1px solid var(--ink-faint)", fontSize: 11 }}>
                        <span><b>{m.parts.join(", ")}</b> — {String(m.text || "").slice(0, 110)} <span style={{ color: "var(--ink-muted)" }}>({m.refs.length > 1 ? tx("{{v1}} +{{v2}} more", { v1: m.refs[0], v2: m.refs.length - 1 }) : m.ref})</span></span>
                        {m.parts.includes("shelf") && !(spec.accessories || []).some((a) => a.source === m.ref) &&
                          <button name="surround-add-accessory" onClick={() => set({ accessories: [...(spec.accessories || []), { id: newId("acc"), label: String(m.text || "").replace(/\s*\|\s*/g, " ").slice(0, 80), qty: 1, source: m.ref }] })} style={{ ...btn(false), height: 22 }}>{tx("+ add")}</button>}
                      </div>
                    ))}
                  </div>
                  {(spec.accessories || []).map((a) => (
                    <div key={a.id} style={{ display: "flex", gap: 6, alignItems: "center", fontSize: 11.5 }}>
                      <input style={{ ...inp, width: 230 }} value={a.label} onChange={(e) => listEdit("accessories", a.id, { label: e.target.value })} />
                      <Num value={a.qty} onChange={(v) => listEdit("accessories", a.id, { qty: v })} /> <span style={{ color: "var(--ink-muted)" }}>{a.source}</span>
                      <button onClick={() => listDel("accessories", a.id)} style={{ ...btn(false), height: 22 }}>{tx("remove")}</button>
                    </div>
                  ))}
                </>)}
              </div>
              <div style={{ display: "flex", justifyContent: "space-between", padding: "10px 12px", borderTop: "1px solid var(--ink-faint)" }}>
                <button onClick={() => setStep(Math.max(0, step - 1))} disabled={step === 0} style={btn(false)}>{tx("← Back")}</button>
                <button onClick={() => setStep(Math.min(STEPS.length - 1, step + 1))} disabled={step === STEPS.length - 1} style={btn(false)}>{tx("Next →")}</button>
              </div>
            </div>

            {/* right: the live elevation + numbers + parts */}
            <div style={{ overflowY: "auto", padding: 14, background: "var(--paper-bright)", display: "flex", flexDirection: "column", gap: 12 }}>
              {live?.c.warnings.map((w, i) => <div key={i} style={{ color: "var(--c-warning)", fontSize: 12 }}>⚑ {w.message}</div>)}
              <div data-surround-svg style={{ flexShrink: 0, background: "var(--paper-cream)", border: "1px solid var(--ink-faint)", overflowX: "auto" }} dangerouslySetInnerHTML={{ __html: live?.svg || "" }} />
              {live?.wall && s0 && (
                <div style={{ flexShrink: 0, display: "grid", gridTemplateColumns: "repeat(4, 1fr)", gap: 8 }}>
                  {[["tiled SF (one)", n1(s0.tiledSf)], [`tiled SF ×${copies}`, n1(s0.tiledSf * copies)], ["trim LF (one)", n1(live.wall.edges.filter((e) => e.profile && e.profile !== "SEALANT" && e.kind in { outside_corner: 1, exposed_end: 1, top_exposed: 1, niche_edge: 1, bench_edge: 1, curb_edge: 1, opening_edge: 1 }).reduce((n, e) => n + e.lengthFt, 0))], ["seam band LF (one)", n1(s0.bandLf)]].map(([k, v]) => (
                    <div key={k} style={{ background: "var(--paper-bright)", border: "1px solid var(--ink-faint)", padding: "8px 10px" }}>
                      <div style={{ fontSize: 10.5, color: "var(--ink-muted)", textTransform: "uppercase", letterSpacing: ".04em" }}>{k}</div>
                      <div style={{ ...mono, fontSize: 18, fontWeight: 700 }}>{v}</div>
                    </div>
                  ))}
                </div>
              )}
              {live?.parts && (
                <div data-surround-parts style={{ flexShrink: 0, background: "var(--paper-bright)", border: "1px solid var(--ink-faint)", padding: 10 }}>
                  <div style={{ fontWeight: 700, fontSize: 12.5, marginBottom: 6 }}><Tx k={"Parts — this run ×<0/> <1>· quantities only · rolls, packs and bags bought once for the job</1>"} c={[copies, <span style={{ fontWeight: 400, color: "var(--ink-muted)", fontSize: 11 }} />]} /></div>
                  <table style={{ width: "100%", borderCollapse: "collapse", ...mono, fontSize: 11 }}>
                    <thead><tr style={{ color: "var(--ink-muted)", textAlign: "left" }}><th>{tx("group")}</th><th>{tx("code")}</th><th>{tx("item")}</th><th style={{ textAlign: "right" }}>{tx("qty")}</th><th>{tx("unit")}</th><th>{tx("from")}</th></tr></thead>
                    <tbody>{live.parts.order.map((l, i) => (
                      <tr key={i} style={{ borderTop: "1px solid var(--ink-faint)" }}>
                        <td>{l.group}</td><td>{l.code}</td><td title={l.need || l.note || ""}>{l.desc}</td><td style={{ textAlign: "right", fontWeight: 700 }}>{l.qty}</td><td>{l.unit}</td>
                        <td style={{ color: l.carried ? "#9a5b00" : "var(--ink-muted)" }}>{l.source}{l.carried ? " ⚑" : ""}</td>
                      </tr>
                    ))}</tbody>
                  </table>
                  {live.parts.decisions.map((d) => (
                    <div key={d.id} data-surround-decision style={{ marginTop: 8, padding: 8, border: "1px solid var(--c-warning)", background: "rgba(212,166,74,.10)", fontSize: 11.5 }}>
                      <b>{d.body.title}</b><div style={{ color: "var(--ink-muted)" }}>{d.body.context}</div>
                      <div style={{ marginTop: 4 }}>{d.body.options.map((o) => <span key={o.key} style={{ marginRight: 10 }}><b>{o.key}</b> {o.label}{o.citations.length ? ` [${o.citations.map((c) => c.ref).join("; ")}]` : ""}</span>)}</div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
