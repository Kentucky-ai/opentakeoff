import { useEffect, useRef, useState } from 'react';
import { Icon } from '../brand/icons.jsx';
import { api } from '../api.js';
import { askEstimatingAssistant } from '../lib/estimatingWorkspace.js';
// its look lives with the estimate workspace's: loaded here too, so the Library (opened first, without a visit to an
// estimate) never shows it as raw stacked text with a browser disclosure triangle
import '../styles/estimatingWorkspace.css';
import { tx } from "../i18n/index.js";

// `onClose`: opened on purpose (Assemblies' "Draft with the assistant"): shown open, the cursor in the description,
// with a Close instead of a disclosure the person would have to click a second time
export default function LibraryAssistant({ purpose, previewId, disabled, onUse, onClose }) {
  const [saved, setSaved] = useState([]);
  const [instructions, setInstructions] = useState(''), [request, setRequest] = useState(null), [error, setError] = useState(''), [busy, setBusy] = useState(false);
  const pending = useRef(false), requestKey = useRef(null), generation = useRef(0), box = useRef(null);
  useEffect(() => { if (onClose) box.current?.focus(); }, []);
  useEffect(() => {
    const ticket = ++generation.current; setRequest(null); setInstructions(''); setBusy(false); setSaved([]); setError(''); requestKey.current = null;
    api.libraryAssistanceRequests(purpose, previewId).then(value => { if (ticket === generation.current) setSaved(value.requests); }).catch(e => { if (ticket === generation.current) setError(e.message); });
    return () => { generation.current += 1; };
  }, [previewId, purpose]);
  async function resume(id) {
    if (!id) { setRequest(null); setInstructions(''); requestKey.current = null; return; }
    const ticket = generation.current; setBusy(true); setError('');
    try {
      const value = await api.libraryAssistance(id);
      if (ticket === generation.current) { setRequest(value); setInstructions(value.instructions); requestKey.current = null; }
    } catch (e) { if (ticket === generation.current) { setError(e.message); if ([403, 404, 409].includes(e.status)) { setRequest(null); requestKey.current = null; } } }
    finally { if (ticket === generation.current) setBusy(false); }
  }
  async function refresh() {
    if (!request) return;
    const ticket = generation.current;
    setBusy(true); setError('');
    try { const value = await api.libraryAssistance(request.id); if (ticket === generation.current) setRequest(value); }
    catch (e) { if (ticket === generation.current) { setError(e.message); if ([403, 404, 409].includes(e.status)) { setRequest(null); requestKey.current = null; } } }
    finally { if (ticket === generation.current) setBusy(false); }
  }
  useEffect(() => {
    const changed = () => { if (request) refresh(); };
    window.addEventListener('otp:assistant-wrote', changed);
    return () => window.removeEventListener('otp:assistant-wrote', changed);
  }, [request?.id]);
  async function start() {
    if (pending.current) return;
    const ticket = generation.current;
    pending.current = true; setBusy(true); setError('');
    const body = { purpose, instructions: instructions.trim(), ...(previewId ? { preview_id: previewId } : {}) };
    const signature = JSON.stringify(body);
    if (requestKey.current?.signature !== signature) requestKey.current = { signature, id: request?.instructions === body.instructions && (request.preview_id || undefined) === previewId ? request.id : crypto.randomUUID().replaceAll('-', '') };
    try {
      const value = await api.startLibraryAssistance({ ...body, request_id: requestKey.current.id });
      if (ticket !== generation.current) return;
      setRequest(value);
      setSaved(rows => [{ id: value.id, label: value.instructions.slice(0, 160), state: value.suggestion ? 'draft_ready' : 'waiting' }, ...rows.filter(row => row.id !== value.id)].slice(0, 20));
      askEstimatingAssistant(`Help with library assistance request ${value.id}. Read the request, check the current company records as needed, and save a draft for me to review. Explain ambiguity and rejected rows. Use only stated rates and existing product matches; leave unknown parameters explicit. Do not apply changes to the company library.`, { library_request_id: value.id });
    } catch (e) { if (ticket === generation.current) { setError(e.message); if ([403, 404, 409].includes(e.status)) { setRequest(null); requestKey.current = null; } } }
    finally { pending.current = false; if (ticket === generation.current) setBusy(false); }
  }
  const instructionsChanged = request && instructions.trim() !== request.instructions;
  const title = <><span className="ew-ai-emblem"><Icon name="assistant" size={18} /></span><span className="ew-ai-title"><strong>{purpose === 'assembly' ? tx("Build an assembly with AI") : tx("Get AI help with this import")}</strong><small>{purpose === 'assembly' ? tx("Describe your build-up. Review the components before saving.") : tx("Map unfamiliar columns and understand rejected rows.")}</small></span></>;
  const Wrap = onClose ? 'section' : 'details';
  return <Wrap className={`ew-library-ai${onClose ? ' is-panel' : ''}`} aria-label={onClose ? (purpose === 'assembly' ? tx("Build an assembly with AI") : tx("AI help")) : undefined} open={!onClose && purpose === 'import_mapping' ? true : undefined}>
    {onClose ? <div className="ew-ai-head">{title}<button type="button" className="ot-btn ot-btn-sm ot-btn-ghost" onClick={onClose} aria-label={tx("Close the assistant draft")}>{tx("Close")}</button></div>
      : <summary>{title}<Icon name="chevronDown" size={16} /></summary>}
    <div className="ew-review-body ew-assistance-body">
    {saved.length > 0 && <label>{tx("Resume saved help")}<select className="ot-input" aria-label={tx("Resume saved library help")} disabled={busy || disabled} value={request?.id || ''} onChange={e => resume(e.target.value)}>
      <option value="">{tx("New request")}</option>{saved.map(row => <option value={row.id} key={row.id} disabled={['stale', 'applied'].includes(row.state)}>{row.label} · {row.state.replaceAll('_', ' ')}</option>)}
    </select></label>}
    <label>{purpose === 'assembly' ? tx("Describe your build-up and the inputs you know") : tx("What do these columns mean, or what needs explaining?")}<textarea ref={box} aria-label={purpose === 'assembly' ? tx("Describe your build-up and the inputs you know") : tx("What do these columns mean, or what needs explaining?")} className="ot-input" rows={3} maxLength={4000} disabled={busy || disabled} value={instructions} onChange={e => setInstructions(e.target.value)} placeholder={purpose === 'assembly' ? tx("For example: a two-coat wall finish using my coating and crew. Ask me for coverage rather than guessing.") : tx("For example: Net Buy is my unit cost, SKU is the product code. Explain any rejected rows.")} /></label>
    <p className="ot-help">{tx("AI proposes a draft. You review it before any company data changes. Unknown prices and production assumptions stay unknown.")}</p>
    <div className="ew-actions"><button className="ot-btn ot-btn-sm ot-btn-primary" disabled={busy || disabled || !instructions.trim()} onClick={start}><Icon name="assistant" size={15} />{tx("Ask AI for a draft")}</button>{request && <button className="ot-btn ot-btn-sm" disabled={busy} onClick={refresh}>{tx("Check for draft")}</button>}</div>
    {error && <p role="alert">{error}</p>}
    {request?.suggestion && <div className="ew-draft"><div className="ew-panel-heading"><h3>{tx("Review AI draft")}</h3><span className="ot-badge is-info">{tx("Unsaved draft")}</span></div><p>{request.suggestion.explanation}</p>{request.suggestion.questions?.length > 0 && <ul>{request.suggestion.questions.map((q, i) => <li key={i}>{q}</li>)}</ul>}
      {request.suggestion.mapping && <dl>{Object.entries(request.suggestion.mapping).map(([field, column]) => <div key={field}><dt>{field}</dt><dd>{column}</dd></div>)}</dl>}
      {request.suggestion.assembly && <><p><strong>{request.suggestion.assembly.name}</strong> · {request.suggestion.assembly.trade} · {request.suggestion.assembly.measure_kind}</p><ul>{request.suggestion.assembly.components.map((c, i) => <li key={i}>{c.item} · {c.qty_formula || c.basis} · {c.unit}{c.cost_item_ref ? " " + tx("· company cost {{cost_item_ref}}", { cost_item_ref: c.cost_item_ref }) : " " + tx("· rate not bound")}</li>)}</ul><p>{tx("Parameters:")}{" "}{Object.keys(request.suggestion.assembly.parameter_definitions || request.suggestion.assembly.params || {}).join(', ') || 'none stated'}</p></>}
      {instructionsChanged && <p role="status">{tx("Your description changed. Ask for a fresh draft before using these suggestions.")}</p>}
      <button className="ot-btn ot-btn-sm" disabled={busy || disabled || instructionsChanged} onClick={() => onUse(request.suggestion, request.id)}>{purpose === 'assembly' ? tx("Open draft in assembly editor") : tx("Use mapping in preview")}</button><p className="ot-help">{purpose === 'assembly' ? tx("This opens an unsaved draft. Check components, formulas and rates, then Save assembly.") : tx("Refresh and inspect the import preview after selecting the mapping. Commit remains a separate action.")}</p>
    </div>}
  </div></Wrap>;
}
