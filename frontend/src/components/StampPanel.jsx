// StampPanel — the stamp palette (the tool-chest). A floating, workspace-
// global panel (like the markup panel it swaps with on the left edge): the
// shared stamp library, one row per stamp with a live geometric preview.
// Click "Place" to arm a stamp — the next canvas click(s) drop it as normal,
// editable markups. Save the selected markup as a new stamp; export / import
// the whole library as JSON so a crew shares one standard set.
//
// The library and every mutation live in the PARENT (TakeoffCanvas); this view
// is pure presentation. Contract:
//   <StampPanel library armedStamp selectedMarkup
//     onArm(stamp) onSaveSelected(markup) onDelete(id) onRename(id,name)
//     onExport() onImport(file) onImportSvg(file) onClose />
import React, { useMemo, useRef, useState } from "react";
import { Icon } from "../brand/icons.jsx";
import { arrowheadPath } from "../lib/geometry.js";
import { tx } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";
import { transformPath } from "../lib/os/svgpath.js";

// Live preview of a stamp's elements in a small box. Element coords are OFFSETS
// (fractions of sheet w/h) from the anchor; K maps them into preview px, so a
// direction arrow reads as an arrow, an approval stamp as a labeled box.
function StampPreview({ elements = [], w = 54, h = 34 }) {
  const K = 190, cx = w / 2, cy = h / 2;
  const mx = (dx) => cx + dx * K, my = (dy) => cy + dy * K;
  return (
    <svg width={w} height={h} viewBox={`0 0 ${w} ${h}`} style={{ flex: "none", background: "var(--paper-cream)", border: "1px solid var(--ink-faint)" }}>
      {elements.map((el, i) => {
        const col = el.color || "#1f3fc7";
        if (el.type === "arrow" && el.from && el.to) {
          const [fx, fy] = [mx(el.from[0]), my(el.from[1])], [tx, ty] = [mx(el.to[0]), my(el.to[1])];
          return <g key={i}><line x1={fx} y1={fy} x2={tx} y2={ty} stroke={col} strokeWidth={1.4} strokeDasharray={el.line_style === "dashed" ? "3 2" : undefined} /><path d={arrowheadPath(fx, fy, tx, ty, 5)} fill={col} /></g>;
        }
        if (el.type === "bubble" && el.at) {
          return <g key={i}><circle cx={mx(el.at[0])} cy={my(el.at[1])} r={Math.max(4, (Number(el.r) || 0.02) * K)} fill="none" stroke={col} strokeWidth={1.4} />{el.text ? <text x={mx(el.at[0])} y={my(el.at[1])} fill={col} fontSize={8} fontWeight="700" textAnchor="middle" dominantBaseline="central">{el.text}</text> : null}</g>;
        }
        if ((el.type === "highlight" || el.type === "cloud") && el.rect) {
          const x0 = mx(Math.min(el.rect[0][0], el.rect[1][0])), y0 = my(Math.min(el.rect[0][1], el.rect[1][1]));
          const x1 = mx(Math.max(el.rect[0][0], el.rect[1][0])), y1 = my(Math.max(el.rect[0][1], el.rect[1][1]));
          return <g key={i}><rect x={x0} y={y0} width={x1 - x0} height={y1 - y0} fill={el.type === "highlight" ? col + "22" : "none"} stroke={col} strokeWidth={1.2} strokeDasharray={el.type === "cloud" ? "2 1.5" : undefined} />{el.text ? <text x={(x0 + x1) / 2} y={(y0 + y1) / 2} fill={col} fontSize={6} fontWeight="700" textAnchor="middle" dominantBaseline="central">{el.text}</text> : null}</g>;
        }
        if ((el.type === "callout" || el.type === "text") && el.at) {
          return <g key={i}>{el.type === "callout" && el.target ? <line x1={mx(el.target[0])} y1={my(el.target[1])} x2={mx(el.at[0])} y2={my(el.at[1])} stroke={col} strokeWidth={1.2} /> : null}<text x={mx(el.at[0])} y={my(el.at[1])} fill={col} fontSize={9} fontWeight="700" textAnchor="middle" dominantBaseline="central">{el.text || "T"}</text></g>;
        }
        if (el.type === "svg" && el.path && Array.isArray(el.vb)) {
          // a vector symbol (an imported .svg): the viewBox fitted into ~80% of the thumbnail
          const [vw, vh] = el.vb;
          if (!(vw > 0 && vh > 0)) return null;
          const s = Math.min((w * 0.8) / vw, (h * 0.8) / vh);
          const bw = vw * s, bh = vh * s, x0 = (w - bw) / 2, y0 = (h - bh) / 2;
          const fillOn = el.fill && el.fill !== "none";
          return <path key={i} d={transformPath(el.path, (lx, ly) => [x0 + lx * s, y0 + ly * s])} fill={fillOn ? el.fill : "none"} stroke={col} strokeWidth={1} strokeLinejoin="round" />;
        }
        return null;   // unknown types draw nothing
      })}
    </svg>
  );
}

