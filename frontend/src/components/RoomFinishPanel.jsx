// Room finish schedule review — what the drawing's own room → finish table
// says, read deterministically off the text layer (lib/roomFinishSchedule.js,
// on OpenTakeoff's schedule engine), every value cited to its cell.
//
// Docked beside the sheet, not over it: clicking a room or a difference
// flashes the cell it was read from, so the estimator checks the reading
// against the drawing in one glance. Three views:
//   Rooms     every room the schedule lists: floor · base · walls · ceiling
//   Check     the schedule against the rooms the document parse produced —
//             per room and surface, where they differ (only when a parse ran)
//   Plan      every room DRAWN on this file's plans against the schedule
//             (lib/roomReconcile.js, read in the background): answered by a
//             row, covered by a typical row, answered by NOTHING (look before
//             pricing), and scheduled rooms no page draws
//   Finishes  every finish tag the schedule names, by surface and room count;
//             tick the ones to create as conditions (existing ones are marked)
//
// Props: { result: {key, tables, compare|null, tags, warnings?}, existing: Set<normTag>,
//          onShowCell(bbox), onCreate(rows), onContinue(), onClose }
import React, { useMemo, useState } from "react";
import { Icon } from "../brand/icons.jsx";
import { categoryOfTag, isExistingTag } from "../lib/roomFinishSchedule.js";
import { tx } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

const lbl = { fontFamily: "var(--f-body)", fontSize: 11.5, color: "var(--ink-muted)" };
const tagList = (xs) => (xs && xs.length ? xs.join(" / ") : "—");
// a tag never breaks across lines; a list breaks only between tags
const wrap = { display: "flex", flexWrap: "wrap", columnGap: 5, rowGap: 1, minWidth: 0 };
const Tags = ({ list, empty = "—" }) => (list && list.length
  ? <span style={wrap}>{list.map((t, i) => <span key={i} style={{ whiteSpace: "nowrap" }}>{t}{i < list.length - 1 ? " /" : ""}</span>)}</span>
  : <span style={lbl}>{empty}</span>);
const wallText = (w) => {
  if (w.all) return <Tags list={w.all} />;
  const parts = ["N", "E", "S", "W"].filter((d) => w[d]?.length);
  return parts.length
    ? <span style={wrap}>{parts.map((d) => <span key={d} style={{ whiteSpace: "nowrap" }}><span style={lbl}>{d}</span> {w[d].join("/")}</span>)}</span>
    : <span style={lbl}>—</span>;
};

