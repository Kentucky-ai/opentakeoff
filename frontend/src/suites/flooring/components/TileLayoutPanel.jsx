// Right-docked TILE LAYOUT panel: every tile condition on the job, the "Lay out tiles" opt-in, the
// setup the documents gave (each field with its source), and what the layout figured — pieces, cuts,
// offcuts reused, the order and the waste it implies next to the company 8% (tiles and SF — no
// carton counts until the vendor quotes give the carton size), the corner option with BOTH wastes
// (wrap the pattern around corners vs lay each wall on its own), and the Decisions the documents
// leave open. The engine is Kevin Murphy's OpenTakeoff tile engine
// (lib/tile/, ported); the job runs in a worker (lib/tile/tileWorkerClient.js). Edits here write
// condition.tile_setup — the estimator's own — through the canvas's condition patch.
import { useEffect, useMemo, useState } from "react";
import TileDirectionChoices from "../../../components/TileDirectionChoices.jsx";
import { TILE_PATTERNS, isLayoutOn, COMPANY_WASTE_PCT } from "../tile/tileJob.js";
import { dimLabel } from "../../../lib/units.js";
import { tx, appLocale } from "../../../i18n/index.js";
import { Tx } from "../../../i18n/Tx.jsx";

const TILE_TYPES = new Set(["ceramic", "porcelain", "stone", "tile", "mosaic", "glass"]);
const n0 = (v) => Math.round(Number(v) || 0).toLocaleString(appLocale());
const n1 = (v) => (Math.round((Number(v) || 0) * 10) / 10).toLocaleString(appLocale());
const pct = (v) => `${Math.round((Number(v) || 0) * 1000) / 10}%`;
const btn = (on) => ({ height: 26, padding: "0 9px", border: `1px solid ${on ? "var(--cobalt)" : "var(--ink-faint)"}`, background: on ? "var(--cobalt)" : "transparent", color: on ? "#fff" : "var(--ink)", cursor: "pointer", fontSize: 11.5 });
const sel = { height: 24, fontSize: 11.5, border: "1px solid var(--ink-faint)", background: "var(--paper-bright)", color: "var(--ink)" };
const inp = { width: 54, height: 24, fontSize: 11.5, fontFamily: "var(--f-mono,monospace)", border: "1px solid var(--ink-faint)", padding: "0 4px", background: "var(--paper-bright)", color: "var(--ink)" };
const mono = { fontFamily: "var(--f-mono,monospace)" };
const JOINTS = { 0.0625: '1/16"', 0.09375: '3/32"', 0.125: '1/8"', 0.1875: '3/16"', 0.25: '1/4"', 0.375: '3/8"' };
const CHIP = {
  stated: ["#1f6f43", "rgba(31,111,67,.10)"], assumed: ["#9a5b00", "rgba(212,166,74,.16)"], typed: ["#1d4ed8", "rgba(29,78,216,.08)"],
  refused: ["#b03a26", "rgba(176,58,38,.10)"], error: ["#b03a26", "rgba(176,58,38,.10)"], warn: ["#9a5b00", "rgba(212,166,74,.16)"],
};
function Chip({ status, children, title }) {
  const [fg, bg] = CHIP[status] || CHIP.typed;
  return <span title={title} style={{ display: "inline-block", fontSize: 10, fontWeight: 700, padding: "1px 5px", color: fg, background: bg, border: `1px solid ${fg}33`, marginLeft: 4, letterSpacing: ".02em" }}>{children}</span>;
}
const srcTitle = (s) => (s ? [s.status, s.cite ? `${s.cite.ref || ""}${s.cite.quote ? `: "${s.cite.quote}"` : ""}` : "", s.note || ""].filter(Boolean).join(" — ") : "");

