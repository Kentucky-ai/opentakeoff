import { useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import "./specificationLibrary.css";
import PaidFeatureLocked, { paidFeatureOf } from "./PaidFeatureLocked.jsx";
import { tx } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

function Requirement({ projectId, identifier, canEdit, onReviewed }) {
  const [row, setRow] = useState(null), [error, setError] = useState("");
  const [note, setNote] = useState(""), [checked, setChecked] = useState(false), [pending, setPending] = useState(false);
  const [reload, setReload] = useState(0);
  const receipt = useRef(null);
  useEffect(() => {
    let active = true; setRow(null); setError(""); setChecked(false);
    api.specRequirement(projectId, identifier).then(value => { if (active) setRow(value); }).catch(e => { if (active) setError(e.message); });
    return () => { active = false; };
  }, [projectId, identifier, reload]);
  async function review(decision) {
    setError(""); setPending(true);
    const input = { decision, base_revision: row.revision, note, checked_original: checked };
    const signature = JSON.stringify(input);
    if (receipt.current?.signature !== signature) receipt.current = { signature, id: crypto.randomUUID() };
    try {
      setRow(await api.reviewSpecRequirement(projectId, identifier, { ...input, operation_id: receipt.current.id }));
      setChecked(false); setNote(""); onReviewed();
    } catch (e) { setError(e.message); }
    finally { setPending(false); }
  }
  return <section aria-label={tx("Requirement review")} className="spec-library-reader spec-requirement-review">
    {!row && !error && <p role="status">{tx("Loading requirement…")}</p>}
    {row && <>
      <h4>{tx("Requirement interpretation")}</h4>
      <p style={{ whiteSpace: "pre-wrap" }}>{row.interpretation}</p>
      {row.work_package_label && <p>{tx("Work package:")}{" "}{row.work_package_label}</p>}
      <p><Tx k={"Review state: <0/>. This interpretation is not automatically verified."} c={[row.state.replaceAll("_", " ")]} /></p>
      {row.reason && <p>{row.reason}</p>}
      <h4>{tx("Exact source passages")}</h4>
      {row.spans.map((span, i) => <blockquote key={i}>
        <pre style={{ whiteSpace: "pre-wrap", font: "inherit" }}>{span.quote}</pre>
        <a href={span.source_url} target="_blank" rel="noopener noreferrer">{span.source_name}{" "}{tx("· PDF page")}{" "}{span.page_ordinals.join(", ")}</a>
      </blockquote>)}
      {row.warnings.length > 0 && <ul>{row.warnings.map(w => <li key={w}>{w}</li>)}</ul>}
      {!row.source_context_complete && <p>{tx("More source context is required before this requirement can be used.")}</p>}
      {row.review && <p>{tx("Latest review:")}{" "}{row.review.decision} · {row.review.actor.by}. {row.review.note}</p>}
      <p>{tx("Reviewing this interpretation does not change quantities or prices, or establish that every project requirement has been found.")}</p>
      {canEdit && <>
        <label className="spec-requirement-reason">{tx("Review reason")}<textarea aria-label={tx("Review reason")} rows={3} maxLength={1000} value={note} disabled={pending} onChange={e => setNote(e.target.value)} /></label>
        <label style={{ display: "block", margin: "12px 0" }}><input type="checkbox" checked={checked} disabled={pending || row.state === 'needs_review'} onChange={e => setChecked(e.target.checked)} />{" "}{tx("I checked the original source, including its conditions and exceptions.")}</label>
        <div className="spec-library-controls">
          <button type="button" className="ot-btn ot-btn-sm" disabled={pending || !note.trim() || !checked || row.state === 'needs_review'} onClick={() => review('accepted')}>{tx("Accept interpretation")}</button>
          <button type="button" className="ot-btn ot-btn-sm" disabled={pending || !note.trim()} onClick={() => review('rejected')}>{tx("Reject interpretation")}</button>
          <button type="button" className="ot-btn ot-btn-sm" disabled={pending || !note.trim()} onClick={() => review('deferred')}>{tx("Defer review")}</button>
        </div>
      </>}
    </>}
    {error && <p role="alert">{error}</p>}
    <button type="button" className="ot-btn ot-btn-sm" disabled={pending} onClick={() => setReload(v => v + 1)}>{tx("Reload requirement")}</button>
  </section>;
}

export default function SpecificationRequirements({ projectId, canEdit }) {
  const [data, setData] = useState(null), [error, setError] = useState(""), [locked, setLocked] = useState(null);
  const [offsets, setOffsets] = useState([0]), [selected, setSelected] = useState(null), [reload, setReload] = useState(0);
  const offset = offsets.at(-1);
  useEffect(() => {
    let active = true; setData(null); setError(""); setLocked(null);
    api.specRequirements(projectId, offset).then(value => { if (active) setData(value); })
      .catch(e => { if (!active) return; if (paidFeatureOf(e)) setLocked(paidFeatureOf(e)); else setError(e.message); });
    return () => { active = false; };
  }, [projectId, offset, reload]);
  return <section aria-label={tx("Specification requirement proposals")} className="spec-library-reader">
    <h3>{tx("Requirement proposals")}</h3>
    <p>{tx("The agent can propose a requirement from cited source passages. A person reviews the interpretation here before it can be used.")}</p>
    {locked && <PaidFeatureLocked feature="plan_indexer" detail={locked} compact />}
    {error && <p role="alert">{error}</p>}
    {!data && !error && !locked && <p role="status">{tx("Loading proposals…")}</p>}
    {data && <>
      {!data.total && <p>{tx("No requirement proposals yet.")}</p>}
      <ul>{data.requirements.map((row, i) => <li key={row.id}><button type="button" className="ot-btn ot-btn-sm" onClick={() => setSelected(row.id)}>{row.category} · {row.state.replaceAll("_", " ")} · {row.summary || tx("Requirement {{v1}}", { v1: offset + i + 1 })}</button></li>)}</ul>
      <div className="spec-library-controls">
        <button type="button" className="ot-btn ot-btn-sm" disabled={offsets.length === 1} onClick={() => { setSelected(null); setOffsets(v => v.slice(0, -1)); }}>{tx("Previous proposals")}</button>
        <button type="button" className="ot-btn ot-btn-sm" disabled={data.next_offset == null} onClick={() => { setSelected(null); setOffsets(v => [...v, data.next_offset]); }}>{tx("Next proposals")}</button>
      </div>
    </>}
    <button type="button" className="ot-btn ot-btn-sm" onClick={() => setReload(v => v + 1)}>{tx("Refresh proposals")}</button>
    {selected && <Requirement key={selected} projectId={projectId} identifier={selected} canEdit={canEdit} onReviewed={() => setReload(v => v + 1)} />}
  </section>;
}
