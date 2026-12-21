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

const TILE_GRID = 4;
const TILE_ROWS = ["A", "B", "C", "D"];

function shapeCentroid(s) {
  const pts = Array.isArray(s?.verts_norm) ? s.verts_norm : [];
  if (!pts.length) return null;
  let minX = 1, minY = 1, maxX = 0, maxY = 0;
  for (const p of pts) {
    if (!Array.isArray(p) || p.length < 2) continue;
    const x = Number(p[0]), y = Number(p[1]);
    if (!Number.isFinite(x) || !Number.isFinite(y)) continue;
    if (x < minX) minX = x;
    if (y < minY) minY = y;
    if (x > maxX) maxX = x;
    if (y > maxY) maxY = y;
  }
  if (maxX < minX || maxY < minY) return null;
  return [(minX + maxX) / 2, (minY + maxY) / 2];
}

export function groupSuggestionsByTiles(items, sheetId, grid = TILE_GRID) {
  const buckets = Array.from({ length: grid * grid }, (_, idx) => {
    const r = Math.floor(idx / grid), c = idx % grid;
    return { id: `${TILE_ROWS[r] || r + 1}${c + 1}`, row: r, col: c, box: [c / grid, r / grid, (c + 1) / grid, (r + 1) / grid], items: [] };
  });
  for (const s of items) {
    if (sheetId && s.sheet_id !== sheetId) continue;
    const c = shapeCentroid(s);
    if (!c) { buckets[0].items.push(s); continue; }
    const col = Math.min(grid - 1, Math.max(0, Math.floor(Math.min(0.9999, Math.max(0, c[0])) * grid)));
    const row = Math.min(grid - 1, Math.max(0, Math.floor(Math.min(0.9999, Math.max(0, c[1])) * grid)));
    buckets[row * grid + col].items.push(s);
  }
  return buckets;
}

