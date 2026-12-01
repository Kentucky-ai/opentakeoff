// The STAIR card for a flight / landing drawn as a region under a `stairs` condition: the counts
// the plan's note gives (read off the text layer inside the rectangle, or typed), the sides, the
// nosing choice — and what the flight figures (lib/stairs.js, the Tread
// stairMetrics + the nosing fix). Edits patch `shape.stair` as one undo entry with the
// recomputed quantities; the commit sums them onto the scope item's stair measures.
import { useEffect, useRef, useState } from "react";
import { blankStair, parseStairWords } from "../lib/stairs.js";
import { dimLabel } from "../../../lib/units.js";
import { tx, appLocale } from "../../../i18n/index.js";
import { Tx } from "../../../i18n/Tx.jsx";

const mono = { fontFamily: "var(--f-mono,monospace)" };
const inp = { width: 50, height: 22, fontSize: 11.5, ...mono, border: "1px solid var(--ink-faint)", padding: "0 4px", background: "var(--paper-bright)", color: "var(--ink)" };
const sel = { height: 22, fontSize: 11.5, border: "1px solid var(--ink-faint)", background: "var(--paper-bright)", color: "var(--ink)" };
const lab = { display: "flex", flexDirection: "column", gap: 1, fontSize: 9.5, color: "var(--ink-muted)", textTransform: "uppercase", letterSpacing: ".04em" };
const n2 = (v) => (Math.round((Number(v) || 0) * 100) / 100).toLocaleString(appLocale());

