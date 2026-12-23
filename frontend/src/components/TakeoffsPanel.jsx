// TakeoffsPanel — the docked conditions panel on the canvas's right edge
// (reflows the canvas, not an overlay): every condition with its running
// totals and the grouped All · By sheet · By label views, plus the condition
// Plays library, the materials-library favorites, and the shape-labels
// manager. Replaces the old absolute-overlay Takeoffs panel wholesale.
//
// Memo contract: the canvas re-renders ~11Hz during pan/zoom (the tf mirror)
// and on crosshair/status churn — this whole subtree must skip those renders.
// React.memo works only if every prop holds identity: the canvas passes STABLE
// forwarders (minted once over a live ref — see panelHandlersRef in
// TakeoffCanvas.jsx) and memoized data props (visRowById); the state arrays
// (conditions/shapes/plays/…) only change identity on real edits.
//
// View state lives HERE (active tab, grouped-view choice, filter, collapsed
// tag-family groups, the ⌘/⇧ multi-select + bulk-waste draft, the materials
// expander): search keystrokes and bulk inputs re-render only the panel. Four
// couplings reach back to the canvas:
//   · `epoch` — hydrate (mount load or revision restore) bumps it and an
//     effect clears the filter/selection/collapsed-groups in place. An effect,
//     not a `key` remount: the active tab and resize width survive a restore.
//   · `openMaterialsRef` — the canvas registers "open the materials editor
//     for the active condition" here (the condition bar's Materials button,
//     Populate typical, and applyPlay all land the user in the editor).
//   · `clearSelectionRef` — the canvas dismisses a live bulk selection through
//     this ref on ANY activation or shape-selection change (chips, hotkeys,
//     applyPlay, marquee). Bulk MUTATIONS stay in the canvas: onBulkWaste /
//     onBulkColor / onBulkDelete take the LIVE id set computed here
//     (liveChecked derives from the conditions prop, so a checked id deleted
//     elsewhere is inert by construction).
//   · resize — mid-drag the width goes straight to the panel root's DOM node
//     (no state, no re-render); the pref commits ONCE on release.
//
// The panel stays MOUNTED while collapsed (open=false renders null), so all of
// that transient state survives a collapse/expand round-trip.

import { slabOutlineOf, slabOutlinePatch } from "../lib/slabOutline.js";
import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Icon } from "../brand/icons.jsx";
import { areaVal, areaUnit, lenVal, lenUnit } from "../lib/units.js";
import { unitConv, sheetGroupedRows, labelGroupedRows } from "../lib/totals.js";
import { shapeLabelValue } from "../lib/shapeLabels.js";
import { PALETTE, HatchSwatch } from "./hatches.jsx";
import { weightRow } from "../lib/steelWeight.js";
import { sourceChip } from "../lib/docSources.js";
import { ftIn } from "../lib/units.js";
import { isRollType, rollSetupOf, rollQtyForUnit, patternDropFraction } from "../lib/rollgoods.js";
// the grout inputs' spoken names (decision j)
const GROUT_FIELD = { tile_l_in: "tile length (in)", tile_w_in: "tile width (in)", tile_t_in: "tile thickness (in)", joint_in: "joint width (in)" };
// where a cut plan's roll width came from (decision h): the estimator's roll setup, the item, or the 12' default
const ROLL_WIDTH_SOURCE = { setup: "condition setup", item: "width from the item", default: "default: the item states no width" };
import { wasteSourceOf, wasteStamp, patternWasteOf, parseWastePct } from "../lib/waste.js";
import MaterialPicker from "./MaterialPicker.jsx";
import { MEMBRANE_PRESETS, SEAM_TREATMENTS, SPLICE_TREATMENTS, BAND_ROW, membraneProfileFromPreset, guessMembranePreset, maxSplicesOf, spliceTreatmentOf, spliceRuleOf } from "../lib/membranes.js";
import {
  BUILDUP_ROLES, BUILDUP_BASES, BASIS_LABEL, unitForBasis,
  GROUT_DEFAULTS, GROUT_JOINT_MIN, GROUT_JOINT_MAX,
  groutCoverageForRow, groutCoverageUnit, groutParamsForRow, groutCoverageSfPerBag, roundCoverage, baseCourses,
  SEALANT_DEFAULTS, sealantCoverageLfPerTube, groutCoverageStale,
  sourcebookProductsFor, sourcebookProduct, primarySpecRow, normUnit,
} from "../lib/buildup.js";
import { altValue, altPatch, altOptions, altBadge } from "../lib/alternates.js";
import { STAIR_BASIS_KEYS } from "../lib/stairs.js";
import TradeQuantities from "../suites/trades/TradeQuantities.jsx";
import RunBreakdown from "./RunBreakdown.jsx";
import ConditionSummary from "./ConditionSummary.jsx";
import {finishingScopeOptions, scopeRow, hasScopeRow} from "../lib/finishingScope.js";
import PurchaseSetup from "../suites/flooring/components/PurchaseSetup.jsx";
import { purchaseCeil, layoutPurchase } from "../suites/flooring/lib/purchase.js";
import ReportTab from "./ReportTab.jsx";
import { tx, appLocale } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";
import { conditionHeightFt } from "../lib/conditionHeight.js";
import { hotkeyNumber } from "../lib/conditionHotkeys.js";

export const PANEL_MIN_W = 240;
export const PANEL_MAX_W = 560;
export const clampPanelW = (w) => Math.min(PANEL_MAX_W, Math.max(PANEL_MIN_W, w));

// Quick-access palette cap — ≤9 pinned conditions so pins map 1:1 onto the
// 1–9 hotkeys. Canonical home here; TakeoffCanvas imports it.
export const PALETTE_MAX = 9;
// drag-and-drop payload type carrying a condition id — a condition row here is
// a drag SOURCE, the quick-access palette band (TakeoffCanvas) is the drop
// TARGET. Custom MIME so a condition drag never looks like a file drop.
export const CONDITION_DND_MIME = "application/x-spline-condition";

// tag family = the text before the dash (CPT-1 → CPT) — the grouping key for
// the flat view's tag-family grouping. VIEW-ONLY, like sort and search: the
// conditions array order is canonical (1–9 hotkeys are positional and the
// payload serializes it), so nothing here ever reorders the array itself.
const tagFamily = (t) => (String(t || "").split("-")[0].trim().toUpperCase() || "—");
// one module-level collator — localeCompare builds a fresh collator per CALL
// (~56× slower, OT-benchmarked), and natCompare runs n·log n per sorted view
const coll = new Intl.Collator(undefined, { numeric: true, sensitivity: "base" });
const natCompare = (a, b) => coll.compare(String(a), String(b));

const num = (v, d = 1) => v.toLocaleString(appLocale(), { maximumFractionDigits: d });

// add-value input for the labels manager — local draft state, commit on Enter/+
// A waste % box (plumbing trade check 2026-11-21): a number out of 0-100 is refused with a word beside the box and the
// saved waste stays, never clamped to 0 or saved as 500 %. It keeps what is being typed ("-", "1") until it is a value.
export function WasteInput({ name, label, saved, onSave, width }) {
  const [draft, setDraft] = useState(null);
  const [error, setError] = useState("");
  const shown = draft ?? String(saved);
  const change = (raw) => {
    setDraft(raw);
    const r = parseWastePct(raw);
    setError(r.error || "");
    if (r.fraction != null) onSave(r.fraction);
  };
  return (
    <span style={{ display: "inline-flex", flexDirection: "column" }}>
      <input name={name} type="number" step="1" min="0" max="100" value={shown} aria-label={label}
        aria-invalid={error ? true : undefined} title={error || undefined}
        onChange={(e) => change(e.target.value)} onBlur={() => { setDraft(null); setError(""); }}
        style={{ width, padding: "3px 5px", borderRadius: 0, border: `1px solid ${error ? "var(--c-danger, #c0392b)" : "var(--ink-faint)"}`, fontSize: 12 }} />
      {error && <span role="alert" style={{ color: "var(--c-danger, #c0392b)", fontSize: 11, maxWidth: 160 }}>{error}</span>}
    </span>
  );
}

function AddValueInput({ onAdd }) {
  const [v, setV] = useState("");
  const commit = () => { const t = v.trim(); if (t) onAdd(t); setV(""); };
  return (
    <span style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
      <input name="label-add-value" value={v} onChange={(e) => setV(e.target.value)} onKeyDown={(e) => e.key === "Enter" && !e.nativeEvent.isComposing && commit()} placeholder={tx("add label")}
        style={{ padding: "3px 6px", borderRadius: 0, border: "1px solid var(--ink-faint)", fontSize: 12, width: 110 }} />
      <button onClick={commit} title={tx("Add this label to the list")}
        style={{ padding: "2px 7px", borderRadius: 0, border: "1px dashed var(--ink-faint)", background: "transparent", color: "var(--ink-muted)", cursor: "pointer", fontSize: 12 }}>+</button>
    </span>
  );
}

// ── SHEET MEMBRANE row → cut plan (roll engine P7, lib/membranes.js) ──────────
// A KERDI / DITRA row is a coverage row (ceil(area ÷ roll SF)) until the estimator ticks "figure as rolls":
// then it carries a roll_profile, the canvas lays every drop at the roll width across the
// condition's floor regions (×N units nested) and buys each physical roll as the shortest stock
// length that holds its cuts. The readout is the figure the commit sends and the estimate prints —
// one line per stock size. The KERDI-BAND it figures (laps are not banded; butt seams when banded;
// the floor/wall plane change when "band at walls") is what a band row on basis "band LF" buys.
function MembranePlanBox({ row, plan, hasBandRow, onUpdate, onAddBandRow }) {
  const prof = row.roll_profile;
  const inNum = { width: 48, padding: "2px 4px", borderRadius: 0, border: "1px solid var(--ink-faint)", fontSize: 11.5 };
  const n = (v, d = 0) => (Math.round((Number(v) || 0) * 10 ** d) / 10 ** d).toLocaleString(appLocale());
  if (!prof) {
    const guess = guessMembranePreset(row.item);
    if (!guess && row.role !== "membrane") return null;
    return (
      <div style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 11 }}>
        <button name="membrane-figure-rolls" onClick={() => onUpdate({ roll_profile: membraneProfileFromPreset(guess || "kerdi_200"), unit: "roll" })}
          title={tx("Figure this membrane as a CUT PLAN — every drop at the roll's width across this condition's floor regions (×N units nested), bought as real stock roll sizes — instead of area ÷ coverage")}
          style={{ padding: "1px 7px", borderRadius: 0, border: "1px dashed var(--cobalt)", background: "transparent", color: "var(--cobalt)", cursor: "pointer", fontSize: 11 }}>
          {tx("⟲ figure as rolls")}</button>
        <span style={{ color: "var(--ink-muted)" }}>{tx("today: whole rolls off area ÷ coverage")}</span>
      </div>
    );
  }
  const set = (patch) => onUpdate({ roll_profile: { ...prof, ...patch } });
  const band = plan?.bandLf || 0;
  return (
    <div data-membrane-plan style={{ display: "flex", flexDirection: "column", gap: 3, padding: "4px 6px", border: "1px solid var(--ink-faint)", background: "var(--paper-bright)", fontSize: 11 }}>
      <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
        <span style={{ fontSize: 11.5, color: "var(--ink-muted)" }}>{tx("Rolls")}</span>
        <select name="membrane-preset" value={prof.preset || ""} title={tx("Which membrane — sets its stock roll sizes, seam method and band rule")}
          onChange={(e) => onUpdate({ roll_profile: membraneProfileFromPreset(e.target.value) })} style={{ ...inNum, width: "auto" }}>
          {!prof.preset && <option value="">{tx("custom")}</option>}
          {MEMBRANE_PRESETS.map((p) => <option key={p.key} value={p.key}>{p.label}</option>)}
        </select>
        <select name="membrane-seam" value={prof.seam_treatment || "overlap"} onChange={(e) => set({ seam_treatment: e.target.value })}
          title={tx("overlap: sheets lap (a 2″ lap is typical); butt: sheets butt, nothing over the seam; butt + band: a seam band over every butt seam")} style={{ ...inNum, width: "auto" }}>
          {SEAM_TREATMENTS.map((x) => <option key={x} value={x}>{x === "butt_band" ? tx("butt + band") : x}</option>)}
        </select>
        {(prof.seam_treatment || "overlap") === "overlap" && (
          <span title={tx("Lap width at a seam (inches) — the membrane's data sheet states it (2″ is typical)")}>{tx("lap")}{" "}<input type="number" name="membrane-overlap" min="0" step="0.5" value={prof.overlap_in ?? 2}
            onChange={(e) => set({ overlap_in: Math.max(0, parseFloat(e.target.value) || 0) })} style={inNum} />″</span>
        )}
        <label style={{ display: "inline-flex", alignItems: "center", gap: 3 }} title={tx("Seam band at the floor/wall plane change (the room's perimeter)")}>
          <input type="checkbox" name="membrane-band-walls" checked={!!prof.band_at_walls} onChange={(e) => set({ band_at_walls: e.target.checked })} />{tx("band at walls")}
        </label>
        <select name="membrane-splices" value={String(maxSplicesOf(prof))} onChange={(e) => set({ max_splices_per_drop: Number(e.target.value) })}
          title={tx("End splices per drop — 1: a drop may be end-joined across two rolls (lapped or butted, per the membrane) when that orders less; 0: every drop comes off one roll")} style={{ ...inNum, width: "auto" }}>
          <option value="1">{tx("≤1 splice/drop")}</option>
          <option value="0">{tx("no splices")}</option>
        </select>
        {maxSplicesOf(prof) > 0 && (
          <select name="membrane-splice-rule" value={spliceRuleOf(prof)} onChange={(e) => set({ splice_rule: e.target.value })}
            title={tx("When to splice. Full pieces (every profile since 2026-09-27): lay every drop whole on the fewest rolls (then least SF), and splice only when that takes a whole roll off the order. Least SF: the plan that orders the fewest square feet wins, splices and short pieces included (how this row was figured before, if it says so).")}
            style={{ ...inNum, width: "auto" }}>
            <option value="full_pieces">{tx("full pieces · splice only to save a roll")}</option>
            <option value="least_sf">{tx("least SF (splice on any saving)")}</option>
          </select>
        )}
        {maxSplicesOf(prof) > 0 && (
          <select name="membrane-splice-how" value={spliceTreatmentOf(prof)} onChange={(e) => set({ splice_treatment: e.target.value })}
            title={tx("How an end splice is made: lap (the next piece laps over), butt (butted, nothing over it), butt + band (a seam band over the joint — counted into the band LF)")} style={{ ...inNum, width: "auto" }}>
            {SPLICE_TREATMENTS.map((x) => <option key={x} value={x}>{x === "butt_band" ? tx("splice: butt + band") : tx("splice: {{x}}", { x })}</option>)}
          </select>
        )}
        <button onClick={() => onUpdate({ roll_profile: undefined })} title={tx("Stop figuring rolls — back to area ÷ coverage")}
          style={{ marginLeft: "auto", padding: "0 5px", borderRadius: 0, border: "1px solid var(--ink-faint)", background: "transparent", color: "var(--ink-muted)", cursor: "pointer", fontSize: 10.5 }}>{tx("coverage")}</button>
      </div>
      <div style={{ color: "var(--ink-muted)" }}>
        {tx("stock:")}{" "}{(prof.rolls || []).map((x) => tx("{{v1}} ({{n}} SF)", { v1: x.label || x.code, n: n(x.sf) })).join(" · ")}
      </div>
      {plan ? (
        <div data-membrane-readout style={{ fontFamily: "var(--f-mono,monospace)", color: "var(--ink)" }}>
          <div><Tx k={"Figured: <0/> = <1><2/> SF</1> · net"} c={[<b>{plan.rolls.map((x) => `${x.count} × ${x.label}`).join(" + ")}</b>, <b />, n(plan.orderSf)]} />{" "} {n(plan.netSf)} SF{plan.wastePct != null ? ` (+${n(plan.wastePct * 100, 1)}%)` : ""}</div>
          <div style={{ color: "var(--ink-muted)" }}>
            {plan.rooms} {plan.wallLf > 0 ? `surface${plan.rooms === 1 ? "" : "s"}` : `room${plan.rooms === 1 ? "" : "s"}`}{plan.roomCopies > plan.rooms ? " " + tx("· {{roomCopies}} on the rolls (×N nested)", { roomCopies: plan.roomCopies }) : ""}{plan.family ? " " + tx("· {{length}} conditions", { length: plan.condTags.length }) : ""} · {plan.cuts}{" "}{tx("drops ·")}{" "}{plan.lapSeamLf > 0 ? tx("lap seams {{n}} LF", { n: n(plan.lapSeamLf, 1) }) : tx("butt seams {{n}} LF", { n: n(plan.buttSeamLf, 1) })}
            {band > 0 ? " " + tx("· band {{n}} LF", { n: n(band, 1) }) : ""}{plan.incomplete ? " " + tx("· waiting on a sheet") : ""}{plan.oversize ? " " + tx("· a drop outruns every roll") : ""}
          </div>
          <div data-membrane-splices style={{ color: plan.splices ? "#7a2e00" : "var(--ink-muted)" }}>{tx("Splices:")}{" "}{plan.spliceLine}</div>
          {plan.fullPiece && plan.splices > 0 && (
            <div data-membrane-full-piece style={{ color: "var(--ink-muted)" }}><Tx k={"full pieces would be <0/> = <1/> SF on <2/> rolls"} c={[plan.fullPiece.rolls.map((x) => `${x.count} × ${x.label}`).join(" + "), n(plan.fullPiece.orderSf), plan.fullPiece.rollCount]} /></div>
          )}
          {plan.wallLf > 0 && (
            <div style={{ color: "var(--ink-muted)" }} title={tx("Surface runs unwrapped flat (vertical drops fold at the corners). Inside corners are banded × the wall height; the floor/wall foot is banded unless a floor membrane on the sheet already bands it.")}>
              <Tx k={"walls <0/> LF · <1/> inside / <2/> outside corner"} c={[n(plan.wallLf, 1), plan.insideCorners, plan.outsideCorners]} />{plan.outsideCorners === 1 ? "" : "s"}{plan.unknownCorners ? " " + tx("· {{unknownCorners}} unknown", { unknownCorners: plan.unknownCorners }) : ""}
            </div>
          )}
          {(plan.warnings || []).map((w) => <div key={w.code} style={{ color: "var(--c-warning, #b36b00)" }}>⚑ {w.message}</div>)}
          {band > 0 && !hasBandRow && (
            <button name="membrane-add-band" onClick={() => { const { roll_lf_text, ...row } = BAND_ROW; onAddBandRow(row); }}
              title={tx("Add the seam band row this plan figures: basis band LF, +10% then whole {{roll_lf_text}} rolls (the consumables rule)", { roll_lf_text: BAND_ROW.roll_lf_text })}
              style={{ marginTop: 2, padding: "1px 7px", borderRadius: 0, border: "1px dashed var(--cobalt)", background: "transparent", color: "var(--cobalt)", cursor: "pointer", fontSize: 11 }}>
              <Tx k={"+ band row (<0/> LF)"} c={[n(band, 1)]} /></button>
          )}
        </div>
      ) : (
        <div style={{ color: "var(--ink-muted)" }}>{tx("no floor region figured yet — draw one (or wait for its sheet to load) and the rolls figure here")}</div>
      )}
    </div>
  );
}

