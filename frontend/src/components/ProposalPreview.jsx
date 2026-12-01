// The proposal as it would print, inside the project (UI rewrite 2026-10-30, audit #39): the real document, rendered
// by the same server code as the download from this project's data, its template and its section toggles — not the
// Library's sample project. It says whether what you see is the client document or an Internal draft.
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import Notice from "./Notice.jsx";
import "../styles/outputs.css";
import { tx } from "../i18n/index.js";

export default function ProposalPreview({ projectId, refreshKey = 0 }) {
  const [state, setState] = useState({ html: "", document: "", loading: false, error: "" });
  const seq = useRef(0);
  const load = useCallback(async () => {
    const mine = ++seq.current;
    setState((s) => ({ ...s, loading: true, error: "" }));
    try {
      const out = await api.proposalPreview(projectId);
      if (mine === seq.current) setState({ html: out.html, document: out.document, loading: false, error: "" });
    } catch (e) {
      if (mine === seq.current) setState((s) => ({ ...s, loading: false, error: e.message || tx("The preview did not load.") }));
    }
  }, [projectId]);
  useEffect(() => { if (projectId) load(); }, [projectId, refreshKey, load]);
  const internal = state.document === "internal-draft";
  return (
    <section className="ot-card" aria-labelledby="pv-title">
      <div className="ot-card-head" style={{ alignItems: "center" }}>
        <div style={{ flex: 1, minWidth: 0 }}>
          <h2 id="pv-title">{tx("Proposal preview")}</h2>
          <p>{tx("This project's proposal exactly as it prints now.")}</p>
        </div>
        <div className="pv-bar">
          {state.html && <span className={`ot-badge ${internal ? "is-warning" : "is-positive"}`}>{internal ? tx("Internal draft: open items") : tx("Client document")}</span>}
          <button type="button" className="ot-btn ot-btn-sm" onClick={load} disabled={state.loading}>{state.loading ? tx("Rendering…") : tx("Refresh preview")}</button>
        </div>
      </div>
      <div className="ot-card-body">
        {state.error && <Notice tone="danger">{state.error}</Notice>}
        {state.loading && !state.html && <div className="rd-loading"><span className="rd-spinner" aria-hidden="true" />{tx("Rendering the proposal…")}</div>}
        {state.html && <iframe className="pv-frame" title={tx("Proposal preview")} sandbox="" srcDoc={state.html} aria-busy={state.loading} />}
      </div>
    </section>
  );
}