// a floor region's laid pieces over its ring, to scale
function FloorPreview({ region, room, color }) {
  if (!room?.ring?.length || !region?.pieces) return null;
  const xs = room.ring.map((p) => p[0]), ys = room.ring.map((p) => p[1]);
  const minX = Math.min(...xs), minY = Math.min(...ys), W = Math.max(...xs) - minX, H = Math.max(...ys) - minY;
  const s = Math.min(560 / Math.max(W, 1), 320 / Math.max(H, 1));
  const P = ([x, y]) => `${((x - minX) * s + 6).toFixed(1)},${((y - minY) * s + 6).toFixed(1)}`;
  const id = `tfp-${String(region.id).replace(/[^\w-]/g, "")}`;
  return (
    <svg data-tile-preview={region.id} width={W * s + 12} height={H * s + 12} style={{ display: "block", background: "#fafbfb", border: "1px solid var(--ink-faint)", maxWidth: "100%" }}>
      <defs><clipPath id={id}><polygon points={room.ring.map(P).join(" ")} /></clipPath></defs>
      <polygon points={room.ring.map(P).join(" ")} fill="#fff" stroke="#374151" strokeWidth="1" />
      <g clipPath={`url(#${id})`}>
        {region.pieces.map((p, i) => {
          const cx = (p.cx - minX) * s + 6, cy = (p.cy - minY) * s + 6;
          return <rect key={i} x={cx - (p.w * s) / 2} y={cy - (p.h * s) / 2} width={p.w * s} height={p.h * s}
            fill={p.cls === "corner" ? "#f0a35e" : p.cls === "cut" ? "#f5d48a" : color} stroke="#9aa3ad" strokeWidth=".4"
            transform={p.rot ? `rotate(${((p.rot * 180) / Math.PI).toFixed(3)} ${cx.toFixed(2)} ${cy.toFixed(2)})` : undefined} />;
        })}
      </g>
      {(room.holes || []).map((h, i) => <polygon key={i} points={h.map(P).join(" ")} fill="#fff" stroke="#6b7280" strokeDasharray="3 2" />)}
      <polygon points={room.ring.map(P).join(" ")} fill="none" stroke="#111827" strokeWidth="1.4" />
    </svg>
  );
}

