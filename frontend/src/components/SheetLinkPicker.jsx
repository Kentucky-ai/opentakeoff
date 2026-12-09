// SheetLinkPicker — pair each page of an addendum with the earlier sheet it replaces, by hand, in two columns with
// page thumbnails (free: no account, no Plan Indexer). Left: this addendum's pages. Right: the earlier sheets. Pick a
// page, then the sheet it replaces; or mark the page a new sheet. A page with no pick leaves its earlier sheet unchanged.
// With the Plan Indexer, Auto-match pre-fills these links and the person still reviews them (AddendaPanel).
import { useEffect, useMemo, useState } from "react";
import { authedFetch } from "../authToken.js";
import { parseSheetKey } from "../lib/sheets.js";
import { filterTargets, nextUndecided, needsDecision, pageHint, pickerSummary, targetsFor } from "../lib/sheetLinkPicker.js";
import "../styles/sheetLinkPicker.css";
import { tx } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

const TARGETS_SHOWN = 24;

function Thumb({ projectId, sheetId, width = 220 }) {
  const { file, page } = parseSheetKey(sheetId || "");
  const [src, setSrc] = useState(null);
  useEffect(() => {
    setSrc(null);
    if (!projectId || !file || !/\.pdf$/i.test(file)) return undefined;
    let url = null, live = true;
    authedFetch(`/api/projects/${encodeURIComponent(projectId)}/canvas/thumb/${encodeURIComponent(file)}?page=${Math.max(1, Number(page) || 1)}&w=${width}`)
      .then(async (r) => {
        if (!live || !r.ok || !(r.headers.get("content-type") || "").startsWith("image/")) return;
        url = URL.createObjectURL(await r.blob());
        if (live) setSrc(url);
      }).catch(() => {});
    return () => { live = false; if (url) URL.revokeObjectURL(url); };
  }, [projectId, file, page, width]);
  return <span className="slp-thumb">{src ? <img src={src} alt="" /> : <svg viewBox="0 0 48 36" aria-hidden="true" focusable="false"><rect x="3" y="3" width="42" height="30" /><rect x="31" y="25" width="14" height="8" /></svg>}</span>;
}

