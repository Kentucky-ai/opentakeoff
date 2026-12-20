// The Schedules workspace: every schedule the plan index read from the drawings, next to the drawing (and beside the
// assistant when the screen has room — lib/rightDock.js). Browse by sheet, click any title, row or cell to frame its
// source on the plan, and review: each row is reconciled against the tags drawn on the plans and the takeoff's
// conditions (observations, never counts — lib/scheduleWorkspace.js), cells can be marked verified / needs attention
// or corrected (saved with who, when and the source text, backend/schedule_review.py), a table can be compared with
// its source crop, its issues listed, conditions created from its marks (through the canvas's import dialog) and the
// whole review exported. Nothing here changes a quantity by itself.
//
// UX audit #10: a room finish schedule is cross-checked against the takeoff (lib/scheduleTakeoff.js): the Takeoff
// column names the conditions drawn in each room, a floor drawn with another code is flagged on the row ("Room 107
// scheduled RF-2, drawn as CPT-1") and listed by condition at the top; every status says its specific reason with an
// action; every row shows by default, and "Only rows that need a look" filters to the ones that need something.
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { api } from '../api.js';
import { AddToConditionsPill } from './CanvasScopePanel.jsx';
import { Icon } from '../brand/icons.jsx';
import { tableTitleText, filterTables, groupBySheet, summarize } from '../lib/scheduleBrowse.js';
import { scheduleTableView } from '../lib/scheduleTableView.js';
import { evidenceBox, evidenceFocus, evidenceWalk, scheduleCitations } from '../lib/planEvidence.js';
import { clampSchedules, dockedWidths, publishDockWidth } from '../lib/rightDock.js';
import { recallSchedulesWidth, rememberSchedulesWidth } from '../lib/schedulesDock.js';
import { boxInCrop, cropAround, cropImageUrl } from '../lib/decisionFocus.js';
import { cellReview, importRows, isTagSchedule, issueSummary, moveCell, reconTable, rowExcluded, rowLookReasons, rowNeedsReview, rowReconcile, scheduleCsv, shownValue, tableIssues } from '../lib/scheduleWorkspace.js';
import { publishScheduleSelection, scheduleSelection } from '../lib/assistantContext.js';
import { downloadText } from '../lib/totals.js';
import { categoriesForTrades, categoryOf, exportFileName, tableCategories, tableInTrades, tradeFacets, tradeSummary } from '../lib/scheduleTrades.js';
import { DockGhost, FloatIcon, Grip, MoreIcon, ResizeEdges, useFloatPanel, useMenu } from './useFloatPanel.jsx';
import { schedulesRect } from '../lib/canvasPanels.js';
import { planRows, planWalk } from '../lib/schedulePlan.js';
import { conditionScheduleFlags, scheduleCrossCheck } from '../lib/scheduleTakeoff.js';
import './planSchedules.css';
import { DoorWorkspace } from './DoorsPanel.jsx';
import PaidFeatureLocked, { indexerLocked, paidFeatureOf } from './PaidFeatureLocked.jsx';
import { usePaidFeatures } from '../hooks/useKentuckyExtensions.js';
import { doorRowLink, hardwareKey, markKey } from '../lib/doorScheduleLinks.js';
import '../styles/intake.css';
import { tx, appLocale } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