export default function ReviewModePanel({ queue, currentId, startId = "", activeSheet = "", sheetLabel = (k) => k, multiSheet = false, filter = null, flaggedOf = () => false, note = null, onUndo,
  hereKeep = 0, onStep, onFocusTile = null, onKeep, onDismiss, onKeepHere, onDismissHere, onClearFilter, onClose,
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
  const tileSheet = activeSheet || cur?.sheet_id || items[0]?.sheet_id || "";
  const sheetItems = useMemo(() => items.filter((s) => !tileSheet || s.sheet_id === tileSheet), [items, tileSheet]);
  const tiles = useMemo(() => groupSuggestionsByTiles(sheetItems, tileSheet), [sheetItems, tileSheet]);
  const populatedTiles = useMemo(() => tiles.filter((t) => t.items.length > 0), [tiles]);
  const canTileMode = !!onFocusTile && sheetItems.length >= 4 && populatedTiles.length > 0;
  const [tileMode, setTileMode] = useState(() => !!onFocusTile && items.length >= 16);
  const [activeTileId, setActiveTileId] = useState(null);
  const activeTile = populatedTiles.find((t) => t.id === activeTileId) || populatedTiles[0] || null;
  const activeTileIdx = activeTile ? populatedTiles.findIndex((t) => t.id === activeTile.id) : -1;
  const focusTile = (tile) => {
    if (!tile || !onFocusTile) return;
    setActiveTileId(tile.id);
    const pad = 0.015;
    onFocusTile(tileSheet, [
      Math.max(0, tile.box[0] - pad),
      Math.max(0, tile.box[1] - pad),
      Math.min(1, tile.box[2] + pad),
      Math.min(1, tile.box[3] + pad),
    ], `${tx("Tile")} ${tile.id} (${tile.items.length})`);
  };
  const actTile = (action) => {
    if (!activeTile) return;
    const ids = activeTile.items.map((s) => s.id);
    const nextTile = populatedTiles[activeTileIdx + 1] || populatedTiles[activeTileIdx - 1] || null;
    if (action === "keep") onKeep(ids, nextTile?.items[0]?.id || null);
    else onDismiss(ids, nextTile?.items[0]?.id || null);
    if (nextTile) setTimeout(() => focusTile(nextTile), 60);
  };
  // the ticked subset, read against the queue: a kept or dismissed suggestion leaves it on its own
  const ticks = Array.isArray(checked) && onCheck ? checked : null;
  const tickSet = useMemo(() => new Set(ticks || []), [ticks]);
  const subset = useMemo(() => reviewSubset(items, ticks || []), [items, ticks]);
  const tooManySheets = subset.sheetIds.length > maxSheets;

  return (
    <section className="rv-mode" role="region" aria-label={tx("Review suggestions")} data-review-mode data-guide-yield="" onPointerDown={(e) => e.stopPropagation()}>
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
      {!readOnly && (hereKeep > 0 || items.length > 0) && (
        <div className="rv-mode-nav" style={{ paddingTop: 0 }}>
          <button type="button" className="ot-btn ot-btn-primary ot-btn-sm" data-testid="rv-keep-all"
            title={tx("Keep every remaining suggestion on this sheet in one click (Undo brings them back)")}
            onClick={() => (hereKeep > 0 && onKeepHere ? onKeepHere() : onKeep(sheetItems.length ? sheetItems.map((s) => s.id) : items.map((s) => s.id), null))}>
            <Icon name="check" size={12} />{tx("Keep all ({{n}})", { n: hereKeep > 0 ? hereKeep : (sheetItems.length || items.length) })}
          </button>
          {onDismissHere && hereKeep > 0 && (
            <button type="button" className="ot-btn ot-btn-sm" data-testid="rv-dismiss-all"
              title={tx("Dismiss every remaining suggestion on this sheet (Undo brings them back)")}
              onClick={onDismissHere}>
              {tx("Dismiss all")}
            </button>
          )}
        </div>
      )}
      {canTileMode && (
        <div className="rv-tile-toggle" role="group" aria-label={tx("Review layout")} data-testid="rv-tile-toggle">
          <button type="button" className={tileMode ? "on" : ""} aria-pressed={tileMode}
            onClick={() => { setTileMode(true); if (activeTile) focusTile(activeTile); }}>
            {tx("16 tiles ({{n}})", { n: populatedTiles.length })}
          </button>
          <button type="button" className={!tileMode ? "on" : ""} aria-pressed={!tileMode}
            onClick={() => setTileMode(false)}>
            {tx("All items ({{n}})", { n: items.length })}
          </button>
        </div>
      )}
      {canTileMode && tileMode && (
        <div className="rv-tile-box" data-testid="rv-tile-grid">
          <div className="rv-tile-map" role="grid" aria-label={tx("4 by 4 sheet tile map")}>
            {tiles.map((t) => {
              const empty = t.items.length === 0;
              const isSel = activeTile?.id === t.id;
              return (
                <button key={t.id} type="button" disabled={empty} aria-pressed={isSel}
                  className={`rv-tile-cell${empty ? " is-empty" : ""}${isSel ? " is-sel" : ""}`}
                  onClick={() => focusTile(t)}>
                  <span className="rv-tile-id">{t.id}</span>
                  <span className="rv-tile-n">{empty ? "·" : t.items.length}</span>
                </button>
              );
            })}
          </div>
          {activeTile && (
            <div className="rv-tile-foot">
              <div className="rv-tile-head">
                <strong>{tx("Tile")} {activeTile.id}</strong>
                <span style={{ color: "var(--ink-muted)" }}>· {activeTile.items.length} {tx("on canvas")}</span>
                <span style={{ flex: 1 }} />
                <button type="button" className="ot-btn ot-btn-sm" disabled={activeTileIdx <= 0}
                  onClick={() => focusTile(populatedTiles[activeTileIdx - 1])}>←</button>
                <button type="button" className="ot-btn ot-btn-sm" disabled={activeTileIdx < 0 || activeTileIdx >= populatedTiles.length - 1}
                  onClick={() => focusTile(populatedTiles[activeTileIdx + 1])}>→</button>
              </div>
              {!readOnly && (
                <div className="rv-tile-acts">
                  <button type="button" className="ot-btn ot-btn-primary ot-btn-sm" data-testid="rv-tile-keep-next"
                    onClick={() => actTile("keep")}>
                    {activeTileIdx < populatedTiles.length - 1 ? tx("Keep tile & next →") : tx("Keep tile")}
                  </button>
                  <button type="button" className="ot-btn ot-btn-sm" data-testid="rv-tile-dismiss"
                    onClick={() => actTile("dismiss")}>
                    {tx("Dismiss tile")}
                  </button>
                </div>
              )}
            </div>
          )}
        </div>
      )}
      {ticks && items.length > 0 && (!canTileMode || !tileMode) && (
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
        {canTileMode && tileMode && activeTile ? (
          activeTile.items.map((s, k) => {
            const g = queue.groups.find((gr) => gr.id === s.condition_id);
            const flagged = flaggedOf(s);
            const what = reviewRowLabel(s, g?.tag || "", k + 1, sheetLabel(s.sheet_id));
            return (
              <button key={s.id} type="button" className="rv-row" data-band={flagged ? "review" : undefined}
                aria-current={s.id === currentId ? "true" : undefined} onClick={() => onStep(s.id)}>
                <span className="rv-row-what">{what}</span>
                <span className="rv-row-qty">{fmtQty(s)}</span>
              </button>
            );
          })
        ) : queue.groups.map((g) => {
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