export default function SheetLinkPicker({ projectId, rec, labelOf, busy, onLink, onOpenSheets, onCompare, readOnly = false }) {
  const rows = useMemo(() => (rec.pages || []).filter((p) => p.status !== "document"), [rec.pages]);
  const [selected, setSelected] = useState(() => (rows.find(needsDecision) || rows[0] || {}).sheet_id || "");
  const [query, setQuery] = useState("");
  const [more, setMore] = useState(false);
  useEffect(() => { if (selected && !rows.some((r) => r.sheet_id === selected)) setSelected((rows.find(needsDecision) || rows[0] || {}).sheet_id || ""); }, [rows, selected]);
  const page = rows.find((r) => r.sheet_id === selected) || null;
  const targets = useMemo(() => filterTargets(targetsFor(rows, rec.link_targets, page), query), [rows, rec.link_targets, page, query]);
  const shown = more || query ? targets : targets.slice(0, TARGETS_SHOWN);
  const target = (id) => (rec.link_targets || []).find((t) => t.sheet_id === id);
  const name = (id) => { const t = target(id); return `${t?.sheet_no ? `${t.sheet_no} · ` : ""}${labelOf(id)}`; };

  const decide = async (p, body) => {
    const r = await onLink({ sheet_id: p.sheet_id, ...body });
    if (r) {   // on to the next page still waiting
      const after = (r.addenda || []).find((a) => a.id === rec.id)?.pages || [];
      const next = nextUndecided(after.filter((q) => q.status !== "document"), p.sheet_id);
      if (next) setSelected(next.sheet_id);
    }
  };

  if (!rows.length) return null;
  return (
    <section className="slp" data-sheet-picker aria-label={tx("Pair {{label}}'s pages with the sheets they replace", { label: rec.label })}>
      <div className="slp-head">
        <strong>{tx("Pair the pages")}</strong>
        <span className="slp-sum" data-picker-summary>{pickerSummary(rows)}</span>
        <span className="slp-help">{tx("Pick a page, then the earlier sheet it replaces. A sheet no page replaces is unchanged.")}</span>
      </div>
      <div className="slp-cols">
        <div className="slp-col" role="list" aria-label={tx("This addendum's pages")}>
          <h4>{tx("This addendum")}</h4>
          {rows.map((p) => (
            <div key={p.sheet_id} role="listitem" className={`slp-card${p.sheet_id === selected ? " is-selected" : ""}`} data-status={p.status} data-page={p.sheet_id}>
              <button type="button" className="slp-pick" aria-pressed={p.sheet_id === selected} onClick={() => setSelected(p.sheet_id)}>
                <Thumb projectId={projectId} sheetId={p.sheet_id} />
                <span className="slp-meta">
                  <span className="slp-name">{p.sheet_no ? `${p.sheet_no} · ` : ""}{labelOf(p.sheet_id)}</span>
                  {p.title && <span className="slp-sub">{p.title}</span>}
                  <span className="slp-state">{p.status === "linked" && p.revises ? <>{tx("Replaces")}{" "}<b>{name(p.revises)}</b>{p.match?.confirmed ? " ✓" : " " + tx("· check it")}{p.voided ? " " + tx("· voids it: its takeoff stops counting") : ""}</>
                    : p.status === "suggested" && p.candidates?.[0] ? <>{pageHint(p)}:{" "}<b>{name(p.candidates[0].sheet_id)}</b></> : pageHint(p)}</span>
                </span>
              </button>
              <span className="slp-acts">
                <button type="button" className="ot-btn ot-btn-sm" onClick={() => onOpenSheets?.([p.sheet_id], false)} title={tx("Open this addendum page")}>{tx("View")}</button>
                {!readOnly && p.status === "suggested" && p.candidates?.[0] && <button type="button" className="ot-btn ot-btn-sm" disabled={!!busy} data-confirm-suggested
                  onClick={() => decide(p, { confirm: true })} title={tx("Both pages print the same sheet number: pair them")}>{tx("Confirm")}</button>}
                {!readOnly && p.status === "linked" && !p.match?.confirmed && <button type="button" className="ot-btn ot-btn-sm" disabled={!!busy}
                  onClick={() => decide(p, { confirm: true })} title={tx("This pairing was matched for you: confirm it once you have checked it")}>{tx("Confirm")}</button>}
                {p.status === "linked" && p.revises && onCompare && <button type="button" className="ot-btn ot-btn-sm" data-compare-pair onClick={() => onCompare(p.sheet_id)}
                  title={tx("Compare this page with the sheet it replaces: what changed, and the takeoffs it touches")}>{tx("Compare")}</button>}
                {p.status === "linked" && p.revises && <button type="button" className="ot-btn ot-btn-sm" onClick={() => onOpenSheets?.([p.revises, p.sheet_id], true)}
                  title={tx("Open the earlier sheet and this page side by side")}>{tx("Side by side")}</button>}
                {!readOnly && p.status === "linked" && p.revises && <button type="button" className="ot-btn ot-btn-sm" disabled={!!busy} data-void-toggle
                  onClick={() => decide(p, { revises: p.revises, void: !p.voided })}
                  title={p.voided ? tx("Count the earlier sheet's takeoff again") : tx("This page is a VOID / DELETED notice: the earlier sheet's takeoff stays but stops counting")}>{p.voided ? tx("Un-void") : tx("Void the sheet")}</button>}
                {!readOnly && p.status !== "new" && <button type="button" className="ot-btn ot-btn-sm" disabled={!!busy}
                  onClick={() => decide(p, { mark_new: true })} title={tx("This page is a sheet the earlier set did not have")}>{tx("New sheet")}</button>}
                {!readOnly && (p.status === "linked" || p.status === "new") && <button type="button" className="ot-btn ot-btn-sm" disabled={!!busy}
                  onClick={() => { setSelected(p.sheet_id); onLink({ sheet_id: p.sheet_id, unlink: true }); }} title={tx("Take the pairing back: this page replaces nothing")}>{tx("Undo")}</button>}
              </span>
            </div>
          ))}
        </div>
        <div className="slp-col" role="list" aria-label={tx("Earlier sheets")}>
          <h4>{page ? <>{tx("Replaced by")}{" "}<em>{page.sheet_no ? `${page.sheet_no} · ` : ""}{labelOf(page.sheet_id)}</em>?</> : tx("Earlier sheets")}</h4>
          <input className="ot-input slp-find" value={query} onChange={(e) => setQuery(e.target.value)} placeholder={tx("Find an earlier sheet (number, title, file)")} name="slp-find" aria-label={tx("Find an earlier sheet")} />
          {shown.map((t) => (
            <div key={t.sheet_id} role="listitem" className={`slp-card${t.current ? " is-current" : ""}${t.takenBy ? " is-taken" : ""}`} data-target={t.sheet_id}>
              <button type="button" className="slp-pick" disabled={readOnly || !page || !!busy || !!t.takenBy || t.current}
                onClick={() => decide(page, { revises: t.sheet_id })}
                title={t.takenBy ? tx("Already replaced by {{labelOf}}", { labelOf: labelOf(t.takenBy) }) : page ? tx("{{labelOf}} replaces this sheet", { labelOf: labelOf(page.sheet_id) }) : tx("Pick an addendum page first")}>
                <Thumb projectId={projectId} sheetId={t.sheet_id} />
                <span className="slp-meta">
                  <span className="slp-name">{t.sheet_no ? `${t.sheet_no} · ` : ""}{labelOf(t.sheet_id)}</span>
                  {t.title && <span className="slp-sub">{t.title}</span>}
                  <span className="slp-state">{t.current ? tx("Replaced by the selected page") : t.takenBy ? tx("Replaced by {{labelOf}}", { labelOf: labelOf(t.takenBy) }) : t.suggested ? tx("Suggested") : tx("Unchanged so far")}</span>
                </span>
              </button>
            </div>
          ))}
          {!shown.length && <p className="slp-empty">{query ? tx("No earlier sheet matches.") : tx("There are no earlier sheets to pair with.")}</p>}
          {!query && targets.length > TARGETS_SHOWN && !more && <button type="button" className="ot-btn ot-btn-sm" onClick={() => setMore(true)}><Tx k={"Show all <0/> earlier sheets"} c={[targets.length]} /></button>}
        </div>
      </div>
    </section>
  );
}
