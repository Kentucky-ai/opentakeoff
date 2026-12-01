// Keep / Dismiss for the assistant's pending estimate changes, the same review card in the chat reply (Turn.jsx,
// link kind "estimate_proposals") and in the project's "waiting for review" list (CatchUpPanel). Each turn's changes are
// kept or dismissed together, or one row at a time; nothing reaches the estimate until a person keeps it.
import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { api } from "../api.js";
import { changeLines, pendingGroups, reviewArgs } from "../lib/estimateChanges.js";
import { REVIEW, plural } from "../lib/vocabulary.js";
import { pollWhileVisible } from "../lib/visiblePoll.js";
import "../styles/review.css";
import { tx } from "../i18n/index.js";

export default function EstimateChangesCard({ projectId, proposalIds = null, onSettled = null, compact = false, anchor = "" }) {
  const [rows, setRows] = useState(null);
  const [busy, setBusy] = useState("");
  const [note, setNote] = useState("");
  const [canReview, setCanReview] = useState(false);
  const seq = useRef(-1);
  // newest answer wins: a poll that started before a review must not put the reviewed rows back
  const load = useCallback((force = false) => api.estimateProposals(projectId).then((r) => {
    const n = Number(r.seq) || 0;
    if (force || n >= seq.current) { seq.current = n; setRows(r.proposals || []); setCanReview(!!r.can_review); }
  }).catch((e) => { setRows((cur) => cur || []); setNote(e.message || tx("The changes could not load.")); }), [projectId]);
  useEffect(() => {
    seq.current = -1; load(true);
    // the agent writes while the person is looking: poll while the tab is visible, and refresh at once after a write
    const stop = pollWhileVisible(() => load(), 5000);
    const now = (e) => { if (!e.detail?.projectId || e.detail.projectId === projectId) load(); };
    window.addEventListener("otp:estimate-changed", now);
    window.addEventListener("otp:assistant-wrote", now);
    return () => { stop(); window.removeEventListener("otp:estimate-changed", now); window.removeEventListener("otp:assistant-wrote", now); };
  }, [load, projectId]);
  if (rows == null) return null;
  const groups = pendingGroups(rows, proposalIds);
  const decided = proposalIds && proposalIds.length && !groups.length;
  if (!groups.length) return decided ? <div className="as-link-card ec-card" data-estimate-changes="done"><span><strong>{tx("Estimate changes reviewed")}</strong>
    <small>{note || tx("Nothing is waiting.")}</small></span></div> : null;
  async function review(group, accept, picked) {
    setBusy(`${group.id}:${accept}`); setNote("");
    try {
      const [id, ids, partial] = reviewArgs(group, picked);
      await api.reviewEstimateProposal(projectId, id, accept, ids, partial);
      setNote(accept ? tx("{{plural}} kept: in the estimate now.", { plural: plural(ids.length, "change") }) : tx("{{plural}} dismissed.", { plural: plural(ids.length, "change") }));
      window.dispatchEvent(new CustomEvent("otp:assistant-wrote", { detail: { projectId } }));
      await load(true); onSettled?.();
    } catch (e) { setNote(e.message || tx("That did not save.")); await load(true); }
    finally { setBusy(""); }
  }
  return (
    <section id={anchor || undefined} className="as-link-card ec-card" data-estimate-changes aria-label={tx("Suggested estimate changes")}>
      <div className="ec-head"><strong>{plural(groups.reduce((n, g) => n + g.rows.length, 0), "estimate change")}{" "}{tx("to review")}</strong>
        <small>{tx("Suggested by the assistant. Nothing is in the estimate until you keep it.")}</small></div>
      {groups.map((g) => (
        <div key={g.id} className="ec-group">
          <ul className="ec-rows">{g.rows.map((row) => (
            <li key={row.id} className="ec-row">
              <span className="ec-what">{row.href ? <Link className="ot-link" to={row.href}>{row.summary || tx("Estimate change")}</Link> : (row.summary || tx("Estimate change"))}
                {!compact && changeLines(row).map((c) => <span key={c.name} className="ec-change">{c.name}: <del>{c.before}</del> → <ins>{c.after}</ins></span>)}</span>
              {canReview && g.rows.length > 1 && <span className="ec-row-act">
                <button type="button" className="ot-btn ot-btn-sm" disabled={!!busy} onClick={() => review(g, true, [row])} aria-label={`${REVIEW.keep} ${row.summary || tx("this change")}`}>{REVIEW.keep}</button>
                <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost" disabled={!!busy} onClick={() => review(g, false, [row])} aria-label={`${REVIEW.dismiss} ${row.summary || tx("this change")}`}>{REVIEW.dismiss}</button></span>}
            </li>))}</ul>
          {canReview ? <div className="ec-act">
            <button type="button" className="ot-btn ot-btn-sm ot-btn-primary" disabled={!!busy} onClick={() => review(g, true)}>{g.rows.length > 1 ? `${REVIEW.keep} all ${g.rows.length}` : REVIEW.keep}</button>
            <button type="button" className="ot-btn ot-btn-sm" disabled={!!busy} onClick={() => review(g, false)}>{g.rows.length > 1 ? `${REVIEW.dismiss} all` : REVIEW.dismiss}</button>
          </div> : <p className="ec-note">{tx("Someone who can edit the estimate keeps or dismisses these.")}</p>}
        </div>))}
      {note && <p className="ec-note" role="status">{note}</p>}
    </section>
  );
}