export default function RoomFinishPanel({ result, existing, onShowCell, onCreate, onContinue, onClose }) {
  const { tables, compare, tags } = result;
  const rooms = useMemo(() => tables.flatMap((t) => t.rooms), [tables]);
  const [view, setView] = useState(compare && compare.differs.length ? "check" : "rooms");
  const creatable = tags.filter((t) => !isExistingTag(existing, t.tag));
  // floor / base finishes start ticked (a flooring takeoff measures them);
  // walls and ceilings are there to opt into, never preselected
  const [picked, setPicked] = useState(() => new Set(creatable.filter((t) => ["floor", "base"].includes(categoryOfTag(t))).map((t) => t.tag)));
  const toggle = (tag) => setPicked((s) => { const n = new Set(s); n.has(tag) ? n.delete(tag) : n.add(tag); return n; });
  const count = creatable.filter((t) => picked.has(t.tag)).length;
  const create = () => onCreate(creatable.filter((t) => picked.has(t.tag)).map((t) => ({
    finish_tag: t.tag, category: categoryOfTag(t), section: "ROOM FINISH SCHEDULE",
    description: tx("{{surfaces2}} — {{rooms}} room{{v1}}", { surfaces2: t.surfaces.join(" / "), rooms: t.rooms, v1: t.rooms === 1 ? "" : "s" }),
    manufacturer: "", style: "", spec_color: "", size: "", suggested: true,
  })), tables);

  const tab = (k, label) => (
    <button key={k} type="button" onClick={() => setView(k)} aria-pressed={view === k}
      style={{ padding: "5px 10px", border: "none", borderBottom: `2px solid ${view === k ? "var(--cobalt)" : "transparent"}`, background: "transparent", color: view === k ? "var(--ink)" : "var(--ink-muted)", fontWeight: view === k ? 700 : 500, fontSize: 12, cursor: "pointer" }}>{label}</button>
  );
  const cellBtn = (bbox, children, title, key) => (
    <button key={key} type="button" onClick={() => bbox && onShowCell(bbox)} disabled={!bbox} title={title}
      style={{ display: "contents", cursor: bbox ? "pointer" : "default" }}>{children}</button>
  );

  return (
    <div data-room-finish role="region" aria-label={tx("Room finish schedule")}
      style={{ position: "absolute", right: 12, top: 12, width: 520, maxHeight: "calc(100% - 96px)", zIndex: 9, display: "flex", flexDirection: "column", background: "var(--paper-bright)", border: "1px solid var(--ink)", boxShadow: "var(--shadow-2)", fontSize: 12.5 }}>
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", padding: "10px 14px", background: "var(--cobalt)", color: "var(--paper-bright)" }}>
        <span style={{ fontWeight: 700 }}><Tx k={"Room finish schedule — <0/> room"} c={[rooms.length]} />{rooms.length === 1 ? "" : "s"}{tables.length > 1 ? " " + tx("in {{length}} tables", { length: tables.length }) : ""}</span>
        <button onClick={onClose} title={tx("Close")} style={{ background: "transparent", border: "none", color: "var(--paper-bright)", cursor: "pointer", display: "inline-flex" }}><Icon name="close" size={14} /></button>
      </div>
      <div style={{ display: "flex", gap: 4, padding: "0 10px", borderBottom: "1px solid var(--ink-faint)" }}>
        {tab("rooms", "Rooms")}
        {compare && tab("check", tx("Check vs parse{{v1}}", { v1: compare.differs.length ? ` · ${compare.differs.length}` : "" }))}
        {tab("plan", tx("Plan{{v1}}", { v1: result.plan && !result.plan.error ? ` · ${result.plan.unmatched.length}` : "" }))}
        {tab("finishes", tx("Finishes · {{length}}", { length: tags.length }))}
      </div>

      <div style={{ overflow: "auto", flex: "1 1 auto", minHeight: 0 }}>
        {view === "rooms" && (result.warnings || []).length > 0 && (
          <div data-rf-warnings style={{ margin: "8px 14px 0", padding: "5px 8px", border: "1px solid var(--ink-faint)", borderLeft: "3px solid var(--c-warning)", ...lbl }}>
            {result.warnings.map((w, i) => <div key={i}>{w}</div>)}
          </div>
        )}
        {view === "rooms" && (
          <div role="table" style={{ display: "grid", gridTemplateColumns: "48px minmax(70px, 1fr) 80px 56px minmax(120px, 1.3fr) 56px", columnGap: 8, paddingRight: 12 }}>
            {["Room", "Name", "Floor", "Base", "Walls", "Ceiling"].map((h) => (
              <span key={h} role="columnheader" style={{ ...lbl, fontWeight: 700, padding: "6px 0 4px", position: "sticky", top: 0, background: "var(--paper-bright)", borderBottom: "1px solid var(--ink-faint)", paddingLeft: h === "Room" ? 14 : 0 }}>{h}</span>
            ))}
            {rooms.map((r, i) => cellBtn(r.cells.number || r.cells.name, (
              <React.Fragment key={i}>
                <span data-rf-room={r.number} style={{ fontFamily: "var(--f-mono)", fontWeight: 600, padding: "4px 0 4px 14px" }}>{r.number || tx("typ.")}</span>
                <span style={{ padding: "4px 0", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{r.name || <span style={lbl}>—</span>}</span>
                <span style={{ fontFamily: "var(--f-mono)", padding: "4px 0" }}><Tags list={r.floor} empty={r.as_written.floor || "—"} /></span>
                <span style={{ fontFamily: "var(--f-mono)", padding: "4px 0" }}><Tags list={r.base} empty={r.as_written.base || "—"} /></span>
                <span style={{ fontFamily: "var(--f-mono)", fontSize: 11.5, padding: "4px 0" }}>{wallText(r.walls)}</span>
                <span style={{ fontFamily: "var(--f-mono)", padding: "4px 0" }}><Tags list={r.ceiling} empty={r.as_written.ceiling || "—"} /></span>
              </React.Fragment>
            ), tx("Show where this row was read"), i))}
          </div>
        )}

        {view === "check" && compare && (
          <div style={{ padding: "8px 14px", display: "flex", flexDirection: "column", gap: 6 }}>
            <div style={lbl}>
              <Tx k={"The schedule against the rooms the document read produced: <0/> surface<1/> agree, <2/> differ."} c={[<b style={{ color: "var(--ink)" }}>{compare.agrees}</b>, compare.agrees === 1 ? "" : "s", <b style={{ color: compare.differs.length ? "var(--c-warning)" : "var(--ink)" }}>{compare.differs.length}</b>]} />
              {compare.schedule_only.length > 0 && <> {compare.schedule_only.length} {" "}<Tx k={"scheduled room<0/> in the parse."} c={[compare.schedule_only.length === 1 ? " " + tx("isn't") : "s aren't"]} /></>}
              {compare.parse_only.length > 0 && <> {compare.parse_only.length} {" "}<Tx k={"parsed room<0/> on this schedule."} c={[compare.parse_only.length === 1 ? " " + tx("isn't") : "s aren't"]} /></>}
            </div>
            {compare.differs.map((d, i) => (
              <button key={i} type="button" data-rf-diff={`${d.room}:${d.surface}`} onClick={() => d.cell && onShowCell(d.cell)}
                style={{ display: "flex", gap: 10, alignItems: "baseline", textAlign: "left", padding: "6px 8px", border: "1px solid var(--ink-faint)", borderLeft: "3px solid var(--c-warning)", background: "transparent", cursor: d.cell ? "pointer" : "default", fontSize: 12.5 }}>
                <span style={{ fontFamily: "var(--f-mono)", fontWeight: 700, minWidth: 44 }}>{d.room}</span>
                <span style={{ ...lbl, minWidth: 36 }}>{d.surface}</span>
                <span><Tx k={"schedule <0/> · parse"} c={[<b style={{ fontFamily: "var(--f-mono)" }}>{tagList(d.schedule)}</b>]} />{" "} <b style={{ fontFamily: "var(--f-mono)" }}>{tagList(d.parse)}</b></span>
              </button>
            ))}
            {!compare.differs.length && <div style={{ padding: "6px 0" }}>{tx("Every compared surface agrees with the document read.")}</div>}
          </div>
        )}

        {view === "plan" && (
          <div data-rf-plan style={{ padding: "8px 14px", display: "flex", flexDirection: "column", gap: 8 }}>
            {!result.plan && <div style={lbl}>{tx("Reading the room labels on this file's plans…")}</div>}
            {result.plan?.error && <div style={lbl}>{tx("Couldn't read this file's plans.")}</div>}
            {result.plan && !result.plan.error && (() => {
              const p = result.plan;
              const row = (x, i, tone, extra) => (
                <button key={`${x.room}-${i}`} type="button" data-rf-plan-room={x.room} onClick={() => x.bbox && onShowCell(x.bbox, x.sheet)}
                  style={{ display: "flex", gap: 10, alignItems: "baseline", textAlign: "left", padding: "5px 8px", border: "1px solid var(--ink-faint)", borderLeft: `3px solid ${tone}`, background: "transparent", cursor: x.bbox ? "pointer" : "default", fontSize: 12.5 }}>
                  <span style={{ fontFamily: "var(--f-mono)", fontWeight: 700, minWidth: 44 }}>{x.room}</span>
                  <span style={{ flex: 1 }}>{x.name || <span style={lbl}>{tx("no name drawn")}</span>}</span>
                  {extra}
                </button>
              );
              return (<>
                <div style={lbl}>
                  <Tx k={"On this file's plans: <0/> room<1/> answered by a schedule row, <2/> covered by a typical row, <3/> answered by nothing; <4/> scheduled room<5/> not drawn here."} c={[<b style={{ color: "var(--ink)" }}>{p.resolved.length}</b>, p.resolved.length === 1 ? "" : "s", <b style={{ color: "var(--ink)" }}>{p.typical.length}</b>, <b style={{ color: p.unmatched.length ? "var(--c-warning)" : "var(--ink)" }}>{p.unmatched.length}</b>, <b style={{ color: "var(--ink)" }}>{p.not_drawn.length}</b>, p.not_drawn.length === 1 ? "" : "s"]} />
                </div>
                {p.partial && (
                  <div data-rf-partial style={{ ...lbl, display: "flex", gap: 10, alignItems: "center", padding: "5px 8px", border: "1px solid var(--ink-faint)", borderLeft: "3px solid var(--c-warning)" }}>
                    <span style={{ flex: 1 }}><Tx k={"Read <0/> of <1/> sheets — the rest are unread, so \"not drawn\" is not reported yet."} c={[p.partial.read, p.partial.total]} /></span>
                    {onContinue && <button type="button" disabled={result.reading} onClick={onContinue} style={{ padding: "4px 10px", border: "1px solid var(--ink)", background: "transparent", color: "var(--ink)", cursor: result.reading ? "default" : "pointer", fontSize: 12, fontWeight: 700 }}>{result.reading ? tx("Reading…") : tx("Continue")}</button>}
                  </div>
                )}
                {p.unmatched.length > 0 && <div style={{ ...lbl, fontWeight: 700 }}>{tx("ON THE PLAN, NO SCHEDULE ROW — LOOK BEFORE PRICING")}</div>}
                {p.unmatched.map((x, i) => row(x, i, "var(--c-warning)", <span style={lbl}>{x.name ? tx("room the schedule omits?") : tx("keynote / detail number?")}</span>))}
                {p.typical.length > 0 && <div style={{ ...lbl, fontWeight: 700 }}>{tx("COVERED BY A TYPICAL ROW")}</div>}
                {p.typical.map((x, i) => row(x, i, "var(--cobalt)", <span style={lbl}>{x.typical_row}</span>))}
                {p.resolved.length > 0 && <div style={{ ...lbl, fontWeight: 700 }}>{tx("ANSWERED BY THE SCHEDULE")}</div>}
                {p.resolved.map((x, i) => row(x, i, "var(--c-positive)", <span style={{ fontFamily: "var(--f-mono)", fontSize: 11.5 }}>{x.finishes.filter((f) => /FLOOR|BASE/.test(f.surface)).map((f) => f.code).join(" · ")}</span>))}
                {p.not_drawn.length > 0 && <div style={{ ...lbl, fontWeight: 700 }}>{tx("SCHEDULED, NOT DRAWN ON THIS FILE")}</div>}
                {p.not_drawn.length > 0 && <div style={{ fontFamily: "var(--f-mono)", fontSize: 12 }}>{p.not_drawn.map((x) => x.room).join(" · ")}</div>}
              </>);
            })()}
          </div>
        )}

        {view === "finishes" && (
          <div style={{ padding: "4px 0" }}>
            {tags.map((t) => {
              const has = isExistingTag(existing, t.tag);
              return (
                <label key={t.tag} data-rf-tag={t.tag} style={{ display: "flex", alignItems: "center", gap: 10, padding: "5px 14px", cursor: has ? "default" : "pointer", opacity: has ? 0.55 : 1 }}>
                  <input type="checkbox" checked={!has && picked.has(t.tag)} disabled={has} onChange={() => toggle(t.tag)} />
                  <span style={{ fontFamily: "var(--f-mono)", fontWeight: 600, minWidth: 64 }}>{t.tag}</span>
                  <span style={{ flex: 1 }}>{t.surfaces.join(" / ")}</span>
                  <span style={lbl}>{has ? tx("already a condition") : `${t.rooms} room${t.rooms === 1 ? "" : "s"}`}</span>
                </label>
              );
            })}
          </div>
        )}
      </div>

      <div style={{ display: "flex", alignItems: "center", justifyContent: "flex-end", gap: 10, padding: "10px 14px", borderTop: "1px solid var(--ink-faint)" }}>
        <span style={{ ...lbl, flex: 1 }}>{tx("Read from the sheet's text — no AI read.")}</span>
        <button onClick={onClose} style={{ padding: "7px 12px", border: "1px solid var(--ink-faint)", background: "transparent", color: "var(--ink)", cursor: "pointer", fontSize: 12 }}>{tx("Close")}</button>
        <button onClick={create} disabled={!rooms.length} data-rf-create
          style={{ padding: "8px 16px", border: "none", background: rooms.length ? "var(--ink)" : "var(--ink-faint)", color: "var(--paper-bright)", cursor: rooms.length ? "pointer" : "default", fontWeight: 700, fontFamily: "var(--f-body)", fontSize: 11 }}>
          {count ? tx("Create {{countN}} condition{{v1}} and use rooms", { countN: count, v1: count === 1 ? "" : "s" }) : tx("Use rooms from schedule")}
        </button>
      </div>
    </div>
  );
}