const REVIEW_WORD = { verified: 'Verified', attention: 'Needs attention' };
const when = (at) => (at ? new Date(at * 1000).toLocaleString(appLocale(), { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' }) : '');

// The schedule's source crop with every cell's box: hovering a cell in the grid outlines its box here, clicking a box
// selects its cell (the "compare with source" view).
function SourceCrop({ projectId, table, rows, columns, hover, picked, onPick, onHover, matchesTag }) {
  const region = evidenceBox(table.region);
  const [loaded, setLoaded] = useState(false);
  if (!region) return <p className="ps-muted">{tx("Source region unavailable for this table.")}</p>;
  const crop = cropAround(region, { pad: 0.02, minSpan: 0.05 });
  const boxes = [];
  rows.forEach((row, ri) => columns.forEach((column) => {
    const c = row.cells?.[column];
    const b = evidenceBox(c?.bbox);
    if (!b || (c.sheet || row.sheet || table.sheet) !== table.sheet) return;
    const at = boxInCrop(b, crop);
    if (at) boxes.push({ ri, column, at });
  }));
  return <div className="ps-source" data-loading={loaded ? undefined : ''}>
    <img className="ot-sheet-image" src={cropImageUrl(projectId, table.sheet, crop, 1200)} alt={tx("{{v1}} as printed on the drawing", { v1: tableTitleText(table) || 'Schedule' })} onLoad={() => setLoaded(true)} />
    {loaded && boxes.map(({ ri, column, at }) => {
      const on = picked?.ri === ri && picked.column === column;
      const preview = hover?.ri === ri && hover.column === column;
      return <button key={`${ri}:${column}`} type="button" className="ps-source-box" data-on={on || undefined} data-preview={preview || undefined}
        data-match={matchesTag(rows[ri], column) || undefined} data-in-row={picked?.ri === ri || undefined} aria-pressed={on} tabIndex={-1}
        onMouseEnter={() => onHover({ ri, column })} onMouseLeave={() => onHover(null)}
        aria-label={tx("Select {{key}} · {{column}}", { key: rows[ri].key, column })} onClick={() => onPick(ri, column)}
        style={{ left: `${at.left}%`, top: `${at.top}%`, width: `${at.width}%`, height: `${at.height}%` }} />;
    })}
  </div>;
}

// A trade's checkbox: checked when every sub-trade is, mixed when some are.
function TriBox({ subs, on, onChange, label }) {
  const ref = useRef(null);
  const n = subs.filter(s => on(s.key)).length;
  useEffect(() => { if (ref.current) ref.current.indeterminate = n > 0 && n < subs.length; });
  return <input ref={ref} type="checkbox" checked={n === subs.length} aria-checked={n > 0 && n < subs.length ? 'mixed' : n === subs.length}
    onChange={e => onChange(e.target.checked)} aria-label={label} />;
}

// The trade filter: a dropdown of checkboxes, one per trade the schedules here belong to, each with its sub-trades.
// It opens on the person's own trades (lib/scheduleTrades.js personTrades); "My trades", "All" and "None" reset it.
function TradeFilter({ facets, selected, mineKeys, hasMine, onChange, summary, note }) {
  const menu = useMenu();
  const [open, setOpen] = useState(() => new Set(facets.filter(f => f.mine).map(f => f.id)));
  const present = facets.flatMap(f => f.subs.map(s => s.key));
  const on = k => !selected || selected.has(k);
  const set = (keys, value) => {
    const next = new Set(selected || present);
    keys.forEach(k => (value ? next.add(k) : next.delete(k)));
    onChange({ mode: 'custom', keys: [...next] });
  };
  return <div className="ps-trades ot-menu-wrap" ref={menu.ref}>
    <button type="button" className="ps-trade-btn" aria-haspopup="true" aria-expanded={menu.open} onClick={() => menu.setOpen(v => !v)}
      data-filtered={selected ? '' : undefined} title={tx("Show only the schedules for the trades you pick")}>
      <Icon name="sliders" size={14} /><span>{summary}</span><Icon name="chevronDown" size={12} /></button>
    {menu.open && <div className="ps-trade-pop" role="group" aria-label={tx("Filter schedules by trade")}>
      <div className="ps-trade-quick">
        <button type="button" className="ps-text-action" disabled={!hasMine} onClick={() => onChange({ mode: 'mine' })}
          title={hasMine ? tx("The trades in this bid, else the trades your company bids") : tx("Set your trades in Settings → Trades we bid")}>{tx("My trades")}</button>
        <button type="button" className="ps-text-action" onClick={() => onChange({ mode: 'all' })}>{tx("All")}</button>
        <button type="button" className="ps-text-action" onClick={() => onChange({ mode: 'custom', keys: [] })}>{tx("None")}</button>
      </div>
      {note && <p className="ps-trade-note">{note}</p>}
      {!facets.length && <p className="ps-trade-note">{tx("No schedules to sort by trade yet.")}</p>}
      <ul className="ps-trade-list">{facets.map(facet => <li key={facet.id} data-trade={facet.id}>
        <div className="ps-trade-row">
          <label><TriBox subs={facet.subs} on={on} onChange={value => set(facet.subs.map(s => s.key), value)} label={tx("{{label}} ({{countN}} schedule{{v1}})", { label: facet.label, countN: facet.count, v1: facet.count === 1 ? '' : 's' })} /><span>{facet.label}</span>{facet.mine && <em className="ps-trade-mine">{tx("Your trade")}</em>}</label>
          <span className="ps-trade-n">{facet.count}</span>
          {facet.subs.length > 1 && <button type="button" className="ot-icon-btn ps-trade-more" aria-expanded={open.has(facet.id)}
            aria-label={`${open.has(facet.id) ? 'Hide' : 'Show'} ${facet.label} sub-trades`}
            onClick={() => setOpen(prev => { const next = new Set(prev); next.has(facet.id) ? next.delete(facet.id) : next.add(facet.id); return next; })}>
            <Icon name={open.has(facet.id) ? 'chevronDown' : 'chevronRight'} size={12} /></button>}
        </div>
        {facet.subs.length > 1 && open.has(facet.id) && <ul className="ps-trade-subs">{facet.subs.map(sub => <li key={sub.key}>
          <label><input type="checkbox" checked={on(sub.key)} onChange={e => set([sub.key], e.target.checked)} /><span>{sub.label}</span>
            {sub.mine && !facet.mine && <em className="ps-trade-mine">{tx("Your trade")}</em>}</label>
          <span className="ps-trade-n">{sub.count}</span></li>)}</ul>}
      </li>)}</ul>
      {!mineKeys.length && <p className="ps-trade-note">{tx("Tip: set the trades you bid in Settings and this list opens on them.")}</p>}
    </div>}
  </div>;
}

function Issues({ issues, onShow, onAsk }) {
  if (!issues.length) return <p className="ps-issues-none">{tx("No open questions in this schedule.")}</p>;
  return <ul className="ps-issues" aria-label={tx("Schedule issues")}>
    {issues.slice(0, 60).map((issue, i) => <li key={i} data-kind={issue.kind}>
      <span className="ot-state" data-state={issue.kind === 'duplicate' ? 'conflict' : issue.kind === 'attention' || issue.kind === 'stale' ? 'review' : 'review'}>{issue.label}</span>
      <strong>{issue.row}{issue.column ? ` · ${issue.column}` : ''}</strong>
      <span className="ps-issue-detail">{issue.detail}</span>
      <span className="ps-issue-actions">
        <button type="button" className="ps-text-action" onClick={() => onShow(issue)}>{tx("Show on plan")}</button>
        <button type="button" className="ps-text-action" onClick={() => onAsk(issue)}>{tx("Ask assistant")}</button>
      </span>
    </li>)}
    {issues.length > 60 && <li className="ps-muted">{issues.length - 60}{" "}{tx("more — export the review to see every issue.")}</li>}
  </ul>;
}

function DigitalSchedule({ projectId, planData, onPreview, scheduleCell, activeTag, table, labelOf, onFocus, onSelect, current, onShowTable, recon, takeoff, review, onReview, onlyReview: onlyReviewAll, focusRow, onImportRows, busy, cross = null, roomBoxes = null, doorSuite = null, tagged = true, offer = null, pill = false }) {
  const [shown, setShown] = useState(40);
  const [showAll, setShowAll] = useState(false);   // this table's rows that need nothing, shown on request
  const onlyReview = onlyReviewAll && !showAll;
  const [selected, setSelected] = useState(null);
  const [cellAt, setCellAt] = useState(null);       // { ri, column } — the selected cell, for review
  const [hover, setHover] = useState(null);
  const plan = useMemo(() => planRows({ ...planData, table, annotations: takeoff?.annotations,
    excluded: row => rowExcluded(review, table, row),
    value: (row, col) => shownValue(review, table, row, col) }), [planData, table, takeoff, review]);
  const [showSource, setShowSource] = useState(false);
  const [showIssues, setShowIssues] = useState(false);
  const [editing, setEditing] = useState(null);     // draft value while correcting the selected cell
  const gridRef = useRef(null);
  const title = tableTitleText(table) || tx("Untitled schedule");
  // If the printed first column is already the row identity, show it once. A schedule whose rows are not marks on the
  // plans (a code table, an area tabulation, notes: isTagSchedule) is shown exactly as printed: its first printed column
  // labels each row, never an extracted "tag".
  const identity = table.headers[0];
  const plain = !tagged;
  const keyed = plain || (table.rows.length > 0 && table.rows.every(r => String(r.cells?.[identity]?.text || '').trim() === String(r.key || '').trim()));
  const columns = keyed ? table.headers.slice(1) : table.headers;
  const hasCross = [...(cross?.rows?.keys() || [])].some(k => k.startsWith(`${table.index}:`));
  const hasRecon = tagged && (!!reconTable(recon, table) || hasCross);
  const ctx = { recon, table, takeoff, review, cross, plan };
  // the Add-to-conditions pill's height while it shows, held as the slot's height once it is answered (Yes or No)
  const pillBox = useRef(null), pillH = useRef(0);
  const [heldH, setHeldH] = useState(0);
  useLayoutEffect(() => {
    if (offer) { pillH.current = pillBox.current?.offsetHeight || pillH.current; if (heldH) setHeldH(0); }
    else if (pillH.current) { setHeldH(pillH.current); pillH.current = 0; }
  });
  const visibleRows = table.rows.map((row, ri) => ({ row, ri })).filter(({ row }) => !onlyReview || rowNeedsReview(ctx, row));
  const issues = useMemo(() => tableIssues(ctx), [recon, table, takeoff, review, cross]);  // eslint-disable-line react-hooks/exhaustive-deps
  const issueWords = issueSummary(issues).map(({ label, n }) => `${label}: ${n}`).join(' · ');
  const hiddenRows = onlyReview ? table.rows.length - visibleRows.length : 0;
  // A row or cell steps through the schedule's rows (the same column for a cell); the whole table through the
  // schedules in the list.
  const pendingRoom = useRef(null);
  const jump = (row, column, selection, mode = 'room') => {
    pendingRoom.current = row && plan && mode === 'room' && !planData.loaded &&
      !plan.rows[selection]?.targets.some(t => t.tag)
      ? { ri:selection, column:column || identity } : null;
    onPreview?.(null);
    if (row && plan) {
      const f = planWalk(plan, table, selection, column || identity, mode);
      if (f) { setSelected(selection); onSelect(); onFocus(f); return; }
    }
    if (!row && !column) { if (evidenceFocus(scheduleCitations(table))) { setSelected(selection); onSelect(); onShowTable(table); } return; }
    const focus = row
      ? evidenceWalk(table.rows.map((r, ri) => ({ citations: scheduleCitations(table, r, column),
          scheduleCell: column ? { table: table.index, ri, column, rowKey: r.key, tag: matchesTag(r, column) ? tag : '' } : null,
          title: `${title} · ${r.key}${column ? ` · ${column}` : ''}` })),
        table.rows.indexOf(row), 'Schedule')
      : evidenceFocus(scheduleCitations(table, null, column), title, 'Schedule');
    if (focus) { setSelected(selection); onSelect(); onFocus(focus); }
  };
  const hasSource = (row, column) => !!evidenceFocus(scheduleCitations(table, row, column));
  const selectCell = (ri, column, frame = true) => {
    const row = table.rows[ri];
    if (!row) return;
    setCellAt({ ri, column }); setEditing(null); setSelected(ri);
    const linked = doorRowLink(doorSuite?.suite, table, row);
    if (linked) { if (linked.kind === 'door') doorSuite.selectDoor(linked.mark); else doorSuite.selectHardware(linked.set); }
    publishScheduleSelection(scheduleSelection({ projectId, sheetId: row.sheet || table.sheet, tableTitle: title, rowKey: row.key, column }));
    if (frame && (plan?.rows[ri]?.targets.length || hasSource(row, column))) jump(row, column, ri);
  };
  // On slow sheets the first click can beat the placed words. Complete just
  // that one jump if the same cell is still active when the tags arrive.
  useEffect(() => {
    if (!planData.loaded || !pendingRoom.current) return;
    const { ri, column } = pendingRoom.current;
    pendingRoom.current = null;
    if (scheduleCell?.table !== table.index || scheduleCell.ri !== ri || scheduleCell.column !== column) return;
    if (plan?.rows[ri]?.targets.some(t => t.tag)) jump(table.rows[ri],column,ri);
  }, [planData.loaded, scheduleCell]); // eslint-disable-line react-hooks/exhaustive-deps
  // A hover previews the room without moving the viewport or replacing a selection.
  useEffect(() => {
    if (!hover || !plan || !onPreview) return undefined;
    const f = planWalk(plan, table, hover.ri, hover.column, 'room', true);
    if (!f) return undefined;
    onPreview(f);
    return () => onPreview(null);
  }, [hover, plan, table, onPreview]);
  // The canvas arrows walk only rows with a source box. Keep the original row index
  // even when a row was skipped, or the same tag was printed several times.
  useEffect(() => {
    if (!scheduleCell || scheduleCell.table !== table.index) return;
    const { ri, column, rowKey } = scheduleCell;
    if (table.rows[ri]?.key !== rowKey || !table.headers.includes(column)) return;
    if (ri >= shown) setShown(ri + 10);
    if (onlyReview && !rowNeedsReview(ctx, table.rows[ri])) setShowAll(true);
    if (cellAt?.ri !== ri || cellAt?.column !== column) selectCell(ri, column, false);
    const frame = requestAnimationFrame(() => {
      gridRef.current?.querySelector('[data-picked]')?.scrollIntoView({ block: 'nearest', inline: 'nearest' });
    });
    return () => cancelAnimationFrame(frame);
  }, [scheduleCell]); // eslint-disable-line react-hooks/exhaustive-deps
  // F3: a chat citation of this schedule's row selects it here too.
  useEffect(() => {
    if (!focusRow) return;
    const ri = table.rows.findIndex(r => String(r.key).toUpperCase() === String(focusRow.row_key || '').toUpperCase());
    if (ri < 0) return;
    if (ri >= shown) setShown(ri + 10);
    setCellAt({ ri, column: focusRow.column && table.headers.includes(focusRow.column) ? focusRow.column : identity }); setSelected(ri);
    requestAnimationFrame(() => gridRef.current?.querySelector(`tr[data-row="${ri}"]`)?.scrollIntoView({ block: 'nearest' }));
  }, [focusRow]);  // eslint-disable-line react-hooks/exhaustive-deps
  const sel = cellAt ? table.rows[cellAt.ri] : null;
  const selReview = sel ? cellReview(review, table, sel, cellAt.column) : null;
  const save = (items) => onReview(items.map(item => ({ sheet: table.sheet, table_title: title, ...item })));
  const mark = (state) => sel && save([{ row_key: sel.key, column: cellAt.column, state: selReview?.state === state ? 'clear' : state,
    fingerprint: String(sel.cells?.[cellAt.column]?.text ?? '') }]);
  const correct = (value) => { if (!sel) return; save([{ row_key: sel.key, column: cellAt.column, value, fingerprint: String(sel.cells?.[cellAt.column]?.text ?? '') }]); setEditing(null); };
  const exclude = () => sel && save([{ row_key: sel.key, excluded: !rowExcluded(review, table, sel), reason: tx("Excluded in the Schedules workspace") }]);
  const ask = (row, column, about) => {
    publishScheduleSelection(scheduleSelection({ projectId, sheetId: row?.sheet || table.sheet, tableTitle: title, rowKey: row?.key || about, column }));
    window.dispatchEvent(new CustomEvent('otp:assistant-request', { detail: {
      prompt: about && !row ? `In ${title} (${labelOf(table.sheet) || table.sheet}), tag ${about} is drawn on the plans but no schedule row defines it. Check the plans and schedule and tell me what it is. Cite the sheets.`
        : `Check ${title} row ${row.key}${column ? ` · ${column}` : ''} against the drawings: is it on the plans, and is it in the takeoff? Cite the cells and sheets you read.` } }));
  };
  const showIssue = (issue) => {
    if (issue.boxes?.length) {
      const f = evidenceWalk(issue.boxes.map(([sheet, bbox]) => ({ citations: [{ sheet, bbox }], title: `${issue.row} on ${labelOf(sheet) || sheet}` })), 0, 'Schedule');
      if (f) { onSelect(); onFocus(f); return; }
    }
    const ri = table.rows.findIndex(r => r.key === issue.row);
    if (ri >= 0) selectCell(ri, issue.column || identity);
  };
  const showOnPlans = (row, rec, boxes = rec.boxes) => {
    const f = evidenceWalk(boxes.map(([sheet, bbox]) => ({ citations: [{ sheet, bbox }], title: `${row.key} on ${labelOf(sheet) || sheet}` })), 0, 'Schedule');
    if (f) { onSelect(); onFocus(f); }
  };
  // the room on the plan (its tag, from the plan index's rooms): where a conflict is checked
  const roomOnPlan = (row, rec) => showOnPlans(row, rec, roomBoxes?.get(rec.room?.room) || []);
  const onGridKey = (e) => {
    if (editing != null || e.target.tagName === 'INPUT' || e.metaKey || e.ctrlKey || e.altKey) return;
    const at = cellAt ? { row: cellAt.ri, column: table.headers.indexOf(cellAt.column) } : null;
    if (['j', 'k', 'h', 'l', 'ArrowDown', 'ArrowUp', 'ArrowLeft', 'ArrowRight'].includes(e.key)) {
      if (!at && !e.key.startsWith('Arrow')) { e.preventDefault(); selectCell(0, columns[0] || identity, false); return; }
      if (!at) return;
      e.preventDefault();
      const next = moveCell(table, at, e.key);
      if (next.row >= shown) setShown(next.row + 20);
      selectCell(next.row, table.headers[next.column], false);
      requestAnimationFrame(() => gridRef.current?.querySelector(`tr[data-row="${next.row}"] [data-column="${CSS.escape(table.headers[next.column])}"]`)?.scrollIntoView({ block: 'nearest', inline: 'nearest' }));
      return;
    }
    if (!sel) return;
    if (e.key === 'v') { e.preventDefault(); mark('verified'); }
    else if (e.key === 'a') { e.preventDefault(); mark('attention'); }
    else if (e.key === 'e') { e.preventDefault(); setEditing(shownValue(review, table, sel, cellAt.column)); }
    else if (e.key === 'x') { e.preventDefault(); exclude(); }
    else if (e.key === 'Enter') { e.preventDefault(); if (hasSource(sel, cellAt.column)) jump(sel, cellAt.column, cellAt.ri); }
    else if (e.key === 'Escape') { setCellAt(null); publishScheduleSelection(null); }
  };
  const cellProps = (row, ri, h) => {
    const r = cellReview(review, table, row, h);
    return { 'data-column': h, 'data-review': r.stale ? 'stale' : r.value ? 'edited' : r.state || undefined,
      'data-match': matchesTag(row, h) || undefined,
      'data-source-preview': hover?.ri === ri && hover.column === h ? true : undefined,
      'data-picked': cellAt && cellAt.ri === ri && cellAt.column === h ? true : undefined,
      onMouseEnter: () => setHover({ ri, column: h }), onMouseLeave: () => setHover(null) };
  };
  // Match only a complete printed value. CPT-1 must never light up CPT-10 or a number in the notes.
  const tag = String(activeTag || '').trim().toUpperCase();
  const matchesTag = (row, h) => !!tag && !rowExcluded(review, table, row)
    && String(shownValue(review, table, row, h) ?? '').trim().toUpperCase() === tag;
  const cellTitle = (row, h) => {
    const r = cellReview(review, table, row, h);
    const original = String(row.cells?.[h]?.text ?? '');
    const bits = [`Highlight ${row.key} · ${h} on the plan`];
    if (r.value && !r.stale) bits.push(tx("Corrected from “{{v1}}”{{v2}}", { v1: original || '—', v2: r.actor ? ` by ${r.actor}` : '' }));
    if (r.state) bits.push(`${REVIEW_WORD[r.state]}${r.actor ? ` by ${r.actor}` : ''}${r.at ? ` · ${when(r.at)}` : ''}`);
    if (r.stale) bits.push(tx("Reviewed against different source text — check again"));
    return bits.join('\n');
  };
  const importable = importRows(table, table.rows, review).length;
  return <article className="ps-table" data-schedule-table={table.index} data-current={current || undefined} onKeyDown={onGridKey}>
    <header className="ps-detail-heading">
      <div><button type="button" className="ps-title" disabled={!hasSource()} onClick={() => jump(null, null, 'table')} title={tx("Show and highlight this schedule on the plan")}>{title}</button>
        <p><span>{labelOf(table.sheet) || table.sheet}</span> · {table.rows.length} {" "}<Tx k={"rows · <0/> columns"} c={[table.headers.length]} /></p></div>
      <div className="ps-detail-tools">
        <button type="button" className="ps-show-plan" aria-pressed={showSource} onClick={() => setShowSource(v => !v)} disabled={!evidenceBox(table.region)}
          title={tx("Compare the extracted cells with the schedule as printed")}>{showSource ? tx("Hide source") : tx("Compare with source")}</button>
        {hasRecon && <button type="button" className="ps-show-plan" aria-pressed={showIssues} aria-expanded={showIssues} onClick={() => setShowIssues(v => !v)}
          data-issues={issues.length || undefined} title={issueWords || undefined}>{issues.length ? `${issues.length} issue${issues.length === 1 ? '' : 's'}` : tx("No issues")}</button>}
        {/* where the schedule's "Add N to conditions?" pill makes the conditions, the older dialog is not offered: it named rows
            its own way (live 2026-12-14: BEDROOM 1 / BEDROOM 2 as trade "Other", unit "unknown" beside the pill's LVT, CPT, CT, GWB) */}
        {onImportRows && !pill && importable > 0 && <button type="button" className="ps-show-plan" disabled={busy}
          onClick={() => onImportRows(importRows(table, table.rows, review))} title={tx("Preview conditions for this schedule's marks, then create the ones you keep")}>{tx("Create conditions…")}</button>}
        <button type="button" className="ps-show-plan" disabled={!hasSource()} onClick={() => jump(null, null, 'table')}>{tx("Show on plan")}{" "}<Icon name="external" size={13} /></button>
      </div>
    </header>
    {/* the pill's place is kept once it is answered: nothing under it jumps up under the pointer (live test 2026-12-15) */}
    <div ref={pillBox} className="ps-add-slot" style={!offer && heldH ? { minHeight: heldH } : undefined}>
      {offer && <AddToConditionsPill n={offer.n} finish={offer.finish} unfound={offer.unfound} differs={offer.differs} priced={offer.priced} sized={offer.sized} marks={offer.marks} busy={offer.busy} onYes={offer.yes} onNo={offer.no} />}
    </div>
    {/* what the issues are, said under the heading while their list is closed */}
    {hasRecon && !showIssues && issueWords && <p className="ps-muted ps-issues-sum" data-testid="schedule-issue-summary">{issueWords}</p>}
    {showIssues && <Issues issues={issues} onShow={showIssue} onAsk={(issue) => {
      const row = table.rows.find(r => r.key === issue.row);
      ask(issue.kind === 'unscheduled' ? null : row, issue.column, issue.kind === 'unscheduled' ? issue.row : undefined);
    }} />}
    {(table.parts || []).map((part, i) => <button key={i} className="ps-part" type="button" disabled={!evidenceFocus([part])}
      onClick={() => onFocus(evidenceFocus([part], `${title} · ${labelOf(part.sheet) || part.sheet}`, 'Schedule'))}>{tx("Show part ·")}{" "}{labelOf(part.sheet) || part.sheet}</button>)}
    {showSource && tag && table.rows.some(row => table.headers.some(h => matchesTag(row, h))) &&
      <div className="ps-match-key"><span aria-hidden="true" />{tx("Condition")} · {activeTag}</div>}
    {showSource && <SourceCrop projectId={projectId} table={table} rows={table.rows} columns={table.headers} hover={hover} picked={cellAt}
      onHover={setHover} matchesTag={matchesTag}
      onPick={(ri, column) => selectCell(ri, column)} />}
    <div className="ps-grid" role="region" aria-label={`${title} rows`} tabIndex={0} ref={gridRef}
      aria-describedby={`ps-keys-${table.index}`}>
      <table><caption>{title}{" "}{tx("— indexed source values")}</caption><thead><tr><th scope="col">{keyed ? identity : tx("Row / tag")}</th>
        {hasRecon && <><th scope="col" className="ps-col-status">{tx("Status")}</th><th scope="col" className="ps-col-num" title={tx("Drawn tags the index saw on the plans (observations, not counts)")}>{tx("Plans")}</th><th scope="col" className="ps-col-num" title={tx("What the takeoff has for this row: shapes under a condition with this tag, or for a room, the conditions drawn in it")}>{tx("Takeoff")}</th></>}
        {columns.map(h => <th key={h} scope="col">
        <button type="button" disabled={!hasSource(null, h)} onClick={() => jump(null, h, `header:${h}`)} title={tx("Highlight {{h}} on the plan", { h })}>{h}</button>
      </th>)}</tr></thead><tbody>{visibleRows.slice(0, shown).map(({ row, ri }) => {
        const rec = hasRecon ? rowReconcile({ ...ctx, row }) : null;
        const lookWhy = rec ? rowLookReasons(ctx, row) : [];
        const excluded = !!rowExcluded(review, table, row);
        const linked = doorRowLink(doorSuite?.suite, table, row);
        const linkedSelected = linked && (linked.kind === 'door' ? markKey(doorSuite.picked) === markKey(linked.mark)
          || (doorSuite.hardware && hardwareKey(linked.set) === doorSuite.hardware) : hardwareKey(linked.set) === (doorSuite.hardware || hardwareKey(doorSuite.byMark?.[markKey(doorSuite.picked)]?.hardware_set)));
        return <tr style={linked ? { '--door-color': linked.color } : undefined} data-door-linked={linked?.kind} data-door-selected={linkedSelected || undefined} key={ri} data-row={ri} data-selected={selected === ri || undefined} data-excluded={excluded || undefined}>
        <th scope="row" {...(keyed ? cellProps(row, ri, identity) : {})}><button type="button" disabled={!hasSource(row) && !linked && !plan?.rows[ri]?.targets.length} aria-pressed={selected === ri} onClick={() => { if (linked) { if (linked.kind === 'door') doorSuite.selectDoor(linked.mark); else doorSuite.selectHardware(linked.set); setSelected(ri); } else jump(row, null, ri); setCellAt({ ri, column: identity }); publishScheduleSelection(scheduleSelection({ projectId, sheetId: row.sheet || table.sheet, tableTitle: title, rowKey: row.key })); }} title={tx("Highlight row {{key}} on the plan", { key: row.key })}>{keyed ? shownValue(review, table, row, identity) || (plain ? '—' : row.key) : row.key || tx("Row {{v1}}", { v1: ri + 1 })}</button></th>
        {rec && <>
          <td className="ps-col-status" data-row-status={rec.status || undefined}>{rec.status || lookWhy.length ? <>
            {rec.status === 'conflict' ? <span className="ot-sched-flag" title={rec.reason}>{rec.label}</span> : <span className="ot-state" data-state={rec.state} title={rec.reason || rec.hint || undefined}>{rec.label}</span>}
            {rec.reason && rec.status !== 'not_seen' && <span className="ot-sched-reason">{rec.status === 'conflict' ? rec.room.conflict.text : rec.reason}</span>}
            {lookWhy.map((why, i) => <span key={i} className="ot-sched-reason" data-look-reason="">{why}</span>)}
            {(rec.status === 'conflict' || rec.status === 'ambiguous') && <span className="ot-sched-actions">
              {rec.status === 'conflict' && <button type="button" className="ps-text-action" disabled={!roomBoxes?.get(rec.room.room)?.length} onClick={() => roomOnPlan(row, rec)}>{tx("Show room on plan")}</button>}
              {rec.status === 'ambiguous' && <button type="button" className="ps-text-action" disabled={!rec.ambiguousBoxes.length} onClick={() => showOnPlans(row, rec, rec.ambiguousBoxes)}><Tx k={"Show the <0/> tag"} c={[rec.ambiguous]} />{rec.ambiguous === 1 ? '' : 's'}</button>}
              <button type="button" className="ps-text-action" onClick={() => ask(row, rec.status === 'conflict' ? 'FLOOR' : null)}>{tx("Ask assistant")}</button>
            </span>}
          </> : <span className="ps-muted">—</span>}</td>
          <td className="ps-col-num">{rec.plan ? <button type="button" onClick={() => showOnPlans(row, rec)} title={[...Object.entries(rec.bySheet).map(([s, n]) => `${labelOf(s) || s}: ${n}`), ...Object.entries(rec.leftOut || {}).map(([why, n]) => tx("Not counted: {{n}} on {{why}}", { n, why: tx(why) })), tx("Step through each on the plan")].join('\n')}>{rec.plan}</button> : <span className="ps-muted" title={Object.entries(rec.leftOut || {}).map(([why, n]) => tx("Not counted: {{n}} on {{why}}", { n, why: tx(why) })).join('\n') || undefined}>{rec.plan === 0 ? '0' : '—'}</span>}</td>
          <td className="ps-col-num" data-takeoff-cell>{rec.takeoff ? <span title={rec.takeoff.pending ? tx("{{pending}} suggested, waiting for Keep", { pending: rec.takeoff.pending }) : tx("Shapes drawn under this condition")}>{rec.takeoff.shapes}{rec.takeoff.pending ? <small> ({rec.takeoff.pending}{" "}{tx("suggested)")}</small> : null}</span>
            : rec.room?.drawn?.length ? <span className="ot-sched-take" title={tx("Drawn in room {{room}}", { room: rec.room.room })}>{rec.room.drawn.map(d => <span key={d.conditionId}>{d.label}{d.pending ? <small> · {d.pending}{" "}{tx("suggested")}</small> : null}</span>)}</span>
            : rec.room ? <span className="ps-muted" title={rec.room.located ? tx("Nothing drawn in room {{room}} yet", { room: rec.room.room }) : tx("Room {{room}} was not found on the indexed plans", { room: rec.room.room })}>{rec.room.located ? tx("Not yet") : '—'}</span>
            : <span className="ps-muted">{rec.tagged ? '0' : '—'}</span>}</td>
        </>}
        {columns.map(h => <td key={h} {...cellProps(row, ri, h)}><button type="button" disabled={!hasSource(row, h) && !plan?.rows[ri]?.targets.length} onClick={() => selectCell(ri, h)} title={cellTitle(row, h)}>{shownValue(review, table, row, h) || '—'}</button></td>)}
      </tr>; })}</tbody></table>
    </div>
    {sel && <div className="ps-cellbar" role="group" aria-label={tx("Review the selected cell")}>
      {plan && <div className="ps-cellbar-actions" data-plan-modes="">
        {plan.rows[cellAt.ri]?.targets.length ? <>
          <button type="button" className="ps-show-plan" aria-pressed={scheduleCell?.table === table.index && scheduleCell.mode === 'room'}
            onClick={() => jump(sel, cellAt.column, cellAt.ri)}>{tx("Room")}</button>
        </> : <span className="ps-muted">{tx("No room tag found")}</span>}
          {plan.rows[cellAt.ri]?.code && (plan.rows[cellAt.ri].targets.length || plan.rows[cellAt.ri].materialSheet) ? <button type="button" className="ps-show-plan" aria-pressed={scheduleCell?.table === table.index && scheduleCell.mode === 'material'}
            onClick={() => jump(sel, plan.cols.floor, cellAt.ri, 'material')}>{tx("All {{code}} on sheet", {code:plan.rows[cellAt.ri].code})}</button> : null}
        <button type="button" className="ps-show-plan" disabled={!hasSource(sel, cellAt.column)}
          aria-pressed={scheduleCell?.table === table.index && !scheduleCell.mode}
          onClick={() => jump(sel, cellAt.column, cellAt.ri, 'source')}>{tx("Source")}</button>
      </div>}
      <div className="ps-cellbar-what"><strong>{sel.key} · {cellAt.column}</strong>
        <span>{String(sel.cells?.[cellAt.column]?.text ?? '') || '—'}{selReview?.value && !selReview.stale ? ` → ${selReview.value}` : ''}</span>
        {selReview?.state && <span className="ot-state" data-state={selReview.state === 'verified' ? 'verified' : 'review'}>{REVIEW_WORD[selReview.state]}{selReview.actor ? ` · ${selReview.actor}` : ''}</span>}
        {selReview?.stale && <span className="ot-state" data-state="unresolved">{tx("Stale review")}</span>}
      </div>
      {editing != null ? <form className="ps-cellbar-edit" onSubmit={e => { e.preventDefault(); correct(editing); }}>
        <input autoFocus aria-label={tx("Corrected value for {{key}} · {{column}}", { key: sel.key, column: cellAt.column })} value={editing} maxLength={400} onChange={e => setEditing(e.target.value)}
          onKeyDown={e => { if (e.key === 'Escape') { e.stopPropagation(); setEditing(null); } }} />
        <button type="submit" className="ot-btn ot-btn-sm" disabled={busy}>{tx("Save")}</button>
        <button type="button" className="ps-text-action" onClick={() => setEditing(null)}>{tx("Cancel")}</button>
      </form> : <div className="ps-cellbar-actions">
        <button type="button" className="ps-show-plan" aria-pressed={selReview?.state === 'verified'} disabled={busy} onClick={() => mark('verified')} title={tx("Checked against the drawing (V)")}><Tx k={"Verified <0>V</0>"} c={[<kbd />]} /></button>
        <button type="button" className="ps-show-plan" aria-pressed={selReview?.state === 'attention'} disabled={busy} onClick={() => mark('attention')} title={tx("Flag for a closer look (A)")}><Tx k={"Needs attention <0>A</0>"} c={[<kbd />]} /></button>
        <button type="button" className="ps-show-plan" disabled={busy} onClick={() => setEditing(shownValue(review, table, sel, cellAt.column))} title={tx("Correct the extracted value (E)")}><Tx k={"Correct <0>E</0>"} c={[<kbd />]} /></button>
        {selReview?.value && <button type="button" className="ps-text-action" disabled={busy} onClick={() => correct('')}>{tx("Undo correction")}</button>}
        <button type="button" className="ps-show-plan" aria-pressed={!!rowExcluded(review, table, sel)} disabled={busy} onClick={exclude} title={tx("Leave this row out of conditions and exports (X)")}>{rowExcluded(review, table, sel) ? tx("Include row") : tx("Exclude row")} <kbd>{tx("X")}</kbd></button>
        <button type="button" className="ps-text-action" onClick={() => ask(sel, cellAt.column)}>{tx("Ask assistant")}</button>
      </div>}
      {selReview?.history?.length > 0 && <details className="ps-cellbar-history"><summary>{tx("History (")}{selReview.history.length})</summary><ol>
        {[...selReview.history].reverse().map((h, i) => <li key={i}>{when(h.at)} · {h.actor || tx("Someone")} · {h.excluded != null ? (h.excluded ? tx("excluded the row") : tx("included the row"))
          : h.value != null ? (h.value ? tx("corrected to “{{value}}”", { value: h.value }) : tx("removed the correction")) : h.state === 'clear' ? tx("cleared the mark") : `marked ${REVIEW_WORD[h.state]?.toLowerCase() || h.state}`}</li>)}
      </ol></details>}
    </div>}
    <p className="ot-sr" id={`ps-keys-${table.index}`}>{tx("Arrow keys or J, K, H, L move between cells; V marks verified, A needs attention, E corrects, X excludes the row, Enter shows it on the plan.")}</p>
    {!!table.rows.length && <footer className="ps-grid-note"><span><Tx k={"Click a cell to highlight it on the plan · <0>J</0>/<1>K</1> move · <2>V</2> verify"} c={[<kbd />, <kbd />, <kbd />]} /></span><span>{tx("Scroll for all columns")}{" "}<Icon name="arrowRight" size={12} /></span></footer>}
    {!table.rows.length && <p>{tx("No rows were extracted. Click the title to inspect the source table.")}</p>}
    {onlyReviewAll && table.rows.length > 0 && (hiddenRows > 0 || showAll) && <p className="ps-muted" data-hidden-rows={hiddenRows || undefined}>
      {showAll ? tx("Showing every row.") + " " : `${visibleRows.length ? tx("{{hiddenRows}} row{{v1}} with nothing to check {{v2}} hidden.", { hiddenRows, v1: hiddenRows === 1 ? '' : 's', v2: hiddenRows === 1 ? 'is' : 'are' }) : tx("Nothing in this schedule needs a look.")} `}
      <button type="button" className="ps-text-action" onClick={() => setShowAll(v => !v)}>{showAll ? tx("Only rows that need a look") : tx("Show all {{length}} rows", { length: table.rows.length })}</button></p>}
    {shown < visibleRows.length && <button type="button" className="ot-btn ot-btn-sm" onClick={() => setShown(n => n + 40)}><Tx k={"Show more rows (<0/> remaining)"} c={[visibleRows.length - shown]} /></button>}
    {!hasSource() && <p className="ps-muted">{tx("Source region unavailable for this table.")}</p>}
  </article>;
}

// v2: the canvas layout opens Schedules as a drawer over the drawing (lib/canvasPanels.js); a docked v1 placement
// would have kept the old column
export const SCHEDULES_FLOAT_KEY = 'otp.schedules.float.v4';   // v4: reset placements the old auto-float saved

// The trade filter is remembered per project on this browser: "mine" follows the person's trades as they change. It
// opens on every schedule in the set (owner, 2026-10-30: Schedules is where all the tables are read); "My trades" is
// one click. v2 key: the old open-on-mine default is not carried over.
const TRADE_KEY = (projectId) => `otp.schedules.trades.v2.${projectId}`;
// Owner 2026-10-31: "Sure we pull all the schedules, but that's why we have filters": every schedule is still read and
// listed, the filter opens on the person's own trades (the project's, else the company's), and All is one click away.
// With no trade of theirs among these schedules, "mine" shows every trade (tradeNote says so).
const readTradePick = (projectId) => { try { const v = JSON.parse(localStorage.getItem(TRADE_KEY(projectId)) || 'null'); return v && ['mine', 'all', 'custom'].includes(v.mode) ? v : { mode: 'mine' }; } catch { return { mode: 'mine' }; } };

export default function PlanSchedules({ projectId, canvasSheet, servedWords, onPreview, activeTag, scheduleCell, index, open, onClose, onFocus, labelOf, takeoff = null, onImportRows = null, onFloatingChange = null, trades = [], sheetTitleOf = null, doorSuite = null, modelResults = null, addOffer = null, planCounts = null, canvasOffer = null }) {
  const [tables, setTables] = useState([]), [error, setError] = useState(''), [loading, setLoading] = useState(false);
  // Schedules are read by the Plan Indexer (a Kentucky AI paid feature): without it the panel says so instead of
  // showing an empty list — the index summary says "locked", the account says it is off, or a read answered 402.
  const [lockDetail, setLockDetail] = useState(null);
  const ka = usePaidFeatures();
  const locked = indexerLocked(index) || !!lockDetail || (ka.loaded && !ka.plan_indexer);
  const [retry, setRetry] = useState(0), [query, setQuery] = useState(''), [sheet, setSheet] = useState('');
  const [closed, setClosed] = useState(() => new Set()), [current, setCurrent] = useState(null);
  // the dock's width as it was last dragged on this project (lib/schedulesDock.js), else its default
  const [viewport, setViewport] = useState(window.innerWidth), [width, setWidth] = useState(() => recallSchedulesWidth(projectId));
  const [review, setReview] = useState({ cells: {}, rows: {}, history: {} }), [reconRaw, setRecon] = useState(null);
  // one count on screen: where the Plan Indexer's per-row plan counts are loaded (the pill's, backend/schedule_counts.py),
  // the Plans column shows them — legends, the schedule itself, risers and the same floor twice are not counted
  const recon = useMemo(() => withPlanCounts(reconRaw, planCounts), [reconRaw, planCounts]);
  // "Only rows that need a look" is on by default (UX audit #10: hide rows that need nothing) and remembered on this
  // browser (a per-person working view)
  // every row shows by default — Schedules is where the tables are read; "Only rows that need a look" is a filter the
  // estimator turns on (owner, 2026-10-30). v2 key: the old default-on preference is not carried over.
  const [onlyReview, setOnlyReviewRaw] = useState(() => { try { return localStorage.getItem('otp.schedules.onlyReview.v2') === '1'; } catch { return false; } });
  const [rooms, setRooms] = useState(null);   // the plan index's rooms (number, name, sheet, tag box), for the cross-check
  const setOnlyReview = v => { setOnlyReviewRaw(v); try { localStorage.setItem('otp.schedules.onlyReview.v2', v ? '1' : '0'); } catch { /* private mode */ } };
  const [saving, setSaving] = useState(false), [notice, setNotice] = useState('');
  const [focusRow, setFocusRow] = useState(null);
  const [tradePick, setTradePickRaw] = useState(() => readTradePick(projectId));
  const setTradePick = v => { setTradePickRaw(v); try { localStorage.setItem(TRADE_KEY(projectId), JSON.stringify(v)); } catch { /* private mode */ } };
  useEffect(() => { setTradePickRaw(readTradePick(projectId)); }, [projectId]);
  const [exportPick, setExportPick] = useState(() => new Set());   // table indexes ticked for export
  const drag = useRef(null), details = useRef(null);
  const version = JSON.stringify([index?.state, index?.files?.map(f => [f.sha256, f.indexed, f.superseded_by]), index?.graph]);
  const [placed, setPlaced] = useState(null);
  useEffect(() => {
    let live = true;
    if (!open || locked || !canvasSheet || !servedWords || index?.state !== 'ready') return undefined;
    servedWords(canvasSheet).then(words => {
      if (live) setPlaced({ projectId, version, sheet:canvasSheet, words });
    }).catch(() => { if (live) setPlaced(null); });
    return () => { live = false; };
  }, [projectId, version, open, locked, canvasSheet]); // servedWords is the canvas's revision-keyed cache
  const planData = useMemo(() => ({tables, rooms, sheet:canvasSheet,
    loaded: placed?.projectId === projectId && placed.version === version && placed.sheet === canvasSheet, words:
    placed?.projectId === projectId && placed.version === version && placed.sheet === canvasSheet ? placed.words : []}),
    [projectId, version, canvasSheet, placed, rooms, tables]);
  useEffect(() => {
    let live = true;
    setTables([]); setError(''); setLoading(false); setLockDetail(null);
    if (index?.state !== 'ready' || indexerLocked(index) || (ka.loaded && !ka.plan_indexer)) return;   // no Plan Indexer: nothing to ask (the server would answer 402)
    setLoading(true);
    (async () => {
      const all = []; let offset = 0;
      while (true) {
        const reply = await api.sheetGraph(projectId, { part: 'tables', limit: 1000, offset });
        if (!live) return;
        if (reply.state !== 'ready') throw new Error(tx("Schedules are still being indexed. Try again when indexing finishes."));
        const items = reply.items || [];
        all.push(...items);
        if (all.length >= reply.total) break;
        if (!items.length) throw new Error(tx("The schedule list was incomplete. Try again."));
        offset += items.length;
      }
      if (live) setTables(all.map(scheduleTableView));
    })().catch(e => { if (!live) return; if (paidFeatureOf(e)) setLockDetail(paidFeatureOf(e)); else setError(e.message || tx("Could not load schedules.")); }).finally(() => { if (live) setLoading(false); });
    return () => { live = false; };
  }, [projectId, version, retry, ka.plan_indexer, ka.loaded]);
  // The review record and the plan observations: optional layers — the schedules still browse without them.
  useEffect(() => {
    let live = true;
    if (index?.state !== 'ready' || !open || locked) return undefined;
    api.scheduleReview(projectId).then(r => { if (live) setReview(r); }).catch(() => {});
    api.scheduleReconciliation(projectId).then(r => { if (live) setRecon(r?.available ? r : null); }).catch(() => { if (live) setRecon(null); });
    api.sheetGraph(projectId, { part: 'rooms', limit: 1000 }).then(r => { if (live) setRooms(r.items || []); }).catch(() => { if (live) setRooms([]); });
    return () => { live = false; };
  }, [projectId, version, open, locked]);
  // The schedule ↔ takeoff cross-check, recomputed as the takeoff and the corrections change.
  const cross = useMemo(() => (tables.length && rooms?.length && takeoff?.annotations
    ? scheduleCrossCheck({ tables, rooms, conditions: takeoff.annotations.conditions, shapes: takeoff.annotations.shapes,
      shownValue: (t, r, c) => shownValue(review, t, r, c) }) : null), [tables, rooms, takeoff, review]);
  const flagged = useMemo(() => {
    const flags = conditionScheduleFlags(cross);
    const conds = new Map((takeoff?.annotations?.conditions || []).map(c => [c.id, c]));
    return [...flags.entries()].map(([id, f]) => ({ id, label: conds.get(id)?.finish_tag || conds.get(id)?.name || tx("A condition"), ...f }));
  }, [cross, takeoff]);
  const roomBoxes = useMemo(() => {
    const m = new Map();
    for (const r of rooms || []) if (r.tag && r.bbox) { const k = String(r.tag).toUpperCase(); if (!m.has(k)) m.set(k, []); m.get(k).push([r.sheet, r.bbox]); }
    return m;
  }, [rooms]);
  useEffect(() => { setQuery(''); setSheet(''); setClosed(new Set()); setCurrent(null); setExportPick(new Set()); }, [projectId, version]);
  const focusDoorSchedule = useCallback(o => {
    const target = tables.find(t => t.rows.some(r => { const link = doorRowLink(doorSuite?.suite, t, r); return link?.kind === 'door' && markKey(link.mark) === markKey(o.mark); }));
    if (!target) return;
    setQuery(''); setSheet(''); setOnlyReviewRaw(false); setCurrent(target.index);
    setClosed(prev => { const next = new Set(prev); next.delete(target.index); return next; });
    setFocusRow({ sheet_id: o.row_sheet, table_title: o.row_title, row_key: o.row_key || o.mark, at: Date.now() });
  }, [tables, doorSuite?.suite]);
  useEffect(() => {
    if (!doorSuite?.open) return;
    const o = doorSuite.byMark?.[markKey(doorSuite.picked)];
    if (o) focusDoorSchedule(o);
    else if (doorSuite.hardware) {
      const t = tables.find(t => t.rows.some(r => { const link = doorRowLink(doorSuite.suite,t,r); return link?.kind === 'hardware' && hardwareKey(link.set) === doorSuite.hardware; }));
      if (t) { setQuery(''); setSheet(''); setOnlyReviewRaw(false); setCurrent(t.index); setClosed(prev => { const next = new Set(prev); next.delete(t.index); return next; }); }
    }
  }, [doorSuite?.selectionTick, doorSuite?.open, focusDoorSchedule]);
  // The assistant may be docked beside this workspace (lib/rightDock.js): its width narrows the room left for schedules.
  const [assistantW, setAssistantW] = useState(() => dockedWidths().assistant || 0);
  useEffect(() => {
    const resize = () => setViewport(window.innerWidth);
    const dock = e => { if (e.detail?.panel === 'assistant') setAssistantW(e.detail.width || 0); };
    window.addEventListener('resize', resize); window.addEventListener('otp:dock-change', dock);
    return () => { window.removeEventListener('resize', resize); window.removeEventListener('otp:dock-change', dock); };
  }, []);
  // A chat citation of a schedule row (Assistant openCitation → otp:schedules-focus) selects that row here too.
  useEffect(() => {
    const focus = e => { const d = e.detail || {}; if (d.projectId === projectId && d.row_key) setFocusRow({ ...d, at: Date.now() }); };
    window.addEventListener('otp:schedules-focus', focus);
    return () => window.removeEventListener('otp:schedules-focus', focus);
  }, [projectId]);
  useEffect(() => () => publishScheduleSelection(null), []);
  // Trades: each table's categories, the person's own, and the selection the dropdown holds (null = every trade).
  const mine = useMemo(() => categoriesForTrades(trades), [JSON.stringify(trades)]);  // eslint-disable-line react-hooks/exhaustive-deps
  const keywords = mine.keys.filter(k => k.startsWith('kw:'));
  const categories = useMemo(() => new Map(tables.map(t => [t.index, tableCategories(t, { sheetLabel: labelOf(t.sheet), keywords })])),
    [tables, keywords.join('|')]);  // eslint-disable-line react-hooks/exhaustive-deps
  const facets = useMemo(() => tradeFacets(categories, mine.keys), [categories, mine]);
  const mineHere = mine.keys.filter(k => facets.some(f => f.subs.some(s => s.key === k && s.count > 0)));
  const tradeSel = tradePick.mode === 'all' || (tradePick.mode === 'mine' && !mineHere.length) ? null
    : tradePick.mode === 'mine' ? new Set(mineHere) : new Set(tradePick.keys || []);
  const tradeNote = tradePick.mode === 'mine' && mine.keys.length && !mineHere.length && tables.length
    ? tx("None of these schedules matched your trades, so every trade is shown.") : '';
  const tradesOf = t => [...new Set((categories.get(t.index) || []).map(k => { const c = categoryOf(k); return c.subLabel === c.tradeLabel ? c.tradeLabel : `${c.tradeLabel} – ${c.subLabel}`; }))].join('; ');
  const inTrades = useMemo(() => tables.filter(t => doorSuite?.open
    ? (categories.get(t.index) || []).some(k => k === 'doors:doors' || k === 'doors:hardware') || t.rows.some(r => doorRowLink(doorSuite.suite, t, r))
    : tableInTrades(categories.get(t.index) || [], tradeSel)), [tables, categories, tradeSel && [...tradeSel].join('|'), doorSuite?.open, doorSuite?.suite]);  // eslint-disable-line react-hooks/exhaustive-deps
  const visible = useMemo(() => filterTables(inTrades, query).filter(t => !sheet || t.sheet === sheet || t.rows.some(r => r.sheet === sheet)), [inTrades, query, sheet]);
  // the schedule in hand: the one picked, else the first one open on screen — the tab opens on a schedule, and its
  // "Add to conditions?" is there without a click into the index first
  const inHand = current != null && visible.some(t => t.index === current && !closed.has(t.index)) ? current : visible.find(t => !closed.has(t.index))?.index;
  // after Yes or No the next schedule with something to add is the one in hand, so a set is worked down the list in a row
  // of clicks. The list stays where it is: the pane scrolling the next pill up under the resting pointer is what made a
  // quick second click land on a schedule never read (retest 2026-12-16; lib/settleGuard.js only ignored that click).
  // `anchored` keeps the scroll-to-current effect below from moving it either.
  const anchored = useRef(false);
  const offerFor = (table) => {
    const o = addOffer?.(table);
    if (!o) return null;
    const next = () => {
      const at = visible.findIndex(t => t.index === table.index);
      const t = visible.slice(at + 1).find(x => !closed.has(x.index) && addOffer?.(x));
      if (!t) return;
      anchored.current = t.index !== current;
      setCurrent(t.index);
    };
    return { ...o, yes: async () => { await o.yes(); next(); }, no: () => { o.no(); next(); } };
  };
  const groups = useMemo(() => groupBySheet(visible), [visible]), totals = summarize(tables);
  const allClosed = visible.length > 0 && visible.every(t => closed.has(t.index));
  // hold the header and drag it off the side to float the workspace; drag it back to the right edge to dock it
  const float = useFloatPanel(SCHEDULES_FLOAT_KEY, { enabled: viewport >= 760, name: 'schedules', open, defaultFloating: false, defaultRect: schedulesRect });
  const menu = useMenu();
  useEffect(() => { onFloatingChange?.(float.floating); }, [float.floating]);  // eslint-disable-line react-hooks/exhaustive-deps
  const docked = viewport >= 760 && !float.floating ? clampSchedules(width, viewport, assistantW) : 0;
  const resize = value => { const w = clampSchedules(value, viewport, assistantW); setWidth(w); rememberSchedulesWidth(projectId, w); };
  useEffect(() => { publishDockWidth('schedules', open ? docked : 0); return () => publishDockWidth('schedules', 0); }, [open, docked]);
  const pick = table => {
    setCurrent(table.index); setClosed(prev => { const next = new Set(prev); next.delete(table.index); return next; });
    const listed = groups.flatMap(group => group.tables);   // the order the index shows them
    const focus = evidenceWalk(listed.map(t => ({ citations: scheduleCitations(t), title: tableTitleText(t) || tx("Untitled schedule") })),
      listed.indexOf(table), 'Schedule');
    if (focus) onFocus(focus);
  };
  const saveReview = useCallback(async (items) => {
    setSaving(true); setNotice('');
    try { setReview(await api.saveScheduleReview(projectId, items)); await doorSuite?.reload?.(); }
    catch (e) { setNotice(tx("Couldn't save the review: {{message}}", { message: e.message })); }
    finally { setSaving(false); }
  }, [projectId, doorSuite?.reload]);
  const reviewCounts = useMemo(() => {
    let need = 0;   // across the schedules shown (the trade and sheet filters), so the count matches what is listed
    for (const t of visible) if (isTagSchedule(t, categories.get(t.index) || [])) for (const row of t.rows) if (rowNeedsReview({ recon, table: t, takeoff, review, cross }, row)) need++;
    return { need, verified: Object.values(review.cells || {}).filter(c => c.state === 'verified').length };
  }, [visible, recon, takeoff, review, cross, categories]);
  const exportCsv = (list = visible) => downloadText(list === visible ? 'schedules-review.csv' : exportFileName(list),
    scheduleCsv(list, { recon, takeoff, review, labelOf, tradeOf: tradesOf, cross }), 'text/csv');
  const picked = readingOrderOf(tables, exportPick);
  const pickedHidden = picked.filter(t => !visible.includes(t)).length;
  const togglePick = (table, value) => setExportPick(prev => { const next = new Set(prev); value ? next.add(table.index) : next.delete(table.index); return next; });
  const allShownPicked = visible.length > 0 && visible.every(t => exportPick.has(t.index));
  useEffect(() => {
    if (anchored.current) { anchored.current = false; return; }   // the next schedule after Yes / No: the list stays put
    if (current != null) [...(details.current?.querySelectorAll('[data-schedule-table]') || [])].find(node => node.dataset.scheduleTable === String(current))?.scrollIntoView({ block: 'nearest' });
  }, [current, closed]);
  if (!open) return null;
  return <aside ref={float.panelRef} className={`ps-panel ot-panel-modern${float.floating ? ' ps-floating ot-floating' : ''}`} aria-label={tx("Schedules")} data-schedules-panel {...float.windowProps}
    style={float.floating ? float.style : { '--ps-width': `${docked || clampSchedules(width, viewport, assistantW)}px` }}>
    <DockGhost float={float} />
    <ResizeEdges float={float} />
    {viewport >= 760 && !float.floating && <div className="ps-resize" role="separator" aria-orientation="vertical" aria-label={tx("Resize schedules")} aria-valuenow={docked} tabIndex={0}
      onPointerDown={e => { if (e.button !== 0) return; drag.current = { x: e.clientX, width: e.currentTarget.parentElement.getBoundingClientRect().width }; e.currentTarget.setPointerCapture(e.pointerId); }}
      onPointerMove={e => { if (drag.current) resize(drag.current.width + drag.current.x - e.clientX); }} onPointerUp={() => { drag.current = null; }} onPointerCancel={() => { drag.current = null; }}
      onKeyDown={e => { if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') { e.preventDefault(); resize(docked + (e.key === 'ArrowLeft' ? 40 : -40)); } }} title={tx("Drag to resize the schedule workspace")} />}
    <header className="ps-heading" onPointerDown={float.onHeaderPointerDown} onDoubleClick={float.onHeaderDoubleClick} data-float-handle
      title={float.floating ? tx("Drag to move · double-click to minimize · drop on the right edge to dock") : tx("Drag off the side to float")}>
      {viewport >= 760 && <Grip />}<Icon name="takeoff" size={17} /><h2>{doorSuite?.open ? tx("Door schedules") : tx("Schedules")}</h2><span className="ps-count">{doorSuite?.open ? inTrades.length : tables.length}</span>
      {/* a model takeoff's results live in Schedules too (owner 2026-12-02): back to them from the schedule tables */}
      {modelResults && <button type="button" className="cv-chip" data-testid="schedules-model-results" onClick={modelResults.open}>{modelResults.label}</button>}
      <span className="ot-menu-wrap" ref={menu.ref}>
        <button type="button" className="ot-icon-btn ps-head-btn" aria-label={tx("More schedule options")} aria-haspopup="menu" aria-expanded={menu.open} title={tx("More")}
          onClick={() => menu.setOpen(v => !v)}><MoreIcon /></button>
        {menu.open && <div className="ot-menu ot-menu-modern" role="menu" aria-label={tx("Schedule options")}>
          <button type="button" role="menuitem" className="ot-menu-item" disabled={!picked.length} onClick={() => { menu.setOpen(false); exportCsv(picked); }}
            title={tx("The schedules ticked in the index, with corrections, status, trade and source sheet")}><Icon name="document" size={15} /><span>{tx("Export selected (")}{picked.length})</span></button>
          <button type="button" role="menuitem" className="ot-menu-item" disabled={!visible.length} onClick={() => { menu.setOpen(false); exportCsv(); }}
            title={tx("Every schedule the filters show, with corrections, status, trade and source sheet")}><Icon name="document" size={15} /><span>{tx("Export all shown (")}{visible.length})</span></button>
          {float.floating && <button type="button" role="menuitem" className="ot-menu-item" onClick={() => { menu.setOpen(false); float.toggleMinimized(); }}>
            <FloatIcon floating={false} /><span>{float.minimized ? tx("Restore window") : tx("Minimize window")}</span><span className="ot-menu-hint">{tx("Double-click title")}</span></button>}
        </div>}
      </span>
      {viewport >= 760 && <button type="button" className="ot-icon-btn ps-head-btn" aria-pressed={float.floating} onClick={float.toggle} aria-label={float.floating ? tx("Dock") : tx("Float")}
        title={float.floating ? tx("Dock beside the drawing") : tx("Float as a window")}><FloatIcon floating={float.floating} /></button>}
      <button type="button" className="ot-icon-btn ps-head-btn" aria-label={tx("Close schedules")} onClick={onClose}><Icon name="close" /></button></header>
    {/* the canvas's offer that lives in the Conditions column this panel docks over ("Price N lines from your Library") */}
    {canvasOffer}
    <div className="ps-filters"><div className="ps-summary">{doorSuite?.open ? <><Tx k={"<0><1/> door / hardware schedules</0> · linked by door mark and hardware set"} c={[<strong />, visible.length]} /></> : <>{visible.length !== tables.length ? <Tx k={"<0><1/> of <2/> schedules</0>"} c={[<strong />, visible.length, tables.length]} /> : tables.length === 1 ? <Tx k={"<0>1 schedule</0>"} c={[<strong />]} /> : <Tx k={"<0><1/> schedules</0>"} c={[<strong />, tables.length]} />}{" "}{totals.sheets === 1 ? tx("across 1 sheet") : tx("across {{n}} sheets", { n: totals.sheets })}{" "}<span>{totals.rows === 1 ? tx("· 1 row") : tx("· {{n}} rows", { n: totals.rows })}</span>
        {(recon || cross) && <span> · {reviewCounts.need ? tx("{{need}} row{{v1}} need a look", { need: reviewCounts.need, v1: reviewCounts.need === 1 ? '' : 's' }) : tx("nothing needs a look")}</span>}{reviewCounts.verified > 0 && <span> · {reviewCounts.verified} {" "}<Tx k={"cell<0/> verified"} c={[reviewCounts.verified === 1 ? '' : 's']} /></span>}</>}</div>
      <div className="ps-search"><Icon name="search" size={15} /><input aria-label={tx("Search schedules")} placeholder={tx("Search title, column, room or tag…")} value={query} onChange={e => setQuery(e.target.value)} /></div>
      <div className="ps-facets">
      {!doorSuite?.open && <TradeFilter facets={facets} selected={tradeSel} mineKeys={mine.keys} hasMine={mine.keys.length > 0} onChange={setTradePick} note={tradeNote}
        summary={tradeSummary(tradeSel, facets, { mineKeys: mineHere })} />}
      <select aria-label={tx("Filter schedules by sheet")} value={sheet} onChange={e => setSheet(e.target.value)}><option value="">{tx("All sheets")}</option>{[...new Set(tables.flatMap(t => [t.sheet, ...t.rows.map(r => r.sheet)]))].filter(Boolean).map(key => <option key={key} value={key}>{sheetTitleOf?.(key) || labelOf(key) || key}</option>)}</select>
      <label className="ps-toggle"><input type="checkbox" checked={onlyReview} onChange={e => setOnlyReview(e.target.checked)} />{" "}{tx("Only rows that need a look")}</label>
      {(query || sheet) && <button type="button" className="ps-text-action" onClick={() => { setQuery(''); setSheet(''); }}>{tx("Clear filters")}</button>}
      <span>{tx("Linked to your drawings")}</span></div>
      {notice && <div className="ps-notice" role="alert">{notice}<button type="button" className="ps-text-action" onClick={() => setNotice('')}>{tx("Dismiss")}</button></div>}
      {flagged.length > 0 && <div className="ot-sched-conflicts" role="status" data-schedule-conflicts>
        <p><Tx k={"<0>Takeoff and room schedule disagree</0> · check these rooms on the plan, then fix the condition or the schedule."} c={[<b />]} /></p>
        {flagged.map(f => <p key={f.id}><span className="ot-sched-flag">{f.label}</span> {f.text}</p>)}</div>}</div>
    {doorSuite?.open && !locked && <DoorWorkspace doors={doorSuite} onFocus={onFocus} onSchedule={focusDoorSchedule} numberOf={labelOf} />}
    <div className="ps-content">
      {locked ? <PaidFeatureLocked feature="plan_indexer" detail={lockDetail} />
        : error ? <div className="ps-empty" role="alert"><h3>{tx("Schedules could not be read")}</h3><p>{error}</p><button type="button" className="ot-btn" onClick={() => setRetry(n => n + 1)}>{tx("Retry schedules")}</button></div>
        : loading || index?.state === 'indexing' || index?.state === 'stale' ? <p role="status">{tx("Reading schedules… They appear when indexing finishes.")}</p>
        : index?.state === 'error' ? <p role="alert">{tx("Plan indexing failed. Reopen the plan set index for details.")}</p>
        : !tables.length ? <p data-schedules-empty="">{tx("No schedules found in the indexed drawing text. Inspect scanned or unread pages on the plan.")}</p>
        : !visible.length ? (tradeSel && !inTrades.length
          ? <div className="ps-empty"><h3>{tx("No schedules for the trades picked")}</h3><p>{tradeSel.size ? tx("None of the schedules here belong to those trades.") : tx("Pick at least one trade.")}</p>
            <button type="button" className="ot-btn ot-btn-sm" onClick={() => setTradePick({ mode: 'all' })}>{tx("Show all trades")}</button></div>
          : <p>{tx("No matching schedules. Try another title or row.")}</p>)
        : <div className="ps-browser"><nav className="ps-navigator" aria-label={tx("Schedules found")}>
          <div className="ps-nav-tools"><span>{tx("Schedule index")}</span><button type="button" className="ps-text-action" onClick={() => setClosed(allClosed ? new Set() : new Set(visible.map(t => t.index)))}>{allClosed ? tx("Expand all") : tx("Collapse all")}</button>
            <label className="ps-pick-all"><input type="checkbox" aria-label={tx("Select all shown for export")} checked={allShownPicked} onChange={e => setExportPick(prev => { const next = new Set(prev); visible.forEach(t => (e.target.checked ? next.add(t.index) : next.delete(t.index))); return next; })} />{" "}{tx("Select all for export")}</label>
            {picked.length > 0 && <div className="ps-export-bar" role="status"><span>{picked.length}{" "}{tx("selected")}{pickedHidden ? " " + tx("({{pickedHidden}} hidden by filters)", { pickedHidden }) : ''}</span>
              <button type="button" className="ot-btn ot-btn-sm" onClick={() => exportCsv(picked)}>{tx("Export CSV")}</button>
              <button type="button" className="ps-text-action" onClick={() => setExportPick(new Set())}>{tx("Clear")}</button></div>}</div>
          {groups.map(group => <section key={group.sheet}><header><strong>{labelOf(group.sheet) || group.sheet}</strong><span>{group.tables.length}{" "}{tx("schedules")}</span></header>
            {group.tables.map(table => {
              const open = isTagSchedule(table, categories.get(table.index) || []) ? table.rows.filter(row => rowNeedsReview({ recon, table, takeoff, review, cross }, row)).length : 0;   // as the header count: a code table or notes list has nothing to check
              return <div className="ps-nav-item" key={table.index} data-current={inHand === table.index || undefined} data-picked={exportPick.has(table.index) || undefined}>
              <div className="ps-nav-row"><input type="checkbox" className="ps-pick" checked={exportPick.has(table.index)} onChange={e => togglePick(table, e.target.checked)}
                aria-label={tx("Select {{v1}} for export", { v1: tableTitleText(table) || tx("Untitled schedule") })} title={tx("Include in export")} />
              <button type="button" className="ps-nav-title" aria-expanded={!closed.has(table.index)} onClick={() => {
                // an open schedule that is not the one in hand is brought up, not folded away (the click that opens a
                // schedule to add it to conditions collapsed it); a second click folds it
                if (!closed.has(table.index) && current !== table.index) {   // in hand only by default (the tab opened on it) is not picked yet
                  setCurrent(table.index);
                  requestAnimationFrame(() => details.current?.querySelector(`[data-schedule-table="${table.index}"]`)?.scrollIntoView({ block: 'start', behavior: 'smooth' }));
                  return;
                }
                setCurrent(table.index); setClosed(prev => { const next = new Set(prev); next.has(table.index) ? next.delete(table.index) : next.add(table.index); return next; }); }}>
                <Icon name={closed.has(table.index) ? 'chevronRight' : 'chevronDown'} size={13} /><strong>{tableTitleText(table) || tx("Untitled schedule")}</strong></button></div>
              <div className="ps-nav-trades">{[...new Set((categories.get(table.index) || []).map(k => categoryOf(k).tradeLabel))].join(' · ')}</div>
              <div className="ps-nav-meta"><span>{table.rows.length} {" "}<Tx k={"rows · <0/> cols"} c={[table.headers.length]} />{(recon || cross) && open ? " " + tx("· {{open}} need a look", { open }) : ''}</span><button type="button" className="ps-text-action" data-guide="schedule-view" disabled={!evidenceFocus(scheduleCitations(table))} onClick={() => pick(table)}>{tx("View")}{" "}<Icon name="arrowRight" size={12} /></button></div>
            </div>; })}</section>)}
        </nav><div className="ps-details" ref={details}>
          {allClosed ? <div className="ps-empty"><h3>{tx("Pick a schedule")}</h3><p>{tx("Open a schedule from the index. View shows its bounding box on the drawing.")}</p></div>
            : visible.filter(table => !closed.has(table.index)).map(table => <DigitalSchedule planData={planData} onPreview={onPreview} scheduleCell={scheduleCell} activeTag={activeTag} key={`${projectId}:${version}:${table.index}`} projectId={projectId} table={table} labelOf={labelOf} onFocus={onFocus} current={inHand === table.index}
              onSelect={() => setCurrent(table.index)} onShowTable={pick} recon={recon} takeoff={takeoff} review={review} onReview={saveReview} onlyReview={onlyReview}
              focusRow={focusRow && reconMatches(focusRow, table) ? focusRow : null} onImportRows={onImportRows} busy={saving} cross={cross} roomBoxes={roomBoxes} doorSuite={doorSuite?.open ? doorSuite : null} tagged={isTagSchedule(table, categories.get(table.index) || [])}
              offer={addOffer && inHand === table.index && !doorSuite?.open ? offerFor(table) : null} pill={!!addOffer} />)}
        </div></div>}
    </div>
  </aside>;
}

// The tables ticked for export, in the index's reading order.
function readingOrderOf(tables, pick) {
  return groupBySheet(tables.filter(t => pick.has(t.index))).flatMap(group => group.tables);
}

function reconMatches(focus, table) {
  const title = String(focus.table_title || '').toUpperCase().trim();
  return (!title || (tableTitleText(table) || '').toUpperCase().trim() === title)
    && (!focus.sheet_id || [table.sheet, ...table.rows.map(r => r.sheet)].some(s => String(s || '').replace(/#1$/, '') === String(focus.sheet_id).replace(/#1$/, '')))
    && table.rows.some(r => String(r.key).toUpperCase() === String(focus.row_key || '').toUpperCase());
}

// The reconciliation's drawn-tag observations, with each row's plan count replaced by the Plan Indexer's count where one
// is loaded: the number, the sheets it is on, the boxes to step through, and what was left out (legends, schedules…).
function withPlanCounts(recon, planCounts) {
  if (!recon?.tables || !planCounts) return recon;
  const norm = (k) => String(k || '').toUpperCase().replace(/[\s\-._]+/g, '');
  return { ...recon, tables: recon.tables.map(t => {
    const counts = planCounts(t.title, t.sheet);
    if (!counts) return t;
    const rows = {};
    for (const [key, r] of Object.entries(t.rows || {})) {
      const p = counts.get(norm(key));
      if (!p) { rows[key] = r; continue; }
      const on = new Set((p.sheets || []).map(x => String(x.sheet_id || '').replace(/#1$/, '')));
      rows[key] = { ...r, plan: p.n, by_sheet: Object.fromEntries((p.sheets || []).map(x => [x.sheet_id, x.n])),
        boxes: (r.boxes || []).filter(([sh]) => on.has(String(sh || '').replace(/#1$/, ''))), left_out: p.left_out || {} };
    }
    return { ...t, rows };
  }) };
}