// Finish waste + supporting-materials editor for ONE condition — the editor
// that used to live in its own toolbar band above the canvas (matOpen),
// moved here wholesale. Same controls, same c.buildup[] contract, same
// quantity math (buildupQty is passed in and mirrors engines/takeoff.py
// _component_qty); only the chrome is restacked for the narrow panel.
// Dollar-free: identity + qty params + waste, never a price.
// A row that quantifies nothing, and WHY. "— needs a measure" alone reads as
// "go trace something", which is the wrong instruction when the condition is
// already measured and the row is simply asking the wrong question of it — a
// wall-tile condition carrying 317 SF of wall while every row reads floor area
// (a waterproofing row added to a wall-tile condition never reached the estimate).
// When the condition HAS a measure this row could read, say so and offer it in
// one click; when it genuinely has none, the original sentence is the true one.
function MeasureGap({ row, measured, onUse, outline, onUseOutline }) {
  const basis = row.basis || "area_sf";
  // `manual` is not a gap — it is the row saying the number is STATED, not derived
  // (the edge trim's LF of exposed edge, the sealant's LF of joint). Offering to
  // re-point it at an area would answer a question it never asked.
  if (basis === "manual") return <>{tx("— type the qty on this row")}</>;
  if (basis === "formula") return <><Tx k={"Formula: <0/> · calculated when saved to estimate"} c={[row.qty_formula || tx("enter a formula in the assembly")]} /></>;
  const want = BASIS_LABEL[basis] || basis;
  const alt = measured.find((m) => m.basis !== basis);
  // A perimeter row on an AREA condition (a slab's edge forms): no run was traced, but the area shapes' own outline is a
  // measure. Offered, named as the slab outline with the shapes it came from, never applied silently.
  const slab = basis === "perimeter_lf" && outline && outline.lf > 0 ? (
    <>
      {" "}<Tx k={"Slab outline <0/> LF (perimeter of <1/> area shape"} c={[num(outline.lf), outline.ids.length]} />{outline.ids.length === 1 ? "" : "s"}: {outline.ids.slice(0, 3).join(", ")}{outline.ids.length > 3 ? "…" : ""}){" "}
      <button onClick={() => onUseOutline(outline)} title={tx("Put the slab outline on this row as its stated quantity (a manual row that cites the shapes)")}
        style={{ border: "1px solid var(--c-warn,var(--ink-faint))", background: "transparent", color: "var(--ink)", cursor: "pointer", fontSize: 10.5, lineHeight: 1, padding: "1px 5px" }}>
        {tx("use slab outline")}
      </button>
    </>
  ) : null;
  if (!alt) return <>{tx("— needs a measure")}{slab}</>;
  return (
    <>
      <Tx k={"— reads <0/>, this condition measures"} c={[want]} />{" "} {alt.text}{slab}{" "}
      <button onClick={() => onUse(alt.basis)} title={tx("Base this row on {{v1}} — the measure this condition actually carries", { v1: BASIS_LABEL[alt.basis] })}
        style={{ border: "1px solid var(--c-warn,var(--ink-faint))", background: "transparent", color: "var(--ink)", cursor: "pointer", fontSize: 10.5, lineHeight: 1, padding: "1px 5px" }}>
        {tx("use")}{" "}{BASIS_LABEL[alt.basis]}
      </button>
    </>
  );
}

