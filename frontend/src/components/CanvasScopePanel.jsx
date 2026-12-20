// The canvas's Scope panel (Plan Indexer): every schedule the indexer pulled from the set, filed under the trades that
// price it (backend/scope_tables.py) — a room finish schedule's floor codes for Flooring, its wall and ceiling codes for
// Paint and Drywall, the door schedule for Doors, the fixture schedules for Plumbing and Electrical, the per-unit
// equipment schedules for Mechanical. Each item says whether a condition on the canvas already carries its tag (live,
// from the canvas's own conditions), opens the question that is about it, or starts the takeoff: Take off makes (or
// picks) the condition for that tag with the trade's measure and arms its tool. Show on plan frames the schedule row.
import { Fragment, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api.js";
import { tx } from "../i18n/index.js";
import { plural } from "../lib/vocabulary.js";
import { evidenceFocus } from "../lib/planEvidence.js";
import { Icon } from "../brand/icons.jsx";
import { useDropAnchor } from "./CanvasQuestionsPanel.jsx";
import { tagLead } from "../lib/tags.js";
import { settleGuard } from "../lib/settleGuard.js";

const ntag = (s) => String(s || "").toUpperCase().replace(/[\s\-._]+/g, "");
const COUNT = new Set(["doors", "windows", "plumbing", "mechanical", "electrical", "fire alarm", "fire sprinkler", "low voltage", "specialties", "equipment", "casework"]);
const LINEAR = new Set(["wood base"]);
export const measureFor = (trade, column = "") => (/base/i.test(column) || LINEAR.has(trade) ? "linear" : COUNT.has(trade) ? "count" : "area");

// a room finish schedule reads by code (LVT-1 in rooms 101, 104, 107), not by room
export function scopeItems(table) {
  if (table.kind !== "room_finish") {
    return table.rows.map((r) => ({ id: r.id, tag: r.key, sub: Object.entries(r.cells || {}).filter(([k, v]) => v && v !== r.key && k).slice(0, 3).map(([, v]) => v).join(" · "),
      rows: [r], question: r.question_id, unresolved: r.unresolved || [], plans: r.plans || null, qty: r.scheduled_qty ?? null,
      assembly: r.assembly || null, what: r.what || "", group: r.group || null }));
  }
  const by = new Map();
  for (const r of table.rows) for (const code of r.codes || []) {
    const k = ntag(code);
    if (!by.has(k)) by.set(k, { id: `${table.schedule_id}:${k}`, tag: code, rooms: [], rows: [], question: null, unresolved: [] });
    const it = by.get(k);
    // the room as printed ("W.I.C."), not the reader's key for it ("WIC"): one room never reads as two
    it.rooms.push(String(r.cells?.[table.headers?.[0]] || r.key)); it.rows.push(r); it.question = it.question || r.question_id;
  }
  return [...by.values()].map((it) => ({ ...it, assembly: table.code_prices?.[it.tag] || null, what: table.code_what?.[it.tag] || "", sub: tx(it.rooms.length === 1 ? "1 room: {{list}}" : "{{n}} rooms: {{list}}", { n: it.rooms.length, list: it.rooms.slice(0, 6).join(", ") + (it.rooms.length > 6 ? "…" : "") }) }));
}

// "on plans": the tag counted on the trade's plans by the Plan Indexer (backend/schedule_counts.py); once a condition
// carries it, "marked / on plans" — green when they agree, amber when not, so a miss or a double count shows.
function planWords(it, marked) {
  const p = it.plans;
  const lines = [];
  if (p) {
    lines.push(p.n ? tx("{{n}} on the plans: {{where}}", { n: p.n, where: p.sheets.map((x) => `${x.sheet} ×${x.n}${x.enlarged ? " " + tx("(enlarged plan)") : ""}`).join(", ") })
      : tx("No tag of it found on the plans"));
    for (const [why, n] of Object.entries(p.left_out || {})) lines.push(tx("Not counted: {{n}} on {{why}}", { n, why: tx(why) }));
  }
  if (it.qty != null) lines.push(tx("The schedule says {{n}}", { n: it.qty }));
  if (marked) lines.push(tx("{{n}} marked on the canvas{{pending}}", { n: marked.n, pending: marked.pending ? " " + tx("({{n}} suggested, not yet accepted)", { n: marked.pending }) : "" }));
  if (it.assembly) lines.push(it.assembly.assembly_id ? tx("Priced with {{name}}: {{why}}", { name: it.assembly.assembly_name, why: it.assembly.why })
    : tx("Priced from {{name}}: {{why}}", { name: it.assembly.item_name, why: it.assembly.why }));
  return lines.join("\n");
}

function PlanCount({ it, marked, onPlace }) {
  const p = it.plans;
  if (!p && it.qty == null) return null;
  const want = it.qty ?? p?.n ?? 0;
  const tone = marked ? (marked.n === want ? "ok" : "off") : (it.qty != null && p && p.n !== it.qty ? "off" : "");
  const text = marked ? `${marked.n}/${want}` : `×${want}`;
  const words = planWords(it, marked);
  // taken off but nothing counted yet: one click places the indexer's marks on the condition, to review
  if (marked && marked.n === 0 && p?.marks?.length && onPlace) {
    const say = `${words}\n${tx("Click to place the {{n}} marks the Plan Indexer found", { n: p.marks.length })}`;
    return <button type="button" className="sp-count is-act" data-tone={tone || undefined} title={say} aria-label={say} onClick={onPlace}>{text}</button>;
  }
  return <span className="sp-count" data-tone={tone || undefined} title={words} aria-label={words}>{text}</span>;
}

function Item({ it, trade, table, taken, marked, onShow, onTakeOff, onQuestion, onPlace }) {
  const state = taken ? "done" : it.question ? "q" : "todo";
  const measure = measureFor(trade, "");
  // "nothing uses this code" is the indexer's note before a takeoff exists: on a schedule row it says nothing the state does not
  const note = it.unresolved.find((u) => u.kind !== "row_without_use");
  const verb = measure === "count" ? tx("Count {{tag}}", { tag: it.tag }) : tx("Measure {{tag}}", { tag: it.tag });
  const stateText = state === "done" ? tx("In the takeoff") : state === "q" ? tx("Question open") : tx("Not taken off");
  return (
    <div className="sp-item" data-state={state} data-scope-item={it.tag} title={[it.sub, note?.why].filter(Boolean).join(" — ") || undefined}>
      <span className="sp-dot" title={stateText} aria-label={stateText} />
      <span className="sp-tag">{it.tag}</span>
      <span className="sp-cells">{it.sub}</span>
      <PlanCount it={it} marked={taken ? marked : null} onPlace={onPlace ? () => onPlace(it, table) : null} />
      <span className="sp-acts">
        {state === "q" && <button type="button" className="qp-icon is-warn" onClick={() => onQuestion(it.question)} title={tx("Open the question")} aria-label={tx("Open the question")}><Icon name="flag" size={14} /></button>}
        <button type="button" className={`qp-icon${state === "done" ? "" : " is-go"}`} onClick={() => onTakeOff(it.tag, measure, table)}
          title={state === "done" ? tx("Pick its condition") : verb} aria-label={state === "done" ? tx("Pick its condition") : verb}>
          <Icon name={state === "done" ? "check" : measure === "count" ? "count" : measure === "linear" ? "linear" : "area"} size={14} /></button>
        {it.rows.some((r) => r.bbox) && <button type="button" className="qp-icon" onClick={() => onShow(it, table)} title={tx("Show in the schedule")} aria-label={tx("Show in the schedule")}><Icon name="pin" size={14} /></button>}
      </span>
    </div>
  );
}

const NO_KEY = (projectId) => `otp.scope-add-no:${projectId}`;
export function readAddNo(projectId) {
  try { return new Set(JSON.parse(localStorage.getItem(NO_KEY(projectId)) || "[]")); } catch { return new Set(); }
}
export function saveAddNo(projectId, set) {
  try { localStorage.setItem(NO_KEY(projectId), JSON.stringify([...set].slice(-200))); } catch { /* the offer just comes back next time */ }
}

// "Add N to conditions? Yes / No" — the Schedules tab shows it on the schedule you open (Michael: "index then click the
// schedule, it should pop up in a pill box: add to conditions y/n").
export function AddToConditionsPill({ n, finish = 0, priced = 0, sized = 0, marks = 0, unfound = [], differs = [], onYes, onNo, busy = false }) {
  // after a Yes the pane scrolls the next schedule's pill under the resting pointer: a click on a pill that just appeared
  // or moved is not one aimed at it (lib/settleGuard.js)
  const guard = useRef(null);
  if (!guard.current) guard.current = settleGuard();
  useEffect(() => {
    const g = guard.current; g.moved();
    const moved = () => g.moved();
    window.addEventListener("scroll", moved, true);
    return () => window.removeEventListener("scroll", moved, true);
  }, []);
  const aimed = (fn) => (e) => { if (guard.current.allows(e)) fn?.(e); };
  if (!n && !finish) return null;
  const list = (tags) => tags.slice(0, 4).join(", ") + (tags.length > 4 ? "…" : "");
  const note = [priced ? tx("{{n}} priced from your library", { n: priced }) : "",
    sized ? tx("{{n}} sizes with labor priced, material to price per size", { n: sized }) : "", marks ? tx(marks === 1 ? "1 mark found on the plans" : "{{n}} marks found on the plans", { n: marks }) : "",
    // what the estimator must still do by hand, said up front (a zero is not a count)
    unfound.length ? tx("still to take off: {{list}}", { list: list(unfound) }) : "",
    differs.length ? tx("plans differ from the schedule's quantity: {{list}}", { list: list(differs) }) : "",
    // a condition comes in at 0 until something is measured (new-user walk 2026-12-18: every row read "Nothing drawn yet" and
    // nothing said what fills the quantities in)
    n && (unfound.length || marks < n) ? tx("quantities fill in as you draw them on the plans or run AI takeoff") : ""].filter(Boolean).join(" · ");
  return (
    <div className="sp-add" role="group" aria-label={tx("Add to conditions")}>
      <span className="sp-add-q"><b>{!n ? (finish === 1 ? tx("Finish 1 condition from this schedule?") : tx("Finish {{n}} conditions from this schedule?", { n: finish }))
        : n === 1 ? tx("Add 1 to conditions?") : tx("Add {{n}} to conditions?", { n })}</b>{note && <small>{note}</small>}</span>
      <button type="button" className="sp-add-yes" disabled={busy} onClick={aimed(onYes)}>{tx("Yes")}</button>
      <button type="button" className="sp-add-no" disabled={busy} onClick={aimed(onNo)}>{tx("No")}</button>
    </div>
  );
}

export default function CanvasScopePanel({ docked = false, projectId, open, onClose, onFocus, onTakeOff, onQuestion, onAddRows, marked = null, conditions = [], refreshKey = "", sheetLabel = (s) => s }) {
  const [data, setData] = useState(null);
  const [trade, setTrade] = useState("");
  const [shut, setShut] = useState(() => new Set());
  useEffect(() => {
    if (!open || !projectId) return undefined;
    let live = true;
    api.scopeTables(projectId).then((d) => { if (live) setData(d); }).catch((e) => { if (live) setData({ error: e?.message || "error", trades: [] }); });
    return () => { live = false; };
  }, [open, projectId, refreshKey]);
  // a tag is taken by its own condition, or by one named by hand that leads with it ("R1 2x4 troffer" for R1)
  const tags = useMemo(() => new Set(conditions.flatMap((c) => [ntag(c.finish_tag), c.schedule_row ? "" : tagLead(c.finish_tag)]).filter(Boolean)), [conditions]);
  const trades = data?.trades || [];
  const bid = trades.filter((t) => t.bid);
  const tabs = bid.length ? bid : trades.slice(0, 6);
  const others = trades.filter((t) => !tabs.includes(t));
  const cur = trades.find((t) => t.trade === trade) || tabs[0];
  useEffect(() => { if (cur && cur.trade !== trade) setTrade(cur.trade); }, [cur, trade]);
  // docked in the Conditions column it is part of the layout, not a dropdown: no anchoring, no click-outside close
  const drop = useDropAnchor("[data-scope-toggle]", open && !docked, onClose);
  if (!open) return null;
  const list = cur ? cur.tables.map((t) => ({ table: t, items: scopeItems(t) })) : [];
  const all = list.flatMap((g) => g.items);
  const done = all.filter((it) => tags.has(ntag(it.tag))).length;
  const show = (it, table) => {
    const cites = it.rows.filter((r) => r.bbox).map((r) => ({ sheet_id: r.sheet || table.sheet, bbox_norm: r.bbox, text: it.tag }));
    const f = evidenceFocus(cites, tx("{{tag}} in the {{title}}", { tag: it.tag, title: table.title }), "Scope");
    if (f) onFocus?.(f);
  };
  return (
    <aside className={`qp sp${docked ? " sp-docked" : ""}`} data-canvas-scope aria-label={tx("Scope")} style={docked ? undefined : drop}>
      <div className="qp-top">
        <b title={tx("Every schedule in the set, filed by the trade that prices it.")}>{tx("Scope")}</b>
        {all.length > 0 && <span className="sp-prog" title={tx("{{label}} in the takeoff", { label: tx(cur.label) })}><i><u style={{ width: `${Math.round((100 * done) / all.length)}%` }} /></i><b>{done}/{all.length}</b></span>}
        <button type="button" className="qp-x" onClick={onClose} aria-label={tx("Close")}><Icon name="close" size={16} /></button>
      </div>
      {tabs.length > 0 && (
        <div className="sp-trades" role="tablist" aria-label={tx("Trades")}>
          {tabs.map((t) => <button key={t.trade} type="button" role="tab" className="qp-tab" aria-selected={cur?.trade === t.trade} onClick={() => setTrade(t.trade)}>{tx(t.label)}<i>{t.rows}</i></button>)}
        </div>
      )}
      {others.length > 0 && (
        <label className="sp-more">{tx("Other trades in the set")}
          <select value={others.some((t) => t.trade === cur?.trade) ? cur.trade : ""} onChange={(e) => e.target.value && setTrade(e.target.value)}>
            <option value="">{tx("Choose…")}</option>
            {others.map((t) => <option key={t.trade} value={t.trade}>{tx(t.label)} ({t.rows})</option>)}
          </select>
        </label>
      )}
      <div className="qp-body">
        {data == null ? <div className="qp-empty">{tx("Reading the schedules…")}</div>
          : data.error ? <div className="qp-empty"><b>{tx("Could not read the schedules")}</b><span>{data.error}</span></div>
          : data.enabled === false ? <div className="qp-empty"><b>{tx("Scope comes with the Plan Indexer")}</b><span>{tx("It reads every schedule and table in the set and files them by trade.")}</span></div>
          : data.ready === false ? <div className="qp-empty"><b>{tx("The set is still being read")}</b><span>{tx("Scope fills in when the Plan Indexer finishes.")}</span></div>
          : !cur ? <div className="qp-empty"><b>{tx("No schedules found")}</b><span>{tx("The indexer read {{n}} tables and none of them is a trade's schedule.", { n: data.tables_read || 0 })}</span></div>
          : (
            <div className="qp-list">
              {list.map(({ table, items: its }) => {
                const key = `${cur.trade}:${table.schedule_id}`;
                const closed = shut.has(key);
                return (
                  <section key={key} className="sp-grp">
                    <button type="button" className="sp-grp-h" aria-expanded={!closed} onClick={() => setShut((s) => { const n = new Set(s); n.has(key) ? n.delete(key) : n.add(key); return n; })}>
                      <Icon name={closed ? "chevronRight" : "chevronDown"} size={14} /><b>{table.title}</b>
                      <span className="qp-ref" title={table.also_on?.length ? tx("Also printed on {{list}}", { list: table.also_on.join(", ") }) : undefined}>{table.sheet_number || sheetLabel(table.sheet)}{table.also_on?.length ? ` +${table.also_on.length}` : ""}</span>
                      <span className="sp-n">{its.length}</span>
                    </button>
                    {!closed && its.map((it) => <Item key={it.id} it={it} trade={cur.trade} table={table} taken={tags.has(ntag(it.tag))} marked={marked ? (marked.get(ntag(it.tag)) || { n: 0, pending: 0 }) : null}
                      onPlace={onAddRows && data.add_to_conditions ? (x) => onAddRows({ trade: cur.trade, table, measure: measureFor(cur.trade, ""),
                        rows: [{ id: x.id, key: x.tag, what: x.what, assembly: x.assembly, plans: x.plans }] }) : null}
                      onShow={show} onTakeOff={(tag, measure) => onTakeOff?.({ tag, measure, trade: cur.trade })} onQuestion={onQuestion} />)}
                  </section>
                );
              })}
              {cur.specs?.length > 0 && (
                <section className="sp-grp">
                  <div className="sp-grp-h"><Icon name="spec" size={14} /><b>{tx("Spec sections")}</b><span className="sp-n">{cur.specs.length}</span></div>
                  <div className="sp-spec">{cur.specs.map((s) => <Fragment key={s.section_id}><code>{s.number || "—"}</code><span>{s.title}</span></Fragment>)}</div>
                </section>
              )}
            </div>
          )}
      </div>
      <div className="qp-foot">
        <span className="sp-pi">{tx("Plan Indexer")}</span>
        <span>{tx("{{tables}} from {{sheets}}", { tables: plural(data?.tables_read || 0, "table"), sheets: plural(data?.sheets_read || 0, "sheet") })}</span>
      </div>
    </aside>
  );
}
