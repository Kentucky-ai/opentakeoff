// "Read this set" on a project's Documents (lib/stacks.js readSetStep): the Plan Indexer did not run for the set (stopped,
// failed or refused, or waiting on its price or a card), so the person can start it here with its price, through the same
// endpoints the rest of the app uses: plan-index/cost-ok (the price, agreed once), plan-index/rebuild (read again) and the
// add-a-card card. Live test 2026-12-14: nothing in a project offered to run it.
import { useState } from "react";
import { api } from "../api.js";
import { readSetStep } from "../lib/stacks.js";
import AddCardCard from "./AddCardCard.jsx";
import IndexCostOk from "./IndexCostOk.jsx";
import { tx } from "../i18n/index.js";

export default function ReadSetAction({ projectId, index, onStarted }) {
  const [state, setState] = useState({ busy: false, error: "" });
  const step = readSetStep(index);
  if (!step) return null;
  if (step.kind === "cost_ok") return <div className="pw-note ds-note" data-read-set="cost_ok"><IndexCostOk detail={{ ...step.detail, project_id: step.detail.project_id || projectId }} compact onDone={onStarted} /></div>;
  if (step.kind === "card") return <AddCardCard kind="indexer" quote={step.quote} compact from="read_set" />;
  const go = async () => {
    setState({ busy: true, error: "" });
    try { const r = await api.planIndexRebuild(projectId); setState({ busy: false, error: "" }); onStarted?.(r); }
    catch (e) { setState({ busy: false, error: e?.message || tx("Could not start the Plan Indexer.") }); }
  };
  return (
    <p className="pw-note ds-note" role="status" data-read-set="rebuild">
      <span>{step.note}</span>{" "}
      <button type="button" className="ot-btn ot-btn-sm ot-btn-primary" onClick={go} disabled={state.busy} data-testid="read-set">
        {state.busy ? tx("Starting…") : step.label}</button>
      {state.error && <span role="alert"> {state.error}</span>}
    </p>
  );
}
