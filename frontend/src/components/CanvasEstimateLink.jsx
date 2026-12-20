import { useEffect, useState } from "react";
import { api } from "../api.js";
import { formatMoney } from "../lib/displayFormat.js";
import { estimateTabShows, subscribePriced, tabFeed } from "../lib/pricedFeed.js";
import { plural } from "../lib/vocabulary.js";
import { pollWhileVisible } from "../lib/visiblePoll.js";
import { tx } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

// Canvas | Estimate: the two tabs of a project, in the canvas's top bar (owner, 2026-12-09: "the estimate is a tab on
// the canvas, not a separate page"). The Estimate tab carries the live bid total. The canvas saves to the estimate as
// you measure, so the total is re-read the moment a save lands (api.js fires otp:estimate-changed after a canvas save
// or commit), and on a slow poll while the page is visible as a safety net (fix round F1: it showed a stale $24,263.85
// against the real $25,313.82). A project with nothing measured yet reads "no lines yet" — asked with ?optional=1, so
// it is an answer, not a 404 in the console. A total that still carries $1 placeholder prices says so instead of
// reading as a bid. `stage`: the tab on screen, "" for the canvas or "estimate".
export default function CanvasEstimateSwitch({ projectId, stage = "", onCanvas, onEstimate }) {
  const [state, setState] = useState(null);
  useEffect(() => {
    const feed = tabFeed({ read: () => api.pricedEstimate(projectId, false, { optional: true }), show: setState });
    feed.readNow();
    const stop = pollWhileVisible(feed.readNow, 30000);
    // a send answers with the estimate it left, priced: take it now; any other save re-prices on the server, so read
    // once things settle (a burst of saves reads once)
    const changed = (e) => {
      if (e.detail?.projectId && e.detail.projectId !== projectId) return;
      if (e.detail?.priced) feed.published(e.detail.priced);
      else feed.soon();
    };
    window.addEventListener("otp:estimate-changed", changed);
    // an edit in the Estimate re-prices there: take that same priced result now (lib/pricedFeed.js), and drop any read
    // already in flight, which started before the edit; a stale notice (a delete sent, its undo) reads again
    const off = subscribePriced(projectId, feed.published);
    return () => { feed.stop(); stop(); off(); window.removeEventListener("otp:estimate-changed", changed); };
  }, [projectId]);
  // a line still without a price or a quantity: the Bid total card's "Not priced · draft $X" (R2), said short enough for
  // the tab ("Not priced · $X"; the whole of it in the title). The separator is in the words themselves: drawn by CSS
  // alone, the text read "Not priceddraft $X" and the tab cut it to "Not priced · draft…" at 1440 px (tester 2026-12-15)
  const shows = estimateTabShows(state);
  const amount = shows.kind === "draft" || shows.kind === "total" ? formatMoney(shows.total, shows.currency) : "";
  // until the first priced result is in: a skeleton, never a figure that is not known yet (R3)
  const label = shows.kind === "loading" ? <span className="skeleton cv-est-skel" aria-hidden="true" />
    : shows.kind === "none" ? "" : shows.kind === "empty" ? tx("no lines yet")
    // on a narrow bar (1024 px) the words go to screen readers only and the tab shows the money alone, in the warning
    // colour, with all of it in the title (live test 2026-12-15: "Not priced · ..." lost the amount at 1024 x 768)
    : shows.kind === "draft" ? <><span className="cv-est-long"><Tx k={"Not priced<0> · <1/></0>"} c={[<small className="cv-est-draft" />, amount]} /></span><span className="cv-est-short" aria-hidden="true">{amount}</span></>
    : amount;
  const warn = shows.kind === "draft";
  // a segmented switch: Canvas, then Estimate with the amount after a hairline; the selected tab's wash covers its
  // label and, on Estimate, the amount too
  return (
    <span className="cv-tabs" role="group" aria-label={tx("Project")} data-tour="canvas-estimate">
      <button type="button" className="cv-tab" aria-pressed={!stage} data-testid="tab-canvas" onClick={onCanvas}><span className="cv-tab-label">{tx("Canvas")}</span></button>
      <button type="button" className="cv-tab cv-tab-est" aria-pressed={stage === "estimate"} data-testid="tab-estimate" data-warn={warn ? "" : undefined} data-state={shows.kind} aria-busy={shows.kind === "loading" || undefined} onClick={onEstimate}
        title={state?.placeholders ? tx("{{plural}} still at the $1 placeholder — open the estimate to price them", { plural: plural(state.placeholders, "line") }) : warn ? tx("Not priced · draft {{amount}}", { amount }) : shows.kind === "loading" ? tx("Pricing…") : tx("Open the estimate")}>
        <span className="cv-tab-label">{tx("Estimate")}</span><span className="cv-est-amt"><span className="cv-est-amt-text">{label}</span></span>
      </button>
    </span>
  );
}
