import { useEffect, useRef, useState } from 'react';
import { Link, useLocation } from 'react-router';
import { api } from '../api.js';
import { Icon } from '../brand/icons.jsx';
import { useAuth } from '../auth.jsx';
import { askEstimatingAssistant } from '../lib/estimatingWorkspace.js';
import { readinessSummary } from '../lib/projectWorkspace.js';
import { plural } from '../lib/vocabulary.js';
import { ReadinessChecks } from './ReadinessPanel.jsx';
import { StatusMark } from './set/index.js';
import { AddFeatureAction } from './PaidFeatureLocked.jsx';
import { usePaidFeatures } from '../hooks/useKentuckyExtensions.js';
import { tx } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

// The Estimate's "Before you bid" block (fix round F1, 2026-10-31). It used to grade the bid on its own — a green
// READY TO SEND and "Saved-state checks: CLEAR" while the title block said 7 of 10 with 4 lines unreviewed and no terms.
// Now its checklist IS the workspace's one readiness list (lib/projectWorkspace.js readinessChecks, the same items as the
// title block, the drawer, Overview, Proposal › Send and the pre-download dialog), each open item with the action that
// fixes it. Below it, the two things only this block holds: the optional AI source review (its findings, each decided
// with a note) and the estimator's own sign-off. "Review with AI" is a quiet action that says why it is off when the
// Kentucky AI account has no hosted models.
export default function EstimateReview({ projectId, revision, canEdit, checks = [], onCheck, onOpenReadiness, aiReady = false, showChecks = true }) {
  const { user } = useAuth();
  const kaIn = usePaidFeatures().signed_in;
  const [data, setData] = useState(null), [error, setError] = useState(''), [reload, setReload] = useState(0), [busy, setBusy] = useState(false);
  const [notes, setNotes] = useState({});
  const [checked, setChecked] = useState(false), [basis, setBasis] = useState(''), [signWhy, setSignWhy] = useState('');
  const pending = useRef(false), location = useLocation(), target = useRef(null);
  useEffect(() => {
    if (location.hash === '#estimate-review') target.current?.scrollIntoView({ block: 'start' });
  }, [location.hash]);
  useEffect(() => {
    let active = true; setError('');
    api.estimatingWorkflow(projectId).then(value => { if (active) setData(value); }).catch(e => { if (active) setError(e.message); });
    const changed = e => { if (!e.detail?.projectId || e.detail.projectId === projectId) setReload(v => v + 1); };
    window.addEventListener('otp:assistant-wrote', changed);
    return () => { active = false; window.removeEventListener('otp:assistant-wrote', changed); };
  }, [projectId, revision, reload]);
  const review = data?.reviews?.[0];
  useEffect(() => { setChecked(false); }, [data?.revision]);
  async function confirm() {
    if (pending.current) return;
    pending.current = true; setBusy(true); setError('');
    try {
      await api.confirmEstimateReview(projectId, { revision: data.revision, checked_sources: checked, note: basis });
      setReload(v => v + 1);
      window.dispatchEvent(new CustomEvent('otp:estimate-reviewed', { detail: { projectId } }));
    } catch (e) { setError(e.message); }
    finally { pending.current = false; setBusy(false); }
  }
  async function decide(finding, status) {
    if (pending.current) return;
    pending.current = true; setBusy(true); setError('');
    try {
      await api.reviewEstimateFinding(projectId, review.id, finding.id, { version: review.version, status, note: notes[finding.id] || '' });
      setReload(v => v + 1);
    } catch (e) { setError(e.message); }
    finally { pending.current = false; setBusy(false); }
  }
  const sum = readinessSummary(checks);
  const writer = canEdit && !['owner', 'reviewer', 'viewer'].includes(user?.role);
  const openFindings = review ? review.findings.filter(f => f.status === 'open').length : 0;
  const aiWhy = !aiReady ? (kaIn ? tx("Add Kentucky AI models first") : tx("Sign in to Kentucky AI to use AI features")) : !writer ? tx("Your role can read this estimate, not ask for a review") : '';
  const askAi = () => askEstimatingAssistant("Do a read-only pre-bid review. Check the estimate for scope omissions, conflicting requirements, missing supporting materials, assembly choices and inclusions/exclusions. Read the current records and the source documents, and save each concern with its citation for me to review. Say what you checked and what you didn't. Don't change quantities, prices or scope.", { record_kind: 'estimate_review' });
  return <div className="er" id="estimate-review" ref={target} aria-label={tx("Before you bid")}>
    {/* the one readiness list, from the same model as the title block (Proposal › Send lists it above this block) */}
    {showChecks && <><div className="er-head">
      <p className="er-state" role="status">
        <StatusMark status={sum.blocking ? 'needs' : sum.done === sum.total ? 'done' : 'progress'} decorative />
        <span><b>{sum.done} {" "}<Tx k={"of <0/> checks pass"} c={[sum.total]} /></b>{sum.blocking ? " " + tx("· {{plural}} a client bid", { plural: plural(sum.blocking, 'blocks', 'block') }) : ''}{sum.warnings ? " " + tx("· {{warnings}} to check", { warnings: sum.warnings }) : ''}</span>
      </p>
      {onOpenReadiness && sum.done < sum.total && <button type="button" className="ot-btn ot-btn-sm" onClick={onOpenReadiness}>{tx("Step through them")}</button>}
    </div>
    <ReadinessChecks checks={checks} ack={false} onCheck={onCheck} projectId={projectId} /></>}

    {error && <p className="er-error" role="alert">{error} <button type="button" className="ot-btn ot-btn-sm" onClick={() => setReload(v => v + 1)}>{tx("Try again")}</button></p>}
    <div className={showChecks ? "er-cols" : "er-cols er-cols-flush"}>
      <section className="er-panel" aria-labelledby="er-ai-h">
        <div className="er-panel-head">
          <h3 id="er-ai-h" className="er-h">{tx("AI source review")}</h3>
          <span className="er-meta">{!data ? tx("Loading…") : !review ? tx("Not run") : review.stale ? tx("Out of date") : openFindings ? plural(openFindings, 'open finding') : tx("No open findings")}</span>
          <button type="button" className="ot-icon-btn" disabled={busy} onClick={() => setReload(v => v + 1)} aria-label={tx("Refresh the AI review")} title={tx("Refresh")}><Icon name="refresh" size={15} /></button>
        </div>
        {!review && <p className="er-note">{tx("Optional. Cited suggestions only: it never changes quantities, prices or scope.")}</p>}
        {review && <>
          <p className={review.stale ? 'er-note is-needs' : 'er-note'}>{review.stale ? tx("Out of date: the estimate, prices or source evidence changed since it ran. Run it again before relying on these suggestions.") : tx("Coverage the AI reported: {{coverage}}", { coverage: review.coverage })}</p>
          {!review.findings.length && <p className="er-note">{tx("No concerns within that coverage. This is not an approval of the whole bid.")}</p>}
          <ul className="er-findings">{review.findings.map(f => <li className="er-finding" key={f.id}>
            <p className="er-finding-h"><b>{f.title}</b><span className="er-meta">{f.severity} · {f.status}</span></p>
            <p>{f.explanation}</p>
            <p><b>{tx("Suggested:")}</b> {f.recommendation}</p>
            <ul className="er-evidence">{f.evidence.map((e, i) => <li key={i}><blockquote>{e.quote}</blockquote><Link className="ot-link" to={e.href}>{e.kind.replaceAll('_', ' ')} · {e.id}</Link>{e.source_links?.filter(href => href.startsWith(`/api/projects/${projectId}/`) || href.startsWith(`/projects/${projectId}/canvas?`)).map(href => <a key={href} className="ot-link" href={href} target="_blank" rel="noreferrer">{" "}{tx("· Open the original")}</a>)}</li>)}</ul>
            {f.note && <p><b>{tx("Your note:")}</b> {f.note}</p>}
            {writer && <div className="er-decide">
              <label className="er-field">{tx("Note")}<textarea className="ot-input" aria-label={tx("Note for {{title}}", { title: f.title })} maxLength={1200} rows={2} disabled={busy || review.stale} value={notes[f.id] || ''} onChange={e => setNotes(n => ({ ...n, [f.id]: e.target.value }))} /></label>
              <div className="er-actions">{['resolved', 'dismissed', 'open'].map(status => <button key={status} type="button" className="ot-btn ot-btn-sm" disabled={busy || review.stale || !notes[f.id]?.trim()}
                title={!notes[f.id]?.trim() ? tx("Write a note first") : undefined} onClick={() => decide(f, status)}>{status === 'open' ? tx("Reopen") : status === 'resolved' ? tx("Mark resolved") : tx("Dismiss with note")}</button>)}</div>
            </div>}
          </li>)}</ul>
        </>}
        {/* never a greyed-out review button: without Kentucky AI models the block says how to add them; a read-only role sees nothing to press */}
        <div className="er-actions">
          {!aiReady ? <span className="er-note">{kaIn ? tx("Needs Kentucky AI models") : tx("Sign in to Kentucky AI to use AI features")} · <AddFeatureAction feature="hosted_models" className="ot-btn ot-btn-sm" /></span>
            : writer ? <button type="button" className="ot-btn ot-btn-sm" title={tx("Ask the assistant for a read-only review")} onClick={askAi}><Icon name="assistant" size={14} />{review ? tx("Run the AI review again") : tx("Review with AI")}</button>
            : <span className="er-note">{aiWhy}.</span>}
        </div>
      </section>

      <section className="er-panel" aria-labelledby="er-sign-h">
        <div className="er-panel-head"><h3 id="er-sign-h" className="er-h">{tx("Your sign-off")}</h3>
          <span className="er-meta">{data?.review_confirmation ? tx("Recorded") : tx("Not recorded")}</span></div>
        {data?.review_confirmation
          ? <p className="er-note" role="status"><StatusMark status="done" decorative size="sm" /> {" "}<Tx k={"Recorded by <0/> for these saved values."} c={[data.review_confirmation.by]} />{data.review_confirmation.note ? ` ${data.review_confirmation.note}` : ''}</p>
          : writer ? <div className="er-sign">
            <label className="er-check"><input type="checkbox" checked={checked} disabled={busy} onChange={e => setChecked(e.target.checked)} /><span>{tx("I checked the source scope, the assumptions and the remaining issues.")}</span></label>
            <label className="er-field">{tx("Based on, and what the bid assumes")}<textarea className="ot-input" rows={2} maxLength={1200} disabled={busy} value={basis} onChange={e => setBasis(e.target.value)} /></label>
            <div className="er-actions"><button type="button" className="ot-btn ot-btn-sm" disabled={busy || !data} title={tx("Kept with these saved values; a later change to the estimate asks for it again")}
              onClick={() => { if (!checked || !basis.trim()) { setSignWhy(!checked ? tx("Tick the box first: it is what the sign-off records.") : tx("Write what the review was based on.")); return; } setSignWhy(''); confirm(); }}>{tx("Record my sign-off")}</button>
              {signWhy && <span className="er-note is-needs" role="alert">{signWhy}</span>}</div>
          </div>
          : <p className="er-note">{tx("An estimator records the sign-off.")}</p>}
      </section>
    </div>
  </div>;
}
