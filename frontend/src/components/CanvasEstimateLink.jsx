import { useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { api } from "../api.js";
import { formatMoney } from "../lib/displayFormat.js";
import { placeholderSummary } from "../lib/estimateGrid.js";
import { plural } from "../lib/vocabulary.js";
import { pollWhileVisible } from "../lib/visiblePoll.js";
import { Icon } from "../brand/icons.jsx";
import { tx } from "../i18n/index.js";

// The canvas's way to the estimate, with its live total (audit #44: the canvas had only "← Project"). The canvas saves
// to the estimate as you measure, so the total is re-read the moment a save lands (api.js fires otp:estimate-changed
// after a canvas save or commit), and on a slow poll while the canvas is visible as a safety net (fix round F1: it
// showed a stale $24,263.85 against the real $25,313.82). A project with nothing measured yet reads "no lines yet" —
// asked with ?optional=1, so it is an answer, not a 404 in the console. A total that still carries $1 placeholder prices
// says so instead of reading as a bid. Mounted with one line in TakeoffCanvas's top bar.
export default function CanvasEstimateLink({ projectId }) {
  const [state, setState] = useState(null);
  const timer = useRef(0);
  useEffect(() => {
    let live = true, seq = 0;
    const read = () => {
      const mine = ++seq;
      return api.pricedEstimate(projectId, false, { optional: true })
        .then((p) => { if (live && mine === seq) setState({ total: p?.totals?.bid_total, currency: p?.currency || "USD", placeholders: placeholderSummary(p).count, lines: (p?.lines || []).length }); })
        .catch(() => { if (live && mine === seq) setState({ error: true }); });
    };
    read();
    const stop = pollWhileVisible(read, 30000);
    // a save re-prices on the server: read once things settle (a burst of saves reads once)
    const changed = (e) => {
      if (e.detail?.projectId && e.detail.projectId !== projectId) return;
      clearTimeout(timer.current);
      timer.current = setTimeout(read, 600);
    };
    window.addEventListener("otp:estimate-changed", changed);
    return () => { live = false; stop(); clearTimeout(timer.current); window.removeEventListener("otp:estimate-changed", changed); };
  }, [projectId]);
  const label = !state ? "" : state.error ? "" : !state.lines ? tx("no lines yet") : state.placeholders ? tx("not priced") : formatMoney(state.total, state.currency);
  // a boxed chip: the word opens the estimate, the total sits in its own tinted cell (amber while lines are unpriced)
  return <Link to={`/projects/${projectId}#estimate`} className="cv-est-chip" data-warn={state?.placeholders ? "" : undefined}
    title={state?.placeholders ? tx("{{plural}} still at the $1 placeholder — open the estimate to price them", { plural: plural(state.placeholders, "line") }) : tx("Open the estimate")}>
    <span className="cv-est-word"><Icon name="list" size={14} /><span className="cv-est-label">{tx("Estimate")}</span></span>
    {label && <span className="cv-est-amt">{label}</span>}
  </Link>;
}
