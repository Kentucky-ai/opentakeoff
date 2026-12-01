// SPDX-License-Identifier: AGPL-3.0-only — includes code ported from OpenTakeoff (Kentucky AI and contributors); see THIRD-PARTY-NOTICES.md
// Layer panel (OpenTakeoff #85 phase 2, ported in phase 5) — the docked right-rail surface for a sheet's PDF layer
// table (Optional Content Groups): every layer the drawing STATES, with its classified role (lib/layers.js), and a
// per-layer Auto / Wall / Off control feeding One-Click's mask (role short-circuit) — "ignore demolition and
// furniture for my clicks". Display is untouched: this governs what a flood treats as boundary, never what the
// sheet renders.
//
// The rail button that opens it renders ONLY when an open sheet carries layers (most exporters flatten Optional
// Content). A pure view: the classified tables and the override map live in the canvas (persisted per sheet as the
// additive `layer_overrides` key); every change goes up through onOverride.
import { Icon } from "../brand/icons.jsx";
import { autoLayerMeaning } from "../lib/layers.js";
import { tx } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

// stated-role chip copy + tint; demolition reads as the hazard it is (traced as a wall it is a confident wrong number)
const ROLE_LABEL = {
  boundary: "boundary", structure: "structure", "finish-pattern": "pattern", door: "door",
  annotation: "annotation", demolition: "demolition", unknown: "unclassified",
};
const ROLE_TINT = {
  boundary: "var(--cobalt)", structure: "var(--ink-soft)", "finish-pattern": "var(--ink-muted)", door: "var(--cobalt)",
  annotation: "var(--ink-muted)", demolition: "var(--c-danger)", unknown: "var(--text-faint)",
};

function LayerRow({ layer: l, override, onOverride }) {
  const seg = (on) => ({
    padding: "2px 8px", border: `1px solid ${on ? "var(--cobalt)" : "var(--ink-faint)"}`,
    background: on ? "var(--cobalt)" : "transparent", color: on ? "var(--paper-bright)" : "var(--ink-muted)",
    cursor: "pointer", fontSize: 10.5, fontFamily: "var(--f-mono)", lineHeight: 1.5,
  });
  const conf = Math.round((l.confidence || 0) * 100);
  return (
    <div data-layer-row={l.id} style={{ padding: "7px 12px", borderBottom: "1px solid var(--divider-soft)" }}
      title={tx("{{v1}} — {{seg_count}} segment{{v2}} on this sheet\nStated role: {{v3}}{{v4}}{{v5}}", { v1: l.name || l.id, seg_count: l.seg_count, v2: l.seg_count === 1 ? "" : "s", v3: ROLE_LABEL[l.role] || l.role, v4: conf ? " " + tx("({{conf}}% sure)", { conf }) : "", v5: l.visible === false ? "\n" + tx("Hidden in the drawing's default view — Auto excludes it") : "" })}>
      <div style={{ display: "flex", alignItems: "baseline", gap: 8 }}>
        <b style={{ flex: 1, fontFamily: "var(--f-mono)", fontSize: 11.5, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{l.name || l.id}</b>
        <span style={{ fontFamily: "var(--f-mono)", fontSize: 9.5, color: "var(--ink-muted)", flexShrink: 0 }}>{l.seg_count}</span>
      </div>
      <div style={{ display: "flex", alignItems: "center", gap: 6, marginTop: 4 }}>
        <span style={{ fontFamily: "var(--f-mono)", fontSize: 9.5, letterSpacing: "0.08em", textTransform: "uppercase", color: ROLE_TINT[l.role] || "var(--ink-muted)" }}>
          {ROLE_LABEL[l.role] || l.role}{l.visible === false ? " · hidden" : ""}
        </span>
        <span style={{ flex: 1 }} />
        <button type="button" onClick={() => onOverride(null)} style={seg(!override)} aria-pressed={!override}
          title={tx("Auto — follow the stated role: {{autoLayerMeaning}}", { autoLayerMeaning: autoLayerMeaning(l) })}>{tx("auto")}</button>
        <button type="button" onClick={() => onOverride(override === "include" ? null : "include")} style={seg(override === "include")} aria-pressed={override === "include"}
          title={tx("Wall — treat this layer's ink as hard boundary (a fill stops at it)")}>{tx("wall")}</button>
        <button type="button" onClick={() => onOverride(override === "exclude" ? null : "exclude")} style={seg(override === "exclude")} aria-pressed={override === "exclude"}
          title={tx("Off — ignore this layer's ink entirely (a fill passes through it)")}>{tx("off")}</button>
      </div>
    </div>
  );
}

export default function LayerPanel({
  entries,     // [{ key, label, layers: LayerInfo[], overrides: { ocgId: "include"|"exclude" } }] — open sheets with layers
  onOverride,  // (sheetKey, ocgId, "include"|"exclude"|null) — null returns the layer to Auto
  onReset,     // (sheetKey) — clear every override on the sheet
  onClose,
  readOnly = false,
}) {
  return (
    <div data-layer-panel style={{ width: 300, flexShrink: 0, display: "flex", flexDirection: "column", borderLeft: "1px solid var(--ink-faint)", background: "var(--paper-bright)", overflow: "hidden", minHeight: 0 }}>
      <div style={{ display: "flex", alignItems: "center", gap: 8, padding: "9px 12px", background: "var(--ink)", color: "var(--paper-cream)" }}>
        <Icon name="layers" size={15} />
        <strong style={{ flex: 1, fontSize: 12.5 }}>{tx("Layers")}</strong>
        <button type="button" onClick={onClose} aria-label={tx("Close layers")} title={tx("Close panel")} style={{ border: "none", background: "transparent", color: "var(--paper-cream)", fontSize: 16, cursor: "pointer", padding: "0 2px" }}>×</button>
      </div>
      <div style={{ padding: "8px 12px", borderBottom: "1px solid var(--ink-faint)", fontSize: 11, lineHeight: 1.5, color: "var(--ink-muted)" }}>
        <Tx k={"What the drawing states each ink is — feeds One-Click on these sheets. <0>Wall</0> stops a fill, <1>Off</1> is passed through, <2>Auto</2> follows the stated role. The sheet itself draws unchanged."} c={[<b />, <b />, <b />]} />
      </div>
      <div style={{ flex: 1, overflow: "auto", fontSize: 12 }}>
        {entries.map(({ key, label, layers, overrides }) => (
          <div key={key} data-layer-sheet={key}>
            {entries.length > 1 && (
              <div className="t-label" style={{ padding: "8px 12px 4px", borderBottom: "1px solid var(--divider-soft)" }}>{label}</div>
            )}
            {layers.map((l) => (
              <LayerRow key={l.id} layer={l} override={overrides[l.id]}
                onOverride={(state) => !readOnly && onOverride(key, l.id, state)} />
            ))}
            {Object.keys(overrides).length > 0 && !readOnly && (
              <div style={{ padding: "6px 12px", borderBottom: "2px solid var(--ink-faint)" }}>
                <button type="button" onClick={() => onReset(key)}
                  style={{ border: "none", background: "none", color: "var(--ink-muted)", cursor: "pointer", fontSize: 11, padding: 0, textDecoration: "underline" }}
                  title={tx("Return every layer on this sheet to Auto")}>{tx("Reset to stated roles")}</button>
              </div>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}
