// Review mode (audit #25): careful review as fast as Keep all. A queue of every suggestion grouped by condition —
// count, flagged count and quantity per group — and a walker: ← / → step to the previous / next suggestion (the
// canvas selects it and zooms to it, opening its sheet when needed), ↵ keeps it and ⌫ dismisses it, each moving on
// to the next. "Dismiss all on this sheet" and the sheet keep sit in the footer. Opened from the Suggestions menu,
// the legend, a sheet's pending badge, or a link: /projects/:id/canvas?review=<conditionId>[&sheet=<key>] opens it
// filtered to that condition (the estimate's "N suggestions waiting — Review" link).
//
// Presentation and keys only; the queue is lib/suggestions.reviewQueue and every action is the canvas's own Keep /
// Dismiss path, so the saved result is exactly what clicking the shape would save.
//
// A reviewed subset (PR #667): each row and each condition carries a tick box. The ticked group is shown together on the
// plan ("Show on plan") and kept in one step ("Keep N ticked", one Undo for the batch); stepping through rows to inspect
// one never changes what is ticked. lib/reviewSubset.js says what a tick set holds.
import React, { useEffect, useMemo, useRef, useState } from "react";
import { Icon } from "../brand/icons.jsx";
import { qtyText, reviewRowLabel } from "../lib/suggestions.js";
import { proposalMeasure } from "../lib/proposalReview.js";
import { REVIEW, plural } from "../lib/vocabulary.js";
import { reviewSubset, toggleSubset } from "../lib/reviewSubset.js";
import "../styles/review.css";
import { tx, appLocale } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

const fmtQty = (s) => {
  const m = proposalMeasure(s);
  if (m.qty == null) return "";
  return m.unit === "EA" ? "1 EA" : `${Math.round(m.qty).toLocaleString(appLocale())} ${m.unit}`;
};

// keys typed into a field, a menu or a dialog are theirs, never the walker's
const ownedElsewhere = (t) => !!(t && t.closest && (t.closest("input, select, textarea, [contenteditable=true], [role=menu], [role=dialog], [role=listbox]")));

