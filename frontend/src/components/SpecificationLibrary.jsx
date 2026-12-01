import { useEffect, useRef, useState } from "react";
import { specIntakeLabel } from '../lib/specIntakeLabel.js';
import { api } from "../api.js";
import "./specificationLibrary.css";
import SpecificationRequirements from "./SpecificationRequirements.jsx";
import PaidFeatureLocked, { paidFeatureOf } from "./PaidFeatureLocked.jsx";
import { tx } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

const ROLES = { unknown: "Unclassified", drawing: "Drawings", specification: "Specifications", mixed: "Drawings and specifications", reference: "Reference" };
const sourceUrl = (id, sha, page = 1) => `/api/projects/${encodeURIComponent(id)}/specifications/source?source_sha256=${encodeURIComponent(sha)}#page=${page}`;

function SourceRow({ id, source, canEdit, busy, onSaved, onIndex, onOpen }) {
  const [role, setRole] = useState(source.role);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const [showCoverage,setShowCoverage]=useState(false);
  const operation = useRef(null);
  useEffect(() => { setRole(source.role); operation.current = null; }, [source.role, source.role_version]);
  async function save() {
    setPending(true); setError("");
    if (operation.current?.role !== role) operation.current = { role, id: crypto.randomUUID() };
    try {
      await api.specSourceRole(id, { name: source.name, source_sha256: source.source_sha256, role,
        base_version: source.role_version, operation_id: operation.current.id });
      await onSaved();
    } catch (e) { setError(e.message); }
    finally { setPending(false); }
  }
  const coverage = source.coverage;
  const job=source.intake || {};
  const indexing=['waiting','queued','running'].includes(job.state);
  return <li className="spec-library-source">
    <a href={sourceUrl(id, source.source_sha256)} target="_blank" rel="noopener noreferrer">{source.name}</a>
    <div className="spec-library-controls">
      <label>{tx("Document type")}{" "}<select aria-label={tx("Document type for {{name}}", { name: source.name })} value={role} disabled={!canEdit || pending} onChange={e => setRole(e.target.value)}>
        {Object.entries(ROLES).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
      </select></label>
      {canEdit && <button type="button" className="ot-btn ot-btn-sm" disabled={pending || (role === source.role && source.role_origin !== 'filename_hint')} onClick={save}>{tx("Save type")}</button>}
      <span>{source.role_origin === "filename_hint" ? tx("Suggested from filename; not confirmed") : source.role_origin === "human" ? tx("Confirmed by a project editor") : source.role_origin === 'upload' ? tx("Selected at upload") : tx("Carried from an earlier source")}</span>
    </div>
    {source.revises && <p><Tx k={"Replaces <0/>. Earlier source citations and reviews do not carry over; review changed requirements."} c={[source.revises]} /></p>}
    {job.state && <p role="status">{specIntakeLabel(job.state)}{job.message ? ` · ${job.message}` : ''}</p>}
    {coverage && <p>{coverage.source_read_complete ? tx("All pages read") : tx("Source review needed")} · {coverage.unread_or_partial_pages_total} {" "}<Tx k={"unread or partial pages · <0/> pages with quality flags."} c={[coverage.quality_review_required_pages_total]} /></p>}
    <div className="spec-library-controls">
      {canEdit && <button type="button" className="ot-btn ot-btn-sm" disabled={indexing || pending} onClick={() => onIndex(source.source_sha256)}>{job.state === 'error' ? tx("Retry indexing") : job.state === 'partial' ? tx("Retry incomplete pages") : source.indexed ? tx("Recheck index") : tx("Index for specification search")}</button>}
      {source.indexed && <button type="button" className="ot-btn ot-btn-sm" onClick={() => onOpen(source)}>{tx("Browse indexed text")}</button>}
      {source.indexed && <button type="button" className="ot-btn ot-btn-sm" onClick={()=>setShowCoverage(v=>!v)}>{tx("Review page coverage")}</button>}
      {!source.indexed && <span>{tx("No searchable specification index yet.")}</span>}
    </div>
    {error && <p role="alert">{error}{" "}{tx("Refresh the document list before retrying a conflicting change.")}</p>}
    {showCoverage && <CoveragePages id={id} source={source} />}
  </li>;
}

function CoveragePages({id,source}) {
  const [offsets,setOffsets]=useState([0]),[data,setData]=useState(null),[error,setError]=useState('');
  const offset=offsets[offsets.length-1];
  useEffect(()=>{let live=true;setData(null);setError('');api.specCoverage(id,source.source_sha256,offset).then(v=>{if(live){if(v.generation_id!==source.generation_id)setError(tx("The index changed. Refresh documents."));else setData(v);}}).catch(e=>{if(live)setError(e.message);});return()=>{live=false;};},[id,source.source_sha256,source.generation_id,offset]);
  return <div aria-label={tx("Page coverage for {{name}}", { name: source.name })}>
    {error && <p role="alert">{error}</p>}
    {!data && !error && <p>{tx("Loading page coverage…")}</p>}
    {data && <><p><Tx k={"Pages <0/>–<1/>. A readable page can still need OCR or table review."} c={[offset+1, offset+data.pages.length]} /></p>
      <ul>{data.pages.map(p=><li key={p.page_ordinal}><a href={sourceUrl(id,source.source_sha256,p.page_ordinal)} target="_blank" rel="noopener noreferrer">{tx("PDF page")}{" "}{p.page_ordinal}</a> · {p.status} · {p.route}{p.quality_flags.length ? ` · ${p.quality_flags.join(', ')}` : ''}{p.errors.length ? ` · ${p.errors.join(', ')}` : ''}</li>)}</ul>
      <button type="button" className="ot-btn ot-btn-sm" disabled={offsets.length===1} onClick={()=>setOffsets(v=>v.slice(0,-1))}>{tx("Previous pages")}</button>
      <button type="button" className="ot-btn ot-btn-sm" disabled={data.next_offset==null} onClick={()=>setOffsets(v=>[...v,data.next_offset])}>{tx("Next pages")}</button>
    </>}
  </div>;
}

function LongPassage({ id, source, clause }) {
  const [data, setData] = useState(null), [offsets, setOffsets] = useState([0]), [error, setError] = useState("");
  const offset = offsets.at(-1);
  useEffect(() => {
    let active = true; setData(null); setError("");
    api.specClause(id, source.source_sha256, clause, offset).then(value => {
      if (active) {
        if (value.generation_id !== source.generation_id) setError(tx("The source index changed. Refresh documents before continuing."));
        else setData(value);
      }
    }).catch(e => { if (active) setError(e.message); });
    return () => { active = false; };
  }, [id, source.source_sha256, source.generation_id, clause, offset]);
  return <div aria-label={tx("Long source passage")}>
    {error && <p role="alert">{error}</p>}
    {!data && !error && <p role="status">{tx("Loading passage…")}</p>}
    {data && <>
      <p><Tx k={"Passage characters <0/>–<1/> of <2/>. Read every part before using this passage."} c={[data.offset + 1, data.end_offset, data.text_length]} /></p>
      <pre>{data.clause.text}</pre>
      <p>{[...new Set(data.clause.citations.map(c => c.page_ordinal))].map(page => <a key={page} href={sourceUrl(id, source.source_sha256, page)} target="_blank" rel="noopener noreferrer">{tx("PDF page")}{" "}{page}</a>)}</p>
      <p>{tx("Related clauses and table structure may require separate review in the original PDF.")}</p>
      <div className="spec-library-controls">
        <button type="button" className="ot-btn ot-btn-sm" disabled={offsets.length === 1} onClick={() => setOffsets(v => v.slice(0, -1))}>{tx("Previous passage part")}</button>
        <button type="button" className="ot-btn ot-btn-sm" disabled={data.next_offset == null} onClick={() => setOffsets(v => [...v, data.next_offset])}>{tx("Next passage part")}</button>
      </div>
    </>}
  </div>;
}

function Transcript({ id, source, section }) {
  const [data, setData] = useState(null), [offsets, setOffsets] = useState([0]), [error, setError] = useState("");
  const [longPassage, setLongPassage] = useState(null);
  const offset = offsets.at(-1);
  useEffect(() => {
    let active = true; setData(null); setLongPassage(null); setError("");
    api.specSection(id, source.source_sha256, section.section_id, offset).then(value => {
      if (active) {
        if (value.generation_id !== source.generation_id) setError(tx("The source index changed. Refresh documents before continuing."));
        else setData(value);
      }
    }).catch(e => { if (active) setError(e.message); });
    return () => { active = false; };
  }, [id, source.source_sha256, source.generation_id, section.section_id, offset]);
  return <section aria-label={tx("Indexed section text")}>
    <h4>{section.number} {section.title}</h4>
    <p>{tx("Extracted source text. Check the original page for OCR, tables and diagrams. Browsing does not mark requirements as reviewed.")}</p>
    {error && <p role="alert">{error}</p>}
    {!data && !error && <p role="status">{tx("Loading source text…")}</p>}
    {data?.clauses.map(clause => <article key={clause.clause_id} className="spec-library-clause">
      <pre>{clause.text}</pre>
      <p>{[...new Set(clause.citations.map(c => c.page_ordinal))].map(page => <a key={page} href={sourceUrl(id, source.source_sha256, page)} target="_blank" rel="noopener noreferrer">{tx("PDF page")}{" "}{page}</a>)}</p>
      {!!clause.quality_flags?.length && <p>{tx("Needs review:")}{" "}{clause.quality_flags.map(flag => flag.replaceAll("_", " ")).join(", ")}</p>}
    </article>)}
    {data && <>
      {data.external_context_omitted && <p>{tx("Governing clauses in other sections may also apply.")}</p>}
      {data.omitted_due_to_budget && <p>{tx("A passage exceeds the current excerpt. Continue through all parts; the section shown here is incomplete.")}</p>}
      {data.blocked_clause_id && data.next_offset === offset && <>
        <button type="button" className="ot-btn ot-btn-sm" onClick={() => setLongPassage(data.blocked_clause_id)}>{tx("Read long passage")}</button>
        {longPassage && <LongPassage key={longPassage} id={id} source={source} clause={longPassage} />}
        <p><button type="button" className="ot-btn ot-btn-sm" onClick={() => setOffsets(v => [...v, offset + 1])}>{tx("Move past this passage")}</button>{" "}{tx("The passage remains unreviewed.")}</p>
      </>}
      <div className="spec-library-controls">
        <button type="button" className="ot-btn ot-btn-sm" disabled={offsets.length === 1} onClick={() => setOffsets(v => v.slice(0, -1))}>{tx("Previous text")}</button>
        <button type="button" className="ot-btn ot-btn-sm" disabled={data.next_offset == null || data.next_offset === offset} onClick={() => setOffsets(v => [...v, data.next_offset])}>{tx("Next text")}</button>
      </div>
    </>}
  </section>;
}

function SourceReader({ id, source }) {
  const [outline, setOutline] = useState(null), [offsets, setOffsets] = useState([0]);
  const [section, setSection] = useState(null), [error, setError] = useState(""), [locked, setLocked] = useState(null);
  const offset = offsets.at(-1);
  useEffect(() => {
    let active = true; setOutline(null); setSection(null); setError(""); setLocked(null);
    api.specSections(id, source.source_sha256, offset).then(value => {
      if (active) {
        if (value.generation_id !== source.generation_id) setError(tx("The source index changed. Refresh documents before continuing."));
        else setOutline(value);
      }
    }).catch(e => { if (!active) return; if (paidFeatureOf(e)) setLocked(paidFeatureOf(e)); else setError(e.message); });
    return () => { active = false; };
  }, [id, source.source_sha256, source.generation_id, offset]);
  return <section className="spec-library-reader" aria-label={tx("Specification source browser")}>
    <h3>{source.name}</h3>
    {locked && <PaidFeatureLocked feature="plan_indexer" detail={locked} compact />}
    {error && <p role="alert">{error}</p>}
    {!outline && !error && !locked && <p role="status">{tx("Loading sections…")}</p>}
    {outline && <>
      <p>{tx("Browse all indexed sections, including unclassified text. Search results are not an inventory of every requirement.")}</p>
      <ul>{outline.sections.map(row => <li key={row.section_id}><button type="button" className="ot-btn ot-btn-sm" onClick={() => setSection(row)}>{row.number} {row.title} ({row.clause_count}{" "}{tx("passages)")}</button></li>)}
        {outline.unclassified_clause_count > 0 && <li><button type="button" className="ot-btn ot-btn-sm" onClick={() => setSection({ section_id: "unclassified", title: tx("Unclassified text") })}><Tx k={"Unclassified text (<0/> passages)"} c={[outline.unclassified_clause_count]} /></button></li>}
      </ul>
      <div className="spec-library-controls">
        <button type="button" className="ot-btn ot-btn-sm" disabled={offsets.length === 1} onClick={() => setOffsets(v => v.slice(0, -1))}>{tx("Previous sections")}</button>
        <button type="button" className="ot-btn ot-btn-sm" disabled={outline.next_offset == null} onClick={() => setOffsets(v => [...v, outline.next_offset])}>{tx("Next sections")}</button>
      </div>
      {section && <Transcript key={`${outline.generation_id}:${section.section_id}`} id={id} source={source} section={section} />}
    </>}
  </section>;
}

function Library({ id, canEdit, onChanged }) {
  const [data, setData] = useState(null), [offsets, setOffsets] = useState([0]);
  const [status, setStatus] = useState(null), [error, setError] = useState("");
  // The spec book's index comes from the Plan Indexer (a Kentucky AI paid feature): a 402 shows PaidFeatureLocked.
  const [locked, setLocked] = useState(null);
  const fail = (e) => { if (paidFeatureOf(e)) setLocked(paidFeatureOf(e)); else setError(e.message); };
  const [source, setSource] = useState(null), [pending, setPending] = useState(false), [revision, setRevision] = useState(0);
  const previousStatus = useRef(null), previousSignature = useRef(null);
  const uploadRef=useRef(null);
  const [uploadMessage,setUploadMessage]=useState('');
  const offset = offsets.at(-1);
  const busy = pending || ["queued", "running"].includes(status?.state);
  useEffect(()=>{setData(null);setSource(null);},[id,offset]);
  useEffect(() => {
    let active = true; setError("");
    api.specSources(id, offset).then(value => { if (active) {setLocked(null);setData(value);setSource(current=>current && !value.sources.some(row=>row.source_sha256===current.source_sha256 && row.generation_id===current.generation_id) ? null : current);} }).catch(e => { if (active) fail(e); });
    return () => { active = false; };
  }, [id, offset, revision]);
  useEffect(() => {
    let active = true, timer;
    async function poll() {
      try {
        const value = await api.specStatus(id);
        if (!active) return;
        // Re-list the sources only when the indexing status actually changed; bumping on
        // every poll re-fetched the whole list every four seconds while nothing moved.
        const signature = JSON.stringify(value);
        if (previousSignature.current !== null && previousSignature.current !== signature) setRevision(v => v + 1);
        previousSignature.current = signature;
        previousStatus.current = value.state; setStatus(value);
      } catch (e) { if (active) { fail(e); if (paidFeatureOf(e)) return; } }
      if (active) timer = setTimeout(poll, 4000);
    }
    poll(); return () => { active = false; clearTimeout(timer); };
  }, [id]);
  async function index(sha) {
    setPending(true); setError("");
    try { await api.specIndex(id, sha); previousStatus.current = "queued"; setStatus({ state: "queued", message: tx("Specification indexing queued") }); }
    catch (e) { fail(e); }
    finally { setPending(false); }
  }
  async function saved() { setRevision(v => v + 1); await onChanged?.(); }
  async function upload(files) {
    if(!files?.length)return;
    setPending(true);setError('');
    try {await api.uploadDocuments(id,files,p=>setUploadMessage(tx("Uploading {{file}}: {{pct}}%", { file: p.file, pct: p.pct })),'specification');setUploadMessage(tx("Saved. Local indexing is queued; watch each source below."));await saved();}
    catch(e){setError(e.message);}
    finally{setPending(false);if(uploadRef.current)uploadRef.current.value='';}
  }
  return <div className="spec-library-body">
    <p>{tx("Upload specifications for automatic local indexing, cited chat and section browsing. Indexing does not call a generative AI model or change the estimate. Every trade uses the same source index.")}</p>
    <input ref={uploadRef} type="file" accept="application/pdf,.pdf,.zip" multiple hidden onChange={e=>upload(e.target.files)} />
    {canEdit && <button type="button" className="ot-btn ot-btn-sm" disabled={pending} onClick={()=>uploadRef.current?.click()}>{tx("Upload specifications")}</button>}
    {uploadMessage && <p role="status">{uploadMessage}</p>}
    {status && status.state !== "idle" && <p role="status">{status.message || tx("Index status: {{state}}", { state: status.state })}</p>}
    {locked && <PaidFeatureLocked feature="plan_indexer" detail={locked} />}
    {error && <p role="alert">{error}</p>}
    <button type="button" className="ot-btn ot-btn-sm" onClick={() => { setLocked(null); setRevision(v => v + 1); }}>{tx("Refresh documents")}</button>
    {!data && !error && !locked && <p role="status">{tx("Loading documents…")}</p>}
    {data && <>
      {!data.total && <p>{tx("No current PDF sources.")}</p>}
      <ul className="spec-library-sources">{data.sources.map(row => <SourceRow key={`${row.name}:${row.source_sha256}`} id={id} source={row} canEdit={canEdit} busy={busy} onSaved={saved} onIndex={index} onOpen={setSource} />)}</ul>
      <div className="spec-library-controls">
        <button type="button" className="ot-btn ot-btn-sm" disabled={offsets.length === 1} onClick={() => setOffsets(v => v.slice(0, -1))}>{tx("Previous documents")}</button>
        <button type="button" className="ot-btn ot-btn-sm" disabled={data.next_offset == null} onClick={() => setOffsets(v => [...v, data.next_offset])}>{tx("Next documents")}</button>
      </div>
    </>}
    {source && <SourceReader key={`${source.source_sha256}:${source.generation_id}`} id={id} source={source} />}
    <SpecificationRequirements projectId={id} canEdit={canEdit} />
  </div>;
}

export default function SpecificationLibrary({ projectId, canEdit, onChanged }) {
  const [open, setOpen] = useState(false);
  useEffect(()=>{const uploaded=e=>{if(e.detail?.projectId===projectId)setOpen(true);};window.addEventListener('otp:specifications-uploaded',uploaded);return()=>window.removeEventListener('otp:specifications-uploaded',uploaded);},[projectId]);
  return <details className="ot-card spec-library" open={open} onToggle={e => setOpen(e.currentTarget.open)}>
    <summary>{tx("Specification library · document types and indexed text")}</summary>
    {open && <Library key={projectId} id={projectId} canEdit={canEdit} onChanged={onChanged} />}
  </details>;
}