export default function StampPanel({ library = { stamps: [], sets: [] }, armedStamp, selectedMarkup, onArm, onSaveSelected, onDelete, onRename, onExport, onImport, onImportSvg, onClose }) {
  const [setFilter, setSetFilter] = useState("all");   // "all" | set id
  const [editId, setEditId] = useState(null);
  const fileRef = useRef(null);

  const stampById = useMemo(() => new Map(library.stamps.map((s) => [s.id, s])), [library.stamps]);
  const shown = useMemo(() => {
    if (setFilter === "all") return library.stamps;
    const set = library.sets.find((s) => s.id === setFilter);
    return set ? set.stampIds.map((id) => stampById.get(id)).filter(Boolean) : [];
  }, [setFilter, library.stamps, library.sets, stampById]);

  const ctrl = { padding: "3px 8px", border: "1px solid var(--ink-faint)", background: "transparent", cursor: "pointer", fontSize: 11 };
  const chip = (id, label) => {
    const on = setFilter === id;
    return (
      <button key={id} onClick={() => setSetFilter(id)}
        style={{ padding: "2px 8px", border: `1px solid ${on ? "var(--cobalt)" : "var(--ink-faint)"}`, background: on ? "var(--cobalt)" : "transparent", color: on ? "#fff" : "var(--ink)", cursor: "pointer", fontSize: 11 }}>
        {label}
      </button>
    );
  };

  return (
    <div role="region" aria-label={tx("Stamp palette")} style={{ position: "absolute", left: 14, top: 14, width: 340, maxHeight: "calc(100% - 28px)", overflow: "auto", background: "var(--paper-bright)", border: "1px solid var(--cobalt)", borderRadius: 0, boxShadow: "0 6px 22px rgba(0,0,0,.16)", zIndex: 7, fontSize: 12.5 }}>
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", padding: "9px 12px", borderBottom: "1px solid var(--ink-faint)", background: "var(--cobalt)", color: "#fff" }}>
        <strong>{tx("Stamps · palette")}</strong>
        <span style={{ display: "flex", alignItems: "center", gap: 8 }}>
          <button onClick={onExport} title={tx("Export the stamp library as JSON")} style={{ ...ctrl, border: "1px solid rgba(255,255,255,.5)", color: "#fff" }}>{tx("Export")}</button>
          <button onClick={() => fileRef.current?.click()} title={tx("Import a stamp library (.json, merges — same ids replace) or a vector symbol (.svg, added as a stamp)")} style={{ ...ctrl, border: "1px solid rgba(255,255,255,.5)", color: "#fff" }}>{tx("Import")}</button>
          <input name="stamp-import-file" ref={fileRef} type="file" accept="application/json,.json,image/svg+xml,.svg" style={{ display: "none" }}
            onChange={(e) => { const f = e.target.files?.[0]; if (f) { const isSvg = /\.svg$/i.test(f.name) || f.type === "image/svg+xml"; if (isSvg) onImportSvg?.(f); else onImport(f); } e.target.value = ""; }} />
          <button aria-label={tx("Close stamp palette")} onClick={onClose} style={{ background: "none", border: "none", color: "#fff", fontSize: 16, cursor: "pointer" }}>×</button>
        </span>
      </div>

      <div style={{ padding: "8px 10px", color: "var(--ink-muted)" }}>
        {armedStamp
          ? <span><Tx k={"<0>“<1/>” armed</0> — click the plan to place it. Esc to cancel."} c={[<b style={{ color: "var(--cobalt)" }} />, armedStamp.name]} /></span>
          : <span><Tx k={"Click <0>Place</0> on a stamp, then click the plan. Placed stamps are normal, editable markups — shared by the whole team."} c={[<b />]} /></span>}
      </div>

      {/* set filter — the model carries StampSets; the palette groups by them */}
      {library.sets.length > 0 && (
        <div style={{ display: "flex", gap: 6, flexWrap: "wrap", padding: "0 10px 8px" }}>
          {chip("all", "All")}
          {library.sets.map((s) => chip(s.id, s.name || "Set"))}
        </div>
      )}

      {/* define: save the selected markup as a new stamp */}
      <div style={{ padding: "0 10px 10px", borderBottom: "1px solid var(--ink-faint)" }}>
        <button onClick={() => selectedMarkup && onSaveSelected(selectedMarkup)} disabled={!selectedMarkup}
          title={selectedMarkup ? tx("Save the selected markup as a reusable stamp") : tx("Select a markup on the canvas first (Select tool)")}
          style={{ ...ctrl, width: "100%", padding: "6px 8px", color: selectedMarkup ? "var(--cobalt)" : "var(--ink-muted)", fontWeight: 600, cursor: selectedMarkup ? "pointer" : "not-allowed" }}>
          <Icon name="plus" size={12} />{" "}{tx("Save selected markup as stamp")}
        </button>
      </div>

      {shown.length === 0 && <div style={{ padding: "12px", color: "var(--ink-muted)" }}>{tx("No stamps here yet.")}</div>}
      {shown.map((s) => {
        const armed = armedStamp?.id === s.id;
        return (
          <div key={s.id} style={{ display: "flex", alignItems: "center", gap: 10, padding: "10px 12px", borderTop: "1px solid var(--ink-faint)", background: armed ? "color-mix(in srgb, var(--cobalt) 7%, transparent)" : "transparent" }}>
            <StampPreview elements={s.elements} />
            <div style={{ flex: 1, minWidth: 0 }}>
              {editId === s.id ? (
                <input name="stamp-rename" autoComplete="off" autoFocus defaultValue={s.name}
                  onKeyDown={(e) => { if (e.key === "Enter") { onRename(s.id, e.currentTarget.value); setEditId(null); } else if (e.key === "Escape") setEditId(null); }}
                  onBlur={(e) => { onRename(s.id, e.currentTarget.value); setEditId(null); }}
                  style={{ width: "100%", fontSize: 12.5, padding: "1px 4px", border: "1px solid var(--cobalt)", outline: "none" }} />
              ) : (
                <div style={{ fontWeight: 600, color: "var(--ink)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }} title={s.name}>{s.name}</div>
              )}
              <div style={{ fontSize: 10.5, color: "var(--ink-muted)" }}>{s.elements.length}{" "}{tx("element")}{s.elements.length === 1 ? "" : "s"}</div>
            </div>
            <button onClick={() => onArm(s)} title={tx("Arm this stamp for placement")}
              style={{ ...ctrl, color: armed ? "#fff" : "var(--cobalt)", background: armed ? "var(--cobalt)" : "transparent", border: "1px solid var(--cobalt)", fontWeight: 600 }}>
              {armed ? tx("Armed") : tx("Place")}
            </button>
            <button onClick={() => setEditId((id) => (id === s.id ? null : s.id))} title={tx("Rename stamp")} style={{ border: "none", background: "none", cursor: "pointer", color: "var(--ink-muted)" }}>✎</button>
            <button onClick={() => { if (window.confirm(tx("Delete stamp “{{name}}”?", { name: s.name }))) onDelete(s.id); }} title={tx("Delete stamp")} style={{ border: "none", background: "none", cursor: "pointer", color: "var(--c-danger)" }}>🗑</button>
          </div>
        );
      })}
    </div>
  );
}
