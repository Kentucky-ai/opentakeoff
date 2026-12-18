// "Run models" on the canvas bar (Michael 2026-12-04): the Kentucky AI drawing models, one click from the plan, with no
// Assistant and no digging through More tools. Each entry hands off to the flow that already exists for the sheet:
//   Floors & Rooms / HVAC   their own cards (FloorModelPanel / HvacModelPanel: otp:open-floor-model / otp:open-hvac-model)
//   Walls / Windows / Doors   the model suite for that kind, forced open whatever the trade picker says (otp:open-suite,
//            the event a takeoff's result sends; TakeoffCanvas sets suiteForced / suiteChoice)
// Every entry is a Kentucky AI model run, billed to the company's account per use (Michael 2026-12-04: doors too, the
// door finder with the Plan Indexer is the whole door setup). Walls, windows and doors need the models added on the
// account; a model the company has not added in the Marketplace is not listed (one line points there when none is).
// reviews {kind: n}: a model's review still waiting on n items; the button shows the count and the menu reopens it
// (onReview) where it was left.
import { useEffect, useRef, useState } from "react";
import { useBilling } from "../lib/billing.js";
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

// What one sheet costs, said before the click ("1 sheet · $1.00"), from the model's listed price; "" when the platform lists none.
// A company with free model sheets left (billing.first_model_sheets, a newer platform) sees "1 sheet · free" and what is left.
function sheetPrice(usd, free) {
  const n = Number(usd);
  if (usd === undefined || usd === "" || !Number.isFinite(n) || n < 0) return "";
  return free ? tx("1 sheet · free") : tx("1 sheet · {{price}}", { price: `$${n.toFixed(2)}` });
}

function freeLeftLine(fm) {
  return fm && fm.left > 0 ? tx("First {{granted}} sheets free: {{left}} left.", { granted: fm.granted, left: fm.left }) : "";
}

export default function RunModelsButton({ projectId, sheetId, reviews = {}, onReview }) {
  const added = useAddedModels();
  const billing = useBilling();
  const fm = billing?.first_model_sheets;   // {granted, used, left}; absent on an older platform: no free line
  const freeLine = freeLeftLine(fm);
  const [open, setOpen] = useState(false);
  const [checking, setChecking] = useState(false);
  const retry = () => { setChecking(true); refreshAddedModels().finally(() => setChecking(false)); };
  const wrap = useRef(null);
  useEffect(() => {
    if (!open) return undefined;
    const away = (e) => { if (wrap.current && !wrap.current.contains(e.target)) setOpen(false); };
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
      <button type="button" className="ait-trigger" aria-haspopup="menu" aria-expanded={open} data-testid="run-models"
        title={tx("Run the Kentucky AI drawing models on this sheet")} onClick={() => setOpen((o) => !o)}>
        <ScanStar size={13} /><span className="cv-bar-word">{tx("Run models")}</span>
        {waitingN > 0 && <span data-testid="run-models-badge" aria-label={tx("{{n}} waiting for review", { n: waitingN })}
          style={{ minWidth: 18, height: 18, padding: "0 5px", borderRadius: 9, background: "var(--cobalt)", color: "var(--paper-bright)",
            font: "600 var(--fs-xs)/18px var(--f-body)", textAlign: "center" }}>{waitingN}</span>}
      </button>
      {open && (
        <div role="menu" className="rm-menu" data-testid="run-models-menu"
          style={{ position: "absolute", top: "calc(100% + 4px)", right: 0, zIndex: 400, width: 300, padding: "var(--sp-2)", background: "var(--paper-bright)",
            border: "1px solid var(--ink-faint)", borderRadius: "var(--r-1)", boxShadow: "var(--shadow-2)", display: "flex", flexDirection: "column", gap: 2 }}>
          {waiting.map(([id, n]) => (
            <button key={`review-${id}`} type="button" role="menuitem" className="ot-btn ot-btn-sm" data-testid={`run-models-review-${id}`}
              style={{ margin: "2px 8px 6px", justifyContent: "flex-start" }} onClick={() => { setOpen(false); onReview?.(id); }}>
              {reviewLabel(id, n)}
            </button>
          ))}
          {offered.map(({ id, beta }) => (
            <div key={id} className="rm-item" data-model={id} style={{ padding: "6px 8px", borderRadius: "var(--r-1)" }}>
              <button type="button" role="menuitem" className="as-link-btn" data-attr={`run-model-${id}`} onClick={() => run(id)}
                style={{ font: "600 var(--fs-m) var(--f-body)", padding: 0, textAlign: "left" }}>
                {label(id)}
                {beta && <span className="fm-beta">{tx("Beta")}</span>}
              </button>
              <div style={{ font: "var(--fs-xs) var(--f-body)", color: "var(--ink-muted)" }} data-testid={`run-models-price-${id}`}>
                {sheetPrice(added.prices?.[id], !!freeLine) || tx("Billed to your company's Kentucky AI account per use.")}
              </div>
              {freeLine && sheetPrice(added.prices?.[id], true) && (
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
