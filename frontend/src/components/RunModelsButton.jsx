// "Run models" on the canvas bar (Michael 2026-12-04): the Kentucky AI drawing models, one click from the plan, with no
// Assistant and no digging through More tools. Each entry hands off to the flow that already exists for the sheet:
//   Floors & Rooms / HVAC   their own cards (FloorModelPanel / HvacModelPanel: otp:open-floor-model / otp:open-hvac-model)
//   Walls / Windows / Doors   the model suite for that kind, forced open whatever the trade picker says (otp:open-suite,
//            the event a takeoff's result sends; TakeoffCanvas sets suiteForced / suiteChoice)
// Every entry is a Kentucky AI model run, billed to the company's account per use (Michael 2026-12-04: doors too, the
// door finder with the Plan Indexer is the whole door setup). Walls, windows and doors need the models added on the
// account; a model the company has not added in the Marketplace is not listed (one line points there when none is).
// `tile` (2026-12-09): the same menu behind a "Run models" tile at the start of the canvas's tool dock, where the
// measuring tools are; the menu then opens above the tile (fixed, so the dock's scrolling row never clips it).
// reviews {kind: n}: a model's review still waiting on n items; the button shows the count and the menu reopens it
// (onReview) where it was left.
import { useEffect, useRef, useState } from "react";
import { useBilling } from "../lib/billing.js";
import { freeLeftLine, freeModelSheets, modelRunWords, sheetPrice, sheetRunWords } from "../lib/takeoffPrice.js";
import { api } from "../api.js";
import { refreshAddedModels, useAddedModels } from "../hooks/useKentuckyExtensions.js";
import { ScanStar } from "../brand/marks.jsx";
import { tx } from "../i18n/index.js";
import { modelRuns } from "../lib/modelRunEvents.js";
import "./aiTakeoffLauncher.css";

const MODELS = [
  { id: "floors", beta: true },
  { id: "hvac", beta: true },
  { id: "sprinklers", beta: true },
  { id: "walls" },
  { id: "doors" },
  { id: "windows" },
];

function label(id) {
  return { floors: tx("Floors & Rooms"), hvac: tx("HVAC"), sprinklers: tx("Fire Suppression"), walls: tx("Walls"), doors: tx("Doors"), windows: tx("Windows") }[id];
}

function reviewLabel(id, n) {
  return { doors: tx("Review doors ({{n}} left)", { n }), walls: tx("Review walls ({{n}} left)", { n }),
    windows: tx("Review windows ({{n}} left)", { n }), floors: tx("Review floors ({{n}} left)", { n }) }[id];
}