export default function ReviewModePanel({ queue, currentId, startId = "", sheetLabel = (k) => k, multiSheet = false, filter = null, flaggedOf = () => false, note = null, onUndo,
  hereKeep = 0, onStep, onKeep, onDismiss, onKeepHere, onDismissHere, onClearFilter, onClose,
  checked = null, onCheck = null, onShowChecked = null, onKeepChecked = null, onDismissChecked = null, maxSheets = 4, readOnly = false }) {
  const items = queue.items;
  const idx = items.findIndex((s) => s.id === currentId);
  const [collapsed, setCollapsed] = useState(() => new Set());
  const listRef = useRef(null);
  const live = useRef({});
  live.current = { items, idx, onStep, onKeep, onDismiss, onClose };

  // the walk starts once, on the link's sheet (startId) or the first suggestion — and only when nothing in the queue is
  // selected already; after that the selection is the estimator's. A queue emptied by the last answer says so.
  const started = useRef(false);
  useEffect(() => {
    if (started.current || !items.length) return;
    started.current = true;
    if (idx < 0) onStep(startId && items.some((s) => s.id === startId) ? startId : items[0].id);
  }, [idx, items, onStep, startId]);

  useEffect(() => {
    const step = (d) => {
      const { items: it, idx: i } = live.current;
      if (!it.length) return;
      const n = i < 0 ? 0 : (i + d + it.length) % it.length;
      live.current.onStep(it[n].id);
    };
    // the one after the answered item (or before it at the end of the queue)
    const following = () => {
      const { items: it, idx: i } = live.current;
      return (it[i + 1] || it[i - 1] || null)?.id || null;
    };
    const onKey = (e) => {
      if (e.defaultPrevented || e.metaKey || e.ctrlKey || e.altKey || ownedElsewhere(e.target)) return;
      const { items: it, idx: i } = live.current;
      const cur = i >= 0 ? it[i] : null;
      let handled = true;
      if (e.key === "ArrowRight" || e.key === "ArrowDown") step(1);
      else if (e.key === "ArrowLeft" || e.key === "ArrowUp") step(-1);
      else if (e.key === "Enter" && cur) live.current.onKeep([cur.id], following());
      else if ((e.key === "Backspace" || e.key === "Delete") && cur) live.current.onDismiss([cur.id], following());
      else if (e.key === "Escape") live.current.onClose();
      else handled = false;
      if (handled) { e.preventDefault(); e.stopImmediatePropagation(); }
    };
    // capture: the walker owns these keys while it is open (the canvas would nudge the selection with the arrows)
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, []);

  // stepping onto a suggestion (← / →, a click on the plan) opens its group if it was folded, so the current row is in view;
  // folding the group you're on is allowed and sticks until you step again
  useEffect(() => {
    const g = items.find((s) => s.id === currentId)?.condition_id;
    if (g) setCollapsed((c) => { if (!c.has(g)) return c; const n = new Set(c); n.delete(g); return n; });
  }, [currentId]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const row = listRef.current?.querySelector('[aria-current="true"]');
    row?.scrollIntoView?.({ block: "nearest" });
  }, [currentId, collapsed]);

  const sheets = useMemo(() => new Set(items.map((s) => s.sheet_id)).size, [items]);
  const cur = idx >= 0 ? items[idx] : null;
  const next = cur ? (items[idx + 1] || items[idx - 1] || null)?.id || null : null;
  const toggle = (id) => setCollapsed((c) => { const n = new Set(c); if (n.has(id)) n.delete(id); else n.add(id); return n; });
  // the ticked subset, read against the queue: a kept or dismissed suggestion leaves it on its own
  const ticks = Array.isArray(checked) && onCheck ? checked : null;
  const tickSet = useMemo(() => new Set(ticks || []), [ticks]);
  const subset = useMemo(() => reviewSubset(items, ticks || []), [items, ticks]);
  const tooManySheets = subset.sheetIds.length > maxSheets;

  return (
    <section className="rv-mode" role="region" aria-label={tx("Review suggestions")} data-review-mode onPointerDown={(e) => e.stopPropagation()}>
      <div className="rv-mode-head">
        <span className="rv-q" aria-hidden style={{ color: "var(--cobalt)" }}>?</span>
        <h2>{REVIEW.review}{" "}{tx("suggestions")}</h2>
        <button type="button" className="ot-icon-btn" aria-label={tx("Close review")} title={tx("Close review (Esc)")} onClick={onClose}><Icon name="close" size={14} /></button>
      </div>
      <div className="rv-mode-sub" aria-live="polite">
        {items.length
          ? tx("{{plural}}{{v1}} · {{plural2}} — none in the estimate until kept", { plural: plural(items.length, "suggestion"), v1: sheets > 1 ? " " + tx("on {{sheets}} sheets", { sheets }) : "", plural2: plural(queue.groups.length, "condition") })
          : tx("Nothing left to review here.")}
        {filter && (
          <> · <b>{filter.tag}</b>{" "}{tx("only")}{" "}<button type="button" className="rv-link" onClick={onClearFilter}>{tx("show all")}</button></>
        )}
      </div>
      {/* the last answer, with its undo — in the panel, so a receipt never covers the card on the plan */}
      {note && (
        <div className="rv-mode-note" role="status">
          <span>{note}</span>
          {onUndo && <button type="button" className="rv-link" onClick={onUndo}>{tx("Undo")}</button>}
        </div>
      )}
      <div className="rv-mode-nav">
        <button type="button" className="ot-btn ot-btn-sm" aria-label={tx("Previous suggestion")} title={tx("Previous (←)")} disabled={!items.length}
          onClick={() => items.length && onStep(items[idx <= 0 ? items.length - 1 : idx - 1].id)}><Icon name="chevronLeft" size={13} /></button>
        <span className="rv-mode-pos">{items.length ? (idx >= 0 ? `${idx + 1} / ${items.length}` : `— / ${items.length}`) : "0 / 0"}</span>
        <button type="button" className="ot-btn ot-btn-sm" aria-label={tx("Next suggestion")} title={tx("Next (→)")} disabled={!items.length}
          onClick={() => items.length && onStep(items[(idx + 1) % items.length].id)}><Icon name="chevronRight" size={13} /></button>
        <span style={{ flex: 1 }} />
        {!readOnly && cur && (
          <>
            <button type="button" className="ot-btn ot-btn-primary ot-btn-sm" title={tx("Keep this suggestion (↵)")}
              onClick={() => onKeep([cur.id], next)}><Icon name="check" size={12} />{tx("Keep")}</button>
            <button type="button" className="ot-btn ot-btn-sm" title={tx("Dismiss this suggestion (⌫)")}
              onClick={() => onDismiss([cur.id], next)}>{tx("Dismiss")}</button>
          </>
        )}
      </div>
      {ticks && items.length > 0 && (
        <div className="rv-subset" role="group" aria-label={tx("Ticked suggestions")} data-review-subset>
          <div className="rv-subset-row">
            {subset.rows.length
              ? <span className="rv-subset-count" role="status">{tx("{{n}} ticked", { n: subset.rows.length.toLocaleString(appLocale()) })}</span>
              : <span className="rv-subset-count">{tx("Tick suggestions to review them as a group.")}</span>}
            {subset.rows.length < items.length && <button type="button" className="rv-link" onClick={() => onCheck(items.map((s) => s.id))}>{tx("Tick all {{n}}", { n: items.length.toLocaleString(appLocale()) })}</button>}
            {subset.rows.length > 0 && <button type="button" className="rv-link" onClick={() => onCheck([])}>{tx("Clear ticks")}</button>}
          </div>
          {subset.rows.length > 0 && (
            <div className="rv-subset-row">
              <button type="button" className="ot-btn ot-btn-sm" disabled={!subset.locatable.length || tooManySheets} onClick={onShowChecked}
                title={tooManySheets ? tx("Show on plan opens up to {{n}} sheets side by side — tick fewer sheets.", { n: maxSheets }) : tx("Frame the ticked suggestions together on the plan")}>
                <Icon name="focus" size={13} />{tx("Show on plan")}</button>
              {!readOnly && <button type="button" className="ot-btn ot-btn-primary ot-btn-sm" disabled={!subset.keepIds.length} onClick={() => onKeepChecked(subset.keepIds)}
                title={tx("Keep only the ticked suggestions; the rest stay suggested. Undo brings the whole group back.")}>
                <Icon name="check" size={13} />{tx("Keep {{n}} ticked", { n: subset.keepIds.length.toLocaleString(appLocale()) })}</button>}
              {!readOnly && onDismissChecked && <button type="button" className="ot-btn ot-btn-sm" disabled={!subset.rows.length} onClick={() => onDismissChecked(subset.rows.map((s) => s.id))}
                title={tx("Dismiss the ticked suggestions. Undo brings them back.")}>
                {tx("Dismiss {{n}}", { n: subset.rows.length.toLocaleString(appLocale()) })}</button>}
            </div>
          )}
          {tooManySheets && <p className="rv-subset-note">{tx("Show on plan opens up to {{n}} sheets side by side — tick fewer sheets.", { n: maxSheets })}</p>}
          {subset.locatable.length < subset.rows.length && <p className="rv-subset-note">{tx("Ticked suggestions without a place on a sheet cannot be shown or kept from here.")}</p>}
        </div>
      )}
      <div className="rv-mode-list" ref={listRef}>
        {queue.groups.map((g) => {
          const shut = collapsed.has(g.id);
          const nTicked = ticks ? g.items.reduce((n, s) => n + (tickSet.has(s.id) ? 1 : 0), 0) : 0;
          return (
            <div key={g.id} className="rv-group">
              <div className="rv-check-row">
              {ticks && <input type="checkbox" className="rv-check" checked={nTicked > 0 && nTicked === g.items.length}
                ref={(el) => { if (el) el.indeterminate = nTicked > 0 && nTicked < g.items.length; }}
                aria-label={tx("Tick every {{tag}} suggestion", { tag: g.tag })} onChange={() => onCheck(toggleSubset(ticks, g.items.map((s) => s.id)))} />}
              <button type="button" className="rv-group-head" aria-expanded={!shut} onClick={() => toggle(g.id)}
                title={`${g.tag}: ${plural(g.items.length, "suggestion")}${g.flagged ? tx(", {{flagged}} flagged", { flagged: g.flagged }) : ""}`}>
                <Icon name={shut ? "chevronRight" : "chevronDown"} size={12} />
                <span className="rv-swatch" style={{ borderColor: g.color || undefined }} aria-hidden />
                <span className="rv-group-tag">{g.tag} <span style={{ color: "var(--ink-muted)", fontWeight: 400 }}>· {g.items.length}{g.flagged ? " " + tx("· {{flagged}} flagged", { flagged: g.flagged }) : ""}</span></span>
                <span className="rv-group-qty">{qtyText(g.qty)}</span>
              </button>
              </div>
              {!shut && g.items.map((s, k) => {
                const flagged = flaggedOf(s);
                const what = reviewRowLabel(s, g.tag, k + 1, sheetLabel(s.sheet_id));
                const row = (
                  <button key={s.id} type="button" className="rv-row" data-band={flagged ? "review" : undefined}
                    aria-current={s.id === currentId ? "true" : undefined} onClick={() => onStep(s.id)}>
                    <span className="rv-row-what">{what}</span>
                    <span className="rv-row-qty">{fmtQty(s)}</span>
                  </button>
                );
                if (!ticks) return row;
                return (
                  <div key={s.id} className="rv-check-row" data-ticked={tickSet.has(s.id) || undefined}>
                    <input type="checkbox" className="rv-check rv-check-item" checked={tickSet.has(s.id)} aria-label={tx("Tick {{what}}", { what })}
                      onChange={() => onCheck(toggleSubset(ticks, [s.id]))} />
                    {row}
                  </div>
                );
              })}
            </div>
          );
        })}
      </div>
      <p className="rv-mode-help"><Tx k={"← → step and zoom · ↵ <0/> · ⌫ <1/> · Esc close"} c={[REVIEW.keep.toLowerCase(), REVIEW.dismiss.toLowerCase()]} /></p>
    </section>
  );
}