// Bid-alternate picker (lib/alternates.js) — base bid / only in ALT n / base, ALT n deducts
// it. Renders nothing on a project with no alternates, so the panel is unchanged there.
function AltSelect({ alternates, item, onChange, title, name }) {
  if (!(alternates && alternates.length) && !altValue(item)) return null;
  const v = altValue(item);
  return (
    <select name={name} value={v} onChange={(e) => onChange(altPatch(e.target.value))}
      title={title || tx("Bid alternate — base bid, only in an alternate (out of the base), or a base item an alternate deducts")}
      style={{ maxWidth: 190, padding: "3px 4px", borderRadius: 0, fontSize: 11.5,
        border: v ? "1px solid var(--c-warning, var(--cobalt))" : "1px solid var(--ink-faint)",
        background: v ? "var(--paper-cream)" : "var(--paper-bright)", color: v ? "var(--ink)" : "var(--ink-muted)" }}>
      {altOptions(alternates, v).map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
    </select>
  );
}

// Which rung of the waste ladder the finish % reads from (lib/waste.js): layout / this
// condition / mine / company — a chip beside the waste input, its tooltip the whole story,
// plus the one deliberate way to put a default back on a condition ("use mine 8%").
function WasteSourceChip({ cond, me, wastePrefs, onUseWasteDefault, estRules = null, onAnswerPatternWaste }) {
  const ws = wasteSourceOf(cond, me, estRules);
  if (ws.level === "none") return null;
  const stamp = wasteStamp(wastePrefs);
  const dfltPct = stamp ? Math.round(stamp.pct * 1e4) / 100 : null;
  const dfltLabel = stamp?.source === "estimator" ? "mine" : "company";
  // offered only when it would change the NUMBER — relabelling an 8% "this condition" as
  // "mine 8%" moves no quantity and is just noise on a row the estimator already owns
  const offer = onUseWasteDefault && stamp && ws.level !== "layout" && Math.abs(ws.pct - dfltPct) > 1e-9;
  return (
    <span style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
      <span data-waste-source={ws.level} title={ws.title}
        style={{ padding: "1px 6px", borderRadius: 999, border: `1px solid ${ws.level === "condition" ? "var(--ink)" : "var(--ink-faint)"}`, fontFamily: "var(--f-body)", fontSize: 11, color: ws.level === "layout" ? "var(--cobalt)" : ws.level === "condition" ? "var(--ink)" : "var(--ink-muted)", whiteSpace: "nowrap" }}>
        {ws.label}
      </span>
      {ws.pattern && onAnswerPatternWaste && ws.pattern.questionId && (
        // the pattern-waste Decision, answered where the carpet is — the same PATCH the Decisions
        // tab sends; "" re-opens it (the estimate then carries A again)
        <select name="pattern-waste-answer" value={ws.pattern.decided ? ws.pattern.choice : ""}
          title={tx("Pattern waste on {{finishTag}}: the cut plan + 10% (the Decision). Taken on the cut plan by default; you can take it on the net or leave it off.", { finishTag: ws.pattern.finishTag })}
          onChange={(e) => onAnswerPatternWaste(ws.pattern.questionId, e.target.value)}
          style={{ fontSize: 10, padding: "1px 3px", borderRadius: 0, border: "1px solid var(--ink-faint)", background: "transparent", color: "var(--ink-muted)" }}>
          <option value="">{tx("open — carrying A")}</option>
          <option value="A">{tx("A · +10% on cut plan")}</option>
          <option value="C">{tx("C · +10% on net")}</option>
          <option value="B">{tx("B · leave it off")}</option>
        </select>
      )}
      {offer && (
        <button name="use-waste-default" onClick={() => onUseWasteDefault(cond.id)}
          title={tx("Put this condition back on the {{v1}} default — {{dfltPct}}%. Nothing else changes.", { v1: dfltLabel === "mine" ? tx("your own") : tx("company"), dfltPct })}
          style={{ border: "1px dashed var(--ink-faint)", background: "transparent", color: "var(--ink-muted)", cursor: "pointer", fontSize: 10.5, lineHeight: 1, padding: "2px 5px", whiteSpace: "nowrap" }}>
          {tx("use")}{" "}{dfltLabel === "mine" ? tx("mine") : tx("company")} {dfltPct}%
        </button>
      )}
    </span>
  );
}

// Where a build-up row came from — the schedule row, a spec paragraph, a legend, the
// playbook, the labor table, a Decision, or the estimator's own typing (conditions
// from the documents, 2026-09-27). A document chip with a located region opens the
// sheet at the citation (the Decisions click-through); a Decision chip opens the
// Decisions tab.
const CHIP_TONE = {
  schedule: "var(--cobalt)", spec: "var(--cobalt)", legend: "var(--cobalt)", decision: "var(--c-warning, #b8860b)",
  playbook: "#2f7d54", labor: "var(--ink-muted)", typed: "var(--ink-muted)", assembly: "var(--c-danger)", none: "var(--c-danger)",
};
function SourceChip({ row, onOpen }) {
  const c = sourceChip(row);
  if (!c.label) return null;
  const tone = CHIP_TONE[c.kind] || "var(--ink-muted)";
  const can = c.clickable && onOpen;
  return (
    <button type="button" data-source-chip={c.kind} disabled={!can} onClick={can ? () => onOpen(row) : undefined}
      title={`${c.title || c.label}${can ? (c.kind === "decision" ? " " + tx("— open it under Questions") : " " + tx("— click to open the sheet at this citation")) : ""}`}
      style={{ flexShrink: 0, maxWidth: 170, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap",
        fontFamily: "var(--f-mono)", fontSize: 9.5, lineHeight: 1.2, padding: "2px 5px", borderRadius: 0,
        border: `1px ${c.kind === "assembly" ? "dashed" : "solid"} ${tone}`, color: tone, background: "transparent",
        cursor: can ? "pointer" : "default", textDecoration: can && c.kind !== "decision" ? "underline dotted" : "none" }}>
      {c.label}
    </button>
  );
}
function DocAlternates({ cond, onOpen }) {
  const alts = (cond?.doc_alternates || []).filter((a) => a && (a.basis || (a.alternates || []).length || a.or_equal));
  if (!alts.length) return null;
  const fnLabel = (f) => ({ finish: "finish", mortar: "setting material", grout: "grout", adhesive: "adhesive", primer: "primer" }[f] || f);
  return (
    <div data-doc-alternates style={{ margin: "6px 0 8px", padding: "4px 6px", border: "1px dashed var(--ink-faint)", fontSize: 11 }}>
      <div style={{ fontSize: 11.5, color: "var(--ink-muted)", marginBottom: 2 }}>
        {tx("Acceptable alternates · listed, not priced")}
      </div>
      {alts.map((a, i) => (
        <div key={i} style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
          <span style={{ color: "var(--ink-muted)", minWidth: 70 }}>{fnLabel(a.fn)}</span>
          <span style={{ flex: "1 1 160px", minWidth: 0 }}>
            {a.basis ? <><b>{a.basis}</b>{" "}{tx("(basis of design)")}{(a.alternates || []).length ? " · " : ""}</> : null}
            {(a.alternates || []).join(", ")}{a.or_equal ? " " + tx("· or equal") : ""}
          </span>
          <SourceChip row={{ src: "document", source: a.source }} onOpen={onOpen} />
        </div>
      ))}
    </div>
  );
}

function BuildupEditor({ cond: aCond, sourcebook, buildupQty, measured = [], slabOutline = null, rollPlan = null, tilePlan = null, parent, alternates = [], onUpdateBuildupRow, onRemoveBuildupRow,
    onAcceptBuildupEdit, onRejectBuildupEdit, onAcceptAllBuildupEdits, onAddSupportRow, onAddWaterproofing, onSetFinishWaste, onPopulateTypical,
    onFollowFamilyRow, onRestoreDroppedRow, onSplitCondition, me = "", wastePrefs = null, onUseWasteDefault, onOpenSource, membranePlans = null,
    estRules = null, onAnswerPatternWaste }) {
  const buildup = aCond?.buildup || [];
  const [purchaseRow, setPurchaseRow] = useState(null);
  // Family state (lib/variants.js): a twin's rows FOLLOW its parent's until edited here. Every
  // row says which it is, because "why did my 2nd-floor glue change" has exactly one answer and
  // the estimator should be able to see it without opening anything.
  const twin = !!aCond?.variant_of;
  const dropped = twin ? (aCond.buildup_dropped || []) : [];
  // The waste + qty readout target is the type's PRIMARY material line, which is
  // `role:"finish"` for field goods but the base/transition material otherwise —
  // those assemblies own no finish line, so this header read a flat 0% while the
  // waste the estimator typed actually sat on the base row.
  const finishRow = primarySpecRow(buildup, aCond?.flooring_type);
  const isFinishLine = !finishRow || finishRow.role === "finish";
  // Unchanged: the primary row still renders its own full row below when it isn't a
  // finish line, so it keeps its role/basis/unit/coverage/Spec controls.
  // An alternate-only FINISH row (the VE plank in lieu of the spec one) is not the primary
  // line — it shows here with its own controls and alternate picker.
  const supportRows = buildup.filter((r) => r.role !== "finish" || r !== finishRow);
  // per-category alternates: the Sourcebook products for this flooring type, plus a helper
  // that applies a chosen product onto a row (same patch as the row-level Spec… picker).
  const specProductsAll = sourcebookProductsFor(sourcebook, aCond?.flooring_type);
  const applySpec = (rowKey, key) => {
    const p = sourcebookProduct(sourcebook, key);
    if (!p) { onUpdateBuildupRow(rowKey, { product_key: "", trowel: "", coverage_min: undefined, coverage_max: undefined, grout: undefined }); return; }
    const patch = { product_key: p.key, item: `${p.name} (${p.package})`, unit: p.unit, trowel: "", coverage_min: undefined, coverage_max: undefined };
    if (p.kind === "grout") {
      // The derived coverage is in the ROW'S basis units, so it needs the row — a grout
      // rate landing on a `perimeter_lf` tile-base row is lf/bag, not sf/bag. A linear row
      // with no height on the condition can't be figured: keep the geometry (they're about to
      // type the height) and leave `coverage` alone rather than write an SF rate onto LF.
      const row = buildup.find((r) => r.key === rowKey);
      const g = { ...(p.grout_defaults || GROUT_DEFAULTS) };
      patch.grout = g;
      const cov = groutCoverageForRow(g, row?.basis, conditionHeightFt(aCond));
      if (cov) patch.coverage = roundCoverage(cov);
    } else if (p.kind === "sealant") {
      // Same story as grout: the LF/tube is a function of the bead, not a vendor number.
      const s = { ...SEALANT_DEFAULTS, ...(p.sealant_defaults || {}) };
      patch.sealant = s;
      patch.grout = undefined;
      const cov = sealantCoverageLfPerTube(s);
      if (cov) patch.coverage = roundCoverage(cov);
    } else { patch.grout = undefined; patch.sealant = undefined; }
    onUpdateBuildupRow(rowKey, patch);
  };
  // #91 — an agent's pending propose_condition_edit op: pencil, not ink, until
  // Accept/Reject. add = a whole new row not yet real; remove/patch = the row's
  // LIVE fields are exactly what they were before the proposal — nothing has been
  // applied. Same dashed-cobalt "pencil" convention the canvas uses for unreviewed
  // shape proposals. ONE banner for every row kind: the finish line renders in the
  // header above, not in the supporting list, and a patch proposed on it used to
  // have no Accept anywhere — 1 of 99 pencils on a large job sat un-acceptable
  // until it was withdrawn over MCP.
  const pendingOf = (r) => (r && r.origin && r.origin.reviewed === false ? r.origin : null);
  const renderPending = (r) => {
    const pending = pendingOf(r);
    if (!pending) return null;
    // "Suggested by OpenTakeoff" + Keep / Dismiss (#366): no pencil/proposal vocabulary. A rebuild
    // from the documents (#368, method documents_v1) still says WHY — documents, playbook, or
    // a template row no document backs.
    const fromDocs = pending.method === "documents_v1";
    const pendingMsg = fromDocs
      ? (pending.op === "add" ? (r.src === "play" ? tx("Suggested by OpenTakeoff from your playbook: add this material with the rule above — not counted until kept") : tx("Suggested by OpenTakeoff from the documents: add this material — not counted until kept"))
        : pending.op === "remove" ? tx("Suggested by OpenTakeoff: no document backs this template row — remove it (still counted until kept)")
        : pending.patch?.src === "play" ? tx("Suggested by OpenTakeoff from your playbook: {{v1}} — keep to apply", { v1: pending.patch?.item || "" })
        : tx("Suggested by OpenTakeoff from the documents: {{v1}}", { v1: pending.patch?.item ? `→ ${pending.patch.item}` : tx("cite the source") }))
      : pending.op === "add" ? tx("Suggested by OpenTakeoff: add this material — not counted until kept")
      : pending.op === "remove" ? tx("Suggested by OpenTakeoff: remove this row — still counted until kept")
      : pending.op === "patch"
        ? tx("Suggested by OpenTakeoff: {{map2}}", { map2: Object.entries(pending.patch || {}).map(([k, v]) => `${k} → ${v}`).join(", ") })
        : tx("Suggested by OpenTakeoff");
    return (
      <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap", fontSize: 11, color: "var(--cobalt)" }}>
        <Icon name="agent" size={12} /><span style={{ flex: "1 1 auto" }}>{pendingMsg}</span>
        <button name="keep-row" onClick={() => onAcceptBuildupEdit(r.key)} title={tx("Keep — the suggestion becomes part of this condition")}
          style={{ display: "inline-flex", alignItems: "center", gap: 3, padding: "2px 7px", border: "1px solid var(--cobalt)", background: "transparent", color: "var(--cobalt)", cursor: "pointer", fontSize: 11, fontWeight: 600 }}>
          <Icon name="check" size={11} />{tx("Keep")}
        </button>
        <button name="dismiss-row" onClick={() => onRejectBuildupEdit(r.key)} title={tx("Dismiss — drop the suggestion; the row stays exactly as it was")}
          style={{ display: "inline-flex", alignItems: "center", gap: 3, padding: "2px 7px", border: "1px solid var(--ink-faint)", background: "transparent", color: "var(--ink-muted)", cursor: "pointer", fontSize: 11 }}>
          <Icon name="close" size={11} />{tx("Dismiss")}
        </button>
      </div>
    );
  };
  const finishPending = finishRow && finishRow.role === "finish" ? pendingOf(finishRow) : null;
  // Accept all — every pencil on THIS condition in one click, through the same per-row
  // Accept (lib/buildupAccept.js). Hidden at 0; no confirm: each row stays undoable/visible.
  const pendingCount = buildup.filter((r) => pendingOf(r)).length;
  return (
    <div style={{ padding: "8px 12px 10px", background: "var(--paper-cream)", borderTop: "1px solid var(--ink-faint)", fontSize: 12 }}>
      {purchaseRow && <PurchaseSetup row={purchaseRow} condition={aCond} measurements={measured}
        onApply={patch => onUpdateBuildupRow(purchaseRow.key, patch)} onClose={() => setPurchaseRow(null)} />}
      {aCond?.buildup_review && <p role="status">{aCond.buildup_review.message}</p>}
      <details className="ps-source"><summary>{tx("Review job scope · prep, edges and finishing")}</summary><p>{tx("Add only the work this contract requires. Each material and its application labor is separate; review products, measured quantities, depth and yield before pricing. A row being present does not confirm the scope is complete.")}</p>
        {finishingScopeOptions(aCond).map(task=><div key={task.id} role="group" aria-label={task.label} style={{marginBottom:10}}><b>{task.label}</b><p>{task.help}</p>{[false,true].map(labor=><button key={String(labor)} type="button" className="ot-btn ot-btn-sm ps-row-button" disabled={hasScopeRow(buildup,task,labor)} onClick={()=>onAddSupportRow(scopeRow(task,{labor,wall:measured.some(m=>m.basis==='wall_sf' && Math.abs(m.qty-(measured.find(a=>a.basis==='area_sf')?.qty || 0))<.01)}))}>{hasScopeRow(buildup,task,labor)?tx("Row added"):tx("Add {{v1}}", { v1: labor?'labor':'material' })}</button>)}</div>)}
        {aCond?.flooring_type==='terrazzo' && <p>{tx("Integral cove/base: add a separate linear base condition and measure its run. Purchase setup there converts its LF and face height to supplier coverage. Confirm placement, grinding/polishing, cure/protection and any minimum charges with the contractor.")}</p>}
      </details>
      {aCond?.flooring_type==='terrazzo' && ['epoxy','cementitious'].includes(aCond.labor_class) && <button type="button" className="ot-btn ot-btn-sm ps-row-button" onClick={()=>onAddSupportRow({item:'Separate terrazzo component — select binder or aggregate',role:'finish',unit:'lb',basis:'manual',needs_product:true,src:'manual'})}>{tx("Add separate mix component")}</button>}
      {(aCond?.tile_setup?.skus || []).length > 1 && <div className="ps-source"><b>{tx("Mixed tile materials")}</b><p>{tx("Select each material's layout SKU in Purchase setup. Add a separate finish row for every SKU being bought.")}</p>{aCond.tile_setup.skus.filter(s=>!buildup.some(r=>r.role==='finish' && r.purchase_calculation?.tile_sku_id===s.id)).map(s=><button key={s.id} type="button" className="ot-btn ot-btn-sm ps-row-button" onClick={()=>onAddSupportRow({item:s.name || s.id,role:'finish',unit:'sf',basis:'area_sf',src:'manual',purchase_calculation:{mode:'measure',basis:'area_sf',unit:'sf',original_unit:'sf',tile_sku_id:s.id,source_ref:`Estimator selected tile layout SKU ${s.name || s.id}; confirm product and quote.`}})}>{tx("Add material for")}{" "}{s.name || s.id}</button>)}</div>}
      {pendingCount > 0 && onAcceptAllBuildupEdits && (
        <div style={{ display: "flex", alignItems: "center", gap: 6, marginBottom: 8, padding: "3px 6px", border: "1px dashed var(--cobalt)", fontSize: 11, color: "var(--cobalt)" }}>
          <Icon name="agent" size={12} />
          <span style={{ flex: 1, minWidth: 0 }}>{pendingCount} {" "}<Tx k={"suggestion<0/> from OpenTakeoff on"} c={[pendingCount === 1 ? "" : "s"]} />{" "} {aCond.finish_tag}</span>
          <button name="accept-all-buildup" onClick={() => onAcceptAllBuildupEdits([aCond.id])}
            title={tx("Keep every suggestion on this condition — the same Keep as each row's; on a family parent it reaches the twins without ever adding a second copy of a row")}
            style={{ display: "inline-flex", alignItems: "center", gap: 3, padding: "2px 7px", border: "1px solid var(--cobalt)", background: "var(--cobalt)", color: "var(--paper-bright)", cursor: "pointer", fontSize: 11, fontWeight: 600, whiteSpace: "nowrap" }}>
            <Icon name="check" size={11} />{tx("Keep all (")}{pendingCount})
          </button>
        </div>
      )}
      {twin && (
        <div style={{ display: "flex", alignItems: "center", gap: 6, marginBottom: 8, padding: "3px 6px", border: "1px solid var(--ink-faint)", background: "var(--paper-bright)", fontSize: 11 }}>
          <span style={{ flex: 1, minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", color: "var(--ink-muted)" }}
            title={tx("These rows follow \"{{v1}}\". Edit one and it stops following — only that row.", { v1: parent?.finish_tag || tx("the original") })}>
            {tx("↳ Twin of")}{" "}<b style={{ color: "var(--ink)" }}>{parent?.finish_tag || "—"}</b>
          </span>
          {onSplitCondition && (
            <button onClick={() => onSplitCondition(aCond.id)}
              title={tx("Split out — freeze the inherited rows where they stand and stop following \"{{v1}}\". Keeps its name, still subtotals with the family.", { v1: parent?.finish_tag || tx("the original") })}
              style={{ padding: "1px 6px", borderRadius: 0, border: "1px solid var(--ink-faint)", background: "transparent", cursor: "pointer", fontSize: 10.5, color: "var(--ink)", flexShrink: 0 }}>{tx("⤴ Split out")}</button>
          )}
        </div>
      )}
      {/* the finish — the condition's main line. A pencil on it gets the same
          Accept/Reject banner the supporting rows get, boxed the same way. */}
      <div style={{ display: "flex", flexDirection: "column", gap: 3, marginBottom: 8,
        border: finishPending ? "1px dashed var(--cobalt)" : undefined, padding: finishPending ? 4 : undefined }}>
      {finishPending && renderPending(finishRow)}
      {finishRow?.purchase_calculation && <small className="ps-source"><Tx k={"Product: <0/> · <1/><2/>Purchase inputs:"} c={[finishRow.item, finishRow.unit, <br />]} />{" "} {finishRow.purchase_calculation.source_ref}</small>}
      {finishRow && !finishPending && finishRow.basis !== "formula" && <button type="button" className="ot-btn ot-btn-sm" onClick={() => setPurchaseRow(finishRow)}>{tx("Set product & purchase quantity")}</button>}
      <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
        <span style={{ fontWeight: 700, color: "var(--ink)" }}
          title={isFinishLine ? "" : tx("This assembly has no separate primary line — the waste applies to the {{role}} material, measured in {{v1}}", { role: finishRow.role, v1: finishRow.unit || "lf" })}>
          {isFinishLine ? (aCond.trade ? tx("Primary material") : tx("Finish")) : finishRow.role.replace(/_/g, " ")} · {aCond.finish_tag}
        </span>
        {finishRow && <SourceChip row={finishRow} onOpen={onOpenSource} />}
        <span style={{ display: "flex", alignItems: "center", gap: 4 }}>
          <span style={{ color: "var(--ink-muted)" }}>{tx("waste")}</span>
          <WasteInput name="finish-waste-pct" label={tx("Waste % on {{v1}}", { v1: finishRow?.item || tx("the primary material") })} saved={finishRow ? num((finishRow.waste_pct || 0) * 100, 2) : 0}
            onSave={(fraction) => onSetFinishWaste(String(fraction * 100))} width={58} />
          <span style={{ color: "var(--ink-muted)" }}>%</span>
          <WasteSourceChip cond={aCond} me={me} wastePrefs={wastePrefs} onUseWasteDefault={onUseWasteDefault}
            estRules={estRules} onAnswerPatternWaste={onAnswerPatternWaste} />
        </span>
        {finishRow && (
          <AltSelect alternates={alternates} item={finishRow} name="finish-alternate"
            title={tx("Bid alternate for the finish line — e.g. a VE alternate deducts the spec product it replaces")}
            onChange={(patch) => onUpdateBuildupRow(finishRow.key, patch)} />
        )}
        {finishRow && isFinishLine && (
          <input aria-label={tx("Finish spec detail")} value={finishRow.spec || ""} onChange={(e) => onUpdateBuildupRow(finishRow.key, { spec: e.target.value })}
            placeholder={tx("color · size · shape / style")}
            title={tx("Product spec for the PM / PO / bid sheet — its color, size, shape, style. Captured once here so it carries through.")}
            style={{ flex: "1 1 150px", minWidth: 110, padding: "3px 5px", borderRadius: 0, border: finishRow.spec ? "1px solid var(--cobalt)" : "1px dashed var(--ink-faint)", fontSize: 12 }} />
        )}
        {finishRow && (() => {
          const q = buildupQty(finishRow);
          const purchase = layoutPurchase(finishRow, { tile: tilePlan, roll: rollPlan,
            patternBase: patternWasteOf(aCond, estRules)?.base });
          if (purchase?.unavailable) return <span role="status">{purchase.note}</span>;
          if (purchase) return <span data-finish-qty role="status" style={{ fontSize: 12 }}>
            <b>{num(purchase.qty)} {purchase.unit}</b> {" "}<Tx k={"ordered from <0/> · <1/> SF before packs."} c={[purchase.kind, num(purchase.orderSf)]} />
            {purchase.note && <small>{purchase.note}</small>}
          </span>;
          // A roll-goods finish prices the family's CUT PLAN, net alongside — the same
          // figure the commit sends and the estimate line carries (engines/takeoff.py
          // _roll_plan_qty). The row's waste % is not stacked on a cut plan.
          const u = normUnit(finishRow.unit) || "sf";
          const rollLine = rollPlan && finishRow.role === "finish" && (finishRow.basis || "area_sf") === "area_sf"
            && !finishRow.coverage && ["sy", "sf", "lf"].includes(u);
          const inRow = (lf) => rollQtyForUnit(lf, rollPlan?.rollWidthFt, u);
          // pattern waste (2026-09-27): cut plan + 10% (on the cut plan, or the net), per the Decision
          const pw = rollLine ? patternWasteOf(aCond, estRules) : null;
          const pwLf = pw?.base === "cut_plan" ? rollPlan.orderLf * 0.1 : pw?.base === "net" ? (rollPlan.netSf / (rollPlan.rollWidthFt || 12)) * 0.1 : 0;
          return (
            <span data-finish-qty style={{ fontFamily: "var(--f-mono,monospace)", fontSize: 11.5, color: "var(--ink-muted)" }}
              title={rollLine ? tx("Roll cut plan: every room of this family, each ×N unit nested on the roll N times. The net is what is installed — attic stock is figured on it.") : undefined}>
              {rollLine ? <><Tx k={"net <0/> → cut plan"} c={[num(inRow(rollPlan.netSf / (rollPlan.rollWidthFt || 12)))]} />{" "} <b style={{ color: pwLf ? "var(--ink-muted)" : "var(--ink)" }}>{num(inRow(rollPlan.orderLf))}</b>{pwLf > 0 && <> + 10% → <b data-pattern-order style={{ color: "var(--ink)" }}>{num(inRow(rollPlan.orderLf + pwLf))}</b></>} {finishRow.unit}{rollPlan.condCount > 1 ? " " + tx("(family)") : ""}</>
                : q.base == null ? tx("draw a region to see qty")
                  : <><Tx k={"base <0/> → finished"} c={[num(q.base)]} />{" "} <b style={{ color: "var(--ink)" }}>{num(q.fin)}</b> {finishRow.unit}</>}
            </span>
          );
        })()}
      </div>
      </div>
      <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginBottom: 8 }}>
        <button name="build-from-documents" onClick={onPopulateTypical}
          title={buildup.length
            ? tx("Rebuild from documents — OpenTakeoff suggests the schedule / legend / spec products for this condition (nothing changes until you Keep). Rows you typed or edited are never touched.")
            : tx("Build from documents — the schedule / legend / spec products for this condition, each cited; anything the documents don't name becomes a question. Waste starts at 0, you set it.")}
          style={{ padding: "3px 9px", borderRadius: 0, border: "1px solid var(--cobalt)", background: "var(--paper-bright)", color: "var(--cobalt)", cursor: "pointer", fontSize: 11.5, whiteSpace: "nowrap" }}>
          {buildup.length ? tx("Rebuild from documents") : tx("Build from documents")}
        </button>
        <button onClick={onAddSupportRow} style={{ padding: "3px 9px", borderRadius: 0, border: "1px dashed var(--ink-faint)", background: "transparent", cursor: "pointer", fontSize: 11.5, whiteSpace: "nowrap" }}>{tx("+ material")}</button>
        {/* Waterproofing goes under ANY finish — wall tile, floor tile, the LVT in a
            locker-room shower — so it is one click on every condition, not a thing only
            the wet-tile assembly can produce. Membrane + its own labor, at this
            condition's own measure, waste left at 0 for him to set. */}
        {!aCond.trade && <button onClick={onAddWaterproofing}
          title={tx("Add a waterproofing membrane and its own labor to this condition, at the measure this condition carries — the catalog's default liquid-applied membrane at its data-sheet 2-coat rate; spec another on the row. Already there? Nothing is duplicated.")}
          style={{ padding: "3px 9px", borderRadius: 0, border: "1px dashed var(--cobalt)", background: "transparent", color: "var(--cobalt)", cursor: "pointer", fontSize: 11.5, whiteSpace: "nowrap" }}>{tx("+ waterproofing")}</button>}
      </div>
      <DocAlternates cond={aCond} onOpen={onOpenSource} />
      {/* supporting materials */}
      <div style={{ fontSize: 11.5, color: "var(--ink-muted)", marginBottom: 4 }}>{tx("Supporting materials")}</div>
      {supportRows.length === 0 ? (
        <div style={{ color: "var(--ink-muted)", fontSize: 11.5, padding: "1px 0 3px" }}>
          <Tx k={"None yet — <0>Build from documents</0> to pull what the schedule, legends and specs name for this condition (anything they don't name becomes a question), or <1>+ material</1> to add your own. Templates come from your playbook. OpenTakeoff never adds waste; you set it per line."} c={[<b />, <b />]} />
        </div>
      ) : (() => {
        const renderRow = (r) => {
            const rawQty = buildupQty(r);
            const laid = layoutPurchase(r, {tile:tilePlan, roll:rollPlan});
            const q = laid ? {...rawQty, fin:laid.unavailable ? null : laid.qty} : rawQty;
            // Spec: resolve by key across the whole book (row keeps its trowels even if
            // the condition's type changes); the picker lists only type-matched products.
            const specProducts = sourcebookProductsFor(sourcebook, aCond.flooring_type);
            const specProd = sourcebookProduct(sourcebook, r.product_key);
            const _it = (r.item || "").toLowerCase();
            // The calculator follows the row's IDENTITY as a grout line, not just whether it
            // already carries geometry: an assembly-minted grout row arrives with a flat
            // recipe coverage and no `grout` block, and that is exactly the row whose number
            // is a guess. Withholding the calculator from it is what left tile base priced
            // off a hardcoded LF/bag nobody could see, let alone correct.
            const isGroutRow = specProd?.kind === "grout" || !!r.grout
              || r.role === "grout" || /grout/.test(_it);
            const covTitle = r.coverage_min && r.coverage_max && r.coverage_min !== r.coverage_max
              ? tx("Coverage per {{v1}} — TDS range {{num}}–{{num2}}; conservative min applied, override freely", { v1: r.unit || "unit", num: num(r.coverage_min), num2: num(r.coverage_max) })
              : tx("Coverage — base units per {{v1}}", { v1: r.unit || tx("purchase unit") });
            // Spec detail (color · size · finish · shape) captured once for the PM/PO. The
            // prompt adapts per material so the estimator records the RIGHT detail — grout
            // color, Schluter finish/size/shape, base color/height. Travels with the line.
            const isGrout = isGroutRow;
            const isTransition = r.role === "transition" || r.role === "trim" || specProd?.kind === "transition" || specProd?.kind === "trim"
              || /transition|reducer|schluter|schiene|jolly|reno-|rondec|trep|quarter round|threshold|stair nos/.test(_it);
            const isBase = r.role === "base" || /\bbase\b|cove/.test(_it);
            const specPlaceholder = isGrout ? tx("grout color (e.g. 5 Chamois)")
              : isTransition ? tx("color · size · shape")
              : isBase ? tx("color · height")
              : tx("color · size · finish");
            // #91 — an agent's pending propose_condition_edit op: pencil, not ink, until
            // Accept/Reject. add = a whole new row not yet real; remove/patch = the row's
            // LIVE fields below are exactly what they were before the proposal — nothing
            // has been applied. Same dashed-cobalt "pencil" convention the canvas uses for
            // unreviewed shape proposals.
            const pending = pendingOf(r);
            return (
            <div key={r.key} style={{ display: "flex", flexDirection: "column", gap: 3, paddingBottom: 4,
              border: pending ? "1px dashed var(--cobalt)" : undefined,
              borderBottom: pending ? "1px dashed var(--cobalt)" : "1px dashed var(--ink-faint)",
              padding: pending ? 4 : undefined }}>
            {pending && renderPending(r)}
            <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
              {twin && (
                <span title={r.inherited
                  ? tx("Following {{v1}} — edit any field here and this row stops following (the others keep following).", { v1: parent?.finish_tag || tx("the family") })
                  : tx("This row is this condition's own{{v1}}.", { v1: r.origin_key ? " " + tx("— it no longer follows {{v1}}", { v1: parent?.finish_tag || tx("the family") }) : "" })}
                  style={{ fontFamily: "var(--f-mono)", fontSize: 9.5, lineHeight: 1, flexShrink: 0, padding: "2px 3px",
                    color: r.inherited ? "var(--text-faint)" : "var(--cobalt)",
                    border: `1px solid ${r.inherited ? "var(--ink-faint)" : "var(--cobalt)"}` }}>{r.inherited ? "↳" : "✎"}</span>
              )}
              <SourceChip row={r} onOpen={onOpenSource} />
              <input aria-label={tx("Material name")} value={r.item || ""} onChange={(e) => onUpdateBuildupRow(r.key, { item: e.target.value, needs_product: false })} placeholder={tx("material")}
                title={r.needs_product ? tx("The documents name no product for this — type it here (or answer its question). It prices TBD until named.") : undefined}
                style={{ flex: "1 1 130px", minWidth: 110, padding: "3px 5px", borderRadius: 0, fontSize: 12,
                  border: r.needs_product ? "1px dashed var(--c-warning, #b8860b)" : "1px solid var(--ink-faint)",
                  color: r.needs_product ? "var(--c-warning, #b8860b)" : undefined }} />
              <input aria-label={tx("Spec detail for {{v1}}", { v1: r.item || "material" })} value={r.spec || ""} onChange={(e) => onUpdateBuildupRow(r.key, { spec: e.target.value })} placeholder={specPlaceholder}
                title={tx("Spec detail for the PM / PO — color · size · finish · shape. Captured once here so the order is exact (grout color, trim finish/size/shape, base color/height…).")}
                style={{ flex: "1 1 120px", minWidth: 90, padding: "3px 5px", borderRadius: 0, border: r.spec ? "1px solid var(--cobalt)" : "1px dashed var(--ink-faint)", fontSize: 12 }} />
              {twin && !r.inherited && r.origin_key && onFollowFamilyRow && (
                <button onClick={() => onFollowFamilyRow(r.key)}
                  title={tx("Follow the family again — take this row's values back from \"{{v1}}\" and keep it in step from here on", { v1: parent?.finish_tag || tx("the original") })}
                  style={{ border: "1px solid var(--ink-faint)", background: "transparent", cursor: "pointer", color: "var(--ink-muted)", fontSize: 10.5, lineHeight: 1, padding: "2px 5px", flexShrink: 0 }}>{tx("↺ follow")}</button>
              )}
              <button aria-label={tx("Remove {{v1}}", { v1: r.item || "material" })} onClick={() => onRemoveBuildupRow(r.key)} title={twin && r.inherited ? tx("Remove this material from this condition — the family keeps it, and it won't come back here") : tx("Remove this material")}
                style={{ border: "none", background: "none", cursor: "pointer", color: "var(--c-danger)", fontSize: 14, lineHeight: 1 }}>×</button>
            </div>
            <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
              <select aria-label={tx("Role of {{v1}}", { v1: r.item || "material" })} value={r.role || ""} onChange={(e) => onUpdateBuildupRow(r.key, { role: e.target.value })}
                style={{ padding: "3px 4px", borderRadius: 0, border: "1px solid var(--ink-faint)", fontSize: 11.5, background: "var(--paper-bright)" }}>
                {BUILDUP_ROLES.map((x) => <option key={x} value={x}>{x || tx("role…")}</option>)}
                {/* an alternate's own finish row (the VE product) lists here, not in the header */}
                {r.role && !BUILDUP_ROLES.includes(r.role) && <option value={r.role}>{r.role.replace(/_/g, " ")}</option>}
              </select>
              <select aria-label={tx("Quantity basis for {{v1}}", { v1: r.item || "material" })} value={r.basis || "area_sf"} onChange={(e) => onUpdateBuildupRow(r.key, { basis: e.target.value })} title={tx("Which measure drives this line's quantity")}
                style={{ padding: "3px 4px", borderRadius: 0, border: "1px solid var(--ink-faint)", fontSize: 11.5, background: "var(--paper-bright)" }}>
                {BUILDUP_BASES.map((x) => <option key={x} value={x}>{x.replace(/_/g, " ")}</option>)}
              </select>
              <input aria-label={tx("Unit for {{v1}}", { v1: r.item || "material" })} value={r.unit || ""} onChange={(e) => onUpdateBuildupRow(r.key, { unit: e.target.value })} placeholder={tx("unit")}
                style={{ width: 44, padding: "3px 5px", borderRadius: 0, border: "1px solid var(--ink-faint)", fontSize: 12 }} />
              <AltSelect alternates={alternates} item={r} name="row-alternate"
                onChange={(patch) => onUpdateBuildupRow(r.key, patch)} />
              {r.basis === "formula" && <label className="ps-field">{tx("Quantity formula")}<input className="ot-input" aria-label={tx("Quantity formula for {{v1}}", { v1: r.item || 'material' })} value={r.qty_formula || ''} placeholder={tx("area_sf * 0.25")} onChange={e=>onUpdateBuildupRow(r.key,{qty_formula:e.target.value})} /><small>{tx("Uses this condition's measured quantities; calculated and checked when saved to estimate.")}</small></label>}
              {(r.basis || "area_sf") === "manual" && (
                // The stated quantity — a manual row has no measure to read, so this
                // IS its base (in the basis units: LF of edge, SF, EA). Waste and
                // coverage then apply like any other row; the commit sums it across
                // the conditions that carry the row. Empty = "needs qty", as before.
                <span style={{ display: "flex", alignItems: "center", gap: 4 }}
                  title={tx("Stated quantity for this manual row, in its base units (e.g. LF of exposed edge). Waste and coverage apply on top; empty leaves the line flagged needs-qty.")}>
                  <span style={{ color: "var(--ink-muted)" }}>{tx("qty")}</span>
                  <input aria-label={tx("Manual quantity for {{v1}}", { v1: r.item || "material" })} type="number" min="0" step="1" value={r.manual_qty ?? ""} placeholder="—"
                    onChange={(e) => { const v = parseFloat(e.target.value); onUpdateBuildupRow(r.key, { manual_qty: Number.isFinite(v) && v > 0 ? v : undefined }); }}
                    style={{ width: 64, padding: "3px 5px", borderRadius: 0, border: r.manual_qty > 0 ? "1px solid var(--cobalt)" : "1px dashed var(--c-warning, var(--ink-faint))", fontSize: 12 }} />
                </span>
              )}
              {(specProducts.length > 0 || specProd) && (
                <select aria-label={tx("Product for {{v1}}", { v1: r.item || "material" })} value={r.product_key || ""} title={tx("Spec a Sourcebook product onto this line — fills name, unit and TDS coverage (never waste)")}
                  onChange={(e) => {
                    const p = sourcebookProduct(sourcebook, e.target.value);
                    if (!p) { onUpdateBuildupRow(r.key, { product_key: "", trowel: "", coverage_min: undefined, coverage_max: undefined, grout: undefined }); return; }
                    const patch = { product_key: p.key, item: `${p.name} (${p.package})`, unit: p.unit, trowel: "", coverage_min: undefined, coverage_max: undefined };
                    if (p.kind === "grout") {
                      const g = { ...(p.grout_defaults || GROUT_DEFAULTS) };
                      patch.grout = g; patch.coverage = Math.round(groutCoverageSfPerBag(g));
                    } else { patch.grout = undefined; }
                    onUpdateBuildupRow(r.key, patch);
                  }}
                  style={{ maxWidth: 190, padding: "3px 4px", borderRadius: 0, border: r.product_key ? "1px solid var(--cobalt)" : "1px solid var(--ink-faint)", fontSize: 11.5, background: "var(--paper-bright)" }}>
                  <option value="">{tx("Spec…")}</option>
                  {specProducts.map((p) => (
                    <option key={p.key} value={p.key}>{p.name}{p.tier ? ` · ${p.tier}` : ""} · {p.package}</option>
                  ))}
                  {specProd && !specProducts.some((p) => p.key === specProd.key) && (
                    <option value={specProd.key}>{specProd.name} · {specProd.package}</option>
                  )}
                </select>
              )}
              {specProd && (specProd.trowels || []).length > 0 && (
                <select aria-label={tx("Trowel for {{v1}}", { v1: r.item || "material" })} value={r.trowel || ""} title={tx("TDS trowel/applicator — sets the coverage rate (conservative low end of the range)")}
                  onChange={(e) => {
                    const t = (specProd.trowels || []).find((x) => x.notch === e.target.value);
                    if (!t) { onUpdateBuildupRow(r.key, { trowel: "", coverage_min: undefined, coverage_max: undefined }); return; }
                    onUpdateBuildupRow(r.key, { trowel: t.notch, coverage: t.min, coverage_min: t.min, coverage_max: t.max });
                  }}
                  style={{ maxWidth: 190, padding: "3px 4px", borderRadius: 0, border: "1px solid var(--ink-faint)", fontSize: 11.5, background: "var(--paper-bright)" }}>
                  <option value="">{tx("trowel…")}</option>
                  {(specProd.trowels || []).map((t) => (
                    <option key={t.notch} value={t.notch}>{t.notch} · {t.min === t.max ? num(t.min) : `${num(t.min)}–${num(t.max)}`} sf/{specProd.unit}</option>
                  ))}
                </select>
              )}
              <span style={{ display: "flex", alignItems: "center", gap: 4 }} title={covTitle}>
                <span style={{ color: "var(--ink-muted)" }}>{tx("cov")}</span>
                <input aria-label={tx("Coverage for {{v1}}", { v1: r.item || "material" })} type="number" min="0" step="1" value={r.coverage ?? ""} placeholder="—"
                  onChange={(e) => { const v = parseFloat(e.target.value); onUpdateBuildupRow(r.key, { coverage: Number.isFinite(v) && v > 0 ? v : undefined }); }}
                  style={{ width: 58, padding: "3px 5px", borderRadius: 0, border: "1px solid var(--ink-faint)", fontSize: 12 }} />
              </span>
              <span style={{ display: "flex", alignItems: "center", gap: 4 }}>
                <WasteInput label={tx("Waste % on {{v1}}", { v1: r.item || r.role || tx("this material") })} saved={num((r.waste_pct || 0) * 100, 2)}
                  onSave={(fraction) => onUpdateBuildupRow(r.key, { waste_pct: fraction }, true)} width={50} />
                <span style={{ color: "var(--ink-muted)" }}>{tx("% waste")}</span>
                {/* The recipe's standard, offered rather than applied — the app forces waste
                    to 0 on populate so the number is always a deliberate choice, but that
                    left the shop standard living only in the estimator's head. One click, and it stops
                    showing once the row's waste matches it. */}
                {r.waste_suggested > 0 && Math.abs((r.waste_pct || 0) - r.waste_suggested) > 1e-9 && (
                  <button onClick={() => onUpdateBuildupRow(r.key, { waste_pct: r.waste_suggested }, true)}
                    title={tx("Apply the recipe's standard waste for this material ({{num}}%)", { num: num(r.waste_suggested * 100) })}
                    style={{ padding: "0 5px", borderRadius: 0, border: "1px dashed var(--cobalt)", background: "transparent", color: "var(--cobalt)", cursor: "pointer", fontSize: 10.5 }}>
                    {tx("use")}{" "}{num(r.waste_suggested * 100)}%
                  </button>
                )}
              </span>
              <span style={{ fontFamily: "var(--f-mono,monospace)", fontSize: 11, color: "var(--ink-muted)" }}>
                {r.roll_profile ? <>{tx("→ figured as rolls (below)")}</>
                  : q.base == null
                  ? <MeasureGap row={r} measured={measured} onUse={(b) => onUpdateBuildupRow(r.key, { basis: b, unit: unitForBasis(b, r.unit) })}
                      outline={slabOutline} onUseOutline={(o) => onUpdateBuildupRow(r.key, slabOutlinePatch(o, r.unit))} />
                  : <><Tx k={"base <0/> → fin"} c={[num(q.base)]} />{" "} <b style={{ color: "var(--ink)" }}>{num(q.fin)}</b> {r.unit}{r.coverage ? ` · ÷${num(r.coverage)}/${r.unit}` : ""}</>}
              </span>
            </div>
            {r.purchase_calculation && <small className="ps-source">{tx("Purchase inputs:")}{" "}{r.purchase_calculation.source_ref}</small>}
            {r.role !== "labor" && r.basis !== "formula" && !pendingOf(r) && <button type="button" className="ot-btn ot-btn-sm ps-row-button" onClick={() => setPurchaseRow(r)}>{tx("Purchase setup:")}{" "}{r.item}</button>}
            {(r.roll_profile || r.role === "membrane" || guessMembranePreset(r.item)) && (
              <MembranePlanBox row={r} plan={membranePlans?.[r.key] || null}
                hasBandRow={buildup.some((b) => (b.basis || "") === "band_lf")}
                onUpdate={(patch) => onUpdateBuildupRow(r.key, patch)} onAddBandRow={onAddSupportRow} />
            )}
            {isGroutRow && !r.purchase_calculation && (() => {
              // A LINEAR grout row is tile base: its "tile" is the base piece, so the long
              // dimension is the base HEIGHT and comes from the condition (height_ft) rather
              // than being typed here — one number, one owner. The width stays theirs: for a
              // catalog cove it is the piece width, for field-cut base it is the parent tile
              // dimension they didn't rip (6" ripped from 12×24 is 6H × 24W, and reading 12
              // there doubles the grout). No height on the condition = not figurable, which
              // shows as an explicit prompt instead of a rate computed off a default.
              const linear = (r.basis || "area_sf") === "perimeter_lf";
              const hFt = conditionHeightFt(aCond) || 0;
              const g = groutParamsForRow({ ...GROUT_DEFAULTS, ...(r.grout || {}) }, r.basis, hFt);
              const covUnit = groutCoverageUnit(r.basis);
              const courses = linear ? baseCourses(g, hFt) : 1;
              const setG = (field, raw) => {
                let v = parseFloat(raw);
                if (field === "joint_in" && Number.isFinite(v)) v = Math.min(GROUT_JOINT_MAX, Math.max(GROUT_JOINT_MIN, v));
                const next = { ...g, [field]: Number.isFinite(v) ? v : 0 };
                // A piece height at or above the base height means ONE COURSE, which is the
                // derived state — store it as "derive" rather than as a literal, so the row
                // keeps following the condition's height instead of freezing today's value
                // into a number that silently becomes a multi-course claim if the base ever
                // gets taller.
                if (linear && field === "tile_l_in" && hFt && !(next.tile_l_in > 0 && next.tile_l_in < hFt * 12)) {
                  delete next.tile_l_in;
                }
                const cov = groutCoverageForRow(next, r.basis, hFt);
                onUpdateBuildupRow(r.key, { grout: next, coverage: cov ? roundCoverage(cov) : undefined });
              };
              const gin = (field, step, w = 48) => (
                <input aria-label={tx("Grout {{v1}} for {{v2}}", { v1: GROUT_FIELD[field] || field.replace(/_/g, " "), v2: r.item || "material" })} type="number" min="0" step={step} value={g[field] || ""}
                  onChange={(e) => setG(field, e.target.value)}
                  style={{ width: w, padding: "2px 4px", borderRadius: 0, border: "1px solid var(--ink-faint)", fontSize: 11.5 }} />
              );
              return (
                <div style={{ display: "flex", alignItems: "center", gap: 5, flexWrap: "wrap", marginLeft: 10, fontSize: 11, color: "var(--ink-muted)" }}
                  title={linear
                    ? tx("Base grout from the base piece + joint (the same TDS-validated formula, converted to LF/bag by the base's face SF per LF = its height in feet). Height comes from the condition; width is the piece width — for field-cut base, the parent tile dimension you did NOT rip.")
                    : tx("Grout coverage from tile size + joint (TDS-validated formula). Joint accepts 1/32\"–1/2\"; below 1/16\" the value is formula-derived (TDS tabulates 1/16\"+).")}>
                  {linear ? (
                    <>
                      <span>{tx("└ base")}</span>
                      <span title={tx("Base height — set on the condition above, not here")}
                        style={{ fontFamily: "var(--f-mono,monospace)", color: hFt ? "var(--ink)" : "var(--c-warning)" }}>
                        {hFt ? tx("{{num}}″ H", { num: num(hFt * 12) }) : tx("set height ↑")}
                      </span>
                      {/* piece height: defaults to the base height (one course). Type a
                          SHORTER one for multi-course base — a 6" band of 2×2 mosaic is six
                          courses, and read as one 6"×2" piece it under-buys grout by a third. */}
                      <span>{tx("· pc")}</span>{gin("tile_l_in", 1, 44)}<span>×</span>{gin("tile_w_in", 1)}
                      {courses > 1 && <span title={tx("Courses of base — a fractional last course is a CUT (waste), not more grout")}>({num(courses)}{" "}{tx("crs)")}</span>}
                    </>
                  ) : (
                    <><span>{tx("└ tile")}</span>{gin("tile_l_in", 1)}<span>×</span>{gin("tile_w_in", 1)}</>
                  )}
                  <span>×</span>{gin("tile_t_in", 0.0625)}<span>{tx("″ · joint")}</span>{gin("joint_in", 0.03125)}
                  <span>{tx("″ · bag")}</span>
                  {(specProd?.bags || []).length ? (
                    <select aria-label={tx("Grout bag size for {{v1}}", { v1: r.item || "material" })} value={g.bag_lbs} onChange={(e) => setG("bag_lbs", e.target.value)}
                      style={{ padding: "2px 4px", borderRadius: 0, border: "1px solid var(--ink-faint)", fontSize: 11.5, background: "var(--paper-bright)" }}>
                      {specProd.bags.map((b) => <option key={b.lbs} value={b.lbs}>{b.label}</option>)}
                    </select>
                  ) : gin("bag_lbs", 5)}
                  <span style={{ fontFamily: "var(--f-mono,monospace)" }}>
                    → {r.coverage ? `${num(r.coverage)} ${covUnit}/bag` : (linear && !hFt ? tx("needs base height") : "—")}
                  </span>
                  {/* The base height lives on the CONDITION, so this row can go stale with
                      nothing on it changing — set or change the height and the stored rate
                      still reflects the old one. Offered, never applied: silently rewriting
                      a rate he typed moves money on a live bid. */}
                  {(() => {
                    const want = groutCoverageStale(r, hFt);
                    return want ? (
                      <button onClick={() => onUpdateBuildupRow(r.key, { coverage: want })}
                        title={tx("This row's geometry and the condition's base height derive {{want}} {{covUnit}}/bag, but the row carries {{v1}}. A rate figured for different geometry — a recipe seed, a library entry, or a hand edit — does not follow the height. Click to re-derive.", { want, covUnit, v1: num(r.coverage) || "—" })}
                        style={{ padding: "0 5px", borderRadius: 0, border: "1px solid var(--c-warning)", background: "transparent", color: "var(--c-warning)", cursor: "pointer", fontSize: 10.5 }}>
                        <Tx k={"⚠ derives <0/> · re-derive"} c={[num(want)]} />
                      </button>
                    ) : null;
                  })()}
                </div>
              );
            })()}
            </div>
          );
        };
        // Group support rows into named categories from the condition's
        // material_groups; rows in no group render flat (identical to pre-grouping).
        const byKey = Object.fromEntries(supportRows.map((r) => [r.key, r]));
        const used = new Set();
        const cats = [];
        for (const g of (aCond?.material_groups || [])) {
          const rws = (g.item_ids || []).map((k) => byKey[k]).filter(Boolean);
          if (!rws.length) continue;
          rws.forEach((rr) => used.add(rr.key));
          cats.push({ name: g.name, select: g.select, spec_kind: g.spec_kind, selected: g.selected, rows: rws });
        }
        const ungrouped = supportRows.filter((rr) => !used.has(rr.key));
        return (
          <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
            {cats.map((cat) => {
              // per-category alternates dropdown: swap the product for a "choose one"
              // category, filtered to that category's kind (Thinset→mortars, Grout→grouts…).
              const kind = cat.spec_kind || cat.rows[0]?.role;
              const primary = cat.rows.find((r) => r.key === cat.selected) || cat.rows[0];
              const alts = (cat.select === "one" && kind) ? specProductsAll.filter((p) => p.kind === kind) : [];
              return (
              <div key={cat.name} style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                <div style={{ display: "flex", alignItems: "center", gap: 6, marginTop: 2 }}>
                  <span style={{ fontSize: 11, fontWeight: 700, color: "var(--ink)" }}>{cat.name}</span>
                  <span style={{ fontSize: 11.5, color: "var(--ink-muted)", border: "1px solid var(--ink-faint)", padding: "0 4px", borderRadius: 2 }}>{cat.select === "one" ? tx("Choose one") : tx("All")}</span>
                  {alts.length > 0 && primary && (
                    <select aria-label={`${cat.name} product`} value={primary.product_key || ""} title={tx("Choose the {{name}} product — swaps it on the line", { name: cat.name })}
                      onChange={(e) => applySpec(primary.key, e.target.value)}
                      style={{ marginLeft: "auto", maxWidth: 210, padding: "2px 4px", borderRadius: 0, border: primary.product_key ? "1px solid var(--cobalt)" : "1px solid var(--ink-faint)", fontSize: 11, background: "var(--paper-bright)" }}>
                      <option value="">{tx("choose…")}</option>
                      {alts.map((p) => <option key={p.key} value={p.key}>{p.name}{p.tier ? ` · ${p.tier}` : ""} · {p.package}</option>)}
                    </select>
                  )}
                </div>
                {cat.rows.map(renderRow)}
              </div>
              );
            })}
            {ungrouped.map(renderRow)}
          </div>
        );
      })()}
      {/* Rows this twin threw away. They stay visible (struck through) rather than silently
          vanishing, because "the 2nd floor has no moisture barrier" is a DECISION — and this is
          also what stops a later family edit from quietly putting it back. */}
      {dropped.length > 0 && (
        <div style={{ display: "flex", flexDirection: "column", gap: 2, marginTop: 5, paddingTop: 4, borderTop: "1px dashed var(--ink-faint)" }}>
          {dropped.map((k) => {
            const src = (parent?.buildup || []).find((r) => r.key === k);
            return (
              <div key={k} style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 11, color: "var(--ink-muted)" }}>
                <span style={{ flexShrink: 0, color: "var(--c-danger)" }}>✕</span>
                <span style={{ flex: 1, minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", textDecoration: "line-through" }}>
                  {src?.item || tx("(removed material)")}{src?.role ? ` · ${src.role.replace(/_/g, " ")}` : ""}
                </span>
                <span style={{ flexShrink: 0, fontSize: 10 }}>{tx("removed here")}</span>
                {onRestoreDroppedRow && src && (
                  <button onClick={() => onRestoreDroppedRow(k)} title={tx("Put it back — takes the row from \"{{v1}}\" again", { v1: parent?.finish_tag || tx("the family") })}
                    style={{ border: "1px solid var(--ink-faint)", background: "transparent", cursor: "pointer", color: "var(--ink-muted)", fontSize: 10.5, lineHeight: 1, padding: "2px 5px", flexShrink: 0 }}>{tx("↺ restore")}</button>
                )}
              </div>
            );
          })}
        </div>
      )}
      <div style={{ fontSize: 10.5, color: "var(--ink-muted)", marginTop: 6 }}>
        {tx("Quantities mirror the estimate engine — base × (1 + waste) ÷ coverage. They save to the estimate on their own. Dollar-free; pricing joins later.")}
      </div>
    </div>
  );
}

// The ACTIVE condition under its row: a one-line summary that opens the rail's settings editor (UI rewrite
// 2026-10-30, audit #53 — the panel used to carry a second copy of Line/Fill/hatch/×N/H/T/type, so the same field had
// two live editors), plus the roll-goods setup, which only lives here. Every mutation still flows through the canvas
// handlers (updateCond), so the edit trail and capture's cond_edit rows are identical.
// Base minus doors: one click asks which doors open into each room a base run traces and deducts their widths
export function BaseDoorsBox({ cond: c, onBaseDoors }) {
  const [busy, setBusy] = useState(false);
  const [got, setGot] = useState(null);
  const run = async () => { setBusy(true); try { setGot(await onBaseDoors(c.id)); } finally { setBusy(false); } };
  const notes = (got?.results || []).filter((r) => r.note);
  return (
    <div style={{ border: "1px dashed var(--ink-faint)", padding: "6px 8px", display: "flex", flexDirection: "column", gap: 4 }}>
      <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
        <button type="button" className="ot-btn ot-btn-sm" disabled={busy} onClick={run}
          title={tx("Each base run that traces a room loses its doors' widths: doors placed in the room, else the door schedule's room column, else the same door placed at the room on another sheet. Nothing is guessed.")}>
          {busy ? tx("Finding doors…") : tx("Less door openings")}</button>
        {got?.summary && <span role="status" style={{ color: "var(--ink-secondary)" }}>{got.summary}</span>}
      </div>
      {notes.length > 0 && <ul style={{ margin: 0, paddingLeft: 16, color: "var(--ink-muted)" }}>
        {notes.slice(0, 6).map((r) => <li key={r.shape_id}>{r.room ? `${r.room}: ` : ""}{r.note}</li>)}
        {notes.length > 6 && <li><Tx k={"…and <0/> more"} c={[notes.length - 6]} /></li>}
      </ul>}
    </div>
  );
}

function ConditionAppearanceEditor({ cond: c, onUpdateCond, onEditSettings, rollMeta, onBaseDoors }) {
  const inNum = { padding: "3px 5px", borderRadius: 0, border: "1px solid var(--ink-faint)", fontSize: 12 };
  return (
    <div style={{ padding: "4px 12px 10px", display: "flex", flexDirection: "column", gap: 7, fontSize: 11 }}>
      {/* one editor per field (audit #53): tag, colours, hatch, ×N, H, T, pitch, type and alternate are edited in the
          canvas rail's settings — this line says what they are and opens that editor */}
      <ConditionSummary cond={c} compact editLabel={tx("Edit settings")} onEdit={onEditSettings ? () => onEditSettings(c.id) : null} />
      {c.flooring_type === "base" && onBaseDoors && <BaseDoorsBox cond={c} onBaseDoors={onBaseDoors} />}
      {isRollType(c.flooring_type) && (() => {
        const rs = rollSetupOf(c);
        const set = (patch) => onUpdateCond({ roll_setup: { ...rs, ...patch } });
        const num = (k, step = "0.25") => <input type="number" min="0" step={step} value={rs[k]} onChange={(e) => set({ [k]: Math.max(0, parseFloat(e.target.value) || 0) })} style={{ ...inNum, width: 46 }} />;
        return (
          <div style={{ border: "1px dashed var(--cobalt)", padding: "6px 8px", display: "flex", flexDirection: "column", gap: 6 }}
            title={tx("Roll goods setup — figures the fixed-width roll layout and draws the cuts on the plan")}>
            <div style={{ fontFamily: "var(--f-body)", fontSize: 11.5, color: "var(--cobalt)" }}>{tx("Roll goods")}</div>
            <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
              <span style={{ color: "var(--ink-muted)" }}>{tx("Width")}</span>
              {c.flooring_type === "carpet" ? (
                <select value={rs.roll_width_ft} onChange={(e) => set({ roll_width_ft: parseFloat(e.target.value) })} style={{ ...inNum }}>
                  {![12, 15].includes(rs.roll_width_ft) && <option value={rs.roll_width_ft}>{+rs.roll_width_ft.toFixed(2)} ft</option>}
                  <option value={12}>{tx("12 ft")}</option><option value={15}>{tx("15 ft")}</option>
                </select>
              ) : (() => {
                // Sheet vinyl / rubber roll widths vary — enter ft + in manually.
                const wf = Math.floor(rs.roll_width_ft || 0);
                const wi = Math.round(((rs.roll_width_ft || 0) - wf) * 12);
                const setW = (f, i) => set({ roll_width_ft: Math.max(0, (parseFloat(f) || 0) + (parseFloat(i) || 0) / 12) });
                return (<>
                  <input type="number" min="0" step="1" value={wf} onChange={(e) => setW(e.target.value, wi)} style={{ ...inNum, width: 40 }} /><span style={{ color: "var(--ink-muted)" }}>ft</span>
                  <input type="number" min="0" max="11.75" step="0.25" value={wi} onChange={(e) => setW(wf, e.target.value)} style={{ ...inNum, width: 42 }} /><span style={{ color: "var(--ink-muted)" }}>in</span>
                </>);
              })()}
              <span style={{ color: "var(--ink-muted)" }} title={tx("Max length of ONE roll (ft) — cuts pack across multiple rolls; 0 = continuous / no limit")}>{tx("Max roll (ft)")}</span>
              <input type="number" min="0" step="1" value={rs.roll_length_ft || 0} onChange={(e) => set({ roll_length_ft: Math.max(0, parseFloat(e.target.value) || 0) })} style={{ ...inNum, width: 52 }} />
            </div>
            <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
              <span style={{ color: "var(--ink-muted)" }} title={tx("Seam allowance PER PIECE (inches) — adjacent strips overlap by 2× this")}>{tx("Seam (in)")}</span>{num("seam_allowance_in")}
              <span style={{ color: "var(--ink-muted)" }} title={tx("Wall overage / tuck-up at each cut end (inches)")}>{tx("Wall (in)")}</span>{num("wall_overage_in")}
            </div>
            {/* One piece to the roll width (D1-A: rooms up to 12'0" wide = one
                piece, no side seam). A spec stored before the box existed reads unchecked and
                figures as it always did; a new spec mints it checked (defaultRollSetup). */}
            <label style={{ display: "flex", alignItems: "center", gap: 6, cursor: "pointer" }}
              title={tx("A room no wider than the roll is laid as ONE piece: the side wall trim shrinks to what the roll leaves, the run ends keep theirs. Off = one lane holds only roll − 2 × wall trim, so a room exactly the roll width seams a sliver lane.")}>
              <input type="checkbox" name="roll-one-piece" checked={rs.one_piece_to_roll_width === true}
                onChange={(e) => set({ one_piece_to_roll_width: e.target.checked })} />
              <span style={{ color: "var(--ink-muted)" }}>{tx("Rooms up to roll width: one piece (no side trim)")}</span>
            </label>
            <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
              <span style={{ color: "var(--ink-muted)" }}>{tx("Run")}</span>
              <select value={rs.direction} onChange={(e) => set({ direction: e.target.value })} style={{ ...inNum }}>
                <option value="auto">{tx("Auto")}</option><option value="ns">{tx("N/S")}</option><option value="ew">{tx("E/W")}</option>
              </select>
              {/* Unit of sale only — NO price here. The stored takeoff is
                  quantities-only by construction (conditions ride revisions,
                  exports, and the training corpus); dollars join at the
                  estimate layer like every other material. */}
              <span style={{ color: "var(--ink-muted)" }}>{tx("Sold")}</span>
              <select value={rs.price_unit} onChange={(e) => set({ price_unit: e.target.value })} style={{ ...inNum }}>
                <option value="sy">{tx("per SY")}</option><option value="sf">{tx("per SF")}</option><option value="lf">{tx("per LF")}</option>
              </select>
            </div>
            {/* Pattern repeat — the manufacturer's repeat off the spec sheet
                ("Pattern Rpt: 72"W x 140.6"L"), in inches. 0 = plain goods.
                Every drop is cut to whole length repeats so adjacent drops
                match (lib/rollgoods.js applyPatternRepeat). */}
            <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}
              title={tx("Pattern repeat off the product spec sheet, in inches (e.g. Pattern Rpt: 72\"W x 140.6\"L). 0 = plain goods, no repeat.")}>
              <span style={{ color: "var(--ink-muted)" }} title={tx("Length repeat (inches) — every drop is cut to a whole number of these so adjacent drops match")}>{tx("Pattern repeat — length (in)")}</span>
              <input type="number" name="roll-pattern-repeat-length" min="0" step="0.1" value={rs.pattern_repeat_length_in ?? 0}
                onChange={(e) => set({ pattern_repeat_length_in: Math.max(0, parseFloat(e.target.value) || 0) })} style={{ ...inNum, width: 56 }} />
              <span style={{ color: "var(--ink-muted)" }} title={tx("Width repeat (inches) — seams side-match only when the roll width is a whole multiple of it; a mismatch is flagged below")}>{tx("Pattern repeat — width (in)")}</span>
              <input type="number" name="roll-pattern-repeat-width" min="0" step="0.1" value={rs.pattern_repeat_width_in ?? 0}
                onChange={(e) => set({ pattern_repeat_width_in: Math.max(0, parseFloat(e.target.value) || 0) })} style={{ ...inNum, width: 56 }} />
              <span style={{ display: "inline-flex", alignItems: "center", gap: 6, whiteSpace: "nowrap" }}>
                <span style={{ color: "var(--ink-muted)" }} title={tx("Straight: every drop starts at the same point in the pattern. Half-drop: every other drop starts half a length repeat lower. Drop (progressive): each drop starts a further fraction of a repeat lower — a quarter drop steps 0, ¼, ½, ¾. Stagger (alternating): every other drop is offset by the fraction, so the third drop is back in line with the first.")}>{tx("Match")}</span>
                <select name="roll-pattern-match" value={["half_drop", "drop", "stagger"].includes(rs.pattern_match) ? rs.pattern_match : "straight"} onChange={(e) => set({ pattern_match: e.target.value })} style={{ ...inNum }}>
                  <option value="straight">{tx("straight")}</option><option value="half_drop">{tx("half-drop")}</option>
                  <option value="drop">{tx("drop (progressive)")}</option><option value="stagger">{tx("stagger (alternating)")}</option>
                </select>
                {(rs.pattern_match === "drop" || rs.pattern_match === "stagger") && (() => {
                  // the drop fraction: presets ¼ ⅓ ½, or any 0 < f < 1 typed in
                  const f = patternDropFraction(rs.pattern_drop_fraction);
                  const preset = [0.25, 1 / 3, 0.5].find((v) => Math.abs(v - f) < 1e-6);
                  return (<>
                    <select name="roll-pattern-drop-fraction" value={preset != null ? String(preset) : "custom"} title={tx("Drop fraction — how far down the length repeat each offset drop starts")}
                      onChange={(e) => set({ pattern_drop_fraction: Number(e.target.value) })} style={{ ...inNum }}>
                      <option value={String(0.25)}>¼</option><option value={String(1 / 3)}>⅓</option><option value={String(0.5)}>½</option>
                      {preset == null && <option value="custom" disabled>{tx("custom")}</option>}
                    </select>
                    <input type="number" name="roll-pattern-drop-fraction-custom" min="0.01" max="0.99" step="0.01" value={Math.round(f * 1000) / 1000}
                      title={tx("Any drop fraction 0–1 (e.g. 0.2)")}
                      onChange={(e) => { const v = parseFloat(e.target.value); if (v > 0 && v < 1) set({ pattern_drop_fraction: v }); }} style={{ ...inNum, width: 52 }} />
                  </>);
                })()}
              </span>
              {/* Which drops the match applies to: every drop, or only
                  the drops of a room that seams — a one-lane room has no neighbouring drop
                  to match, so it is cut to its run. "All" is the stored default. Centered
                  runs is the corridor match: a run one width repeat wide is cut on a repeat
                  column, centered, two to a 12-ft width on a 72" repeat; border bands pack
                  many to a width (lib/rollgoods.js centeredMode). */}
              <span style={{ display: "inline-flex", alignItems: "center", gap: 6, whiteSpace: "nowrap" }}>
                <span style={{ color: "var(--ink-muted)" }} title={tx("Every drop: every cut rounds to whole repeats. Where drops seam: only rooms of two or more drops round; a single-drop room is cut to its run. Centered runs (corridors): a run no wider than the width repeat is cut on one repeat column, centered, with no side trim — the roll's columns side by side; border bands narrower than half a repeat pack many to a width; a run rounds to whole repeats only where it butts another end to end. Needs the width repeat.")}>{tx("Match on")}</span>
                <select name="roll-pattern-match-scope" value={["seamed", "centered"].includes(rs.pattern_match_scope) ? rs.pattern_match_scope : "all"} onChange={(e) => set({ pattern_match_scope: e.target.value })} style={{ ...inNum }}>
                  <option value="all">{tx("every drop")}</option><option value="seamed">{tx("where drops seam")}</option><option value="centered">{tx("centered runs (corridors)")}</option>
                </select>
              </span>
            </div>
            {rollMeta && rollMeta.warnings && rollMeta.warnings.length > 0 && rollMeta.warnings.map((w) => (
              <div key={w.code} data-roll-warning={w.code} style={{ fontSize: 11, color: "var(--c-danger)" }}>⚠ {w.message}</div>
            ))}
            {rollMeta && rollMeta.plan && rollMeta.plan.orderFt > 0 && (() => {
              // The FAMILY's plan (lib/rollgoods.js figureRollPlans) — the same figure the
              // estimate's finish line prices, so it reads the plan's roll and sell unit
              // rather than this condition's spec. A twin shows its family's one order.
              const pl = rollMeta.plan;
              const rollFtPlan = pl.orderFt;
              const qty = pl.orderQty;   // the inch-rounded order — the number the finish line prices
              const unit = pl.priceUnit.toUpperCase();
              const fmt = (v) => v.toFixed(Math.abs(v) < 100 ? 1 : 0);
              const plainFt = rollMeta.patterned && Number.isFinite(rollMeta.plainFt) ? rollMeta.plainFt : null;
              const extraFt = plainFt != null ? Math.max(0, rollFtPlan - plainFt) : 0;
              const extraQty = plainFt != null ? Math.max(0, qty - rollQtyForUnit(plainFt, pl.rollWidthFt, pl.priceUnit)) : 0;
              return (
                <div data-roll-figured style={{ fontSize: 11, color: "var(--ink)", background: "var(--paper-cream)", padding: "4px 6px" }}>
                  {rollMeta.oversize || pl.offColumnLanes > 0 ? <b role="status">{tx("Cut plan cannot be ordered: correct stock length and pattern alignment.")}</b> : <><Tx k={"Figured: order <0><1/> ft</0> · <2/> on a <3><4/> roll</3>"} c={[<b />, Math.ceil(rollFtPlan), <b>{fmt(qty)} {unit}</b>, <b data-roll-width />, ftIn(pl.rollWidthFt)]} /> ({ROLL_WIDTH_SOURCE[pl.rollWidthSource] || tx("condition setup")})</>}
                  {!rollMeta.oversize && !pl.offColumnLanes && pl.netQty > 0 ? <>{" "}{tx("· net")}{" "}{fmt(pl.netQty)} {unit} (+{((qty / pl.netQty - 1) * 100).toFixed(1)}%)</> : null}
                  {rollMeta && rollMeta.rollLenFt > 0 ? <> · <b>{rollMeta.rolls}{" "}{tx("roll")}{rollMeta.rolls === 1 ? "" : "s"}</b> @ {rollMeta.rollLenFt} ft</> : null}
                  <div data-roll-plan style={{ marginTop: 2, color: "var(--ink-secondary)" }}
                    title={tx("The cut plan the estimate prices: every room of every condition in this family, each ×N unit nested on the roll N times. Runs are chosen per room — fewest seams first, then least footage. A border, frame or L/U corridor at most half its bounding box is laid as straight bands, each along its own length.")}>
                    {pl.condCount > 1 ? tx("family of {{condCount}} ·", { condCount: pl.condCount }) + " " : ""}{pl.units} {" "}<Tx k={"unit<0/> · <1/> room<2/> nested · <3/> cut<4/> · <5/> seamed room<6/><7/> · runs <8/> N/S ·"} c={[pl.units === 1 ? "" : "s", pl.roomCopies, pl.roomCopies === 1 ? "" : "s", pl.cuts, pl.cuts === 1 ? "" : "s", pl.seamedRooms, pl.seamedRooms === 1 ? "" : "s", pl.onePieceRooms ? " " + tx("· {{onePieceRooms}} one piece at the roll width", { onePieceRooms: pl.onePieceRooms }) : "", pl.runs.ns]} />{" "} {pl.runs.ew} {tx("E/W")}{pl.runs.bands ? " " + tx("· {{bands}} in bands", { bands: pl.runs.bands }) : ""}
                  </div>
                  {(pl.flags || []).map((f) => (
                    <div key={f.code} data-roll-flag={f.code} style={{ marginTop: 2, color: "var(--c-warning)" }}>⚑ {f.message}</div>
                  ))}
                  {pl.incomplete ? <div style={{ color: "var(--c-danger)", marginTop: 2 }}>{tx("⚠ still reading a sheet's page size — the plan is short rooms until it lands.")}</div> : null}
                  {plainFt != null ? (
                    <div data-roll-pattern-extra style={{ marginTop: 2 }}
                      title={tx("The same cut layout figured as plain goods, versus cut to whole pattern repeats. The difference is what the pattern match costs.")}>
                      <Tx k={"Pattern match: <0/> (+<1/> ft) over plain goods ("} c={[<b>+{fmt(extraQty)} {unit}</b>, extraFt.toFixed(1)]} />{fmt(qty - extraQty)} {unit})
                    </div>
                  ) : null}
                  {rollMeta && rollMeta.oversize ? <div style={{ color: "var(--c-danger)", marginTop: 2 }}>{tx("⚠ a cut is longer than one roll — it needs a cross-seam.")}</div> : null}
                </div>
              );
            })()}
          </div>
        );
      })()}
    </div>
  );
}

