// Selected pages scope reading and AI writes.
import "./assistant.css";
// The sheet picker — before an AI takeoff run, the person chooses which sheets the run may
// land takeoff on. The choice rides on the next assistant turns (ChatBody.sheets) and the
// server refuses any AI takeoff outside it. Thumbnails come from the sheet-image route,
// loaded as tiles scroll into view.
import { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { api } from "../../api.js";
import { authedFetch } from "../../authToken.js";
import { pagesUnknown, pickerRows } from "../../lib/sheetPickerRows.js";
import { Ico } from "./icons.jsx";
import { readPriceWords } from "../../lib/takeoffPrice.js";
import { tx } from "../../i18n/index.js";

function Thumb({ projectId, sheetId }) {
  const ref = useRef(null);
  const [src, setSrc] = useState("");
  useEffect(() => {
    const el = ref.current;
    if (!el) return undefined;
    let url = "", live = true;
    const load = async () => {
      try {
        const q = new URLSearchParams({ sheet: sheetId, px: "240" });
        const res = await authedFetch(`/api/projects/${encodeURIComponent(projectId)}/canvas/sheet-image?${q}`);
        if (!res.ok || !live) return;
        url = URL.createObjectURL(await res.blob());
        if (live) setSrc(url);
      } catch { /* a missing thumbnail leaves the sheet number to do the work */ }
    };
    const io = new IntersectionObserver((ents) => {
      if (ents.some((e) => e.isIntersecting)) { io.disconnect(); load(); }
    }, { rootMargin: "120px" });
    io.observe(el);
    return () => { live = false; io.disconnect(); if (url) URL.revokeObjectURL(url); };
  }, [projectId, sheetId]);
  return <span ref={ref} className="as-pick-thumb">{src ? <img className="ot-sheet-image" src={src} alt="" /> : null}</span>;
}

export default function SheetPicker({ projectId, initial = [], onClose, onConfirm, purpose = "read" }) {
  const [rows, setRows] = useState(null);
  const [error, setError] = useState("");
  const [sel, setSel] = useState(() => new Set(initial));
  const [pvError, setPvError] = useState("");
  const [q, setQ] = useState("");
  const [scope, setScope] = useState("");
  const touched = useRef(false);
  const reading = purpose === "read";

  // Opened while the upload is still being counted (Multi-Trade 2026-10-18: 15 of 38 pages listed, none picked), the list
  // refreshes until the index is ready, and the suggested pages arrive with it unless the person already chose.
  const [counting, setCounting] = useState(false);
  useEffect(() => {
    let live = true, timer = 0, tries = 0;
    const load = () => Promise.all([api.canvasSheets(projectId), api.planIndex(projectId).catch(() => null), reading ? api.parseSuggestions(projectId).catch(() => null) : Promise.resolve(null)])
      .then(([files, index, suggestions]) => {
        if (!live) return;
        const listed = (files?.sheets || []).filter(file => !reading || !suggestions?.readable_files || suggestions.readable_files.includes(file.name));
        setRows(pickerRows(listed, index));
        if (!initial.length && !touched.current && suggestions?.sheets?.length) setSel(new Set(suggestions.sheets));
        // a file whose page count is not stamped yet (the server counts it in the background) is asked for again, a few times
        const busy = ["indexing", "stale"].includes(index?.state) || (pagesUnknown(listed, index) && ++tries <= 10);
        setCounting(busy);
        if (busy) timer = setTimeout(load, 3000);
      })
      .catch((e) => { if (live) setError(e.message || tx("Couldn't list this project's sheets.")); });
    load();
    return () => { live = false; clearTimeout(timer); };
  }, [projectId, reading]);

  const picked = useMemo(() => (rows || []).filter((r) => sel.has(r.sheet_id)), [rows, sel]);
  // what reading the picked pages costs (GET parse-estimate's price), asked again as the pick changes; never $0.00
  const [quote, setQuote] = useState(null);
  const pickedKey = picked.map((r) => r.sheet_id).join("|");
  useEffect(() => {
    if (!reading || !picked.length) { setQuote(null); return undefined; }
    let live = true;
    const t = setTimeout(() => { api.parseEstimate(projectId, picked.map((r) => r.sheet_id)).then((e) => { if (live) setQuote(e); }, () => { if (live) setQuote(null); }); }, 250);
    return () => { live = false; clearTimeout(t); };
  }, [projectId, reading, pickedKey]);   // eslint-disable-line react-hooks/exhaustive-deps
  const price = reading && picked.length ? readPriceWords(quote, picked.length) : null;
  const shown = (rows || []).filter((r) => !q || `${r.label} ${r.sheet_id}`.toLowerCase().includes(q.toLowerCase()));
  const allShown = shown.length > 0 && shown.every((r) => sel.has(r.sheet_id));
  const toggleShown = () => { touched.current = true; setSel((s) => { const n = new Set(s); for (const r of shown) { if (allShown) n.delete(r.sheet_id); else if (n.size < 200) n.add(r.sheet_id); } return n; }); };
  const toggle = (id) => { touched.current = true; setSel((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else if (n.size < 200) n.add(id); return n; }); };

  // Into the page body: inside the assistant panel the overlay sat in the panel's stacking context, under the
  // Quantities / Schedules launchers (live 2026-10-19, owner: "these hover over things and block stuff").
  return createPortal((
    <div className="ot-overlay" style={{ zIndex: 240 }} role="presentation" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="ot-dialog as-pick" role="dialog" aria-modal="true" aria-labelledby="as-pick-title">
        <div className="ot-dialog-head">
          <div style={{ minWidth: 0, flex: 1 }}>
            <h2 id="as-pick-title">{tx("Pick the pages to read")}</h2>
            <p>{tx("Choose drawing pages here; specification books use the indexed library. Only selected pages go to the reader. Suggestions can be changed.")}</p>
          </div>
          <button type="button" className="ot-icon-btn" aria-label={tx("Close")} onClick={onClose}>{Ico.close(14)}</button>
        </div>
        <div className="ot-dialog-body">
          {reading && <div style={{display:"flex",gap:8,marginBottom:12}}>
            <input className="ot-input" value={scope} onChange={e=>setScope(e.target.value)} placeholder={tx("Scope to suggest, e.g. electrical")} aria-label={tx("Reading scope")} />
            <button className="ot-btn" type="button" onClick={async()=>{try { const result = await api.parseSuggestions(projectId, scope); touched.current=true; setSel(new Set(result.sheets)); if(result.status!=="ready") setPvError(tx("Index the documents to get suggestions, or pick any pages below.")); } catch(e){setPvError(e.message);}}}>{tx("Suggest pages")}</button>
          </div>}
          {rows && rows.length > 8 && (
            <input className="ot-input" placeholder={tx("Filter by sheet number or title")} value={q} onChange={(e) => setQ(e.target.value)} aria-label={tx("Filter sheets")} />
          )}
          {rows && rows.length > 0 && (
            <div style={{ display: "flex", alignItems: "center", gap: 10, margin: "8px 0" }}>
              <button type="button" className="ot-btn ot-btn-sm" onClick={toggleShown}>
                {allShown ? tx("Clear") : q ? tx("Select all {{length}} shown", { length: shown.length }) : tx("Select all {{length}}", { length: shown.length })}
              </button>
              {counting && <span className="as-pick-empty" role="status" style={{ padding: 0 }}>{tx("Still counting pages — more will appear.")}</span>}
            </div>
          )}
          {error && <div className="ot-notice is-danger"><span className="ot-notice-body">{error}</span></div>}
          {!rows && !error && <div className="as-pick-empty">{tx("Loading the sheets…")}</div>}
          {rows && rows.length === 0 && <div className="as-pick-empty">{tx("This project has no plan sheets yet — drop the plans on the assistant panel first.")}</div>}
          {rows && rows.length > 0 && (
            <ul className="as-pick-grid" aria-label={tx("Sheets")}>
              {shown.map((r) => {
                const on = sel.has(r.sheet_id);
                return (
                  <li key={r.sheet_id}>
                    <button type="button" className={`as-pick-tile${on ? " is-on" : ""}`} aria-pressed={on} onClick={() => toggle(r.sheet_id)} title={r.sheet_id}>
                      <Thumb projectId={projectId} sheetId={r.sheet_id} />
                      <span className="as-pick-label">
                        <span className="as-pick-check" aria-hidden="true">{on ? Ico.check(12) : null}</span>
                        <span className="as-pick-num">{r.number || r.label}</span>
                        {r.number && r.title && <span className="as-pick-title">{r.title}</span>}
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
        <div className="ot-dialog-foot as-pick-foot">
          <span className="as-pick-line" role="status" data-testid="pick-preview">
            {pvError || (picked.length ? tx("{{length}} {{v1}}{{v2}} picked.", { length: picked.length, v1: reading ? tx("page") : tx("sheet"), v2: picked.length === 1 ? "" : "s" }) : tx("Pick the {{v1}}.", { v1: reading ? tx("pages to read") : tx("sheets the AI takeoff may work on") }))}
            {!pvError && price && quote && <span data-testid="pick-price"> {price.known ? tx("Kentucky AI models, billed to your company: {{text}}.", { text: price.text }) : `${price.text}.`}</span>}
          </span>
          <button type="button" className="ot-btn ot-btn-ghost" onClick={onClose}>{tx("Cancel")}</button>
          <button type="button" className="ot-btn ot-btn-primary" disabled={!picked.length}
            onClick={() => onConfirm(picked.map((r) => ({ sheet_id: r.sheet_id, label: r.number || r.label })))}>
            {reading && price && quote ? price.button : <>{reading ? tx("Read") : tx("Use")} {picked.length || ""} {reading ? "page" : "sheet"}{picked.length === 1 ? "" : "s"}</>}
          </button>
        </div>
      </div>
    </div>
  ), document.body);
}
