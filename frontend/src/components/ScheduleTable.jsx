// Finish Schedule — the verbatim schedule table joined to the takeoff via the
// finish-tag cross-reference. Each row shows where a tag is defined (schedule) and
// where it's used (rooms/scope), with a coverage status so missed scope is obvious.
// Click a row to expand the schedule detail + the room list (provenance).
import { track } from "../lib/track.js";
import { conditionCreatedProps } from "../lib/conditionEvents.js";
import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router";
import { api } from "../api.js";
import { evidenceFocus, scheduleCitations } from "../lib/planEvidence.js";
import { encodeFocus } from "../lib/decisionFocus.js";
import { scheduleTableView } from "../lib/scheduleTableView.js";
import { tableTitleText } from "../lib/scheduleBrowse.js";
import Notice from "./Notice.jsx";
import PaidFeatureLocked, { paidFeatureOf } from "./PaidFeatureLocked.jsx";
import { inferFlooringType, flooringFromScheduleType } from "../lib/buildup.js";
import { schedulePresentation } from "../lib/projectNav.js";
import { tx, appLocale } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

const STATUS = {
  ok: { label: tx("Scoped"), color: "var(--c-positive)", bg: "rgba(25,122,61,.10)" },
  scheduled_not_scoped: { label: tx("Not in takeoff"), color: "var(--c-warning)", bg: "rgba(214,158,46,.16)" },
  // Measured on the canvas, absent from the schedule. Neutral, not an alarm: most jobs bid
  // from conditions the estimator drew, and a missing schedule is not a missing finish.
  scoped_not_scheduled: { label: tx("From canvas"), color: "var(--ink-muted)", bg: "transparent" },
  // Another trade riding the schedule (paint, ceiling grid, casework) — muted, never
  // amber: it is not a gap, and it folds under the collapsed "Other trades" group.
  other_trade: { label: tx("By others"), color: "var(--ink-muted)", bg: "transparent" },
  // The estimator took it out of the bid. Not a gap — an answered question, so it
  // is muted like other_trade and folds into its own group rather than shouting
  // amber "Not in takeoff" every time the Scope tab opens.
  removed: { label: tx("Removed"), color: "var(--ink-muted)", bg: "transparent" },
};

// Human-confirm lane (backend confidence.py): why a row was flagged for review.
const REVIEW_REASONS = {
  single_model: "Only one model extracted this row",
  no_spec: "No manufacturer / product / color / size",
  near_duplicate: "Looks like a mis-read of a similar tag",
};
const reasonList = (rs) => (rs || []).map((r) => {
  if (r.startsWith("native_cell_corrected:")) return tx("{{v1}} corrected from the source table · check the original", { v1: r.split(":")[1] });
  if (r.startsWith("unverified:")) return tx("{{replaceAll}} needs source verification", { replaceAll: r.split(":")[1].replaceAll("_", " ") });
  return REVIEW_REASONS[r] || r;
});

// finish-tag identity — mirrors backend _norm_finish_tag so "is this already a
// condition?" agrees with the parser's tag identity (CPT-1 == CPT1 == CPT 1).
const ntag = (s) => (s || "").toUpperCase().replace(/[\s\-._]+/g, "");

// Manual flooring-type picker for rows the parser couldn't auto-classify (the
// "other"/unknown gap) — the concrete FlooringType enum values that map to an
// assembly recipe (subset of ProjectDetail's FLOORING_TYPES; drops other/unknown).
const PICKER_TYPES = ["carpet_tile", "carpet", "lvt", "vct", "sheet_vinyl", "rubber",
  "ceramic", "porcelain", "stone", "terrazzo", "hardwood", "epoxy", "polished_concrete", "base", "stairs", "transition"];

const GRID = "1.1fr 2fr 1.5fr 0.6fr 0.7fr 1.1fr";