export default function RunModelsButton({ projectId, sheetId, reviews = {}, onReview, tile = false }) {
  const added = useAddedModels();
  const billing = useBilling();
  const freeLine = freeLeftLine(freeModelSheets(billing));   // absent on an older platform: no free line
  const [open, setOpen] = useState(false);
  const [checking, setChecking] = useState(false);
  const retry = () => { setChecking(true); refreshAddedModels().finally(() => setChecking(false)); };
  const wrap = useRef(null), menu = useRef(null);
  const [at, setAt] = useState(null);   // tile: where the menu sits on the page, above the tile
  // the models already run on this sheet ({key: "project|sheet", floors, hvac}: their status answers), asked when the menu
  // opens: such an entry says it opens the finished run free, never the price of a new run
  const [ran, setRan] = useState(null);
  const ranKey = `${projectId}|${sheetId}`;
  useEffect(() => {
    if (!open || !projectId || !sheetId) return undefined;
    let live = true;
    const look = { floors: added.floors && api.floorCvStatus, hvac: added.hvac && api.hvacStatus, sprinklers: added.sprinklers && api.sprinklerStatus };
    for (const [id, get] of Object.entries(look)) {
      if (!get) continue;
      get(projectId, sheetId).then((st) => {
        if (live) setRan((r) => ({ ...(r?.key === ranKey ? r : { key: ranKey }), [id]: st }));
      }, () => { /* not known: the price is said */ });
    }
    return () => { live = false; };
  }, [open, projectId, sheetId, ranKey, added.floors, added.hvac, added.sprinklers]);
  const ranHere = (id) => (ran?.key === ranKey ? sheetRunWords(ran[id]) : "");
  useEffect(() => {
    if (!open || !tile) { setAt(null); return undefined; }
    const place = () => { const r = wrap.current?.getBoundingClientRect(); if (r) setAt({ left: Math.max(8, Math.min(r.left, window.innerWidth - 308)), bottom: Math.max(8, window.innerHeight - r.top + 8) }); };
    place();
    window.addEventListener("resize", place);
    return () => window.removeEventListener("resize", place);
  }, [open, tile]);
  useEffect(() => {
    if (!open) return undefined;
    const away = (e) => { if (wrap.current && !wrap.current.contains(e.target) && !menu.current?.contains(e.target)) setOpen(false); };
    const esc = (e) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", away);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", away); document.removeEventListener("keydown", esc); };
  }, [open]);
  if (!projectId || !sheetId) return null;
  // only the models the company has added in the Marketplace; one line to the Marketplace when none is (owner 2026-12-05)
  const offered = MODELS.filter(({ id }) => added[id]);
  const waiting = Object.entries(reviews || {}).filter(([, n]) => n > 0);
  const waitingN = waiting.reduce((a, [, n]) => a + n, 0);
  const run = (id) => {
    setOpen(false);
    const usd = Number(added.prices?.[id]);   // analytics: which model, how many sheets, what it costs, whether free (lib/track.js)
    // the run starts (model_run_started, once) where it is really sent: the panel's Run or the suite's run; this click only notes
    // the price the person saw, which rides that start (lib/modelRuns.js)
    modelRuns.intend(id, { sheets: 1, price_usd: Number.isFinite(usd) ? usd : -1, free_sheet: !!freeLine });
    if (id === "floors") {
      window.dispatchEvent(new CustomEvent("otp:open-floor-model", { detail: { projectId, sheetId, autoRun: true }, cancelable: true }));
      return;
    }
    if (id === "hvac") {
      window.dispatchEvent(new CustomEvent("otp:open-hvac-model", { detail: { projectId, sheetId }, cancelable: true }));
      return;
    }
    if (id === "sprinklers") {
      window.dispatchEvent(new CustomEvent("otp:open-sprinkler-model", { detail: { projectId, sheetId }, cancelable: true }));
      return;
    }
    window.dispatchEvent(new CustomEvent("otp:open-suite", { detail: { projectId, kind: id, sheetId, autoRun: true }, cancelable: true }));
  };
  return (
    <span ref={wrap} className="rm-wrap" style={{ position: "relative", display: "inline-flex" }}>
      <button type="button" className={tile ? "cv-tile" : "ait-trigger"} data-text={tile ? "" : undefined} data-armed={tile && open ? "" : undefined} aria-haspopup="menu" aria-expanded={open} data-testid="run-models"
        aria-label={tile ? tx("Run models") : undefined} title={tx("Run the Kentucky AI drawing models on this sheet")} onClick={() => setOpen((o) => !o)}>
        <ScanStar size={tile ? 16 : 13} />{tile ? <span className="cv-tile-text">{tx("Run models")}</span> : <span className="cv-bar-word">{tx("Run models")}</span>}
        {waitingN > 0 && <span data-testid="run-models-badge" aria-label={tx("{{n}} waiting for review", { n: waitingN })}
          style={{ minWidth: 18, height: 18, padding: "0 5px", borderRadius: 9, background: "var(--cobalt)", color: "var(--paper-bright)",
            font: "600 var(--fs-xs)/18px var(--f-body)", textAlign: "center" }}>{waitingN}</span>}
      </button>
      {open && (
        // data-guide-yield: Foreman steps aside to his chip while the menu is open (live run 2026-12-16: his "Done
        // reading" card sat over it, and Floors & Rooms could not be clicked until he was closed)
        <div ref={menu} role="menu" className="rm-menu" data-testid="run-models-menu" data-guide-yield=""
          style={{ ...(tile ? { position: "fixed", left: at?.left ?? 8, bottom: at?.bottom ?? 8, visibility: at ? "visible" : "hidden" } : { position: "absolute", top: "calc(100% + 4px)", right: 0 }), zIndex: 400, width: 300, padding: "var(--sp-2)", background: "var(--paper-bright)",
            border: "1px solid var(--ink-faint)", borderRadius: "var(--r-1)", boxShadow: "var(--shadow-2)", display: "flex", flexDirection: "column", gap: 2,
            // the menu's own text colour: in the dock it otherwise took the dark dock's light ink, near-invisible on paper (QA 2026-12-15)
            color: "var(--ink)" }}>
          {waiting.map(([id, n]) => (
            <button key={`review-${id}`} type="button" role="menuitem" className="ot-btn ot-btn-sm" data-testid={`run-models-review-${id}`}
              style={{ margin: "2px 8px 6px", justifyContent: "flex-start" }} onClick={() => { setOpen(false); onReview?.(id); }}>
              {reviewLabel(id, n)}
            </button>
          ))}
          {offered.map(({ id, beta }) => (
            <div key={id} className="rm-item" data-model={id} style={{ padding: "6px 8px", borderRadius: "var(--r-1)" }}>
              <button type="button" role="menuitem" className="as-link-btn" data-attr={`run-model-${id}`} onClick={() => run(id)}
                style={{ font: "600 var(--fs-m) var(--f-body)", padding: 0, textAlign: "left", color: "var(--ink)" }}>
                {label(id)}
                {beta && <span className="fm-beta">{tx("Beta")}</span>}
              </button>
              <div style={{ font: "var(--fs-xs) var(--f-body)", color: "var(--ink-muted)" }} data-testid={`run-models-price-${id}`}>
                {ranHere(id) || modelRunWords(added.prices?.[id], freeModelSheets(billing))}
              </div>
              {freeLine && !ranHere(id) && sheetPrice(added.prices?.[id], true) && (
                <div style={{ font: "var(--fs-xs) var(--f-body)", color: "var(--ink-muted)" }} data-testid={`run-models-free-${id}`}>{freeLine}</div>
              )}
            </div>
          ))}
          {added.loaded && added.error && !offered.length && (
            <div role="status" data-testid="run-models-error" style={{ padding: "6px 8px", font: "var(--fs-s) var(--f-body)", display: "flex", alignItems: "center", gap: "var(--sp-2)", flexWrap: "wrap" }}>
              <span>{tx("Couldn't check your models.")}</span>
              <button type="button" role="menuitem" className="as-link-btn" data-testid="run-models-retry"
                disabled={checking} onClick={retry}>{checking ? tx("Checking…") : tx("Retry")}</button>
            </div>
          )}
          {added.loaded && !added.error && !offered.length && (
            <a href="/marketplace" role="menuitem" className="as-link-btn" data-testid="run-models-marketplace"
              style={{ padding: "6px 8px", font: "var(--fs-s) var(--f-body)" }}>{tx("Add models in the Marketplace")}</a>
          )}
        </div>
      )}
    </span>
  );
}