export default function TileLayoutPanel({ conditions, selectedConditionId, comparisonInput, job, jobState, rooms = [], onClose, onOptIn, onPatchSetup, onRaise, onFocusRegion, overlayOn, onToggleOverlay }) {
  const tileConds = useMemo(() => (conditions || []).filter((c) => isLayoutOn(c) || c.tile_setup || TILE_TYPES.has(String(c.flooring_type || "").toLowerCase()) || (c.flooring_type === "terrazzo" && c.labor_class === "precast")), [conditions]);
  const selected = tileConds.some(c => c.id === selectedConditionId) ? selectedConditionId : null;
  const [cid, setCid] = useState(() => selected || tileConds.find(isLayoutOn)?.id || tileConds[0]?.id || null);
  useEffect(() => { if (selected) { setCid(selected); setRegionId(null); } }, [selected]);
  const [regionId, setRegionId] = useState(null);
  const [raised, setRaised] = useState({});
  const cond = tileConds.find((c) => c.id === cid) || null;
  const ts = cond?.tile_setup || null;
  // Opting in must expose dimensions even before there is a usable SKU.
  // isLayoutOn remains the stricter engine gate, so unknown sizes are not laid.
  const setupEnabled = !!ts && ts.enabled !== false;
  const agg = cond && job?.byCond?.[cond.id];
  const prim = agg?.primary || null;
  const product = prim ? job?.products?.[prim.product] : null;
  const regions = (job?.regions || []).filter((r) => r.condId === cid);
  const region = regions.find((r) => r.id === regionId) || regions[0] || null;
  const room = region?.kind === "floor" ? rooms.find((r) => r.id === region.id) : null;
  const decisions = (job?.decisions || []).filter((d) => d.conditions.includes(cid));
  const sku = ts?.skus?.[0] || null;
  const setSku = (patch) => onPatchSetup(cid, { skus: [{ ...(sku || { id: `sku-${Date.now().toString(36)}`, name: cond.finish_tag || "Tile", color: cond.color || "#8a8f98" }), ...patch }, ...(ts?.skus || []).slice(1)],
    sources: { ...(ts?.sources || {}), size: { status: "typed" } } });
  const typed = (key, v, src) => onPatchSetup(cid, { [key]: v, ...(src ? { sources: { ...(ts?.sources || {}), [src]: { status: "typed" } } } : {}) });
  const raise = async (d) => { const r = await onRaise(d.body); setRaised((m) => ({ ...m, [d.id]: r ? "raised" : "failed" })); };

  return (
    <div data-tile-panel style={{ position: "fixed", top: 0, right: 0, bottom: 0, width: 640, maxWidth: "96vw", zIndex: 400, background: "var(--paper-bright)", borderLeft: "1px solid var(--ink-faint)", boxShadow: "-6px 0 28px rgba(0,0,0,.20)", display: "flex", flexDirection: "column" }}>
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", padding: "12px 14px", borderBottom: "1px solid var(--ink-faint)", flexShrink: 0 }}>
        <div>
          <div className="t-label">{tx("Tile layout")}</div>
          <div style={{ ...mono, fontSize: 10.5, color: "var(--ink-muted)" }}>
            {jobState?.pending ? tx("figuring… (off the main thread)") : jobState?.error ? `⚑ ${jobState.error}` : job ? tx("{{regions}} rooms / walls laid in {{ms}} ms", { regions: job.perf.regions, ms: job.perf.ms }) : tx("no tile condition is laid yet")}
          </div>
        </div>
        <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
          <label style={{ fontSize: 11.5 }} title={tx("Draw the laid tile over the plan")}><input type="checkbox" checked={!!overlayOn} onChange={(e) => onToggleOverlay(e.target.checked)} />{" "}{tx("on the plan")}</label>
          <button onClick={onClose} title={tx("Close")} style={{ ...btn(false), width: 28, padding: 0 }}>✕</button>
        </div>
      </div>
      <div style={{ flex: 1, overflowY: "auto", padding: 12, fontSize: 12 }}>
        {!tileConds.length && <p style={{ color: "var(--ink-soft)" }}>{tx("No tile conditions on this job (ceramic / porcelain / stone, or a wall-tile labor class).")}</p>}
        <div style={{ display: "flex", flexWrap: "wrap", gap: 4, marginBottom: 10 }}>
          {tileConds.map((c) => (
            <button key={c.id} data-tile-cond={c.finish_tag} onClick={() => { setCid(c.id); setRegionId(null); }} style={btn(c.id === cid)} title={c.name || c.finish_tag}>
              {c.finish_tag || c.id}{isLayoutOn(c) ? " ▦" : ""}{job?.byCond?.[c.id]?.errors?.length ? " ⚑" : ""}
            </button>
          ))}
        </div>

        {cond && !setupEnabled && (
          <div style={{ border: "1px dashed var(--ink-faint)", padding: 10 }}>
            <div style={{ fontWeight: 700 }}>{cond.finish_tag}{" "}{tx("— tile layout is off")}</div>
            <p style={{ color: "var(--ink-muted)", margin: "4px 0 8px" }}><Tx k={"Off, this finish orders its net + <0/> waste. On, every room and wall face is laid in its pattern and the order is the tiles the layout needs — no % on top. Size, joint and pattern come from the documents; what they leave open is carried and raised as a question."} c={[pct(((cond.buildup || []).find((r) => r.role === "finish")?.waste_pct) ?? COMPANY_WASTE_PCT)]} /></p>
            <button name="tile-opt-in" onClick={() => onOptIn(cond.id)} style={btn(true)}>{tx("Lay out tiles")}</button>
          </div>
        )}

        {cond && setupEnabled && (
          <>
            {!isLayoutOn(cond) && <p role="status">{tx("Enter a positive tile width and height to calculate the layout.")}</p>}
            {/* the setup, each field with where it came from */}
            <div data-tile-setup style={{ border: "1px solid var(--ink-faint)", background: "var(--paper-cream)", padding: 8, marginBottom: 10 }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline" }}>
                <div style={{ fontWeight: 700, fontSize: 12.5 }}>{cond.finish_tag}{sku?.name ? <span style={{ fontWeight: 400, color: "var(--ink-muted)" }}> · {sku.name}</span> : null}</div>
                <button name="tile-opt-out" onClick={() => onPatchSetup(cid, { enabled: false })} style={btn(false)} title={tx("Turn the layout off — the finish goes back to net + its waste %")}>{tx("Turn off")}</button>
              </div>
              <div style={{ display: "flex", flexWrap: "wrap", gap: 10, alignItems: "center", marginTop: 6 }}>
                <label>{tx("size")}{" "}<input aria-label={tx("tile width in")} style={inp} defaultValue={sku?.w_in ?? ""} key={`w${sku?.w_in}`} onBlur={(e) => { const v = parseFloat(e.target.value); if (v > 0 && v !== sku?.w_in) setSku({ w_in: v }); }} />
                  {" × "}<input aria-label={tx("tile height in")} style={inp} defaultValue={sku?.h_in ?? ""} key={`h${sku?.h_in}`} onBlur={(e) => { const v = parseFloat(e.target.value); if (v > 0 && v !== sku?.h_in) setSku({ h_in: v }); }} /> in
                  <Chip status={ts.sources?.size?.status || "typed"} title={srcTitle(ts.sources?.size)}>{(ts.sources?.size?.status || "typed").toUpperCase()}</Chip></label>
                <label>{tx("joint")}{" "}<select aria-label={tx("joint")} style={sel} value={String(ts.joint?.width_in ?? 0.125)} onChange={(e) => typed("joint", { width_in: parseFloat(e.target.value) }, "joint")}>
                  {[...new Set([...Object.keys(JOINTS).map(Number), Number(ts.joint?.width_in ?? 0.125)])].sort((a, b) => a - b).map((v) => <option key={v} value={String(v)}>{JOINTS[v] || `${v}"`}</option>)}
                </select><Chip status={ts.sources?.joint?.status || "typed"} title={srcTitle(ts.sources?.joint)}>{(ts.sources?.joint?.status || "typed").toUpperCase()}</Chip></label>
                <label>{tx("pattern")}{" "}<select aria-label={tx("pattern")} style={sel} value={ts.pattern} onChange={(e) => typed("pattern", e.target.value, "pattern")}>
                  {!TILE_PATTERNS[ts.pattern] && <option value={ts.pattern}>{ts.pattern}{" "}{tx("(no generator)")}</option>}
                  {Object.entries(TILE_PATTERNS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                </select><Chip status={ts.sources?.pattern?.status || "typed"} title={srcTitle(ts.sources?.pattern)}>{(ts.sources?.pattern?.status || "typed").toUpperCase()}</Chip></label>
                <label title={tx("On a wall: long side along the wall (horizontal) or up the wall (vertical)")}>{tx("walls")}{" "}<select aria-label={tx("orientation")} style={sel} value={ts.orientation || "horizontal"} onChange={(e) => typed("orientation", e.target.value === "horizontal" ? null : e.target.value)}>
                  <option value="horizontal">{tx("long side horizontal")}</option><option value="vertical">{tx("long side vertical")}</option></select></label>
                <label title={tx("balanced = no sub-half-tile slivers, cuts balanced on opposite walls; start full = full tile at the origin")}>{tx("start")}{" "}<select aria-label={tx("edge strategy")} style={sel} value={ts.edge_strategy || "balanced"} onChange={(e) => typed("edge_strategy", e.target.value)}>
                  <option value="balanced">{tx("balanced cuts")}</option><option value="start_full">{tx("full at origin")}</option></select></label>
                <label title={tx("Where a straight cut's offcut may be reused: within one room / wall (×N units each), across every room and wall of this product on the job, or never")}>{tx("offcuts")}{" "}<select aria-label={tx("reuse scope")} style={sel} value={ts.reuse?.scope || "room"} onChange={(e) => typed("reuse", { ...(ts.reuse || {}), scope: e.target.value })}>
                  <option value="room">{tx("reuse in the room")}</option><option value="job">{tx("reuse across the job")}</option><option value="none">{tx("no reuse")}</option></select></label>
                <label title={tx("Wrap = the pattern runs on around a corner (a tile cut at the corner serves both walls). Each wall on its own = every wall lays its own balanced layout. A run can override this in ▥ Wall elevations. The result below shows both wastes.")}>{tx("corners")}{" "}<select aria-label={tx("corner mode")} name="tile-corner-mode" style={sel} value={ts.wall_corner_mode === "reset" ? "reset" : "wrap"} onChange={(e) => typed("wall_corner_mode", e.target.value, "corners")}>
                  <option value="wrap">{tx("wrap the pattern around corners")}</option><option value="reset">{tx("lay each wall on its own")}</option></select>
                  <Chip status={ts.sources?.corners?.status === "carried" ? "assumed" : "typed"} title={srcTitle(ts.sources?.corners) || tx("the estimator's pick")}>{ts.sources?.corners?.status === "carried" ? tx("CARRIED") : "TYPED"}</Chip></label>
              </div>
              {(agg?.chips || []).map((c, i) => <div key={i} style={{ marginTop: 4, fontSize: 11, color: (CHIP[c.kind] || CHIP.warn)[0] }}>{c.kind === "assumed" ? "⚑" : "·"} {c.text}</div>)}
              {(agg?.errors || []).map((e, i) => <div key={i} data-tile-error={e.code} style={{ marginTop: 4, fontSize: 11.5, color: "#b03a26", fontWeight: 600 }}>⛔ {e.message}</div>)}
            </div>

            {setupEnabled&&prim&&<TileDirectionChoices input={comparisonInput} conditionId={cid} onApply={angle=>typed("rotation_deg",angle,"rotation")}/>}
            {/* what the layout figured */}
            {prim && product && (
              <div data-tile-result style={{ border: "1px solid var(--ink-faint)", padding: 8, marginBottom: 10 }}>
                <table style={{ width: "100%", borderCollapse: "collapse", ...mono, fontSize: 11.5 }}>
                  <tbody>
                    <tr><td>{tx("pieces laid")}</td><td style={{ textAlign: "right" }}><b>{n0(prim.full)}</b> {" "}<Tx k={"full · <0/> cut · <1/> corner"} c={[<b>{n0(prim.cut)}</b>, <b>{n0(prim.corner)}</b>]} /></td></tr>
                    <tr><td>{tx("tiles bought (one per full piece and per cut")}{ts.reuse?.scope !== "none" ? tx(", offcuts reused") : ""})</td><td style={{ textAlign: "right" }}><b>{n0(prim.whole)}</b> {" "}<Tx k={"tiles = <0><1/> SF</0>"} c={[<b />, n1(prim.orderSf)]} />{prim.safe !== prim.whole ? <span style={{ color: "var(--ink-muted)" }}>{" "}{tx("(no reuse:")}{" "}{n0(prim.safe)})</span> : null}</td></tr>
                    <tr><td>{tx("laid net")}</td><td style={{ textAlign: "right" }}>{n1(prim.netSf)} SF</td></tr>
                    <tr style={{ borderTop: "1px solid var(--ink-faint)" }}><td title={tx("SF of tile bought per SF laid — the ratio the estimate line and the company 8% both speak")}><b>{tx("order over the laid net")}</b></td><td style={{ textAlign: "right" }}><b>{pct(prim.wastePct)}</b></td></tr>
                    <tr><td title={tx("tiles bought × their pitch (tile + joint) ÷ the laid net − 1: the material the cuts and offcuts throw away")}>{tx("cut waste (joints netted out)")}</td><td style={{ textAlign: "right" }}>{pct(prim.cutWastePct)}</td></tr>
                    <tr><td style={{ color: "var(--ink-muted)" }}><Tx k={"vs company <0/> (net × 1.08)"} c={[pct(COMPANY_WASTE_PCT)]} /></td><td style={{ textAlign: "right", color: "var(--ink-muted)" }}>{n1(prim.netSf * (1 + COMPANY_WASTE_PCT))}{" "}{tx("SF → the layout needs")}{" "}{prim.orderSf >= prim.netSf * (1 + COMPANY_WASTE_PCT) ? "+" : "−"}{n1(Math.abs(prim.orderSf - prim.netSf * (1 + COMPANY_WASTE_PCT)))} SF</td></tr>
                    {agg.corners?.folded > 0 && (["wrap", "reset"].map((m) => {
                      const c = agg.corners[m], on = agg.corners.mode === m;
                      return (
                        <tr key={m} data-tile-corners={m} style={m === "wrap" ? { borderTop: "1px solid var(--ink-faint)" } : undefined}>
                          <td title={tx("The same walls laid both ways — the corner option's cost")}>{m === "wrap" ? tx("corners: wrap the pattern around them") : tx("corners: lay each wall on its own")}{on ? <b> ← {agg.corners.overrides ? tx("this condition's pick") : "carried"}</b> : null}</td>
                          <td style={{ textAlign: "right" }}>{n0(c.pieces)} {" "}<Tx k={"tiles = <0/> SF ·"} c={[n1(c.orderSf)]} />{" "} <b>{pct(c.wastePct)}</b></td>
                        </tr>
                      );
                    }))}
                  </tbody>
                </table>
                {agg.corners?.folded > 0 && <div style={{ fontSize: 10.5, color: "var(--ink-muted)", marginTop: 2 }}>{agg.corners.folded} {" "}<Tx k={"wall<0/> turn a corner"} c={[agg.corners.folded === 1 ? "" : "s"]} />{agg.corners.overrides ? " " + tx("· {{overrides}} run{{v1}} set their own corner option (▥ Wall elevations), counted as set", { overrides: agg.corners.overrides, v1: agg.corners.overrides === 1 ? "" : "s" }) : ""}{agg.corners.jobPool ? " " + tx("· the comparison reuses offcuts per wall, not across the job") : ""}.</div>}
                <div style={{ fontSize: 10.5, color: "var(--ink-muted)", marginTop: 2 }} data-tile-no-cartons>{tx("Ordered in tiles and SF. Carton counts wait on the vendor / supplier quote, which gives the carton size.")}</div>
                <div style={{ fontSize: 10.5, color: "var(--ink-muted)", marginTop: 4 }}><Tx k={"The estimate's finish line prices this layout (no % on top) once the canvas sends; labor and setting materials stay on the net. Figured in <0/> ms."} c={[agg.ms]} /></div>
              </div>
            )}

            {/* Decisions the documents leave open */}
            {decisions.length > 0 && (
              <div data-tile-decisions style={{ border: "1px solid #d4a64a", background: "rgba(212,166,74,.10)", padding: 8, marginBottom: 10 }}>
                <div style={{ fontWeight: 700, marginBottom: 4 }}><Tx k={"Needs a decision (<0/>) <1>· option A is carried until answered</1>"} c={[decisions.length, <span style={{ fontWeight: 400, color: "var(--ink-muted)" }} />]} /></div>
                {decisions.map((d) => (
                  <div key={d.id} style={{ borderTop: "1px solid rgba(212,166,74,.45)", padding: "5px 0" }}>
                    <div style={{ fontWeight: 600 }}>{d.body.title}</div>
                    <div style={{ color: "var(--ink-muted)", fontSize: 11 }}>{d.body.context}</div>
                    <div style={{ fontSize: 11, marginTop: 2 }}>{d.body.options.map((o) => `${o.key}. ${o.label}`).join(" · ")}</div>
                    <button name="tile-raise" onClick={() => raise(d)} disabled={raised[d.id] === "raised"} style={{ ...btn(false), marginTop: 4 }}>{raised[d.id] === "raised" ? tx("under Questions ✓") : raised[d.id] === "failed" ? tx("retry — raise under Questions") : tx("Raise under Questions")}</button>
                  </div>
                ))}
              </div>
            )}

            {/* every room / wall laid */}
            {regions.length > 0 && (
              <div style={{ border: "1px solid var(--ink-faint)", padding: 8 }}>
                <div style={{ fontWeight: 700, marginBottom: 4 }}>{tx("Rooms and walls (")}{regions.length})</div>
                <table style={{ width: "100%", borderCollapse: "collapse", ...mono, fontSize: 10.5 }}>
                  <thead><tr style={{ color: "var(--ink-muted)", textAlign: "right" }}><th style={{ textAlign: "left" }}>{tx("where")}</th><th>{tx("size")}</th><th>{tx("net SF")}</th><th>{tx("full")}</th><th>{tx("cut")}</th><th>{tx("corner")}</th><th>{tx("tiles")}</th><th>×</th><th>{tx("ms")}</th></tr></thead>
                  <tbody>{regions.map((r) => (
                    <tr key={r.id} onClick={() => setRegionId(r.id)} style={{ textAlign: "right", cursor: "pointer", borderTop: "1px solid var(--ink-faint)", background: r.id === region?.id ? "rgba(37,99,235,.08)" : "transparent" }}>
                      <td style={{ textAlign: "left" }}>{r.error ? "⛔ " : ""}{r.kind === "floor" ? (rooms.find((x) => x.id === r.id)?.name || "floor") : `${r.strip?.wallName || "wall"} ${r.strip?.kind === "return" ? r.strip.label : `F${(r.strip?.faceIds || []).map((f) => f.split(":f").pop()).join("-")}`}`}</td>
                      <td>{r.strip ? `${dimLabel(r.strip.L)}×${dimLabel(r.strip.H)}` : ""}</td>
                      <td>{n1(r.netSf)}</td><td>{r.counts?.full ?? "—"}</td><td>{r.counts?.cut ?? "—"}</td><td>{r.counts?.corner ?? "—"}</td><td><b>{r.whole ?? "—"}</b></td><td>{r.copies}</td><td>{r.ms ?? ""}</td>
                    </tr>
                  ))}</tbody>
                </table>
                {region && !region.error && (
                  <div style={{ marginTop: 8 }}>
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", fontSize: 11 }}>
                      <span>{region.kind === "floor" ? tx("origin {{v1}} ({{map2}}){{v2}}", { v1: region.pinned ? tx("pinned") : tx("balanced"), map2: region.origin.map((v) => dimLabel(v)).join(", "), v2: region.search?.solves ? " " + tx("· {{solves}} solves in {{ms}} ms", { solves: region.search.solves, ms: region.search.ms }) : region.search?.memo ? " " + tx("· remembered") : "" }) : tx("{{v1}}{{v2}} · {{v3}} tiles cut at a corner", { v1: region.mode === "reset" ? tx("each wall on its own") : tx("wrapped around corners"), v2: region.strip?.cornerMode ? " " + tx("(set on the run)") : "", v3: region.foldCuts || 0 })}</span>
                      {onFocusRegion && region.kind === "floor" && <button onClick={() => onFocusRegion(region)} style={btn(false)}>{tx("on the plan")}</button>}
                    </div>
                    {region.kind === "floor" && <FloorPreview region={region} room={room} color={cond.color ? `${cond.color}55` : "#dfe3e8"} />}
                    {region.kind === "wall" && <div style={{ fontSize: 11, color: "var(--ink-muted)" }}>{tx("This wall's tile is drawn on its developed elevation — open ▥ Wall elevations.")}</div>}
                    {region.cuts?.length > 0 && (
                      <details style={{ marginTop: 6 }}><summary style={{ cursor: "pointer", fontSize: 11 }}><Tx k={"cut list (<0/> cuts"} c={[region.cuts.reduce((n, c) => n + c.count, 0)]} />{region.copies > 1 ? `, ×${region.copies}` : ""})</summary>
                        <table style={{ ...mono, fontSize: 10.5, borderCollapse: "collapse" }}><tbody>{region.cuts.slice(0, 40).map((c, i) => <tr key={i}><td style={{ paddingRight: 10 }}>{c.w_in}″ × {c.h_in}″{c.lShaped ? " " + tx("(L)") : ""}{c.corner ? " corner" : ""}</td><td>× {c.count}</td></tr>)}</tbody></table>
                      </details>
                    )}
                  </div>
                )}
              </div>
            )}
          </>
        )}
      </div>
    </div>
  );
}