export default function StairCard({ shape, cond, onPatch, readLines }) {
  const st = { ...blankStair(shape.stair?.kind || "flight"), ...(shape.stair || {}) };
  const m = shape.computed?.stair || null;
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const [noteCandidate,setNoteCandidate]=useState(null);
  const source=JSON.stringify([shape.id,shape.sheet_id,shape.verts_norm,shape.stair]),current=useRef(source),ticket=useRef(0);
  current.current=source;
  useEffect(()=>{ticket.current++;setBusy(false);setMsg("");setNoteCandidate(null);return()=>{ticket.current++}},[source]);
  const set = (patch) => onPatch({ ...st, ...patch });
  const numIn = (k, step = 1) => <input aria-label={k} name={`stair-${k}`} type="number" step={step} style={inp} value={st[k] ?? ""} onChange={(e) => set({ [k]: e.target.value === "" ? null : Number(e.target.value) })} />;
  const readNote = async () => {
    if (!readLines) return;
    const readTicket=++ticket.current,readSource=source;
    setBusy(true); setMsg("");setNoteCandidate(null);
    try {
      const lines = await readLines();
      if(readTicket!==ticket.current||current.current!==readSource)return;
      const words = lines.flatMap((l) => String(l.text || "").split(/\s+/)).filter(Boolean);
      const r = parseStairWords(words);
      if (!r) { setMsg(tx("no stair note inside the rectangle — type the counts")); return; }
      setNoteCandidate({ treads: r.treads ?? st.treads, risers: r.risers ?? st.risers, tread_in: r.tread_in ?? st.tread_in, riser_in: r.riser_in ?? st.riser_in,
        note: words.join(" ").slice(0, 160), ...(r.by_size ? { note_by_size: r.by_size } : { note_by_size: undefined }) });
      setMsg(tx("read: {{v1}}T @ {{v2}}\" · {{v3}}R @ {{v4}}\"{{v5}}", { v1: r.treads ?? "?", v2: r.tread_in ?? "?", v3: r.risers ?? "?", v4: r.riser_in ?? "?", v5: r.by_size ? " " + tx("({{by_size2}} by size)", { by_size2: r.by_size.join(", ") }) : "" }));
    } catch (e) {
      if(readTicket!==ticket.current||current.current!==readSource)return;
      setMsg(tx("could not read the sheet text: {{v1}}", { v1: e.message || e }));
    } finally { if(readTicket===ticket.current&&current.current===readSource)setBusy(false); }
  };
  return (
    <div data-stair-card style={{ position: "absolute", right: 14, bottom: 48, width: 372, background: "var(--paper-bright)", border: "1px solid var(--ink-faint)", boxShadow: "var(--shadow-pop)", padding: 10, zIndex: 9, fontSize: 12 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline" }}>
        <b>{tx("Stair ·")}{" "}{cond?.finish_tag || ""}</b>
        <select aria-label={tx("stair kind")} name="stair-kind" style={sel} value={st.kind} onChange={(e) => onPatch({ ...blankStair(e.target.value), ...(e.target.value === "flight" ? { treads: st.treads, risers: st.risers, tread_in: st.tread_in, riser_in: st.riser_in } : {}) })}>
          <option value="flight">{tx("flight")}</option><option value="landing">{tx("landing")}</option>
        </select>
      </div>
      {st.kind === "flight" && (<>
        <div style={{ display: "flex", gap: 6, alignItems: "flex-end", marginTop: 6, flexWrap: "wrap" }}>
          <label style={lab}>{tx("treads")}{numIn("treads")}</label>
          <label style={lab}>{tx("tread \"")}{numIn("tread_in", 0.25)}</label>
          <label style={lab}>{tx("risers")}{numIn("risers")}</label>
          <label style={lab}>{tx("riser \"")}{numIn("riser_in", 0.01)}</label>
          <button name="stair-read-note" onClick={readNote} disabled={busy || !readLines} title={tx("Read the plan's own stair note (e.g. 19T @ 11\" = 17'-5\", 20R @ 6.85\") inside the rectangle")}
            style={{ height: 24, border: "1px solid var(--cobalt)", background: "transparent", color: "var(--cobalt)", cursor: "pointer", fontSize: 11 }}>{busy ? tx("reading…") : tx("Read plan note")}</button>
        </div>
        {noteCandidate&&<div data-stair-note-review style={{padding:7,marginTop:6,border:"1px solid var(--cobalt)"}}><b>{tx("Plan note · review counts")}</b><div>{noteCandidate.note}</div><div>{st.treads??"?"} → {noteCandidate.treads??"?"} {" "}<Tx k={"treads · <0/> → <1/> risers"} c={[st.risers??"?", noteCandidate.risers??"?"]} /></div><button className="ot-btn ot-btn-sm" onClick={()=>{onPatch({...st,...noteCandidate});setNoteCandidate(null)}}>{tx("Use these counts")}</button> <button className="ot-btn ot-btn-sm" onClick={()=>setNoteCandidate(null)}>{tx("Keep my counts")}</button></div>}
        {msg && <div style={{ fontSize: 10.5, color: "var(--ink-muted)", marginTop: 3 }}>{msg}</div>}
        <div style={{ display: "flex", gap: 6, alignItems: "flex-end", marginTop: 6, flexWrap: "wrap" }}>
          {[0, 1].map((i) => (
            <label key={i} style={lab}>{i ? "right side" : "left side"}
              <select style={sel} value={st.sides?.[i] || "wall"} onChange={(e) => { const sides = [...(st.sides || ["wall", "wall"])]; sides[i] = e.target.value; set({ sides }); }}>
                <option value="wall">{tx("wall")}</option><option value="open">{tx("open (stringer wraps)")}</option>
              </select>
            </label>
          ))}
          <label style={{ fontSize: 11 }}><input type="checkbox" checked={!!st.skirts} onChange={(e) => set({ skirts: e.target.checked })} />{" "}{tx("skirts")}</label>
        </div>
        <div style={{ display: "flex", gap: 10, marginTop: 4, flexWrap: "wrap", fontSize: 11 }}>
          <label title={tx("The landing / floor edge at the top of the flight takes a nosing too (one per riser)")}><input type="checkbox" checked={st.top_nosing !== false} onChange={(e) => set({ top_nosing: e.target.checked })} />{" "}{tx("nosing at top landing")}</label>
          <label title={tx("The finish runs down the riser (carpet, rubber tread-riser)")}><input type="checkbox" checked={st.wrap_risers !== false} onChange={(e) => set({ wrap_risers: e.target.checked })} />{" "}{tx("finish on risers")}</label>
          <label title={tx("Hollywood wraps the nosing: +2\" of carpet per tread (Tread)")}><input type="checkbox" checked={!!st.hollywood} onChange={(e) => set({ hollywood: e.target.checked })} />{" "}{tx("Hollywood")}</label>
        </div>
        <div data-stair-3d style={{ display: "flex", gap: 8, alignItems: "flex-end", marginTop: 4, flexWrap: "wrap", fontSize: 11 }}>
          <label style={lab} title={tx("Where the bottom riser starts, above the floor. Empty = on the landing its foot lands in, else the floor (3D only — no quantity changes)")}>{tx("starts at (ft AFF)")}{numIn("base_ft", 0.25)}</label>
          <label title={tx("The 3D climbs from the end you drew first; flip it if it climbs the wrong way (no quantity changes)")}><input type="checkbox" name="stair-flip" checked={!!st.flip} onChange={(e) => set({ flip: e.target.checked })} />{" "}{tx("flip up direction (3D)")}</label>
        </div>
      </>)}
      {st.kind === "landing" && (
        <div data-stair-3d style={{ display: "flex", gap: 8, alignItems: "flex-end", marginTop: 6, fontSize: 11 }}>
          <label style={lab} title={tx("The landing's floor above the floor below. Empty = the top of the flight that arrives at it (3D only)")}>{tx("elevation (ft AFF)")}{numIn("elev_ft", 0.25)}</label>
        </div>
      )}
      {m && (
        <table data-stair-figures style={{ width: "100%", borderCollapse: "collapse", ...mono, fontSize: 11, marginTop: 8 }}>
          <tbody>
            {(m.kind === "landing"
              ? [["landing", `${dimLabel(m.width_ft)} × ${dimLabel(m.run_ft)}`], ["landing SF", `${n2(m.landing_sf)} SF = ${n2(m.landing_sf / 9)} SY`],
                // Landings are in the BASE bid (not an alternate), itemized on the runner line
                ["bid", shape?.alternate ? `alternate ${shape.alternate} (set on this landing)` : "base bid — itemized as landings"]]
              : [["width × run", `${dimLabel(m.width_ft)} × ${dimLabel(m.run_ft)}${m.noted_run_ft ? ` (note ${dimLabel(m.noted_run_ft)})` : ""}`],
                ["treads / risers / steps", `${m.treads} / ${m.risers} / ${m.steps}`],
                ["nosing", `${m.nosing_count} × ${dimLabel(m.width_ft)} = ${n2(m.nosing_lf)} LF`],
                ["tread / riser SF", `${n2(m.tread_sf)} / ${n2(m.riser_sf)}`],
                ["finish surface", `${n2(m.stair_sf)} SF = ${n2(m.stair_sf / 9)} SY`],
                ["stringer / skirt", `${n2(m.stringer_lf)} LF`],
                ["rise", dimLabel(m.rise_ft)]]
            ).map(([k, v]) => <tr key={k} style={{ borderTop: "1px solid var(--ink-faint)" }}><td style={{ color: "var(--ink-muted)" }}>{k}</td><td style={{ textAlign: "right" }}>{v}</td></tr>)}
          </tbody>
        </table>
      )}
      {(m?.warnings || []).length > 0 && <div style={{ color: "var(--c-warning)", fontSize: 10.5, marginTop: 4 }}>⚑ {m.warnings.join(" · ").replace(/_/g, " ")}</div>}
      {Number(cond?.multiplier) > 1 && <div style={{ color: "var(--ink-muted)", fontSize: 10.5, marginTop: 4 }}>× {cond.multiplier}{" "}{tx("on the condition (every stair like this one)")}</div>}
    </div>
  );
}