export function useScheduleTable(projectId, rev) {
  const [data, setData] = useState(null);
  const [err, setErr] = useState("");
  const [locked, setLocked] = useState(null);     // 402 paid_feature_locked: the room / finish schedule comes from the Plan Indexer
  const [open, setOpen] = useState(() => new Set());
  const [busyTag, setBusyTag] = useState("");     // tag whose add/remove is in flight
  const [condTags, setCondTags] = useState(() => new Set());   // normalized finish tags already present as canvas conditions
  const [pickType, setPickType] = useState({});   // per-tag manual flooring-type choice (unclassified rows)
  const [corrected, setCorrected] = useState(() => new Set());   // `${tag}|${field}` fixes saved
  const [reviewing, setReviewing] = useState("");                 // tag with a verdict in flight
  const [showOther, setShowOther] = useState(false);              // collapsed other-trades group
  const [showRemoved, setShowRemoved] = useState(false);          // collapsed removed-from-bid group
  const loadRequest = useRef(0);
  const correctionPending = useRef(new Set());
  const [savingCorrections, setSavingCorrections] = useState(new Set());
  const [failedCorrections, setFailedCorrections] = useState({});
  const [rowMenu, setRowMenu] = useState("");                     // tag whose overflow menu is open

  // Source of truth for "already added" = the live canvas conditions, not local
  // state — so the toggle survives a reload / tab switch and never double-adds.
  const reload = useCallback(async () => {
    const request = ++loadRequest.current;
    setErr("");
    try {
      const [next, annotations] = await Promise.all([api.crossReference(projectId), api.getAnnotations(projectId)]);
      if (request !== loadRequest.current) return;
      setData(next); setLocked(null);
      setCondTags(new Set((annotations?.conditions || []).map((c) => ntag(c.finish_tag))));
    } catch (e) {
      if (request !== loadRequest.current) return;
      if (paidFeatureOf(e)) setLocked(paidFeatureOf(e)); else setErr(e.message);
    }
  }, [projectId]);

  // §7 flywheel + persistence: a human fix is a labeled pair for training AND a
  // schedule_row decision — it sticks to the project and survives reparse. No reload
  // needed (the decision already holds the typed value).
  async function saveCorrection(tag, field, extracted, next, sc) {
    if ((extracted || "").trim() === (next || "").trim()) return;   // no-op
    const key = `${tag}|${field}`;
    if (correctionPending.current.has(key)) return;
    correctionPending.current.add(key); setSavingCorrections(new Set(correctionPending.current));
    setErr("");
    try {
      const resp = await api.logCorrections(projectId, [{
        tag, field, row_id: sc.id || "", action: "corrected",
        extracted_value: extracted ?? "", corrected_value: next,
        source_sheet: sc.source_sheet || "", page: sc.source_page ?? null,
      }]);
      if ((resp?.applied || 0) > 0 || (resp?.logged || 0) > 0)
        setCorrected((s) => new Set(s).add(key));
      setFailedCorrections((s) => { const next = { ...s }; delete next[key]; return next; });
    } catch (e) {
      setErr(e.message);
      setFailedCorrections((s) => ({ ...s, [key]: { tag, field, extracted, next, sc } }));
    } finally {
      correctionPending.current.delete(key); setSavingCorrections(new Set(correctionPending.current));
    }
  }

  // Row-level verdict, persisted as a decision + logged to the flywheel. Two lanes
  // share this POST: confirmed/rejected (extraction quality, schedule_row_review) and
  // not_ours/ours (TRADE scope, schedule_row_scope — "not ours" folds the row into the
  // muted Other-trades group and out of the coverage RFI; "ours" restores it).
  async function reviewRow(t, sc, action) {
    setReviewing(t.tag); setErr("");
    try {
      await api.logCorrections(projectId, [{
        tag: t.tag, row_id: sc.id || "", action, field: "",
        source_sheet: sc.source_sheet || "", page: sc.source_page ?? null,
      }]);
      await reload();
    } catch (e) { setErr(e.message); }
    finally { setReviewing(""); }
  }
  async function addAsCondition(t, sc, ft) {
    setBusyTag(t.tag); setErr("");
    try {
      await api.addConditionFromSchedule(projectId, {
        tag: t.tag, flooring_type: ft,
        product: t.product?.name || sc.product || "", color: sc.color || "", size: sc.size || "",
        // the manufacturer is half of a material's identity — without it the condition
        // supplied a nameless product and the estimator retyped the Mfr by hand
        manufacturer: t.product?.manufacturer || sc.manufacturer || "",
        remarks: sc.remarks || "", schedule_type: sc.type || "",
      });
      setCondTags((s) => new Set(s).add(ntag(t.tag)));   // optimistic; reload confirms
      track("condition_created", conditionCreatedProps("area", "schedule"));   // analytics: kind and route only, never the tag
      await reload();
    } catch (e) { setErr(e.message); }
    finally { setBusyTag(""); }
  }
  // "Remove from bid" — excludes the row's scope item(s), the SAME reversible flag
  // the parsed-scope list uses (restore lives there, under "removed"). crossref now
  // drops a row whose only source is excluded scope items, so strays from a shared
  // spec book actually leave this table; the estimator can always remove a row they don't want.
  async function removeFromBid(t) {
    if (!t.active_item_ids?.length) return;
    setBusyTag(t.tag);
    try {
      for (const sid of t.active_item_ids) {
        await api.edit(projectId, "scope_item",
          { id: sid, fields: { excluded: true, exclude_reason: "removed from Finish Schedule" } });
      }
      await reload();
    } catch (e) { setErr(e.message); }
    setBusyTag("");
  }

  async function removeAsCondition(t) {
    setBusyTag(t.tag); setErr("");
    try {
      await api.removeConditionFromSchedule(projectId, { tag: t.tag });
      setCondTags((s) => { const n = new Set(s); n.delete(ntag(t.tag)); return n; });
      await reload();
    } catch (e) { setErr(e.message); }
    finally { setBusyTag(""); }
  }

  // Where each tag is printed on the drawings (the indexed schedules): a schedule row keyed by the tag, else the first
  // cell that reads exactly the tag, so a row here opens its source on the plan like the canvas Schedules workspace.
  const nav = useNavigate();
  const [sources, setSources] = useState(() => new Map());
  useEffect(() => {
    let live = true;
    api.sheetGraph(projectId, { part: "tables", limit: 1000 }).then((reply) => {
      if (!live || reply?.state !== "ready") return;
      const byTag = new Map();
      const tables = (reply.items || []).map(scheduleTableView);
      for (const table of tables) for (const row of table.rows) {
        const k = ntag(row.key);
        if (k && !byTag.has(k)) byTag.set(k, { citations: scheduleCitations(table, row), title: `${tableTitleText(table) || "Schedule"} · ${row.key}` });
      }
      for (const table of tables) for (const row of table.rows) for (const h of table.headers) {
        const k = ntag(row.cells?.[h]?.text);
        if (k && !byTag.has(k)) byTag.set(k, { citations: scheduleCitations(table, row, h), title: `${tableTitleText(table) || "Schedule"} · ${row.key} · ${h}` });
      }
      setSources(byTag);
    }).catch((e) => { if (live && paidFeatureOf(e)) setLocked((l) => l || paidFeatureOf(e)); });
    return () => { live = false; };
  }, [projectId]);
  const showOnPlan = (tag) => {
    const src = sources.get(ntag(tag));
    const focus = src && evidenceFocus(src.citations, src.title, "Schedule");
    if (focus) nav(`/projects/${encodeURIComponent(projectId)}/canvas?focus=${encodeFocus(focus)}`);
  };
  const sourceLink = (t) => sources.has(ntag(t.tag)) && (
    <button type="button" className="ps-text-action sched-source-link" onClick={(e) => { e.stopPropagation(); showOnPlan(t.tag); }}
      title={tx("Open the drawing at {{title}}", { title: sources.get(ntag(t.tag)).title })}>{tx("Show on plan ↗")}</button>
  );

  // A refresh keeps the table on screen until the new answer lands: clearing it first
  // collapsed the section to a loading line and back on every model change.
  useEffect(() => {
    reload();
    return () => { loadRequest.current += 1; };
  }, [reload, rev]);
  useEffect(() => { setData(null); }, [projectId]);
  useEffect(() => {
    if (!rowMenu) return undefined;
    const close = (e) => { if (e.type === "keydown" ? e.key === "Escape" : !e.target.closest?.("[data-row-menu]")) setRowMenu(""); };
    document.addEventListener("mousedown", close); document.addEventListener("keydown", close);
    return () => { document.removeEventListener("mousedown", close); document.removeEventListener("keydown", close); };
  }, [rowMenu]);

  // The row's flooring type for add-as-condition. Prefer what the panel already knows:
  // the parser's scope classification (t.flooring_type), then the extractor's own
  // CATEGORY (sc.type, read off the schedule), then infer from EACH text field in turn.
  // `inferFlooringType(t.tag || sc.description || sc.product)` once short-circuited on
  // the always-truthy tag, and an opaque tag ("RB-1", "F-3") carries no keyword, so the
  // row fell through to the generic SF assembly — wrong for base and transitions — while
  // its row said "base" the whole time.
  const rowType = (t, sc) => t.flooring_type || flooringFromScheduleType(sc.type) || inferFlooringType(t.tag)
    || inferFlooringType(sc.description) || inferFlooringType(sc.product);

  // "Remove from bid" sits behind a row's ⋯ menu: one quiet control per row instead of a
  // column of REMOVE buttons, and a removal still takes a deliberate second click.
  const overflow = (t, busy) => !!t.active_item_ids?.length && (
    <span data-row-menu style={{ position: "relative", flex: "0 0 auto" }}>
      <button type="button" className="ot-icon-btn" aria-haspopup="menu" aria-expanded={rowMenu === t.tag} aria-label={tx("More actions for {{tag}}", { tag: t.tag })}
        onClick={(e) => { e.stopPropagation(); setRowMenu((m) => (m === t.tag ? "" : t.tag)); }} disabled={busy} style={{ width: 28, height: 28 }}>⋯</button>
      {rowMenu === t.tag && (
        <div className="ot-menu" role="menu" style={{ right: 0, top: "calc(100% + 4px)", minWidth: 200 }}>
          <button type="button" role="menuitem" className="ot-menu-item is-danger" onClick={(e) => { e.stopPropagation(); setRowMenu(""); removeFromBid(t); }}
            title={tx("Remove from the bid — reversible under Saved scope summary → removed; a canvas condition you drew is untouched")}>{tx("Remove from bid")}</button>
        </div>
      )}
    </span>
  );

  // One tag's detail: review flags, the add-as-condition toggle, the editable extracted
  // fields (a fix logs a correction), location / remarks and the rooms it sits in. Shared
  // by this table's rows and the Scope list's rows, so a tag shown once loses nothing.
  const detail = (t, other = false) => {
    const sc = t.schedule || {};
    const ft = !other && t.status === "scheduled_not_scoped" ? rowType(t, sc) : "";
    const isAdded = condTags.has(ntag(t.tag));
    const busy = busyTag === t.tag;
    return (
      <div style={{ padding: "4px 14px 14px 28px", background: "var(--paper-bright)", borderTop: "1px dashed var(--ink-faint)" }}>
        {sourceLink(t) && <div className="sched-source">{sourceLink(t)}<span><Tx k={"Where <0/> is printed in the indexed schedules"} c={[t.tag]} /></span></div>}
        {sc.needs_review && (
          <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap", fontFamily: "var(--f-body)", fontSize: 12, color: "var(--c-warning)", marginBottom: 8 }}>
            <span><Tx k={"⚠ Flagged for review — <0/>. Fix the fields below (saved to this project + used to improve extraction), or:"} c={[reasonList(sc.review_reasons).join("; ")]} /></span>
            <button disabled={reviewing === t.tag} onClick={(e) => { e.stopPropagation(); reviewRow(t, sc, "confirmed"); }}
              title={tx("The extraction is right as-is — clears the flag and records the confirm")}
              style={{ padding: "3px 10px", border: "1px solid var(--c-positive)", background: "transparent", color: "var(--c-positive)", fontFamily: "var(--f-mono)", fontSize: 12, cursor: reviewing === t.tag ? "default" : "pointer" }}>
              {reviewing === t.tag ? tx("Saving…") : tx("✓ Confirm row")}
            </button>
            <button disabled={reviewing === t.tag} onClick={(e) => { e.stopPropagation(); reviewRow(t, sc, "rejected"); }}
              title={tx("Not a real schedule row (mis-read / duplicate) — clears the flag and records the rejection")}
              style={{ padding: "3px 10px", border: "1px solid var(--c-danger)", background: "transparent", color: "var(--c-danger)", fontFamily: "var(--f-mono)", fontSize: 12, cursor: reviewing === t.tag ? "default" : "pointer" }}>
              {tx("✕ Not a real row")}
            </button>
          </div>
        )}
        {sc.confidence === "rejected" && (
          <div style={{ fontFamily: "var(--f-body)", fontSize: 12, color: "var(--ink-muted)", marginBottom: 8 }}>
            {tx("✕ Marked \"not a real row\" by a reviewer — kept for the record, ignore in scope.")}
          </div>
        )}
        {other && (
          <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap", fontFamily: "var(--f-body)", fontSize: 12, color: "var(--ink-muted)", marginBottom: 8 }}>
            <span><Tx k={"Reads as <0/> — not our scope, stated on the bid as by others."} c={[t.trade || tx("another trade")]} /></span>
            <button disabled={reviewing === t.tag} onClick={(e) => { e.stopPropagation(); reviewRow(t, sc, "ours"); }}
              title={tx("This IS our scope — restore the row to the schedule table (persists across reparses)")}
              style={{ padding: "3px 10px", border: "1px solid var(--cobalt)", background: "transparent", color: "var(--cobalt)", fontFamily: "var(--f-mono)", fontSize: 12, cursor: reviewing === t.tag ? "default" : "pointer" }}>
              {reviewing === t.tag ? tx("Saving…") : tx("↺ This is ours")}
            </button>
          </div>
        )}
        {t.status === "scheduled_not_scoped" && (
          <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap", fontFamily: "var(--f-body)", fontSize: 12, color: "var(--c-warning)", marginBottom: 8 }}>
            <span>{tx("⚠ On the schedule but placed in no room — take it off, or dismiss it if it’s another trade.")}</span>
            <button disabled={reviewing === t.tag} onClick={(e) => { e.stopPropagation(); reviewRow(t, sc, "not_ours"); }}
              title={tx("Not our scope (another trade / by others) — folds the row into the muted Other-trades group and out of the coverage RFI. Reversible there.")}
              style={{ padding: "3px 10px", border: "1px solid var(--ink-faint)", background: "transparent", color: "var(--ink-muted)", fontFamily: "var(--f-mono)", fontSize: 12, cursor: reviewing === t.tag ? "default" : "pointer" }}>
              {reviewing === t.tag ? tx("Saving…") : tx("✕ Not ours")}
            </button>
          </div>
        )}
        {t.status === "scheduled_not_scoped" && (() => {
          // Full-width toggle mirroring the inline row control: turn a parsed finish
          // into a canvas condition (assembly auto-filled, parser's product/color rides
          // along), or remove it. "Already added" is read from the live canvas conditions
          // (hoisted above), so it survives reloads and can't double-add. Unclassified
          // rows fall through to the manual flooring-type picker.
          if (isAdded) {
            return (
              <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 12 }}>
                <span style={{ fontFamily: "var(--f-mono)", fontSize: 12, color: "var(--c-positive)", fontWeight: 700 }}>{tx("✓ Added to takeoff")}</span>
                <button disabled={busy} onClick={() => removeAsCondition(t)}
                  title={tx("Remove this condition from the takeoff canvas")}
                  style={{ padding: "5px 11px", border: "1px solid var(--c-danger)", background: "transparent", color: "var(--c-danger)", fontFamily: "var(--f-mono)", fontSize: 12, cursor: busy ? "default" : "pointer" }}>
                  {busy ? tx("Removing…") : "− Remove"}
                </button>
              </div>
            );
          }
          if (ft) {
            return (
              <button disabled={busy} onClick={() => addAsCondition(t, sc, ft)}
                style={{ marginBottom: 12, padding: "6px 13px", border: "1px solid var(--cobalt)", background: "var(--cobalt)", color: "var(--accent-contrast)", fontFamily: "var(--f-mono)", fontSize: 12, cursor: busy ? "default" : "pointer" }}>
                {busy ? tx("Adding…") : tx("+ Add as condition · {{replaceN}}", { replaceN: ft.replace(/_/g, " ") })}
              </button>
            );
          }
          // Parser couldn't classify a flooring type — let the estimator pick one,
          // then add (for a real flooring scope the parser missed; skip for non-flooring).
          const picked = pickType[t.tag] || "";
          return (
            <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 12, flexWrap: "wrap" }}>
              <span style={{ fontFamily: "var(--f-mono)", fontSize: 13, color: "var(--ink-muted)" }}>{tx("Type not recognized —")}</span>
              <select value={picked} onChange={(e) => setPickType((m) => ({ ...m, [t.tag]: e.target.value }))}
                style={{ fontFamily: "var(--f-body)", fontSize: 12, padding: "4px 6px", border: "1px solid var(--ink-faint)", background: "var(--paper-bright)", color: "var(--ink)" }}>
                <option value="">{tx("choose flooring type…")}</option>
                {PICKER_TYPES.map((pt) => <option key={pt} value={pt}>{pt.replace(/_/g, " ")}</option>)}
              </select>
              <button disabled={busy || !picked} onClick={() => addAsCondition(t, sc, picked)}
                title={picked ? tx("Add as a {{replaceN}} condition", { replaceN: picked.replace(/_/g, " ") }) : tx("Pick a flooring type first")}
                style={{ padding: "6px 13px", border: "1px solid var(--cobalt)", background: "var(--cobalt)", color: "var(--accent-contrast)", fontFamily: "var(--f-mono)", fontSize: 12, cursor: (busy || !picked) ? "default" : "pointer", opacity: picked ? 1 : 0.5 }}>
                {busy ? tx("Adding…") : tx("+ Add as condition")}
              </button>
            </div>
          );
        })()}
        {/* only a real schedule table can be missing a tag; without one, the row's own
            document check (Nothing measured / Not in the documents) says what is true */}
        {t.status === "scoped_not_scheduled" && Number(data?.counts?.scheduled) > 0 && (
          <div style={{ fontFamily: "var(--f-body)", fontSize: 12, color: "var(--ink-muted)", marginBottom: 8 }}>
            {tx("Measured on the canvas; this tag is not on the finish schedule. If the schedule names it differently, check the spelling.")}
          </div>
        )}
        {/* Editable extracted fields — fixing one logs a correction (§7). */}
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(190px, 1fr))", gap: "10px 18px", marginBottom: 8 }}>
          {[["Manufacturer", "manufacturer", t.product?.manufacturer || sc.manufacturer],
            ["Product", "product", t.product?.name || sc.product],
            ["Color", "color", sc.color], ["Size", "size", sc.size]].map(([label, key, val]) => {
            const orig = val || "";
            const correctionKey = `${t.tag}|${key}`;
            const isSaved = corrected.has(correctionKey);
            const failed = failedCorrections[correctionKey];
            return (
              <label key={key} style={{ display: "flex", flexDirection: "column", gap: 2 }}>
                <span style={{ fontFamily: "var(--f-mono)", fontSize: 13, color: "var(--ink-muted)" }}>
                  {label}{isSaved && <span title={tx("correction logged for training")} style={{ color: "var(--c-positive)", marginLeft: 6 }}>{tx("✓ logged")}</span>}
                </span>
                <input defaultValue={orig} placeholder="—" disabled={savingCorrections.has(correctionKey)} onClick={(e) => e.stopPropagation()}
                  onChange={() => {
                    setCorrected((s) => { const next = new Set(s); next.delete(correctionKey); return next; });
                    setFailedCorrections((s) => { const next = { ...s }; delete next[correctionKey]; return next; });
                  }}
                  onBlur={(e) => saveCorrection(t.tag, key, orig, e.target.value.trim(), sc)}
                  style={{ fontFamily: "var(--f-body)", fontSize: 12.5, padding: "3px 6px", border: "1px solid var(--ink-faint)", background: "var(--paper-bright)", color: "var(--ink)" }} />
                {failed && <button type="button" className="ot-btn ot-btn-sm" disabled={savingCorrections.has(correctionKey)}
                  onClick={(e) => { e.preventDefault(); e.stopPropagation(); saveCorrection(failed.tag, failed.field, failed.extracted, failed.next, failed.sc); }}>{tx("Retry")}{" "}{label}</button>}
              </label>
            );
          })}
        </div>
        {(sc.location || sc.remarks) && (
          <div style={{ display: "flex", gap: 24, flexWrap: "wrap", marginBottom: t.rooms?.length ? 10 : 0 }}>
            {[["Location", sc.location], ["Remarks", sc.remarks]].filter(([, v]) => v).map(([k, v]) => (
              <span key={k} style={{ fontFamily: "var(--f-body)", fontSize: 12 }}>
                <span style={{ fontFamily: "var(--f-mono)", fontSize: 13, color: "var(--ink-muted)", marginRight: 5 }}>{k}</span>{v}
              </span>
            ))}
          </div>
        )}
        {t.rooms?.length > 0 && (
          <div>
            <div style={{ fontFamily: "var(--f-mono)", fontSize: 13, color: "var(--ink-muted)", marginBottom: 4 }}>{tx("Rooms (")}{t.room_count})</div>
            <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
              {t.rooms.map((r) => (
                <span key={r.id} title={r.name} style={{ fontFamily: "var(--f-mono)", fontSize: 12, padding: "2px 7px", border: "1px solid var(--ink-faint)", background: "var(--paper-cream)", borderRadius: 12, color: "var(--ink)" }}>
                  {r.number || r.name || r.id}{r.area_sf ? " " + tx("· {{area_sf2}} sf", { area_sf2: r.area_sf.toLocaleString(appLocale()) }) : ""}
                </span>
              ))}
            </div>
          </div>
        )}
        {t.canvas?.rooms?.length > 0 && (
          <div style={{ marginTop: 8 }}>
            <div style={{ fontFamily: "var(--f-mono)", fontSize: 13, color: "var(--ink-muted)", marginBottom: 4 }}>{tx("On the canvas (")}{t.canvas.rooms.length} {t.canvas.rooms.length === 1 ? "room" : "rooms"} · {t.canvas.shape_count} {t.canvas.shape_count === 1 ? "area" : "areas"})</div>
            <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
              {t.canvas.rooms.map((r) => (
                <span key={r} style={{ fontFamily: "var(--f-mono)", fontSize: 12, padding: "2px 7px", border: "1px solid var(--ink-faint)", background: "var(--paper-cream)", borderRadius: 12, color: "var(--ink)" }}>{r}</span>
              ))}
            </div>
          </div>
        )}
      </div>
    );
  };

  return { data, err, locked, setErr, reload, condTags, busyTag, open, setOpen, rowType, overflow, detail, sourceLink,
    removeAsCondition, addAsCondition, showOther, setShowOther, showRemoved, setShowRemoved };
}

