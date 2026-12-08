import { askEstimatingAssistant } from '../../lib/estimatingWorkspace.js';
import { DraftSelect } from "./DraftField.jsx";
import RowPresence from "./RowPresence.jsx";
import { FLOORING_TYPES, SCOPE_COLOR, SCOPE_LABEL, SectionTitle } from "./shared.jsx";
import { LABOR_CLASSES } from "../../lib/laborClasses.js";
import ProvenancePopover from "../../components/ProvenancePopover.jsx";
import ScheduleTable, { useScheduleTable } from "../../components/ScheduleTable.jsx";
import { scopeBasisLine, scopeQuantity, scopeQuantityCell, scopeRooms, scopeStatusKey, sourceFileLine, sourceSheetLabel } from "../../lib/projectNav.js";
import usePlanSheets from "../../hooks/usePlanSheets.js";
import { conditionTypeList } from "../../lib/conditionTypes.js";
import { groupScopeByTrade } from "../../lib/projectPackages.js";
import { scopeCiteHref, scopeCiteLabel } from "../../lib/docSources.js";
import { api } from "../../api.js";
import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { tx, appLocale } from "../../i18n/index.js";

// The row's citation, as the set names the sheet ("A121 · Roof plan", from the plan-set index; "file.pdf p.17" only
// when the index has not named that page). When it names one planset it is a link: the click asks /provenance where
// the tag is defined on that page and opens the canvas framed on it (lib/docSources.js scopeCiteHref); nothing located
// still opens the cited page. A modified click (new tab) opens the page as cited.
function ScopeCite({ projectId, si, sheets }) {
  const nav = useNavigate();
  const [busy, setBusy] = useState(false);
  const text = sourceSheetLabel(si, sheets);
  const file = sourceFileLine(si);
  const href = scopeCiteHref(projectId, si);
  const style = { fontFamily: "var(--f-body)", fontSize: 13, fontWeight: 500, color: "var(--ink-muted)" };
  if (!href) return <span style={style} title={file ? tx("Read from {{file}}", { file }) : tx("Where this was read")}>{text}</span>;
  const open = async (e) => {
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    let loc = null;
    try { loc = (await api.provenance(projectId, { scope_item: si.id }))?.location || null; } catch { /* the cited page still opens */ }
    setBusy(false);
    nav(scopeCiteHref(projectId, si, loc));
  };
  return (
    <Link to={href} onClick={open} className="ot-link" data-scope-cite={si.id} aria-label={scopeCiteLabel(si)} aria-busy={busy || undefined}
      title={tx("Open {{text}}{{v1}} on the takeoff canvas, boxed where the tag is defined", { text, v1: file && file !== text ? ` (${file})` : "" })} style={{ ...style, color: "var(--cobalt)", cursor: busy ? "progress" : "pointer" }}>
      {text}
    </Link>
  );
}

const GRID = "30px 1.1fr 1fr 0.9fr 0.45fr 0.7fr 0.6fr";
const ntag = (s) => (s || "").toUpperCase().replace(/[\s\-._]+/g, "");
const CHECK = {
  nothing_measured: [tx("Nothing measured"), tx("The documents name this finish and nothing on the canvas measures it yet")],
  not_in_documents: [tx("Not in the documents"), tx("Measured on the canvas, but no document this scope was read from names this tag — check the spelling, or that it belongs in the bid")],
};

