// The ask before the first paid Plan Indexer read (backend plan_index._cost_ok_detail, code cost_ok_required): the set's
// price, then "Read it". Asked once for the company (POST /plan-index/cost-ok); nothing is read or charged before.
// Live e2e: an upload started a billed read with no word of its price.
import { useState } from "react";
import { api } from "../api.js";
import { Icon } from "../brand/icons.jsx";
import { costOkWords } from "../lib/stacks.js";
import { tx } from "../i18n/index.js";

export default function IndexCostOk({ detail, compact = false, strip = false, className = "", onClose, onDone }) {
  const [state, setState] = useState({ busy: false, error: "" });
  const words = costOkWords(detail?.quote);
  const pid = detail?.project_id || "";
  const ok = async () => {
    if (!pid) return;
    setState({ busy: true, error: "" });
    try {
      const r = await api.planIndexCostOk(pid);
      setState({ busy: false, error: "" });
      onDone?.(r);
      onClose?.();
    } catch (e) {
      setState({ busy: false, error: e?.message || tx("Could not start the Plan Indexer.") });
    }
  };
  const button = (cls) => (
    <button type="button" className={cls} onClick={ok} disabled={state.busy || !pid} data-testid="index-cost-ok" title={words.message}>
      {state.busy ? tx("Starting…") : words.button}</button>);
  if (strip || compact) return button("ot-btn ot-btn-sm");
  return (
    <section className={`pf-locked pf-card${className ? ` ${className}` : ""}`} role="region" aria-labelledby="pf-cost-ok" data-index-cost-ok="">
      <div className="pf-locked-head">
        <Icon name="sparkle" size={16} />
        <h2 id="pf-cost-ok">{words.title}</h2>
        {onClose && <button type="button" className="pf-locked-x" aria-label={tx("Close")} onClick={onClose}>×</button>}
      </div>
      <p>{words.message}</p>
      {state.error && <p className="pf-locked-note" role="alert">{state.error}</p>}
      <div className="pf-locked-actions">{button("ot-btn ot-btn-primary")}</div>
    </section>
  );
}