// The schedule rows the Scope list above does not already show (each tag shows once):
// scheduled finishes with no scope item (add-as-condition lives here), other trades, and
// — when no schedule table was read — the canvas tags nothing in the documents names.
export default function ScheduleTable({ st, scopeTags = new Set() }) {
  const { data, err, locked, setErr, reload, condTags, busyTag, open, setOpen, rowType, overflow, detail,
    removeAsCondition, addAsCondition, showOther, setShowOther, showRemoved, setShowRemoved } = st;
  if (!data && locked) return <PaidFeatureLocked feature="plan_indexer" detail={locked} />;
  if (!data) return err ? <div><Notice tone="danger">{tx("Couldn’t load the finish schedule:")}{" "}{err}</Notice>
    <button className="ot-btn" onClick={reload}>{tx("Retry finish schedule")}</button></div>
    : <div aria-busy="true" role="status" aria-label={tx("Loading the finish schedule")} style={{ display: "flex", flexDirection: "column", gap: 8 }}>
        <div className="skeleton" style={{ height: 18, width: 220, borderRadius: 6 }} />
        <div className="skeleton" style={{ height: 96, borderRadius: 12 }} />
      </div>;

  // Each tag shows once: a tag the Scope list above carries (any scope item, in the bid
  // or removed) is not listed again here — its detail opens from that row.
  const tags = (data.tags || []).filter((t) => !scopeTags.has(ntag(t.tag)));
  // Flooring rows in the table; other trades (paint / ceiling / casework — plus the
  // estimator's own "not ours" verdicts) fold under one collapsed muted group below.
  const mine = tags.filter((t) => t.status !== "other_trade" && t.status !== "removed");
  const others = tags.filter((t) => t.status === "other_trade");
  // Removed from the bid — kept on screen (it is a line on a real document) but out
  // of the working list, one reveal away, restorable under Parsed scope → removed.
  const removed = tags.filter((t) => t.status === "removed");
  const c = data.counts || {};
  const flagged = mine.filter((t) => t.schedule && t.schedule.needs_review).length;
  const view = schedulePresentation(data);
  if (view.mode === "empty") {
    return <div style={{ fontFamily: "var(--f-body)", fontSize: 13, color: "var(--ink-soft)", padding: "20px 0" }}>
      {tx("No finish schedule yet. It fills in when the documents are read, or as you add conditions on the takeoff canvas.")}
    </div>;
  }
  if (view.mode !== "schedule") {
    // No schedule table: the Scope list above IS the list (its header says where the
    // finishes were read). What is left: tags drawn on the canvas that no scope item
    // carries yet, and tags the documents name that nothing in scope takes off.
    const loose = [...(data.canvas_only || []).map((x) => ({ ...x, canvasOnly: true })), ...mine];
    if (!loose.length) return <Notice tone="danger" onClose={() => setErr("")}>{err}</Notice>;
    return (
      <div>
        <Notice tone="danger" onClose={() => setErr("")}>{err}</Notice>
        <h3 className="ot-section-title" style={{ fontSize: 14, margin: "0 0 8px" }}>{tx("Not in the scope list yet ·")}{" "}{loose.length}</h3>
        <div style={{ border: "1px solid var(--ink-faint)", background: "var(--paper-cream)", borderRadius: 12 }}>
          {loose.map((t, i, arr) => (
            <div key={`${t.canvasOnly ? "c" : "t"}:${t.tag}`} data-loose-tag={t.tag} className="row" style={{ display: "flex", alignItems: "center", gap: 12, padding: "10px 14px", borderBottom: i === arr.length - 1 ? "none" : "1px solid var(--ink-faint)" }}>
              <span style={{ fontFamily: "var(--f-mono)", fontSize: 12, fontWeight: 600, color: "var(--cobalt)", minWidth: 90 }}>{t.tag}</span>
              <span style={{ flex: 1, fontSize: 12.5, color: "var(--ink-soft)", minWidth: 0 }}>
                {t.canvasOnly
                  ? tx("Drawn on the canvas · {{shape_count}} {{v1}}{{v2}} · not sent to scope", { shape_count: t.shape_count, v1: t.shape_count === 1 ? tx("area") : tx("areas"), v2: t.rooms?.length ? ` · ${t.rooms.length} ${t.rooms.length === 1 ? "room" : "rooms"}` : "" })
                  : tx("Named in the documents{{v1}} · no scope item", { v1: t.product?.name ? ` · ${t.product.name}` : "" })}
              </span>
              {t.check === "not_in_documents" && <span className="ot-badge no-dot is-warning" title={tx("No document this scope was read from names this tag — check the spelling, or that it belongs in the bid")}>{tx("Not in the documents")}</span>}
              {t.check === "nothing_measured" && <span className="ot-badge no-dot is-warning" title={tx("The documents name this finish and nothing on the canvas measures it")}>{tx("Nothing measured")}</span>}
            </div>
          ))}
        </div>
      </div>
    );
  }

  const toggle = (tag) => setOpen((s) => { const n = new Set(s); n.has(tag) ? n.delete(tag) : n.add(tag); return n; });
  const chip = (n, label, color) => n > 0 && (
    <span style={{ fontFamily: "var(--f-mono)", fontSize: 12, color, fontWeight: 600 }}>{n} {label}</span>
  );

  const renderRow = (t, i, arr, other) => {
          const st = STATUS[t.status] || STATUS.ok;
          const sc = t.schedule || {};
          const isOpen = open.has(t.tag);
          // add/remove-as-condition state, shared by the inline row control + the expanded
          // panel. Other-trade rows never offer adoption — the restore verb is "this is ours".
          const canToggle = !other && t.status === "scheduled_not_scoped";
          const ft = canToggle ? rowType(t, sc) : "";
          const isAdded = condTags.has(ntag(t.tag));
          const busy = busyTag === t.tag;
          return (
            <div key={t.tag} style={{ borderBottom: i === arr.length - 1 ? "none" : "1px solid var(--ink-faint)" }}>
              <div className="row" onClick={() => toggle(t.tag)} style={{ display: "grid", gridTemplateColumns: GRID, gap: 10, padding: "10px 14px", alignItems: "center", cursor: "pointer" }}>
                <span style={{ display: "flex", flexDirection: "column" }}>
                  <span style={{ fontFamily: "var(--f-mono)", fontSize: 12, fontWeight: 600, color: "var(--cobalt)" }}>
                    <span aria-hidden="true" style={{ color: "var(--ink-muted)", fontSize: 13, marginRight: 6, display: "inline-block", width: 8 }}>{isOpen ? "▾" : "▸"}</span>{t.tag}
                    {sc.needs_review && (
                      <span title={reasonList(sc.review_reasons).join(" · ")}
                        className="ot-badge no-dot is-warning" style={{ marginLeft: 8, fontSize: 12, padding: "1px 7px" }}>{tx("Needs review")}</span>
                    )}
                    {sc.confidence === "rejected" && (
                      <span title={tx("marked not-a-real-row by a reviewer")}
                        className="ot-badge no-dot" style={{ marginLeft: 8, fontSize: 12, padding: "1px 7px" }}>{tx("Rejected")}</span>
                    )}
                  </span>
                  {sc.source_sheet && <span style={{ fontFamily: "var(--f-mono)", fontSize: 13, color: "var(--ink-muted)", marginLeft: 14 }} title={tx("source sheet")}>{sc.source_sheet}</span>}
                </span>
                <span style={{ fontFamily: "var(--f-body)", fontSize: 12.5, color: "var(--ink)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }} title={sc.description || ""}>
                  {sc.description || <span style={{ color: "var(--ink-muted)", fontStyle: "italic" }}>—</span>}
                </span>
                <span style={{ fontFamily: "var(--f-body)", fontSize: 12, color: "var(--ink-soft)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                  {(t.product?.name || sc.product || "—")}{(t.product?.manufacturer || sc.manufacturer) ? ` · ${t.product?.manufacturer || sc.manufacturer}` : ""}
                  {t.supplier?.supplier && <span title={tx("who sells it{{v1}}", { v1: t.supplier.channel ? ` · ${t.supplier.channel}` : "" }) + " "} style={{ marginLeft: 6, fontFamily: "var(--f-mono)", fontSize: 13, padding: "1px 4px", border: "1px solid var(--ink-faint)", color: "var(--cobalt)", whiteSpace: "nowrap" }}>{tx("via")}{" "}{t.supplier.supplier}</span>}
                  {t.product?.owner_furnished && <span title={tx("owner-furnished — we still install")} style={{ marginLeft: 6, fontFamily: "var(--f-mono)", fontSize: 13, padding: "1px 4px", border: "1px solid var(--ink-faint)", color: "var(--ink-muted)" }}>{tx("Owner-furnished · we install")}</span>}
                </span>
                <span style={{ fontFamily: "var(--f-mono)", fontSize: 13, color: t.room_count ? "var(--ink)" : "var(--ink-muted)" }}>{t.room_count}</span>
                <span style={{ fontFamily: "var(--f-mono)", fontSize: 13, color: "var(--ink-soft)" }}>{t.area_sf ? t.area_sf.toLocaleString(appLocale()) : "—"}</span>
                <span style={{ display: "flex", alignItems: "center", gap: 8, justifyContent: "flex-start" }}>
                  {canToggle && (isAdded ? (
                    // remove inline
                    <button onClick={(e) => { e.stopPropagation(); removeAsCondition(t); }} disabled={busy}
                      title={tx("Remove this condition from the takeoff")}
                      style={{ flex: "0 0 auto", width: 24, height: 24, minHeight: 24, lineHeight: "22px", textAlign: "center", border: "1px solid var(--c-danger)", borderRadius: 6, background: "transparent", color: "var(--c-danger)", fontSize: 15, fontWeight: 600, cursor: busy ? "default" : "pointer", padding: 0 }}>−</button>
                  ) : (
                    // add inline: one-click when the type is known, else open the row's type picker
                    <button onClick={(e) => { e.stopPropagation(); ft ? addAsCondition(t, sc, ft) : setOpen((s) => new Set(s).add(t.tag)); }} disabled={busy}
                      title={ft ? tx("Add as {{replaceN}} condition", { replaceN: ft.replace(/_/g, " ") }) : tx("Pick a flooring type to add as a condition")}
                      style={{ flex: "0 0 auto", width: 24, height: 24, minHeight: 24, lineHeight: "22px", textAlign: "center", border: "1px solid var(--cobalt)", borderRadius: 6, background: "var(--cobalt)", color: "var(--accent-contrast)", fontSize: 15, fontWeight: 600, cursor: busy ? "default" : "pointer", padding: 0 }}>+</button>
                  ))}
                  <span className="ot-badge" style={{ "--tone": st.color }}>{st.label}</span>
                  {overflow(t, busy)}
                </span>
              </div>

              {isOpen && detail(t, other)}
            </div>
          );
  };

  return (
    <div>
      <Notice tone="danger" onClose={() => setErr("")}>{err}</Notice>
      {locked && <PaidFeatureLocked feature="plan_indexer" detail={locked} compact />}
      <div style={{ display: "flex", alignItems: "baseline", gap: 14, marginBottom: 10, flexWrap: "wrap" }}>
        <h3 className="ot-section-title" style={{ fontSize: 14, margin: 0 }}>{tx("Finish schedule")}{c.scheduled ? <span style={{ color: "var(--ink-muted)", fontWeight: 500 }}> · {c.scheduled} {" "}<Tx k={"rows · <0/> not in the scope list"} c={[mine.length]} /></span> : null}</h3>
        <span style={{ display: "flex", gap: 14 }}>
          {chip(c.ok, "scoped", "var(--c-positive)")}
          {chip(c.scheduled_not_scoped, tx("not in takeoff"), "var(--c-warning)")}
          {chip(c.scoped_not_scheduled, tx("from canvas"), "var(--ink-muted)")}
          {chip(flagged, tx("flagged for review"), "var(--c-warning)")}
        </span>
      </div>

      <div style={{ border: "1px solid var(--ink-faint)", background: "var(--paper-cream)", borderRadius: 12 }}>
        <div className="ot-legacy-thead" style={{ display: "grid", gridTemplateColumns: GRID, gap: 10, padding: "10px 14px", borderBottom: "1px solid var(--ink-faint)", fontSize: 12, color: "var(--ink-muted)", fontWeight: 500 }}>
          <span>{tx("Tag")}</span><span>{tx("Description")}</span><span>{tx("Product / manufacturer")}</span><span>{tx("Rooms")}</span><span>{tx("Area (SF)")}</span><span>{tx("Status")}</span>
        </div>
        {mine.map((t, i) => renderRow(t, i, mine, false))}
        {mine.length === 0 && (
          <div style={{ padding: 14, fontFamily: "var(--f-body)", fontSize: 12.5, color: "var(--ink-muted)" }}>
            {others.length ? tx("Every other scheduled row reads as another trade — see Other trades below.") : tx("Every scheduled finish is in the scope list above.")}
          </div>
        )}
      </div>

      {removed.length > 0 && (
        <div style={{ marginTop: 8 }}>
          <button onClick={() => setShowRemoved((v) => !v)}
            title={tx("Rows you removed from the bid. They stay on the schedule because they are real lines on the documents — restore one under Saved scope summary → removed.")}
            style={{ background: "transparent", border: "none", padding: 0, cursor: "pointer", fontFamily: "var(--f-mono)", fontSize: 12, color: "var(--ink-muted)" }}>
            {showRemoved ? "▾" : "▸"} {" "}<Tx k={"Removed from the bid (<0/>) — not in this scope"} c={[removed.length]} />
          </button>
          {showRemoved && (
            <div style={{ border: "1px solid var(--ink-faint)", background: "var(--paper-cream)", borderRadius: 12, marginTop: 6, opacity: 0.85 }}>
              {removed.map((t, i) => renderRow(t, i, removed, true))}
            </div>
          )}
        </div>
      )}

      {others.length > 0 && (
        <div style={{ marginTop: 8 }}>
          <button onClick={() => setShowOther((v) => !v)}
            title={tx("Rows the schedule carries for other trades (paint, ceilings, casework…) — deducted from our scope and stated on the bid as by-others exclusions. Open to review or reclaim one.")}
            style={{ background: "transparent", border: "none", padding: 0, cursor: "pointer", fontFamily: "var(--f-mono)", fontSize: 12, color: "var(--ink-muted)" }}>
            {showOther ? "▾" : "▸"} {" "}<Tx k={"Other trades (<0/>) — by others · not our scope"} c={[others.length]} />
          </button>
          {showOther && (
            <div style={{ border: "1px solid var(--ink-faint)", background: "var(--paper-cream)", borderRadius: 12, marginTop: 6, opacity: 0.85 }}>
              {others.map((t, i) => renderRow(t, i, others, true))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
