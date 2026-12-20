// The indexing screen over a set just dropped on the canvas (owner's mock, "Reading the set"): the sheets of the set
// listed on the left as they are read, the dark card in the middle, and the real sheet behind it on the canvas, page
// after page, a scan running down it and what the Plan Indexer read popping up in the app's schedule yellow as the scan
// passes (components/DecisionFocus.jsx, kind "Index"; the walk itself is lib/indexWalk.js and TakeoffCanvas).
//
// While the Plan Indexer reads, the pages go by under the scan with nothing boxed and the card names its step. As it
// returns sheets during the read (each page's table boxes as they come back, or an early result), the walk steps onto
// them: each page is scanned once, its tables come up boxed and its row turns read. The screen closes when the read ends.
// A sheet is never shown as read before the indexer returned it.
import React from "react";
import { tx } from "../i18n/index.js";
import { PriceDropOffer } from "./PlanIndexProgress.jsx";
import { walkPhase } from "../lib/indexWalk.js";

export const STAGE_LIST_W = 300;   // the sheet list on the left; the canvas fits each sheet to the right of it
export const STAGE_CARD_H = 150;   // the card's band at the top; the sheet fits below it
export const SCAN_MS = 2400;       // one pass of the scan down a page

const KIND_WORDS = { schedule: ["schedule", "schedules"] };

// What the indexer read across the set, in words: "sheet numbers on 36 · scales on 30 · 51 schedules · 11 legends"
function setTotals(spots) {
  const n = { sheet_no: 0, scale: 0, schedule: 0, legend: 0, callout: 0, room: 0 };
  for (const s of spots) {
    const kinds = s.read || [];   // what the indexer's final pages read, never the drawn live boxes (lib/indexWalk.js)
    if (kinds.includes("sheet_no")) n.sheet_no += 1;
    if (kinds.includes("scale")) n.scale += 1;
    for (const k of kinds) if (k in KIND_WORDS) n[k] += 1;
  }
  const parts = [];
  if (n.sheet_no) parts.push(tx("sheet numbers on {{n}}", { n: n.sheet_no }));
  if (n.scale) parts.push(tx("printed scales on {{n}}", { n: n.scale }));
  for (const [k, [one, many]] of Object.entries(KIND_WORDS)) if (n[k]) parts.push(`${n[k]} ${tx(n[k] === 1 ? one : many)}`);
  return parts.join(" · ");
}

function Dot({ state }) {
  return <span className={`ix-dot ix-dot-${state}`} aria-hidden="true" />;
}

export default function IndexingStage({ focus, rowOf, overall, onJump, onClose, sheetShown = true, priceOffer = false }) {
  if (focus?.kind !== "Index") return null;
  const n = focus.spots.length;
  const cur = focus.spots[focus.i];
  const stepping = walkPhase(focus) === "stepping";   // on a sheet the indexer returned: its tables are boxed
  const seen = new Set(focus.seen || []);
  // a row is read once the indexer has returned it and the walk has stepped through it; the sheet the walk is on is "now"
  const rowState = (k) => (k === focus.i ? "now" : seen.has(focus.spots[k].sheet_id) && !focus.spots[k].reading ? "read" : "todo");
  const readCount = focus.spots.filter((s) => seen.has(s.sheet_id) && !s.reading).length;
  const pct = stepping || readCount ? Math.max(4, Math.round(((readCount + (stepping ? 1 : 0)) / n) * 100))
    : Math.max(4, Math.min(96, overall || 0));
  // the sheet the walk is on, named the way its row reads once the indexer returned it (printed number, title)
  const curRow = stepping ? (rowOf(cur?.sheet_id) || {}) : {};
  const curName = [curRow.no, curRow.title].filter(Boolean).join(" · ") || cur?.label;
  const totals = setTotals(focus.spots.filter((s) => seen.has(s.sheet_id) && !s.reading));
  return (
    <>
      {/* The walk steps to the sheet the read has reached; that sheet takes a moment to draw, and its own scan
          (DecisionFocus.jsx) only starts once it has. Meanwhile the scan keeps running here, so the reading screen never
          blinks off mid-read (live 2026-12-11: gone for a second at "drawings 5/11", while the next sheet drew). */}
      {!sheetShown && (
        <div className="ix-wait" data-index-walk="reading" aria-hidden="true">
          <div className="ix-scan ix-scan-loop" style={{ "--ix-h": "100vh", animationDuration: `${SCAN_MS}ms` }} />
        </div>
      )}
      <aside className="ix-list" data-indexing-list data-guide-yield="" aria-label={tx("Sheets being read")}
        onPointerDown={(e) => e.stopPropagation()} onWheel={(e) => e.stopPropagation()}>
        <div className="ix-list-head">
          <b>{focus.reading && !stepping && !readCount ? (n === 1 ? tx("Reading 1 sheet") : tx("Reading {{n}} sheets", { n }))
            : n === 1 ? tx("{{r}} of 1 sheet read", { r: readCount }) : tx("{{r}} of {{n}} sheets read", { r: readCount, n })}</b>
          <span>{tx("titles · scales · schedules")}</span>
        </div>
        <ol className="ix-list-rows">
          {focus.spots.map((s, k) => {
            const st = rowState(k);
            const row = rowOf(s.sheet_id) || {};
            const shown = !s.reading && (st === "read" || st === "now");   // only what the indexer returned
            const scale = shown ? (row.scale || "") : "";
            return (
              <li key={s.sheet_id}>
                <button type="button" data-state={st} aria-current={k === focus.i ? "true" : undefined} onClick={() => onJump(k)}
                  title={st === "read" ? s.ref : undefined}>
                  <span className="ix-no">{shown ? (row.no || `p.${k + 1}`) : `p.${k + 1}`}</span>
                  {shown
                    ? <span className="ix-title">{row.title || ""}</span>
                    : <span className="ix-skel" style={{ width: `${38 + ((k * 37) % 45)}%` }} />}
                  <span className="ix-scale">{scale}</span>
                  <Dot state={st} />
                </button>
              </li>
            );
          })}
        </ol>
      </aside>
      <div className="ix-card" role="status" aria-live="polite" data-indexing-card={stepping ? "read" : "reading"}
        onPointerDown={(e) => e.stopPropagation()}>
        <h3>
          {stepping
            ? <>{tx("Plan Indexer · sheet {{i}} of {{n}}", { i: focus.i + 1, n })} · <span className="ix-acc">{curName}</span></>
            : <>{tx("Plan Indexer · reading {{n}} sheets", { n })} · <span className="ix-acc">{focus.step || tx("Reading sheets")}</span></>}
        </h3>
        <p>
          {stepping ? cur?.ref
            : tx("Sheet numbers and titles from the title blocks · printed scales · schedules. Each page's tables are boxed here once it is read.")}
        </p>
        <div className="ix-prog"><i style={{ width: `${pct}%` }} /></div>
        <div className="ix-foot">
          <span>{totals || tx("You can start measuring now.")}</span>
          <span className="ix-acts">
            {/* the wait is the time to bring the prices in (lib/priceDropOffer.js): only while the set is read */}
            <PriceDropOffer show={priceOffer && focus.reading} />
            <button type="button" onClick={onClose} title={tx("Close the reading view")}>✕</button>
          </span>
        </div>
      </div>
    </>
  );
}
