// QuickTakeoffPanel — the whole left rail in Quick takeoff mode.
//
// Pick or type a tag, draw an area / line / count, read the quantities. That is
// the entire surface: no build-up, pricing, roll/tile, alternates, Decisions,
// supporting materials or review steps (lib/quickTakeoff.js has the why). The
// canvas owns the state; this is presentation plus one text box.
import React, { useEffect, useState } from "react";
import { Icon } from "../brand/icons.jsx";
import { qtyText } from "../lib/quickTakeoff.js";
import { tx } from "../i18n/index.js";

const TOOLS = [
  { id: "area", icon: "area", label: tx("Area"), key: "A", unit: "SF" },
  { id: "linear", icon: "linear", label: tx("Line"), key: "L", unit: "LF" },
  { id: "count", icon: "count", label: tx("Count"), key: "C", unit: "EA" },
];

export default function QuickTakeoffPanel({
  conditions, rows, activeCond, tool, sheetLabel = (k) => k, currentKeys = [],
  toolOk = () => true, readOnly = false, onAddCondition, onPickTag, onActivate, onTool, onExportCsv, onExportXlsx, onSwitchFull,
}) {
  const [draft, setDraft] = useState("");
  const [open, setOpen] = useState(() => window.innerWidth > 600);
  useEffect(() => {
    const narrow = window.matchMedia("(max-width: 600px)");
    const collapse = () => { if (narrow.matches) setOpen(false); };
    narrow.addEventListener("change", collapse);
    return () => narrow.removeEventListener("change", collapse);
  }, []);
  const byId = new Map((rows || []).map((r) => [r.id, r]));
  const listed = (conditions || []).filter((c) => byId.has(c.id) || c.id === activeCond);
  // the tag is picked → hand the keyboard back to the canvas (A / L / C, ↵ to finish a shape)
  const submit = (e) => { e.preventDefault(); if (!draft.trim()) return; onPickTag(draft); setDraft(""); e.currentTarget.querySelector("input")?.blur(); };
  const mono = { fontFamily: "var(--f-mono)", fontVariantNumeric: "tabular-nums" };
  return (
    <div data-quick-panel data-tour="canvas-conditions"
      style={{ width: open ? 256 : 46, flexShrink: 0, display: "flex", flexDirection: "column", borderRight: "1px solid var(--ink-faint)", background: "var(--paper-bright)", overflow: "hidden" }}>
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", padding: "8px 10px 6px 12px", borderBottom: "1px solid var(--ink-faint)" }}>
        {open && <span style={{ fontSize: 11.5, color: "var(--ink-muted)" }}>{tx("Quick takeoff")}</span>}
        {open && <button type="button" name="quick-switch-full" onClick={onSwitchFull}
          title={tx("Switch to Full — every tag is already a condition and everything drawn is kept; build-ups, pricing and the rest come back")}
          style={{ padding: "3px 8px", border: "1px solid var(--ink-faint)", background: "transparent", color: "var(--ink)", cursor: "pointer", fontSize: 11 }}>{tx("Full →")}</button>}
        <button type="button" className="cv-icon-btn" aria-label={open ? tx("Collapse quick takeoff panel") : tx("Expand quick takeoff panel")} aria-expanded={open} onClick={() => setOpen(value => !value)}>
          <Icon name={open ? "chevronLeft" : "chevronRight"} size={13} />
        </button>
      </div>

      <div style={{ display: open ? "contents" : "none" }}>
      <form onSubmit={submit} style={{ padding: "10px 10px 6px", display: "flex", gap: 6 }}>
        <input name="quick-tag" list="quick-tags" value={draft} disabled={readOnly} onChange={(e) => setDraft(e.target.value)}
          placeholder={tx("Tag — e.g. CPT-1, RB-1")} aria-label={tx("Pick or type a tag")} autoComplete="off"
          style={{ flex: 1, minWidth: 0, padding: "6px 8px", border: "1px solid var(--ink-faint)", background: "var(--paper)", color: "var(--ink)", fontSize: 12.5, ...mono }} />
        <datalist id="quick-tags">{(conditions || []).map((c) => <option key={c.id} value={c.finish_tag} />)}</datalist>
        <button type="submit" name="quick-tag-go" disabled={readOnly} title={tx("Use this tag (↵) — an existing tag is picked, a new one is created")}
          style={{ padding: "6px 10px", border: "none", background: "var(--ink)", color: "var(--paper-bright)", cursor: "pointer", fontSize: 12, fontWeight: 700 }}>↵</button>
      </form>

      <button type="button" aria-label={tx("Add a condition")} disabled={readOnly} className="ot-btn ot-btn-sm" style={{ margin: "0 10px 8px" }} onClick={onAddCondition}>{tx("Create condition")}</button>

      <div role="toolbar" aria-label={tx("Draw")} style={{ display: "flex", gap: 6, padding: "2px 10px 10px" }}>
        {TOOLS.map((t) => {
          const on = tool === t.id, ok = toolOk(t.id);
          return (
            <button key={t.id} type="button" name={`quick-tool-${t.id}`} disabled={!ok} onClick={() => onTool(t.id)} aria-pressed={on}
              title={ok ? `${t.label} (${t.key}) — ${t.unit}` : tx("This tag measures another way")}
              style={{ flex: 1, display: "inline-flex", alignItems: "center", justifyContent: "center", gap: 5, padding: "6px 4px", cursor: ok ? "pointer" : "default", opacity: ok ? 1 : 0.4, fontSize: 12, fontWeight: 600,
                border: `1px solid ${on ? "var(--cobalt)" : "var(--ink-faint)"}`, background: on ? "var(--cobalt)" : "transparent", color: on ? "var(--paper-bright)" : "var(--ink)" }}>
              <Icon name={t.icon} size={13} />{t.label}
            </button>
          );
        })}
      </div>

      <div style={{ flex: 1, overflowY: "auto", minHeight: 0, borderTop: "1px solid var(--ink-faint)" }}>
        {!listed.length && (
          <div style={{ padding: "14px 12px", fontSize: 12, color: "var(--ink-muted)", lineHeight: 1.5 }}>
            {tx("Type a tag above and press ↵, then draw. Quantities show up here as you go.")}
          </div>
        )}
        {listed.map((c) => {
          const r = byId.get(c.id);
          const on = c.id === activeCond;
          return (
            <div key={c.id} data-quick-row={c.finish_tag} style={{ borderBottom: "1px solid var(--divider-soft, var(--ink-faint))", background: on ? "var(--paper-cream)" : "transparent", borderLeft: `3px solid ${on ? "var(--cobalt)" : "transparent"}` }}>
              <button type="button" onClick={() => onActivate(c.id)} title={tx("Draw on {{finish_tag}}", { finish_tag: c.finish_tag })}
                style={{ width: "100%", display: "flex", alignItems: "center", gap: 8, padding: "8px 10px 4px 9px", border: "none", background: "transparent", color: "var(--ink)", cursor: "pointer", textAlign: "left" }}>
                <span style={{ width: 10, height: 10, flexShrink: 0, background: c.color || "var(--ink-faint)" }} />
                <span style={{ ...mono, fontWeight: 700, fontSize: 12.5, flex: 1, minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{c.finish_tag}</span>
                <span data-quick-total style={{ ...mono, fontSize: 12, fontWeight: 700 }}>{r ? qtyText(r.total) : "—"}</span>
              </button>
              {r && r.sheets.map((q) => (
                <div key={q.key} style={{ display: "flex", gap: 8, padding: "0 10px 4px 27px", ...mono, fontSize: 10.5, color: currentKeys.includes(q.key) ? "var(--ink)" : "var(--ink-muted)" }}>
                  <span style={{ flex: 1, minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{sheetLabel(q.key)}</span>
                  <span>{qtyText(q)}</span>
                </div>
              ))}
              {r && <div style={{ height: 4 }} />}
            </div>
          );
        })}
      </div>

      <div style={{ display: "flex", gap: 6, padding: "8px 10px", borderTop: "1px solid var(--ink-faint)" }}>
        <span style={{ fontSize: 11.5, color: "var(--ink-muted)", alignSelf: "center", marginRight: "auto" }}>{tx("Export")}</span>
        <button type="button" name="quick-export-csv" onClick={onExportCsv} disabled={!rows?.length}
          style={{ padding: "4px 10px", border: "1px solid var(--ink-faint)", background: "transparent", color: "var(--ink)", cursor: "pointer", fontSize: 11.5, opacity: rows?.length ? 1 : 0.4 }}>CSV</button>
        <button type="button" name="quick-export-xlsx" onClick={onExportXlsx} disabled={!rows?.length}
          style={{ padding: "4px 10px", border: "1px solid var(--ink-faint)", background: "transparent", color: "var(--ink)", cursor: "pointer", fontSize: 11.5, opacity: rows?.length ? 1 : 0.4 }}>Excel</button>
      </div>
      </div>
    </div>
  );
}
