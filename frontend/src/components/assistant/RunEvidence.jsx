import { useRef, useState } from "react";
import { useAuth } from "../../auth.jsx";
import { runOwner } from "../../lib/assistantRunAnchor.js";
import { assistantApi } from "./assistantApi.js";
import { tx } from "../../i18n/index.js";
const states = { prepared: "Outcome pending", reported_result: "Tool result recorded",
  reported_error: "Tool error recorded", waiting_for_approval: "Approval needed" };

export default function RunEvidence({ turnId }) {
  const { user } = useAuth();
  const scope = `${runOwner(user)}:${turnId}`;
  const scopeRef = useRef(scope);
  scopeRef.current = scope;
  const [saved, setSaved] = useState(null);
  const [pending, setPending] = useState(null);
  const [error, setError] = useState(null);
  const [asking, setAsking] = useState(null);
  const record = saved?.scope === scope ? saved.record : null;
  const busy = pending === scope;
  const load = async () => {
    setPending(scope); setError(null);
    try {
      const result = await assistantApi.runSummary(turnId);
      if (scopeRef.current === scope) setSaved({ scope, record: result });
    } catch (e) { if (scopeRef.current === scope) setError({ scope, message: e.message }); }
    finally { if (scopeRef.current === scope) setPending(null); }
  };
  const remove = async () => {
    if (!record) return;
    setPending(scope); setError(null);
    try {
      const result = await assistantApi.redactRun(record.run_id);
      if (scopeRef.current === scope) { setSaved({ scope, record: result }); setAsking(null); }
    } catch (e) { if (scopeRef.current === scope) setError({ scope, message: e.message }); }
    finally { if (scopeRef.current === scope) setPending(null); }
  };
  return <details className="as-run-evidence" onToggle={event => { if (event.currentTarget.open && !record && !busy) load(); }}>
    <summary>{tx("Saved execution evidence")}</summary>
    {busy && <p>{tx("Loading…")}</p>}
    {error?.scope === scope && <p role="alert">{error.message}</p>}
    {record && <>
      <p>{record.tool_intents}{" "}{tx("tool request(s) recorded.")}{" "}{record.diagnostic_content_removed ? tx("Diagnostic content removed.") : ""}</p>
      <ul>{Object.entries(record.tools).map(([tool, count]) => <li key={tool}>{tool}: {count}</li>)}</ul>
      <ul>{Object.entries(record.intent_states).map(([state, count]) => <li key={state}>{states[state] || tx("Other recorded state")}: {count}</li>)}</ul>
      <p>{record.uncertain_effects ? tx("Some effects remain uncertain. Inspect saved project work before continuing.") :
        tx("A recorded result shows what the tool reported. Takeoff verification remains ungraded.")}</p>
      <button type="button" className="as-btn as-btn-quiet" disabled={busy} onClick={load}>{tx("Refresh evidence")}</button>
      {!record.diagnostic_content_removed && !["queued", "running"].includes(record.state) &&
        <button type="button" className="as-btn as-btn-quiet" disabled={busy} onClick={() => setAsking(scope)}>{tx("Remove diagnostic content")}</button>}
      {asking === scope && <>
        <p>{tx("Remove stored diagnostic text and arguments? Saved work, approvals and chat history remain. A small record prevents this request from executing again.")}</p>
        <button type="button" className="as-btn" disabled={busy} onClick={remove}>{tx("Confirm removal")}</button>
        <button type="button" className="as-btn as-btn-quiet" disabled={busy} onClick={() => setAsking(null)}>{tx("Keep evidence")}</button>
      </>}
    </>}
  </details>;
}