export default function ScopeTab({ dupGroups, editScope, flooringOn, id, mergeScopeDupes, merging, model, packages, removedOpen, scopeOpen, setRemovedOpen, setScopeOpen, planIndex, onBringIn, bringing }) {
  // ONE list: the scope items, each joined (read-only, by tag) to the cross-reference —
  // its schedule detail, its canvas conditions and the document check. The schedule
  // card below lists only what this list does not already show.
  const [typing, setTyping] = useState(() => new Set());   // rows whose floor-type picker the person opened
  const st = useScheduleTable(id, `${model.finish_schedule?.length}|${model.scope_items?.length}|${model.rooms?.length}`);
  const xByTag = new Map((st.data?.tags || []).map((t) => [ntag(t.tag), t]));
  const scopeTags = new Set(model.scope_items.map((si) => ntag(si.finish_tag)));
  // the sheet names and the schedule count come from the plan-set index — the same source Documents shows
  const sheets = usePlanSheets(id, planIndex?.state === "ready" ? `ready:${planIndex?.pages_total || 0}` : "reading");
  const schedules = planIndex?.state === "ready" ? planIndex?.graph?.tables : null;
  const basisLine = scopeBasisLine(st.data?.basis, { sheets, schedules });
  return (
    <div data-tour="scope-schedule">
      {/* Duplicate scope items — the same finish recorded twice under
          drifted labels. Shown only when a project actually has them,
          with the merge previewed before anything is combined. */}
      {dupGroups.length > 0 && (
        <div className="ot-card" style={{ marginBottom: 20, borderColor: "color-mix(in srgb, var(--c-warning) 45%, transparent)" }}>
          <div style={{ padding: "14px 16px 0", fontWeight: 600, fontSize: 14, color: "var(--ink)" }}>
            {tx("Duplicate scope items ·")}{" "}{dupGroups.length}
          </div>
          <div style={{ padding: "4px 16px 10px", fontSize: 13, color: "var(--ink-muted)", lineHeight: 1.5 }}>
            {tx("These name the same finish under different labels — the takeoff used to split across them. Merging keeps one row and moves any quantity the other carries onto it (nothing is added together; it's one finish counted twice).")}
          </div>
          {dupGroups.map((g) => (
            <div key={g.key} style={{ display: "flex", alignItems: "center", gap: 12, padding: "10px 14px", borderTop: "1px solid var(--ink-faint)" }}>
              <div style={{ flex: 1, display: "flex", flexDirection: "column", gap: 3 }}>
                {g.items.map((it) => (
                  <div key={it.id} style={{ display: "flex", alignItems: "baseline", gap: 8, fontSize: 12.5, opacity: it.keep ? 1 : 0.6 }}>
                    <b style={{ fontFamily: "var(--f-mono)", fontSize: 12, minWidth: 74 }}>{it.finish_tag}</b>
                    <span style={{ fontFamily: "var(--f-mono)", fontSize: 13, color: "var(--ink-muted)", fontVariantNumeric: "tabular-nums", minWidth: 80 }}>
                      {it.area_sf ? `${it.area_sf.toLocaleString(appLocale())} SF` : "—"}
                    </span>
                    <span style={{ fontFamily: "var(--f-mono)", fontSize: 12, color: "var(--ink-muted)" }}>{it.source}</span>
                    {it.keep && <span className="ot-badge no-dot is-info">{tx("Keep")}</span>}
                  </div>
                ))}
              </div>
              <button onClick={() => mergeScopeDupes(g)} disabled={merging === g.key}
                title={tx("Merge into {{finish_tag}} — canvas conditions pointing at the other row are re-linked so the next Send to Scope lands here", { finish_tag: g.items.find((x) => x.keep)?.finish_tag })}
                className="ot-btn ot-btn-sm">
                {merging === g.key ? tx("Merging…") : tx("Merge")}
              </button>
            </div>
          ))}
        </div>
      )}
      {(() => {
        // Removal CLEARS THE SCREEN (less clutter on the screen).
        // excluded=true already zeroes every dollar path (takeoff, bid sheet,
        // proposal, readiness) — this split just stops rendering the corpses:
        // removed rows live behind one muted "N removed" reveal, restore is one
        // click, nothing is deleted. Removing a PARSED item never touches a
        // canvas condition (the estimator's own tracing has its own remove).
        const activeScope = model.scope_items.filter((si) => !si.excluded);
        const removedScope = model.scope_items.filter((si) => si.excluded);
        const scopeRow = (si, i, arr) => {
          const x = xByTag.get(ntag(si.finish_tag));
          const qty = scopeQuantity(si, model.units_system);
          const rooms = scopeRooms(si, x);
          const cell = scopeQuantityCell(si, x);
          const drawn = cell.drawn;
          const check = !si.excluded && CHECK[x?.check];
          const status = scopeStatusKey(si, x);   // agrees with the check: no "On plans" for a canvas-only tag
          const openKey = `si:${si.id}`;
          const isOpen = st.open.has(openKey);
          const toggle = () => st.setOpen((s) => { const n = new Set(s); n.has(openKey) ? n.delete(openKey) : n.add(openKey); return n; });
          return (
          <div key={si.id} style={{ borderBottom: i === arr.length - 1 ? "none" : "1px solid var(--ink-faint)" }}>
          <div data-activity-kind="scope_item" data-activity-id={si.id} className="row" style={{ display: "grid", gridTemplateColumns: GRID, gap: 10, padding: "10px 14px", alignItems: "center", opacity: si.excluded ? 0.45 : si.reviewed ? 0.6 : 1 }}>
            <input type="checkbox" checked={!!si.reviewed} onChange={() => editScope(si.id, { reviewed: !si.reviewed })} style={{ accentColor: "var(--cobalt)", width: 15, height: 15 }} title={tx("Mark reviewed")} aria-label={tx("Mark {{finish_tag}} reviewed", { finish_tag: si.finish_tag })} />
            <span style={{ display: "flex", flexDirection: "column", minWidth: 0 }}>
              <span style={{ display: "flex", alignItems: "center", gap: 2, flexWrap: "wrap" }}>
                {x ? (
                  <button type="button" onClick={toggle} aria-expanded={isOpen} aria-label={tx("{{v1}} details for {{finish_tag}}", { v1: isOpen ? tx("Hide") : tx("Show"), finish_tag: si.finish_tag })}
                    style={{ border: "none", background: "transparent", padding: "0 4px 0 0", cursor: "pointer", color: "var(--ink-muted)", fontSize: 13 }}>{isOpen ? "▾" : "▸"}</button>
                ) : null}
                <span style={{ fontFamily: "var(--f-mono)", fontSize: 12, fontWeight: 600, color: "var(--cobalt)", textDecoration: si.excluded ? "line-through" : "none" }}>{si.finish_tag}</span>
                <ProvenancePopover projectId={id} scopeItemId={si.id} />
                <button type="button" className="ot-btn ot-btn-sm" aria-label={tx("Find requirements for {{finish_tag}}", { finish_tag: si.finish_tag })} onClick={() => askEstimatingAssistant(`Find the drawing and specification requirements behind scope item ${si.id}. Read its current saved record and actual sources. Cite exact requirements, exceptions and unchecked coverage. Do not change scope.`, { record_kind: 'scope_item', record_id: si.id })}>{tx("Ask AI")}</button>
                <RowPresence kind="scope_item" id={si.id} />
                {check && <span className="ot-badge no-dot is-warning" data-scope-check={x.check} title={check[1]} style={{ marginLeft: 6 }}>{check[0]}</span>}
                {x?.schedule?.needs_review && <button type="button" className="ot-badge no-dot is-warning" onClick={toggle} title={tx("The schedule row behind this tag is flagged for review — open its details")} style={{ marginLeft: 6, cursor: "pointer" }}>{tx("Needs review")}</button>}
              </span>
              {(si.source_sheet || si.source_file) && <span><ScopeCite projectId={id} si={si} sheets={sheets} /></span>}
            </span>
            {/* a trade item (paint, roofing, ceilings…) is that trade, measured its own way: no floor-finish type to choose */}
            {si.trade && si.trade !== "flooring" ? <span data-scope-trade style={{ fontSize: "var(--fs-s)", color: "var(--ink-muted)", textTransform: "capitalize" }}>{si.trade}</span> : !flooringOn || (!typing.has(si.id) && ["unknown", "other", ""].includes(si.flooring_type || "")) ? (
              // a floor-finish type is offered only for a floor finish: an item the reading could not type (a window tag, an
              // electrical mark) is not given a 50-option flooring list (audit 3.2 #9)
              <span data-scope-trade className="pw-faint">{flooringOn ? <button type="button" className="ot-link pw-small" onClick={() => setTyping((s) => new Set(s).add(si.id))} aria-label={tx("Set a floor finish type for {{finish_tag}}", { finish_tag: si.finish_tag })}>{tx("Not typed · set floor type")}</button> : "—"}</span>
            ) : (
            <DraftSelect field="flooring_type" aria-label={tx("Floor finish type for {{finish_tag}}", { finish_tag: si.finish_tag })} value={`${si.flooring_type}|${si.labor_class || ""}`} onChange={(e) => { const [ft, lc] = e.target.value.split("|"); editScope(si.id, { flooring_type: ft, labor_class: lc }); }} title={tx("finish type + labor subgroup — each subgroup prices its own labor line")} style={{ fontFamily: "var(--f-body)", fontSize: 12, padding: "3px 4px", border: "1px solid var(--ink-faint)", background: "var(--paper-bright)", color: (si.flooring_type === "other" || si.flooring_type === "unknown") ? "var(--c-warning)" : "var(--ink)", maxWidth: "100%" }}>
              {conditionTypeList(flooringOn, FLOORING_TYPES, si.flooring_type).map((t) => LABOR_CLASSES[t]
                ? (
                  <optgroup key={t} label={t.replace(/_/g, " ")}>
                    {LABOR_CLASSES[t].map(([lc, lbl]) => <option key={lc} value={`${t}|${lc}`}>{lbl}</option>)}
                  </optgroup>
                )
                : <option key={t} value={`${t}|`}>{t.replace(/_/g, " ")}</option>)}
            </DraftSelect>
            )}
            <span data-scope-qty style={{ fontFamily: "var(--f-mono)", fontSize: 13, color: qty ? "var(--ink)" : "var(--ink-muted)" }}
              title={drawn ? tx("Measured on the canvas; its quantity is not in the estimate yet") : qty ? tx("This item's committed measure — what the estimate prices") : tx("Nothing measured yet")}>
              {cell.text}
              {cell.bringIn && onBringIn && !si.excluded && (
                <button type="button" className="ot-btn ot-btn-sm" data-scope-bring-in disabled={bringing} style={{ marginLeft: 8 }}
                  onClick={() => onBringIn({ force: true, tags: [si.finish_tag] })} aria-label={tx("Bring {{finish_tag}} into the estimate", { finish_tag: si.finish_tag })}>
                  {bringing ? tx("Bringing in…") : tx("Bring in")}</button>
              )}
            </span>
            <span data-scope-rooms style={{ fontFamily: "var(--f-mono)", fontSize: 13, color: rooms.n ? "var(--ink)" : "var(--ink-muted)" }}
              title={rooms.from === "canvas" ? tx("rooms this item covers on the canvas") : rooms.from === "documents" ? tx("rooms the documents place it in") : tx("no rooms yet")}>{rooms.n}</span>
            <span data-scope-status={status} style={{ display: "flex", alignItems: "center", gap: 6, fontFamily: "var(--f-mono)", fontSize: 13, fontWeight: 600, color: SCOPE_COLOR[status] }}
              title={status === "canvas_only" ? tx("Measured on the canvas; no document this scope was read from names this tag") : undefined}>
              <span className="status-dot" style={{ background: SCOPE_COLOR[status] }} /> {SCOPE_LABEL[status] || status}
            </span>
            {si.excluded ? (
              <button type="button" className="ot-btn ot-btn-sm" onClick={() => editScope(si.id, { excluded: false, exclude_reason: "" })} title={si.exclude_reason || tx("removed from the bid — click to put back")} style={{ justifySelf: "start" }}>{tx("Restore")}</button>
            ) : (
              <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost" onClick={() => editScope(si.id, { excluded: true, exclude_reason: "removed — not in this bid" })} title={tx("Remove from the bid and clear it from this list (reversible below; the canvas conditions you drew are untouched)")} style={{ justifySelf: "start" }}>{tx("Remove")}</button>
            )}
          </div>
          {isOpen && x && st.detail(x, si.excluded || x.status === "other_trade")}
          </div>
          );
        };
        return (<>
      <p className="pw-lead">{tx("What the documents call for, by trade. Tick each item reviewed as you check it against the drawings; a trade not in this bid shows under By others. What you bid comes from the measurements you keep on the canvas.")}</p>
      {basisLine && <p className="ot-section-help" data-scope-basis={st.data?.basis?.kind} style={{ marginTop: -4, color: "var(--ink-soft)" }}>{basisLine}</p>}
      <div style={{ display: scopeOpen ? "block" : "none", border: "1px solid var(--ink-faint)", background: "var(--paper-cream)", borderRadius: 12 }}>
        <div className="ot-legacy-thead" style={{ display: "grid", gridTemplateColumns: GRID, gap: 10, padding: "10px 14px", borderBottom: "1px solid var(--ink-faint)", fontSize: 12, color: "var(--ink-muted)", fontWeight: 500 }}>
          <span title={tx("Reviewed")}>✓</span><span>{tx("Tag")}</span><span>{tx("Type")}</span><span title={tx("the scope item's committed measure")}>{tx("Quantity")}</span><span>{tx("Rooms")}</span><span>{tx("Status")}</span><span title={tx("Include in the bid, or remove it")}>{tx("In bid")}</span>
        </div>
        {groupScopeByTrade(activeScope, packages).map((g) => (
          <div key={g.key} data-scope-trade={g.key}>
            <div className={`ot-scope-group${g.inBid ? "" : " is-out"}`} style={{ padding: "0 14px" }}>{tx(g.label)} · {g.items.length}</div>
            {g.items.map((si, i) => scopeRow(si, i, g.items))}
          </div>
        ))}
        {activeScope.length === 0 && (
          <div style={{ padding: 14, fontFamily: "var(--f-body)", fontSize: 12.5, color: "var(--ink-muted)" }}>
            {tx("Nothing from the document reading is in the bid")}{removedScope.length ? " " + tx("— everything was removed (see below)") : ""}.
          </div>
        )}
      </div>
      {scopeOpen && removedScope.length > 0 && (
        <div style={{ marginTop: 6 }}>
          <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost" aria-expanded={removedOpen} onClick={() => setRemovedOpen((v) => !v)}>
            {removedOpen ? tx("Hide") : tx("Show")} {removedScope.length}{" "}{tx("removed")}
          </button>
          {removedOpen && (
            <div style={{ border: "1px solid var(--ink-faint)", background: "var(--paper-cream)", borderRadius: 12, marginTop: 6, opacity: 0.85 }}>
              {removedScope.map((si, i) => scopeRow(si, i, removedScope))}
            </div>
          )}
        </div>
      )}
        </>);
      })()}
      {/* Finish Schedule merged into Scope — all finishes are scope, each tag shown once. A Flooring suite section: a
          project that did not pick flooring has no finish schedule here (its schedules are on the canvas). */}
      {flooringOn && <div style={{ marginTop: 28 }}>
        <ScheduleTable st={st} scopeTags={scopeTags} />
      </div>}
    </div>
  );
}