const EMPTY_HIDDEN = new Set();   // stable default — a fresh Set() per render would defeat the memo

function TakeoffsPanel({
  allowFlooring, open, width, multiSheet, units = "imperial", quoteMetric = false,
  conditions, activeCond, hiddenConds = EMPTY_HIDDEN, rollFtByCond = {}, rollMetaByCond = {}, tileByCond = {}, rollSeamByCond = {}, membraneByCond = {}, membraneBandByCond = {}, shapes, shapeLabels = [], palette = [],
  visRowById, projRowById = new Map(), dirtyConds = new Set(),
  plays = [], playsStatus = "ready", matLib = [], matLibStatus = "ready", sourcebook,
  panelPrefs, epoch, openMaterialsRef, clearSelectionRef, reassigning, alternates = [],
  onBaseDoors,
  onSetActive, onActivate, onLocate, onTogglePin, onToggleHidden, onAddCondition, onDeleteCondition,
  onBulkWaste, onBulkColor, onBulkDelete,
  onUpdateCond, onSetCondParam, onSetFlooringType, onEditConditionSettings,
  onUpdateBuildupRow, onRemoveBuildupRow, onAcceptBuildupEdit, onRejectBuildupEdit, onAcceptAllBuildupEdits,
  onAddSupportRow, onApplyTradeRows, onSetEdgeRole, tradeRingFt, onAddWaterproofing, onSetFinishWaste, onPopulateTypical, onUseWasteDefault,
  onFollowFamilyRow, onRestoreDroppedRow, onSplitCondition, me = "", wastePrefs = null, onOpenSource,
  estRules = null, onAnswerPatternWaste,
  onSavePlay, onApplyPlay, onDeletePlay, onRefreshPlays,
  onAddLabel, onRenameLabel, onRemoveLabel,
  onAddLibraryMaterial, onDeleteLibMaterial, onRefreshMatLib,
  sheetLabel, onPanelPrefs, onToggleCollapse, onHoldGesture, projectName = "",
}) {
  const [panelTab, setPanelTab] = useState("takeoffs");       // "takeoffs" | "library" | "materials" | "labels"
  const [takeoffsView, setTakeoffsView] = useState("all");    // "all" (flat, visible sheets) | "sheet" | "label" (grouped, whole project)
  const [condQuery, setCondQuery] = useState("");             // live filter over the condition list (transient, never persisted)
  const [matQuery, setMatQuery] = useState("");               // Materials tab search (transient; describes the workspace library, so hydrate/epoch leaves it alone)
  const [panelMatOpen, setPanelMatOpen] = useState(false);    // build-up editor expanded inline under the active row
  const [pickerOpen, setPickerOpen] = useState(false);        // MaterialPicker catalog modal
  const [matMsg, setMatMsgText] = useState(""); const [matOk, setMatOk] = useState(false); const setMatMsg = (text, ok = false) => { setMatMsgText(text); setMatOk(ok); };                 // Materials tab feedback line
  const [closedGroups, setClosedGroups] = useState(() => new Set()); // collapsed tag-family groups in the flat view's grouped mode
  // multi-select for bulk edit — VIEW STATE ONLY, never persisted. ⌘/ctrl-click
  // toggles a row into the set, ⇧-click ranges from the last toggle in the
  // current view order, plain click clears (and activates, as always).
  const [checkedConds, setCheckedConds] = useState(() => new Set());
  const [bulkWaste, setBulkWaste] = useState("");             // bulk-band finish-waste draft (percent, as typed)
  const checkAnchorRef = useRef(null);
  const rootRef = useRef(null);   // panel root — mid-drag width writes bypass React
  const dragRef = useRef(null);   // { sx, sw, w } — w is the live width during the drag

  // hydrate (mount load or revision restore) replaced the conditions this view
  // state described — a filter / checked set / range anchor / collapsed groups
  // aimed at the PRE-load list would misfire on ids and tags that happen to
  // survive. Cleared in place so panelTab (and the width pref) survive. On
  // mount this is a no-op (fresh state).
  useEffect(() => {
    setCondQuery(""); setMatMsg("");
    setCheckedConds((s) => (s.size ? new Set() : s));
    checkAnchorRef.current = null;
    setClosedGroups((s) => (s.size ? new Set() : s));
  }, [epoch]);

  // the canvas dismisses a live bulk selection through this ref on ANY
  // condition activation or shape-selection change (chips, hotkeys, applyPlay,
  // marquee) — plain activation must never leave a stale checked set behind
  useEffect(() => {
    if (!clearSelectionRef) return undefined;
    clearSelectionRef.current = () => setCheckedConds((s) => (s.size ? new Set() : s));
    return () => { clearSelectionRef.current = null; };
  }, [clearSelectionRef]);

  // the canvas's "take me to the materials editor" surfaces (condition-bar
  // Materials button, Populate typical, applyPlay) reach this view state
  // through the shared ref
  useEffect(() => {
    if (!openMaterialsRef) return undefined;
    openMaterialsRef.current = () => { setPanelTab("takeoffs"); setPanelMatOpen(true); };
    return () => { openMaterialsRef.current = null; };
  }, [openMaterialsRef]);

  // Resize by dragging the panel's left edge. Mid-drag the width lives in a
  // ref and goes straight to the panel root's DOM style — NO pref commit per
  // move (each one would re-render the whole canvas tree and re-write
  // localStorage). The canvas's detail-crop gesture window is held per move
  // (onHoldGesture, like wheel zoom) and state commits ONCE on release, so the
  // persistence effect and the detail crop fire once per drag.
  const onResizeDown = (e) => {
    e.preventDefault();
    dragRef.current = { sx: e.clientX, sw: width, w: width };
    e.currentTarget.setPointerCapture(e.pointerId);
  };
  const onResizeMove = (e) => {
    const d = dragRef.current; if (!d) return;
    if (e.buttons === 0) { onResizeEnd(e); return; }   // release happened off-window — a missed pointerup must not leave a phantom drag
    onHoldGesture();
    d.w = clampPanelW(d.sw + (d.sx - e.clientX));
    if (rootRef.current) rootRef.current.style.width = `${d.w}px`;
  };
  // shared by pointerup / pointercancel / lostpointercapture — any way the
  // gesture ends, the width commits exactly once
  const onResizeEnd = (e) => {
    const d = dragRef.current; if (!d) return;
    dragRef.current = null;
    onPanelPrefs((p) => (p.w === d.w ? p : { ...p, w: d.w }));
    try { e.currentTarget.releasePointerCapture(e.pointerId); } catch { /* gone */ }
  };

  const condById = useMemo(() => Object.fromEntries(conditions.map((c) => [c.id, c])), [conditions]);
  const aCond = condById[activeCond];
  const anyLabeledShape = useMemo(() => shapes.some((s) => !!shapeLabelValue(s)), [shapes]);
  // "label" with no labels left falls back to flat (same rule as the old overlay)
  const tv = takeoffsView === "label" && !(anyLabeledShape || shapeLabels.length) ? "all" : takeoffsView;

  // the one finish-tag match rule — the row filter and the "no match" message
  // must agree on what "matches" means. The ACTIVE condition is force-included
  // past the filter (hotkeys/palette can activate a row the query hides, and
  // the editors live only in the active row).
  const condQ = condQuery.trim().toLowerCase();
  const matchesQuery = (c) => !condQ || (c?.finish_tag || "").toLowerCase().includes(condQ);
  const passes = (c) => matchesQuery(c) || c?.id === activeCond;

  // grouped views are whole-project reconciliation (lib/totals.js) — grouping
  // exists to reconcile across the set, so it never hides closed sheets.
  // sheetLabel is an identity-stable forwarder, safe as a memo dep.
  const groups = useMemo(() => {
    if (tv === "sheet") return sheetGroupedRows(conditions, shapes).map((g) => ({ key: `s:${g.sheet_id}`, name: sheetLabel(g.sheet_id), rows: g.rows }));
    if (tv === "label") return labelGroupedRows(conditions, shapes, shapeLabels).map((g) => ({ key: `l:${g.label}`, name: g.label, dim: g.value == null, rows: g.rows }));
    return null;
  }, [tv, conditions, shapes, shapeLabels, sheetLabel]);
  const shownGroups = useMemo(() => {
    if (!groups) return null;
    if (!condQ) return groups;
    return groups.map((g) => ({ ...g, rows: g.rows.filter((r) => passes(condById[r.id])) })).filter((g) => g.rows.length);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [groups, condQ, activeCond, condById]);
  const flatConds = useMemo(() => (condQ ? conditions.filter(passes) : conditions),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [conditions, condQ, activeCond]);
  const searchMiss = !!condQ && conditions.length > 0
    && (groups ? !groups.some((g) => g.rows.some((r) => matchesQuery(condById[r.id]))) : !conditions.some(matchesQuery));

  // ── flat view: VIEW-ONLY natural sort + tag-family grouping (az/group
  // panelPrefs, diff-persisted by the canvas). The conditions array order
  // stays canonical — 1–9 hotkeys are positional and the payload serializes
  // it. The grouped By-sheet / By-label views keep their own grouping.
  const sortedFlat = useMemo(
    () => (panelPrefs.az ? [...flatConds].sort((a, b) => natCompare(a.finish_tag, b.finish_tag)) : flatConds),
    [flatConds, panelPrefs.az]
  );
  const flatGroups = useMemo(() => {
    if (!panelPrefs.group) return [{ name: null, items: sortedFlat }];
    const by = new Map();
    for (const c of sortedFlat) {
      const fam = tagFamily(c.finish_tag);
      if (!by.has(fam)) by.set(fam, []);
      by.get(fam).push(c);
    }
    return [...by.entries()].sort((a, b) => natCompare(a[0], b[0])).map(([name, items]) => ({ name, items }));
  }, [sortedFlat, panelPrefs.group]);
  // the one "which rows does a collapsed group show" rule — a collapsed group
  // still renders its ACTIVE row: hotkeys, chips and applyPlay can activate a
  // condition the view hides, and the editors live only in the active row.
  // Shared by the ⇧-range order below AND the render, so they can never
  // disagree on what's visible.
  const groupVisibleItems = useCallback(
    (g) => (g.name != null && closedGroups.has(g.name) ? g.items.filter((c) => c.id === activeCond) : g.items),
    [closedGroups, activeCond]
  );
  // ⇧-ranges follow the DISPLAYED flat order (current sort/grouping, skipping
  // collapsed groups — except the active row, which a collapsed group still
  // renders, so ranges anchored on or through it must see it too)
  const visibleCondOrder = useMemo(
    () => flatGroups.flatMap((g) => groupVisibleItems(g).map((c) => c.id)),
    [flatGroups, groupVisibleItems]
  );
  // bulk actions run on the LIVE intersection — checkedConds is view state and
  // deletes elsewhere (or a stale set) must never inflate a count or a patch
  const liveChecked = conditions.filter((c) => checkedConds.has(c.id));
  const liveIds = () => new Set(liveChecked.map((c) => c.id));
  const toggleChecked = (id) => {
    setCheckedConds((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n; });
    checkAnchorRef.current = id;
  };
  const rangeCheck = (id) => {
    const a = checkAnchorRef.current;
    const ai = a ? visibleCondOrder.indexOf(a) : -1, bi = visibleCondOrder.indexOf(id);
    if (ai < 0 || bi < 0) { toggleChecked(id); return; }
    const [lo, hi] = ai < bi ? [ai, bi] : [bi, ai];
    setCheckedConds((s) => { const n = new Set(s); for (let k = lo; k <= hi; k++) n.add(visibleCondOrder[k]); return n; });
  };
  const applyBulkWaste = () => {
    const v = Math.max(0, parseFloat(bulkWaste));
    if (!Number.isFinite(v)) return;
    onBulkWaste(liveIds(), v);
  };
  const bulkDelete = async () => {
    if (!liveChecked.length) return;
    // the canvas confirms + mutates; the selection clears only if it went through
    if (await onBulkDelete(liveIds())) { setCheckedConds(new Set()); checkAnchorRef.current = null; }
  };

  // unit-system display edge (mirrors the canvas HUD): internal math stays feet
  const fa = (sf) => `${num(areaVal(sf, units))} ${areaUnit(units)}`;
  const fl = (lf) => `${num(lenVal(lf, units))} ${lenUnit(units)}`;

  // build-up quantity preview — EXACT copy of the canvas's buildupQty math
  // (base → unit convert → seam → waste → coverage), fed by the WHOLE-PROJECT
  // totals (projRowById, memoized in the canvas from conditions+shapes, ×N
  // multiplier included) — the number the commit writes and the estimate
  // prices. It read the open-sheet slice before, so waste and container counts
  // under-read whenever a condition ran across sheets (Multifamily, 2026-09-16).
  const visRow = projRowById.get(activeCond) || visRowById.get(activeCond);
  // seam_lf is the FIGURED roll-layout seam length (weld rod / carpet seam tape), passed in from
  // the canvas's rollSeamByCond memo — 0 until the condition carries a roll goods spec, and then
  // the row reads "needs a measure" instead of guessing a fraction of the perimeter
  // area_sf = the condition's TOTAL SF (floor + wall + border) — what
  // commit_annotations writes into the scope item's measure.area_sf and what the
  // estimate then prices off. Previewing it off the floor alone is what made a
  // wall-tile row read "— needs a measure" here while the bid carried the full
  // wall SF for the same row.
  const baseForBasis = (basis) =>
    basis === "perimeter_lf" ? (visRow?.lf || 0)
      : basis === "wall_sf" ? (visRow?.wall_sf || 0)
        : basis === "seam_lf" ? (rollSeamByCond[activeCond] || 0)
        : basis === "band_lf" ? (membraneBandByCond[activeCond] || 0)
        : STAIR_BASIS_KEYS.includes(basis) ? (Number(visRow?.stair?.[basis]) || 0)
          : basis === "count" ? (visRow?.ea || 0)
            : basis === "volume_cy" ? ((visRow?.floor_sf || 0) * (Number(aCond?.params?.depth_ft) || 0) / 27)
              : basis === "manual" || basis === "formula" ? null
              : ((visRow?.floor_sf || 0) + (visRow?.wall_sf || 0) + (visRow?.border_sf || 0));  // area_sf (default)
  // Which measures this condition actually carries — the answer a row gets when
  // its own basis finds nothing. Order matters: the first entry is what the
  // one-click fix offers, so the biggest real measure leads.
  const slabOutline = slabOutlineOf(aCond, shapes);
  const measured = [
    { basis: "area_sf", qty: baseForBasis("area_sf"), text: fa(baseForBasis("area_sf")) },
    { basis: "wall_sf", qty: visRow?.wall_sf || 0, text: tx("{{fa}} of wall", { fa: fa(visRow?.wall_sf || 0) }) },
    { basis: "perimeter_lf", qty: visRow?.lf || 0, text: fl(visRow?.lf || 0) },
    { basis: "seam_lf", qty: rollSeamByCond[activeCond] || 0, text: tx("{{num}} LF of seams", { num: num(rollSeamByCond[activeCond] || 0) }) },
    { basis: "count", qty: visRow?.ea || 0, text: `${num(visRow?.ea || 0)} EA` },
    // a stairs condition's figured flights (lib/stairs.js): the bases its labor / nosing rows read
    ...(visRow?.stair ? STAIR_BASIS_KEYS.map((b) => ({ basis: b, qty: Number(visRow.stair[b]) || 0, text: `${num(Number(visRow.stair[b]) || 0)} ${BASIS_LABEL[b] || b}` })) : []),
  ].filter((m) => m.qty > 0).sort((a, b) => b.qty - a.qty);
  const buildupQty = (row) => {
    const basis = row.basis || "area_sf";
    if (basis === "formula") return { base: null, fin: null };
    // a ton / lb row on a run or a count is a WEIGHT: lb/ft x LF, lb each x count; no weight, no quantity (lib/steelWeight.js)
    const wr = weightRow(row, aCond, { lf: visRow?.lf || 0, ea: visRow?.ea || 0 });
    if (wr.is) return wr.base == null ? { base: null, fin: null } : { base: wr.base, fin: wr.base };
    // a manual row's base is what the estimator STATED on it (manual_qty), never a measure
    let base = basis === "manual" ? (Number(row.manual_qty) > 0 ? Number(row.manual_qty) : null) : baseForBasis(basis);
    if (base == null || !(base > 0)) return { base: null, fin: null };
    const cov = Number(row.coverage) || 0;
    const conversionBasis = row.purchase_calculation && basis === "manual" ? (row.purchase_calculation.manual_measure_unit === "sf" ? "area_sf" : "perimeter_lf") : row.purchase_calculation && basis === "seam_lf" ? "perimeter_lf" : basis;
    const conv = cov ? 0 : unitConv(conversionBasis, row.unit, !!aCond?.trade || quoteMetric || !!row.purchase_calculation);   // a coverage already converts (base units per unit)
    if (conv) base = base / conv;
    let eff = base;
    if (row.purchase_calculation?.mode === "measure") eff *= row.purchase_calculation.area_fraction ?? 1;
    if (row.seam_factor) eff *= 1 + Number(row.seam_factor);
    eff *= 1 + (Number(row.waste_pct) || 0);
    // each-priced items with waste are bought whole (engines/takeoff.py _component_qty_need): 32 bolts + 5 % = 34
    const fin = cov ? purchaseCeil(eff / cov) : (String(row.unit || "").toLowerCase() === "ea" && eff > base) ? purchaseCeil(Math.round(eff * 1e6) / 1e6) : Math.round(eff * 100) / 100;
    return { base: Math.round(base * 100) / 100, fin };
  };

  const matQ = matQuery.trim().toLowerCase();
  const shownMatLib = matQ ? matLib.filter((m) => `${m.name || ""} ${m.spec || ""} ${m.vendor || ""}`.toLowerCase().includes(matQ)) : matLib;

  const btnSmall = { padding: "2px 7px", borderRadius: 0, border: "1px solid var(--ink-faint)", background: "transparent", color: "var(--ink-muted)", cursor: "pointer", fontSize: 11 };
  const btnAddFull = { width: "100%", padding: "6px 10px", borderRadius: 0, border: "1px dashed var(--ink-faint)", background: "transparent", color: "var(--ink-muted)", cursor: "pointer", fontSize: 12 };

  // ONE row renderer for the flat and grouped views. `full` (flat view only)
  // adds the build-up expander + delete; grouped views keep the old overlay's
  // slimmer row (a condition repeats across groups — one editor home).
  const renderCondRow = (c, r, full) => {
    if (!c) return null;
    const on = c.id === activeCond;
    const matOn = full && on && panelMatOpen;
    const checked = checkedConds.has(c.id);
    const pinIdx = palette.indexOf(c.id);
    const pinned = pinIdx >= 0;
    // 1–9 hotkey badge follows the same rule as the keys (lib/conditionHotkeys.js): the pins first, in palette
    // order (cobalt), then every other condition in list order (muted) — one number per row (W14)
    const hIdx = hotkeyNumber(conditions, palette, c.id) - 1;
    const hot = hIdx >= 0 && hIdx < 9;
    const vis = { sf: r?.floor_sf || 0, wsf: r?.wall_sf || 0, lf: r?.lf || 0, ea: r?.ea || 0 };
    // whole-project Σ suffix (flat view only — grouped views already reconcile
    // the whole project): shown ONLY when the project holds more than the open
    // sheets, so the common everything-on-this-sheet case stays one number.
    const qtys = (o) => [o.sf ? fa(o.sf) : "", o.wsf ? `${fa(o.wsf)} wall` : "", o.lf ? fl(o.lf) : "", o.ea ? `${num(o.ea, 0)} EA` : ""].filter(Boolean).join(" · ");
    // Whole-project totals in BOTH views. This used to be flat-view-only, on the
    // reasoning that grouped views already reconcile the project — but the Σ is
    // what keeps a condition traced on a CLOSED sheet from reading as a dead "—".
    // Leitchfield's wall tile lived on p634 while the estimator worked p628, so
    // the rail showed nothing for it and the takeoff read as broken.
    const pr = projRowById.get(c.id) || null;
    const prQ = pr ? { sf: pr.floor_sf || 0, wsf: pr.wall_sf || 0, lf: pr.lf || 0, ea: pr.ea || 0 } : vis;
    const any = (o) => !!(o.sf || o.wsf || o.lf || o.ea);
    const differs = (a, b) => Math.abs(a.sf - b.sf) > 0.005 || Math.abs(a.wsf - b.wsf) > 0.005 || Math.abs(a.lf - b.lf) > 0.005 || Math.abs(a.ea - b.ea) > 0.005;
    // The FLAT view leads with the whole-project number — the one the bid is
    // built on — and the open-sheet share is the aside, shown only when it
    // differs. It was the other way round: the sheet slice led and the project
    // total trailed as a Σ in --ink-faint, the divider colour (the dark tokens
    // say outright it fails contrast as text). Click to a sheet that held none
    // of a condition and its quantity read as gone (Multifamily, 2026-09-16). The
    // grouped views lead with their group's number — that is what grouping is
    // for — and keep the Σ, in readable ink.
    const here = multiSheet ? "these sheets" : "this sheet";
    const lead = full ? prQ : vis;
    const aside = full
      ? (any(prQ) && !any(vis) ? `none on ${here}` : differs(prQ, vis) ? `${qtys(vis)} on ${here}` : "")
      : (differs(prQ, vis) ? `Σ ${qtys(prQ) || "0"}` : "");
    const shapeCount = (full ? pr?.shape_count : r?.shape_count) || 0;
    const buCount = (c.buildup || []).length;
    const hidden = hiddenConds.has(c.id);
    return (
      <div key={c.id} data-cond-id={c.id} style={{ borderTop: "1px solid var(--ink-faint)", background: checked ? "var(--tint-select)" : on ? "var(--tint-active)" : "transparent", borderLeft: on ? `3px solid ${c.color}` : checked ? "3px solid var(--cobalt)" : "3px solid transparent" }}>
        <div className="spline-condition-row" draggable
          onDragStart={(e) => { e.dataTransfer.setData(CONDITION_DND_MIME, c.id); e.dataTransfer.effectAllowed = "copy"; }}
          onClick={(e) => {
            // ⌘/⇧ build the bulk selection (flat view only — grouped views
            // repeat a condition across groups, so ranges would be ambiguous);
            // plain click activates, which also dismisses a live selection.
            if (full && (e.metaKey || e.ctrlKey)) { toggleChecked(c.id); return; }
            if (full && e.shiftKey) { rangeCheck(c.id); return; }
            onActivate(c.id);
          }}
          onDoubleClick={() => onLocate(c.id)}
          title={reassigning ? tx("Make this the active condition (the selected shape keeps its assignment — use the condition chips to reassign)") : tx("Make this the active condition · double-click zooms to its takeoffs{{v1}} · drag to the quick-access palette to pin", { v1: full ? " " + tx("· ⌘-click / ⇧-click selects for bulk edit") : "" })}
          style={{ display: "flex", alignItems: "center", gap: 8, padding: full ? "8px 12px" : "6px 12px", cursor: "pointer", userSelect: "none", opacity: hidden ? 0.45 : 1 }}>
          {hot && <span title={pinned ? tx("Palette shortcut — press {{v1}} to activate", { v1: hIdx + 1 }) : tx("Press {{v1}} to activate (pin to lock this number)", { v1: hIdx + 1 })} style={{ fontSize: 9, fontFamily: "var(--f-mono,monospace)", color: pinned ? "var(--cobalt)" : "var(--ink-muted)", border: `1px solid ${pinned ? "var(--cobalt)" : "var(--ink-faint)"}`, borderRadius: 3, padding: "0 3px", flexShrink: 0 }}>{hIdx + 1}</span>}
          <span style={{ borderRadius: 4, overflow: "hidden", lineHeight: 0, flexShrink: 0 }}><HatchSwatch type={c.hatch || "solid"} line={c.color} fill={c.fill} /></span>
          <div style={{ minWidth: 0, flex: 1 }}>
            <div style={{ fontWeight: on ? 700 : 600, color: "var(--ink)", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>{c.finish_tag}{(c.multiplier || 1) > 1 ? <span style={{ color: "var(--ink-muted)", fontWeight: 500 }}> ×{c.multiplier}</span> : null}{c.unit_type ? <span title={tx("Unit type — this condition is one {{unit_type}} measured once and counted ×{{v1}}. It books onto the same bid line as any other {{finish_tag}} condition.", { unit_type: c.unit_type, v1: c.multiplier || 1, finish_tag: c.finish_tag })} style={{ color: "var(--ink-muted)", fontWeight: 500 }}> · {c.unit_type}</span> : null}{altValue(c) ? <span title={tx("Bid alternate — this condition's shapes are priced in the alternate, not the base bid (+ = only in it, − = the alternate deducts them)")} style={{ color: "var(--c-warning, var(--cobalt))", fontWeight: 600, fontSize: 10.5 }}> {altBadge(alternates, c)}</span> : null}</div>
            <div style={{ fontFamily: "var(--f-mono,monospace)", fontSize: 11, color: "var(--ink-muted)" }}>
              {/* UNSENT — this condition changed since its last Send to Scope, so
                  the bid does not have it yet. Sits in the quantity line because
                  that is the number it contradicts: what you are reading here is
                  the canvas, and the estimate is reading something older. */}
              {dirtyConds.has(c.id) ? (
                <span title={tx("Not in the estimate yet — traced or edited a moment ago. The canvas saves it a few seconds after you stop editing; the status in the top bar says when it landed (or asks the one question it can't answer for you).")}
                  style={{ color: "var(--c-warning)", fontWeight: 700, letterSpacing: "0.06em", marginRight: 6 }}>{tx("Unsent")}</span>
              ) : null}
              {qtys(lead)}{!any(lead) ? "—" : ""}
              {aside ? (
                <span title={full ? tx("Whole project leads — every sheet. The aside is what the open sheets hold of it.") : tx("Σ = whole project, every sheet. The leading numbers count this group only.")}
                  style={{ color: "var(--ink-secondary)" }}>
                  {" · "}{aside}
                </span>
              ) : null}
              {/* always-visible figured-roll suffix (the Σ pattern: a derived
                  number only when it adds information) — the full Figured line
                  lives in the active row's editor; this keeps the ORDER in
                  sight on every roll-goods row, not just the expanded one */}
              {rollFtByCond[c.id] > 0 ? (
                <span title={tx("Figured roll order — footage down the roll (side-by-side cuts share length). Open the row for the full figured line; the exports carry it too.")} style={{ color: "var(--text-faint)" }}>
                  {(any(lead) || aside) ? " · " : ""}⟲ {Math.ceil(rollFtByCond[c.id])} ft
                </span>
              ) : null}
            </div>
          </div>
          <span style={{ fontFamily: "var(--f-mono,monospace)", fontSize: 10.5, color: "var(--ink-muted)", flexShrink: 0 }}>{shapeCount}▦</span>
          <button onClick={(e) => { e.stopPropagation(); onToggleHidden(c.id, e.altKey); }}
            title={hidden ? tx("Show this condition's takeoffs again") : tx("Hide this condition's takeoffs on the canvas — view only, quantities keep counting · ⌥-click SOLOS it (hides everything else, so a marquee grabs just this condition)")}
            style={{ flexShrink: 0, padding: "2px 6px", borderRadius: 0, border: `1px solid ${hidden ? "var(--cobalt)" : "var(--ink-faint)"}`, background: "transparent", color: hidden ? "var(--cobalt)" : "var(--ink-muted)", cursor: "pointer", fontSize: 12, lineHeight: 1 }}>{hidden ? "◌" : "◉"}</button>
          <button onClick={(e) => { e.stopPropagation(); onLocate(c.id); }} title={tx("Zoom the canvas to this condition's takeoffs")}
            style={{ flexShrink: 0, padding: "2px 6px", borderRadius: 0, border: "1px solid var(--ink-faint)", background: "transparent", color: "var(--ink-muted)", cursor: "pointer", fontSize: 12, lineHeight: 1 }}>⌖</button>
          {full && (
            <button onClick={(e) => { e.stopPropagation(); onSetActive(c.id); setPanelMatOpen((v) => (on ? !v : true)); }}
              aria-label={tx("Materials for {{finish_tag}}", { finish_tag: c.finish_tag })} title={tx("Waste + supporting materials for this condition (the primary material starts at your default waste — the chip says where the % came from)")}
              style={{ flexShrink: 0, display: "inline-flex", alignItems: "center", gap: 3, padding: "2px 6px", borderRadius: 0, border: "1px solid var(--ink-faint)", background: matOn ? "var(--ink)" : "transparent", color: matOn ? "var(--paper-bright)" : "var(--ink-muted)", cursor: "pointer", fontSize: 11 }}>
              <Icon name="product" size={11} />{tx("Materials")}{buCount ? ` (${buCount})` : ""}
            </button>
          )}
          <button onClick={(e) => { e.stopPropagation(); onTogglePin(c.id); }}
            title={pinned ? tx("Unpin from the quick-access palette") : (palette.length >= PALETTE_MAX ? tx("Palette is full ({{PALETTE_MAX}})", { PALETTE_MAX }) : tx("Pin to the quick-access palette for one-click access"))}
            style={{ flexShrink: 0, display: "inline-flex", alignItems: "center", padding: "2px 5px", borderRadius: 0, border: `1px solid ${pinned ? "var(--cobalt)" : "var(--ink-faint)"}`, background: "transparent", color: pinned ? "var(--cobalt)" : (!pinned && palette.length >= PALETTE_MAX ? "var(--ink-faint)" : "var(--ink-muted)"), cursor: "pointer", lineHeight: 0 }}>
            <Icon name="pin" size={12} />
          </button>
          {full && (
            <button onClick={(e) => { e.stopPropagation(); onDeleteCondition(c.id); }} title={tx("Delete this condition (and its takeoffs)")}
              style={{ flexShrink: 0, padding: "2px 6px", borderRadius: 0, border: "1px solid var(--ink-faint)", background: "transparent", color: "var(--c-danger)", cursor: "pointer", fontSize: 12 }}>✕</button>
          )}
        </div>
        {/* appearance + params for the ACTIVE condition — the top-bar
            appearance row's compact panel twin, one home per condition (flat
            view only; grouped views repeat a condition across groups) */}
        {full && on && (
          <ConditionAppearanceEditor cond={c} onUpdateCond={onUpdateCond} rollMeta={rollMetaByCond[c.id]} onEditSettings={onEditConditionSettings} onBaseDoors={onBaseDoors} />
        )}
        {full && on && <RunBreakdown shapes={shapes} condId={c.id} units={units} style={{ margin: "4px 10px 8px" }} />}
        {full && on && c.id === activeCond && <TradeQuantities cond={c} conditions={conditions} shapes={shapes} metric={units === "metric"}
          onAddSupportRow={onAddSupportRow} onUpdateBuildupRow={onUpdateBuildupRow} onApplyRows={onApplyTradeRows} onSetEdgeRole={onSetEdgeRole} onSetMultiplier={() => onUpdateCond?.({ multiplier: 1 })} ringFt={tradeRingFt}
          onSaveInputs={(trade_inputs) => onUpdateCond?.({ trade_inputs })} />}
        {matOn && (
          <BuildupEditor cond={c} sourcebook={sourcebook} buildupQty={buildupQty} measured={c.id === activeCond ? measured : []} slabOutline={c.id === activeCond ? slabOutline : null} alternates={alternates}
            rollPlan={rollMetaByCond[c.id]?.plan || null} tilePlan={tileByCond[c.id] || null}
            membranePlans={membraneByCond[c.id] || null}
            parent={c.variant_of ? conditions.find((x) => x.id === c.variant_of) : null}
            onUpdateBuildupRow={onUpdateBuildupRow} onRemoveBuildupRow={onRemoveBuildupRow}
            onAcceptBuildupEdit={onAcceptBuildupEdit} onRejectBuildupEdit={onRejectBuildupEdit} onAcceptAllBuildupEdits={onAcceptAllBuildupEdits}
            onAddSupportRow={onAddSupportRow} onAddWaterproofing={onAddWaterproofing} onSetFinishWaste={onSetFinishWaste} onPopulateTypical={onPopulateTypical}
            onFollowFamilyRow={onFollowFamilyRow} onRestoreDroppedRow={onRestoreDroppedRow} onSplitCondition={onSplitCondition}
            me={me} wastePrefs={wastePrefs} onUseWasteDefault={onUseWasteDefault}
            estRules={estRules} onAnswerPatternWaste={onAnswerPatternWaste}
            onOpenSource={onOpenSource} />
        )}
      </div>
    );
  };

  if (!open) return null;
  return (
    <div role="region" aria-label={tx("Quantities")} ref={rootRef} data-quantities-panel style={{ width, flexShrink: 0, display: "flex", background: "var(--paper-bright)", borderLeft: "1px solid var(--ink-faint)", fontSize: 12.5, fontVariantNumeric: "tabular-nums" }}>
      <div onPointerDown={onResizeDown} onPointerMove={onResizeMove} onPointerUp={onResizeEnd}
        onPointerCancel={onResizeEnd} onLostPointerCapture={onResizeEnd}
        title={tx("Drag to resize")}
        style={{ width: 5, flexShrink: 0, cursor: "col-resize", touchAction: "none", background: "transparent", borderRight: "1px solid var(--ink-faint)" }} />
      <div style={{ flex: 1, minWidth: 0, display: "flex", flexDirection: "column" }}>
        <div data-takeoffs-header style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, padding: "7px 10px", background: "var(--ink)", color: "var(--paper-cream)", flexShrink: 0 }}>
          <span style={{ display: "inline-flex", gap: 2, minWidth: 0, overflow: "hidden" }}>
            {[["takeoffs", "Takeoffs"], ["library", `Plays${plays.length ? ` (${plays.length})` : ""}`], ["materials", `Materials${matLib.length ? ` (${matLib.length})` : ""}`], ["labels", `Labels${shapeLabels.length ? ` (${shapeLabels.length})` : ""}`], ["report", "Report"]].map(([tid, label]) => (
              <button key={tid} aria-pressed={panelTab === tid} onClick={() => setPanelTab(tid)}
                style={{ padding: "3px 7px", border: "none", borderBottom: panelTab === tid ? "2px solid var(--paper-cream)" : "2px solid transparent", background: "none", color: "var(--paper-cream)", opacity: panelTab === tid ? 1 : 0.65, cursor: "pointer", fontWeight: 700, fontSize: 12, whiteSpace: "nowrap" }}>{label}</button>
            ))}
          </span>
          <button onClick={onToggleCollapse} title={tx("Collapse quantities — use Quantities to reopen")}
            style={{ background: "none", border: "none", color: "var(--paper-cream)", fontSize: 15, cursor: "pointer", lineHeight: 1, flexShrink: 0 }}>»</button>
        </div>
        {panelTab === "takeoffs" && <>
        {/* view controls — All (flat, visible sheets) · By sheet · By label
            (grouped, whole project) + the live filter. All VIEW-ONLY. */}
        <div style={{ display: "flex", alignItems: "center", gap: 4, padding: "7px 10px", borderBottom: "1px solid var(--ink-faint)", flexShrink: 0, flexWrap: "wrap" }}>
          {[["all", "All"], ["sheet", "By sheet"], ...((anyLabeledShape || shapeLabels.length) ? [["label", "By label"]] : [])].map(([v, lbl]) => (
            <button key={v} type="button" onClick={() => setTakeoffsView(v)}
              style={{ padding: "3px 8px", border: `1px solid ${tv === v ? "var(--cobalt)" : "var(--ink-faint)"}`, background: tv === v ? "var(--cobalt)" : "transparent", color: tv === v ? "var(--paper-bright)" : "var(--ink)", cursor: "pointer", fontSize: 11.5, fontFamily: "var(--f-body)", lineHeight: 1.4 }}>{lbl}</button>
          ))}
          {/* flat-view transforms (persisted az/group panelPrefs) — VIEW-ONLY:
              the array order (hotkeys, payload) never changes. The grouped
              By-sheet / By-label views have their own grouping, so the
              toggles only show on All. */}
          {tv === "all" && (
            <>
              <button type="button" onClick={() => onPanelPrefs((p) => ({ ...p, az: !p.az }))}
                title={tx("Natural sort by tag (CT-2 before CT-10) — a view; hotkeys 1–9 keep their original numbering")}
                style={{ padding: "3px 8px", border: `1px solid ${panelPrefs.az ? "var(--cobalt)" : "var(--ink-faint)"}`, background: panelPrefs.az ? "var(--cobalt)" : "transparent", color: panelPrefs.az ? "var(--paper-bright)" : "var(--ink-muted)", cursor: "pointer", fontSize: 11.5, fontFamily: "var(--f-body)", lineHeight: 1.4 }}>{tx("A→Z")}</button>
              <button type="button" onClick={() => onPanelPrefs((p) => ({ ...p, group: !p.group }))}
                title={tx("Group by tag family (the text before the dash: P-1 and P-2 are P) — collapsible headers")}
                style={{ padding: "3px 8px", border: `1px solid ${panelPrefs.group ? "var(--cobalt)" : "var(--ink-faint)"}`, background: panelPrefs.group ? "var(--cobalt)" : "transparent", color: panelPrefs.group ? "var(--paper-bright)" : "var(--ink-muted)", cursor: "pointer", fontSize: 11.5, fontFamily: "var(--f-body)", lineHeight: 1.4 }}>{tx("Group")}</button>
            </>
          )}
          <span style={{ fontSize: 11.5, color: "var(--ink-muted)", marginLeft: "auto" }}>{tx("Whole project")}</span>
          <span style={{ display: "flex", alignItems: "center", gap: 4, flexBasis: "100%" }}>
            <input name="condition-filter" value={condQuery} onChange={(e) => setCondQuery(e.target.value)} placeholder={tx("Filter conditions…")}
              style={{ flex: 1, minWidth: 0, padding: "4px 8px", borderRadius: 0, border: "1px solid var(--ink-faint)", fontSize: 12 }} />
            {condQuery && <button onClick={() => setCondQuery("")} title={tx("Clear the filter")} style={{ border: "none", background: "none", color: "var(--ink-muted)", cursor: "pointer", fontSize: 13, padding: 0 }}>×</button>}
          </span>
        </div>
        {/* bulk actions — appear while a ⌘/⇧ multi-selection is live
            (liveChecked: the count never claims ids the list lost). The
            mutations live in the canvas; deletes go through the SAME removal
            core as the per-row ✕ — never a raw setState over the panel's set. */}
        {liveChecked.length > 0 && (
          <div style={{ display: "flex", alignItems: "center", gap: 7, padding: "6px 10px", borderBottom: "1px solid var(--ink-faint)", background: "var(--tint-select)", flexShrink: 0, flexWrap: "wrap", fontSize: 11 }}>
            <strong style={{ color: "var(--cobalt)" }}>{liveChecked.length}{" "}{tx("selected")}</strong>
            <span style={{ display: "inline-flex", alignItems: "center", gap: 3 }} title={tx("Set the waste % on every selected condition (the primary material starts at your default waste — the chip says where the % came from)")}>
              <span style={{ color: "var(--ink-muted)" }}>{tx("Waste")}</span>
              <input name="bulk-waste" aria-label={tx("Waste % for every selected condition")} type="number" min="0" max="100" step="1" value={bulkWaste} onChange={(e) => setBulkWaste(e.target.value)} placeholder="%"
                onKeyDown={(e) => e.key === "Enter" && applyBulkWaste()}
                style={{ width: 44, padding: "2px 5px", borderRadius: 0, border: "1px solid var(--ink-faint)", fontSize: 11 }} />
              <button onClick={applyBulkWaste} title={tx("Apply the waste % to the selection")} style={{ padding: "2px 6px", borderRadius: 0, border: "1px solid var(--ink-faint)", background: "transparent", cursor: "pointer", fontSize: 11 }}>✓</button>
            </span>
            <span style={{ display: "inline-flex", alignItems: "center", gap: 3 }} title={tx("Set the line color on every selected condition")}>
              {PALETTE.map((p) => <button key={p} title={p} onClick={() => onBulkColor(liveIds(), p)} style={{ width: 13, height: 13, borderRadius: 3, background: p, border: "1px solid var(--ink-faint)", cursor: "pointer", padding: 0 }} />)}
            </span>
            <button onClick={bulkDelete} title={tx("Delete every selected condition (and their takeoffs)")}
              style={{ padding: "2px 7px", borderRadius: 0, border: "1px solid var(--ink-faint)", background: "transparent", color: "var(--c-danger)", cursor: "pointer", fontSize: 11, fontWeight: 600 }}>{tx("Delete")}</button>
            <button onClick={() => setCheckedConds(new Set())} title={tx("Clear the selection")}
              style={{ marginLeft: "auto", padding: "2px 6px", border: "none", background: "none", color: "var(--ink-muted)", cursor: "pointer", fontSize: 12 }}>✕</button>
          </div>
        )}
        <div style={{ flex: 1, overflow: "auto" }}>
          {hiddenConds.size > 0 && (
            <div style={{ display: "flex", alignItems: "center", gap: 6, padding: "5px 12px", borderTop: "1px solid var(--ink-faint)", background: "var(--paper-cream)", fontSize: 11.5, color: "var(--ink-muted)" }}>
              <span>◌ {hiddenConds.size} {" "}<Tx k={"condition<0/> hidden on the canvas"} c={[hiddenConds.size > 1 ? "s" : ""]} /></span>
              <button onClick={() => onToggleHidden(null)} title={tx("Show every hidden condition again")}
                style={{ marginLeft: "auto", padding: "2px 8px", border: "1px solid var(--cobalt)", borderRadius: 0, background: "transparent", color: "var(--cobalt)", cursor: "pointer", fontSize: 11.5 }}>{tx("show all")}</button>
            </div>
          )}
          {conditions.length === 0 && <div style={{ padding: "12px", color: "var(--ink-muted)" }}>{tx("No conditions yet — add one and start tracing.")}</div>}
          {shownGroups && shownGroups.length === 0 && conditions.length > 0 && !searchMiss && (
            <div style={{ padding: "12px", color: "var(--ink-muted)" }}>{tx("Nothing traced yet.")}</div>
          )}
          {shownGroups && shownGroups.map((g) => (
            <div key={g.key}>
              <div style={{ padding: "7px 12px 4px", borderTop: "1px solid var(--ink-faint)", fontFamily: "var(--f-body)", fontSize: 11.5, color: "var(--ink-muted)", fontStyle: g.dim ? "italic" : "normal", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>{g.name}</div>
              {g.rows.map((r) => renderCondRow(condById[r.id], r, false))}
            </div>
          ))}
          {!shownGroups && flatGroups.map((g) => (
            <React.Fragment key={g.name ?? "_all"}>
              {g.name != null && (
                <div onClick={() => setClosedGroups((s) => { const n = new Set(s); if (n.has(g.name)) n.delete(g.name); else n.add(g.name); return n; })}
                  title={tx("Collapse / expand this tag family")}
                  style={{ display: "flex", alignItems: "center", gap: 6, padding: "6px 12px", borderTop: "1px solid var(--ink-faint)", background: "var(--paper-cream)", cursor: "pointer", fontFamily: "var(--f-body)", fontSize: 11.5, color: "var(--ink-muted)", userSelect: "none" }}>
                  <span style={{ width: 10 }}>{closedGroups.has(g.name) ? "▸" : "▾"}</span>
                  <span style={{ fontWeight: 700, color: "var(--ink)" }}>{g.name}</span>
                  <span>· {g.items.length}</span>
                </div>
              )}
              {/* groupVisibleItems: a collapsed group still renders its
                  ACTIVE row (see the shared rule above visibleCondOrder) */}
              {groupVisibleItems(g).map((c) => renderCondRow(c, visRowById.get(c.id), true))}
            </React.Fragment>
          ))}
          {searchMiss && <div style={{ padding: "12px", color: "var(--ink-muted)" }}>{tx("No conditions match “")}{condQuery}”.</div>}
          <div style={{ padding: "6px 12px", borderTop: "1px solid var(--ink-faint)" }}>
            <button onClick={onAddCondition} style={{ ...btnAddFull, fontSize: 12.5 }}>{tx("+ condition")}</button>
          </div>
          <div style={{ padding: "8px 12px", borderTop: "1px solid var(--ink-faint)", color: "var(--ink-muted)", fontSize: 10.5 }}>
            {tx("Select a shape on the plan, then ⧉ Copy / ⎘ Paste (⌘C / ⌘V) — it lands on the sheet under your cursor.")}
          </div>
        </div>
        </>}
        {/* Plays tab — reusable condition plays (finish + supporting materials +
            waste), workspace-global via the backend (condition_plays.json).
            Async, unlike a browser-local library: loading/error states matter. */}
        {panelTab === "library" && (
          <div style={{ flex: 1, overflow: "auto" }}>
            <div style={{ padding: "8px 12px 4px", color: "var(--ink-muted)", fontSize: 11 }}>
              {tx("Reusable condition plays — a condition, its supporting materials and waste, saved to the workspace playbook and available on every project.")}
            </div>
            <div style={{ padding: "6px 12px 10px" }}>
              <button onClick={onSavePlay} disabled={!aCond}
                title={tx("Save the active condition + its supporting materials & waste as a reusable play")}
                style={{ ...btnAddFull, cursor: aCond ? "pointer" : "default", color: aCond ? "var(--ink)" : "var(--ink-faint)" }}>
                <Tx k={"⭑ save <0/> as a play"} c={[aCond?.finish_tag || tx("the active condition")]} />
              </button>
            </div>
            {playsStatus === "loading" && <div style={{ padding: "2px 12px 12px", color: "var(--ink-muted)" }}>{tx("Loading plays…")}</div>}
            {playsStatus === "error" && (
              <div style={{ padding: "2px 12px 12px", color: "var(--c-danger)", fontSize: 11.5 }}>
                {tx("Couldn't load the playbook.")}{" "}<button onClick={onRefreshPlays} style={btnSmall}>{tx("Retry")}</button>
              </div>
            )}
            {playsStatus === "ready" && plays.length === 0 && <div style={{ padding: "2px 12px 12px", color: "var(--ink-muted)" }}>{tx("No plays yet — set up a condition's supporting materials + waste, then save it here.")}</div>}
            {plays.map((p) => (
              <div key={p.id} style={{ display: "flex", alignItems: "center", gap: 8, padding: "8px 12px", borderTop: "1px solid var(--ink-faint)" }}>
                <div style={{ minWidth: 0, flex: 1 }}>
                  <div style={{ fontWeight: 600, color: "var(--ink)", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>{p.name}</div>
                  <div style={{ fontFamily: "var(--f-mono,monospace)", fontSize: 10.5, color: "var(--ink-muted)" }}>
                    {p.trigger
                      ? <span data-play-rule title={p.note || ""}>{tx("standing rule · offered on")}{" "}{p.trigger.label || p.trigger.need}</span>
                      : (p.flooring_type || "—").replace(/_/g, " ")} · {(p.buildup?.length || 0)}{" "}{tx("material")}{(p.buildup?.length || 0) === 1 ? "" : "s"}
                  </div>
                </div>
                <button onClick={() => { onApplyPlay(p); setPanelTab("takeoffs"); }} title={tx("Apply this play as a new condition on this project")}
                  style={{ flexShrink: 0, padding: "3px 8px", borderRadius: 0, border: "1px solid var(--ink)", background: "var(--ink)", color: "var(--paper-bright)", cursor: "pointer", fontSize: 11, fontWeight: 600 }}>{tx("Apply")}</button>
                <button onClick={() => onDeletePlay(p.id)} title={tx("Delete this play from the playbook")}
                  style={{ ...btnSmall, color: "var(--c-danger)", flexShrink: 0 }}>✕</button>
              </div>
            ))}
          </div>
        )}
        {/* Materials tab — the workspace materials-library favorites
            (/api/materials-library) + the full catalog picker. Adding attaches
            a build-up row to the ACTIVE condition (the c.buildup[] model
            — never a price, never OT's per-based contract). */}
        {panelTab === "materials" && (
          <div style={{ flex: 1, overflow: "auto", fontSize: 11.5 }}>
            <div style={{ padding: "8px 12px 4px", color: "var(--ink-muted)", fontSize: 11 }}>
              {tx("Your saved materials, workspace-wide (⭑ on a project material saves it here). Adding one attaches it to the active condition's supporting materials — quantities only, you set coverage and waste.")}
            </div>
            <div style={{ padding: "6px 12px" }}>
              <button onClick={() => setPickerOpen(true)} style={btnAddFull}>{tx("Browse catalog…")}</button>
            </div>
            {matMsg && <div style={{ padding: "0 12px 6px", fontFamily: "var(--f-mono)", fontSize: 10.5, color: matOk ? "var(--c-positive)" : "var(--c-danger)" }}>{matMsg}</div>}
            <div style={{ display: "flex", alignItems: "center", gap: 6, padding: "0 12px 8px" }}>
              <input name="material-library-filter" value={matQuery} onChange={(e) => setMatQuery(e.target.value)} placeholder={tx("filter saved materials…")}
                style={{ flex: 1, minWidth: 0, padding: "4px 8px", borderRadius: 0, border: "1px solid var(--ink-faint)", fontSize: 12 }} />
              {matQuery && <button onClick={() => setMatQuery("")} title={tx("Clear the filter")} style={{ border: "none", background: "none", color: "var(--ink-muted)", cursor: "pointer", fontSize: 13, padding: 0 }}>×</button>}
            </div>
            {matLibStatus === "loading" && <div style={{ padding: "2px 12px 12px", color: "var(--ink-muted)" }}>{tx("Loading your library…")}</div>}
            {matLibStatus === "error" && (
              <div style={{ padding: "2px 12px 12px", color: "var(--c-danger)" }}>
                {tx("Couldn't load the materials library.")}{" "}<button onClick={onRefreshMatLib} style={btnSmall}>{tx("Retry")}</button>
              </div>
            )}
            {matLibStatus === "ready" && matLib.length === 0 && <div style={{ padding: "2px 12px 12px", color: "var(--ink-muted)" }}>{tx("No saved materials yet — browse the catalog, or ⭑ one on the project page.")}</div>}
            {matLibStatus === "ready" && matLib.length > 0 && shownMatLib.length === 0 && <div style={{ padding: "2px 12px 12px", color: "var(--ink-muted)" }}>{tx("No saved materials match “")}{matQuery}”.</div>}
            {shownMatLib.map((m) => (
              <div key={m.id} style={{ display: "flex", alignItems: "center", gap: 8, padding: "8px 12px", borderTop: "1px solid var(--ink-faint)" }}>
                <div style={{ minWidth: 0, flex: 1 }}>
                  <div style={{ color: "var(--ink)", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>{m.name}{m.spec ? <span style={{ color: "var(--ink-muted)" }}> · {m.spec}</span> : null}</div>
                  <div style={{ fontFamily: "var(--f-mono,monospace)", fontSize: 9.5, color: "var(--text-faint)" }}>{[m.vendor, m.category].filter(Boolean).join(" · ") || "custom"}</div>
                </div>
                <button onClick={() => { try { onAddLibraryMaterial(m); setMatMsg(tx("Added {{name}} to {{v1}}", { name: m.name, v1: aCond?.finish_tag || tx("the condition") }), true); } catch (e) { setMatMsg(e.message || String(e)); } }}
                  title={aCond ? tx("Add to {{finish_tag}}'s supporting materials", { finish_tag: aCond.finish_tag }) : tx("Pick a condition first")}
                  style={{ flexShrink: 0, padding: "3px 8px", borderRadius: 0, border: "1px solid var(--ink)", background: "var(--ink)", color: "var(--paper-bright)", cursor: "pointer", fontSize: 11, fontWeight: 600, opacity: aCond ? 1 : 0.5 }}>{tx("Add")}</button>
                <button onClick={() => onDeleteLibMaterial(m.id)} title={tx("Remove from your library")}
                  style={{ ...btnSmall, color: "var(--c-danger)", flexShrink: 0 }}>✕</button>
              </div>
            ))}
          </div>
        )}
        {/* Labels tab — the shape-labels manager, mirroring OT's columns-tab
            labels <details>: a flat project-level vocabulary; each shape
            carries at most one label. Assignment lives in the conditions row's
            Label cluster; this manages the list. */}
        {/* Report tab — the open-source app's takeoff report (columns, Labor view, grouping, templates, theme,
            print, CSV / JSON / per-shape exports): components/ReportTab.jsx */}
        {panelTab === "report" && (
          <div style={{ flex: 1, overflow: "auto" }}>
            <ReportTab conditions={conditions} shapes={shapes} shapeLabels={shapeLabels} units={units} projectName={projectName}
              sheetLabel={typeof sheetLabel === "function" ? sheetLabel : (k) => k} />
          </div>
        )}
        {panelTab === "labels" && (
          <div style={{ flex: 1, overflow: "auto", fontSize: 11.5 }}>
            <details open>
              <summary style={{ padding: "8px 12px 4px", cursor: "pointer", fontWeight: 600, fontSize: 11.5 }}>
                {tx("Shape labels")}{shapeLabels.length ? ` (${shapeLabels.length})` : ""}
              </summary>
              <div style={{ padding: "0 12px 4px", color: "var(--ink-muted)", fontSize: 11 }}>
                {tx("Phase / area labels (e.g. Phase 1, East Wing) for grouping the Takeoffs panel and exports By label. New traces get the active label — set it in the conditions row.")}
              </div>
              <div style={{ padding: "2px 12px 10px", display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                {shapeLabels.map((v) => (
                  <span key={v} style={{ display: "inline-flex", alignItems: "center", gap: 3, padding: "2px 3px 2px 8px", border: "1px solid var(--ink-faint)", background: "var(--paper-bright)", fontSize: 11.5, color: "var(--ink)" }}>
                    {v}
                    <button onClick={() => onRenameLabel(v)} title={tx("Rename this label — labeled shapes follow")}
                      style={{ padding: "0 3px", border: "none", background: "transparent", color: "var(--ink-muted)", cursor: "pointer", fontSize: 11 }}>✎</button>
                    <button onClick={() => onRemoveLabel(v)} title={tx("Remove from the list — labeled shapes keep the value (grouped ad-hoc in reports)")}
                      style={{ padding: "0 3px", border: "none", background: "transparent", color: "var(--c-danger)", cursor: "pointer", fontSize: 11 }}>✕</button>
                  </span>
                ))}
                <AddValueInput onAdd={onAddLabel} />
              </div>
            </details>
          </div>
        )}
      </div>
      {/* catalog picker — fixed-position modal; onAdd lands on the active
          condition's build-up through the same canvas handler as the rows */}
      <MaterialPicker open={pickerOpen} onClose={() => setPickerOpen(false)} onAdd={onAddLibraryMaterial} />
    </div>
  );
}

// Memoized so canvas-only renders (the ~11Hz transform mirror during pan/zoom,
// crosshair churn) skip this whole subtree — every callback prop the canvas
// passes is identity-stable (see panelHandlersRef in TakeoffCanvas.jsx).
export default React.memo(TakeoffsPanel);
