import { useCallback, useEffect, useRef, useState } from "react";
import { useLocation } from "react-router";
import { api } from "../api.js";
import Notice from "./Notice.jsx";
import { ShareMemory } from "./LearningMemory.jsx";
import { tx, appLocale } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

const labels = {
  "condition.set_finish_tag": "Rename finish tags",
  "condition.set_waste": "Set waste on selected material rows",
};
const inputStyle = { display: "grid", gap: 5, marginBottom: 10 };

export default function LearningWorkflows({ settings, reloadSettings }) {
  const location = useLocation();
  const handoff = new URLSearchParams(location.search);
  const requestedId = handoff.get('workflow'), requestedRevision = handoff.get('revision');
  const [workflows, setWorkflows] = useState([]), [sources, setSources] = useState([]);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState(""), [message, setMessage] = useState(""), [busy, setBusy] = useState(false);
  const [sourceKey, setSourceKey] = useState(""), [start, setStart] = useState(0), [end, setEnd] = useState(0);
  const [name, setName] = useState(""), [region, setRegion] = useState("unspecified"), [compiled, setCompiled] = useState(null);
  const [previewing, setPreviewing] = useState(null);
  const requestId = useRef(null), generation = useRef(0);
  const openedHandoff = useRef('');
  const active = settings.recording_available && settings.company_enabled && settings.state === "ENABLED";
  const load = useCallback(async () => {
    const current = ++generation.current;
    setLoaded(false);
    try {
      const [saved, choices] = await Promise.all([api.learningWorkflows(), active ? api.learningWorkflowSources() : Promise.resolve({ sources: [] })]);
      if (current === generation.current) { setWorkflows(saved.workflows); setSources(choices.sources); setError(""); setLoaded(true); }
    } catch (e) { if (current === generation.current) setError(e.message); }
  }, [active]);
  useEffect(() => { load(); return () => { generation.current += 1; }; }, [load, settings]);
  useEffect(() => {
    const key = `${requestedId}:${requestedRevision}:${handoff.get('project')}`;
    if (!active || !requestedId || !loaded || openedHandoff.current === key) return;
    openedHandoff.current = key;
    const selected = workflows.find(w => w.id === requestedId && String(w.revision) === requestedRevision && w.enabled);
    if (selected) setPreviewing(selected);
    else { setPreviewing(null); setError(tx("This workflow changed or is unavailable. Select a current draft to review it again.")); }
  }, [active, loaded, workflows, requestedId, requestedRevision, location.search]);
  const source = sources.find(s => `${s.kind}:${s.id}` === sourceKey);
  function change(fn) { fn(); setCompiled(null); requestId.current = null; }
  const selection = source ? { source_kind: source.kind, source_id: source.id, start_index: start, end_index: end, region } : null;
  const eligible = source && start <= end && end - start < 8 && source.actions.slice(start, end + 1).every(s => s.action);
  async function perform(fn, notice) {
    setBusy(true); setError(""); setMessage("");
    try { await fn(); await load(); await reloadSettings?.(); setMessage(notice); return true; }
    catch (e) { setError(e.message); return false; }
    finally { setBusy(false); }
  }
  async function compile() {
    setBusy(true); setError(""); setCompiled(null);
    try { setCompiled(await api.compileLearningWorkflow(selection)); requestId.current = crypto.randomUUID(); }
    catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }
  const previewProject = previewing?.id === requestedId ? handoff.get('project') || '' : '';
  return <section aria-labelledby="workflow-library-title" style={{ display: "grid", gap: 12 }}>
    <h3 id="workflow-library-title">{tx("Private workflow drafts")}</h3>
    <p className="ot-help" style={{ margin: 0 }}>{tx("Save a supported part of a demonstration or saved pattern. Each new project needs its own conditions and reviewed inputs. Changes always need a separate preview and approval.")}</p>
    {active && <details><summary>{tx("Create a workflow draft")}</summary>
      <fieldset disabled={busy} style={{ border: 0, padding: "12px 0" }}>
        <label style={inputStyle}>{tx("Saved source")}<select aria-label={tx("Saved source")} className="ot-input" value={sourceKey} onChange={e => change(() => { setSourceKey(e.target.value); setStart(0); setEnd(0); })}>
          <option value="">{tx("Choose a saved pattern or demonstration")}</option>
          {sources.map((s, i) => <option key={`${s.kind}:${s.id}`} value={`${s.kind}:${s.id}`}>{s.kind === "teach" ? tx("Demonstration") : tx("Pattern")} {i + 1} · {s.actions.length}{" "}{tx("actions")}</option>)}
        </select></label>
        {!sources.length && <p>{tx("Save a demonstration or private pattern first. Expired sources cannot be compiled.")}</p>}
        {source && <>
          <ol>{source.actions.map(s => <li key={s.index}>{s.event_type}{s.reason ? ` — ${s.reason}` : ""}</li>)}</ol>
          <label style={inputStyle}>{tx("First action")}<select aria-label={tx("First action")} className="ot-input" value={start} onChange={e => change(() => setStart(Number(e.target.value)))}>
            {source.actions.map(s => <option key={s.index} value={s.index}>{s.index + 1}: {s.event_type}</option>)}
          </select></label>
          <label style={inputStyle}>{tx("Last action")}<select aria-label={tx("Last action")} className="ot-input" value={end} onChange={e => change(() => setEnd(Number(e.target.value)))}>
            {source.actions.map(s => <option key={s.index} value={s.index}>{s.index + 1}: {s.event_type}</option>)}
          </select></label>
          {(start !== 0 || end !== source.actions.length - 1) && <p className="ot-help"><Tx k={"Only actions <0/>–<1/> will be included. Other recorded actions stay outside this workflow."} c={[start + 1, end + 1]} /></p>}
          <label style={inputStyle}>{tx("Workflow name")}<input className="ot-input" maxLength={80} value={name} onChange={e => change(() => setName(e.target.value))} /></label>
          <label style={inputStyle}>{tx("Region scope")}<input className="ot-input" maxLength={16} value={region} onChange={e => change(() => setRegion(e.target.value))} placeholder={tx("unspecified or US-KY")} /></label>
          <p className="ot-help">{tx("Region is your declared scope, not an inferred building-code rule.")}</p>
          <button className="ot-btn" disabled={!eligible || !name.trim()} onClick={compile}>{tx("Compile selected actions")}</button>
        </>}
        {compiled && <div style={{ marginTop: 12 }}>
          <p>{compiled.notice}</p>
          <ul>{compiled.definition.steps.map(s => <li key={s.action}>{labels[s.action]}</li>)}</ul>
          <details><summary>{tx("Review workflow definition")}</summary><pre style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{JSON.stringify(compiled.definition, null, 2)}</pre></details>
          <button className="ot-btn ot-btn-primary" onClick={() => perform(async () => {
            await api.saveLearningWorkflow({ ...selection, name: name.trim(), source_digest: compiled.source_digest, request_id: requestId.current });
            setCompiled(null); requestId.current = null;
          }, tx("Private workflow draft saved. No project changed."))}>{tx("Save workflow draft")}</button>
        </div>}
      </fieldset>
    </details>}
    {!workflows.length && <p>{tx("No private workflow drafts saved yet.")}</p>}
    {workflows.map(workflow => <WorkflowCard key={workflow.id} workflow={workflow} active={active} memoryActive={active && settings.memory_available} busy={busy} perform={perform}
      onPreview={() => setPreviewing(workflow)} />)}
    {previewing && active && <WorkflowPreview key={`${previewing.id}:${previewing.revision}:${previewProject}`} workflow={workflows.find(w => w.id === previewing.id) || previewing} initialProject={previewProject} memoryAvailable={settings.memory_available} onClose={() => setPreviewing(null)} />}
    <Notice tone="positive">{message}</Notice><Notice tone="danger">{error}</Notice>
    {error && <button className="ot-btn" onClick={load}>{tx("Reload workflow drafts")}</button>}
  </section>;
}

function WorkflowCard({ workflow, active, memoryActive, busy, perform, onPreview }) {
  const [name, setName] = useState(workflow.name), [region, setRegion] = useState(workflow.definition.region);
  const [percent, setPercent] = useState(workflow.definition.default_waste_percent ?? ""), [enabled, setEnabled] = useState(workflow.enabled);
  const [remove, setRemove] = useState(false);
  useEffect(() => { setName(workflow.name); setRegion(workflow.definition.region); setPercent(workflow.definition.default_waste_percent ?? ""); setEnabled(workflow.enabled); }, [workflow]);
  const hasWaste = workflow.definition.steps.some(s => s.action === "condition.set_waste");
  return <article className="ot-card" style={{ padding: 12 }} aria-label={tx("Workflow {{name}}", { name: workflow.name })}>
    <h4 style={{ marginTop: 0 }}>{workflow.name}</h4>
    <p>{workflow.state === "DISABLED" ? tx("Disabled draft") : tx("Private draft")} · {workflow.definition.trade} {" "}<Tx k={"· revision <0/>. Expires"} c={[workflow.revision]} />{" "} {new Date(workflow.expires_at).toLocaleDateString(appLocale())}.</p>
    <ul>{workflow.definition.steps.map(s => <li key={s.action}>{labels[s.action]}</li>)}</ul>
    {workflow.company_standard && <p><Tx k={"Company workflow · pinned version <0/>. A changed company standard requires adoption again."} c={[workflow.company_standard.version]} /></p>}
    {memoryActive && !workflow.company_standard && <ShareMemory kind="workflow" source={workflow} active={!busy} run={perform} />}
    <button className="ot-btn" disabled={!active || !workflow.enabled || busy} onClick={onPreview}>{tx("Preview on a project")}</button>
    {active && <details style={{ marginTop: 10 }}><summary>{tx("Edit workflow draft")}</summary><fieldset disabled={busy} style={{ border: 0, padding: "12px 0" }}>
      <label style={inputStyle}>{tx("Draft name")}<input className="ot-input" value={name} maxLength={80} onChange={e => setName(e.target.value)} /></label>
      <label style={inputStyle}>{tx("Draft region")}<input disabled={!!workflow.company_standard} className="ot-input" value={region} maxLength={16} onChange={e => setRegion(e.target.value)} /></label>
      {hasWaste && <label style={inputStyle}>{tx("Suggested waste percentage")}<input disabled={!!workflow.company_standard} className="ot-input" type="number" min="0" max="100" value={percent} onChange={e => setPercent(e.target.value)} /></label>}
      <label><input type="checkbox" checked={enabled} onChange={e => setEnabled(e.target.checked)} />{tx("Enable this draft for preview")}</label>
      <div style={{ marginTop: 10 }}><button className="ot-btn" disabled={!name.trim() || !workflow.company_standard && hasWaste && percent === ""} onClick={() => perform(() => api.editLearningWorkflow(workflow.id, {
        revision: workflow.revision, name: name.trim(), enabled, definition: workflow.company_standard ? workflow.definition : { ...workflow.definition, region, default_waste_percent: hasWaste ? Number(percent) : null },
      }), tx("Workflow draft version saved."))}>{tx("Save draft changes")}</button></div>
    </fieldset></details>}
    <details style={{ marginTop: 10 }}><summary>{tx("Workflow definition")}</summary><pre style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{JSON.stringify(workflow.definition, null, 2)}</pre></details>
    <button className="ot-btn" disabled={busy} style={{ marginTop: 10 }} onClick={() => setRemove(true)}>{tx("Delete workflow draft")}</button>
    {remove && <div role="alert"><p>{tx("Delete this workflow and its version history?")}</p>
      <button className="ot-btn" disabled={busy} onClick={() => perform(() => api.deleteLearningWorkflow(workflow.id, workflow.revision), tx("Workflow draft deleted."))}>{tx("Confirm workflow deletion")}</button>{" "}
      <button className="ot-btn" onClick={() => setRemove(false)}>{tx("Cancel")}</button>
    </div>}
  </article>;
}

function WorkflowPreview({ workflow, memoryAvailable, onClose, initialProject = '' }) {
  const [projects, setProjects] = useState([]), [projectId, setProjectId] = useState(initialProject), [context, setContext] = useState(null);
  const [targets, setTargets] = useState([]), [tags, setTags] = useState({}), [rows, setRows] = useState({});
  const [percent, setPercent] = useState(workflow.definition.default_waste_percent ?? ""), [reviewed, setReviewed] = useState(false);
  const [preview, setPreview] = useState(null), [error, setError] = useState(""), [busy, setBusy] = useState(false);
  const generation = useRef(0), form = useRef(0);
  const rename = workflow.definition.steps.some(s => s.action === "condition.set_finish_tag"), waste = workflow.definition.steps.some(s => s.action === "condition.set_waste");
  useEffect(() => { let live = true; api.listProjects().then(result => { if (live) setProjects(result); }).catch(e => { if (live) setError(e.message); }); return () => { live = false; }; }, []);
  const [approval, setApproval] = useState(null), [result, setResult] = useState(null);
  const [remembered, setRemembered] = useState(null), [memoryReference, setMemoryReference] = useState(null);
  const requests = useRef({});
  function invalidate() { setPreview(null); setApproval(null); setResult(null); requests.current = {}; }
  const refresh = useCallback(async () => {
    const current = ++generation.current; form.current += 1; setContext(null); setRemembered(null); setMemoryReference(null); setPreview(null); setApproval(null); setResult(null); requests.current = {}; setTargets([]); setTags({}); setRows({}); setReviewed(false); setError("");
    if (!projectId) return;
    try { const value = await api.learningWorkflowContext(projectId); if (current === generation.current) setContext(value); }
    catch (e) { if (current === generation.current) setError(e.message); }
  }, [projectId]);
  useEffect(() => { refresh(); return () => { generation.current += 1; }; }, [refresh]);
  useEffect(() => { invalidate(); setReviewed(false); form.current += 1; }, [workflow.revision]);
  function change(fn) { fn(); form.current += 1; invalidate(); }
  async function run() {
    const current = form.current; setBusy(true); setError(""); setPreview(null); setApproval(null); setResult(null);
    try {
      const body = { project_id: projectId, project_seq: context.seq, workflow_revision: workflow.revision,
        inputs: { condition_ids: targets, finish_tags: rename ? Object.fromEntries(targets.map(id => [id, tags[id]])) : {},
          row_keys: waste ? Object.fromEntries(targets.map(id => [id, rows[id] || []])) : {}, waste_percent: waste ? Number(percent) : null,
          region: workflow.definition.region, specifications_reviewed: reviewed, memory_reference: memoryReference } };
      requests.current.preview ||= crypto.randomUUID();
      const result = await (workflow.approval_available
        ? api.createWorkflowPreview({ ...body, workflow_id: workflow.id, request_id: requests.current.preview })
        : api.previewLearningWorkflow(workflow.id, body));
      if (current === form.current) setPreview(result);
    } catch (e) { if (current === form.current) setError(e.message); }
    finally { setBusy(false); }
  }
  async function loadMemory() {
    const current = form.current; setBusy(true); setError("");
    try { const value = await api.resolveLearningMemory({ trade: workflow.definition.trade, region: workflow.definition.region });
      if (current === form.current) setRemembered(value);
    } catch (e) { if (current === form.current) setError(e.message); }
    finally { setBusy(false); }
  }
  async function approve() {
    const current = form.current; setBusy(true); setError("");
    requests.current.approve ||= crypto.randomUUID();
    try {
      const value = await api.approveWorkflowPreview(preview.id, { request_id: requests.current.approve, approval_digest: preview.approval_digest });
      if (current === form.current) setApproval(value);
    } catch (e) { if (current === form.current) setError(e.message); }
    finally { setBusy(false); }
  }
  async function apply() {
    const current = form.current; setBusy(true); setError("");
    requests.current.apply ||= crypto.randomUUID();
    try {
      const value = await api.applyWorkflowPreview(preview.id, { request_id: requests.current.apply, approval_digest: preview.approval_digest, nonce: approval.nonce });
      if (current === form.current) { setResult(value); setPreview(null); setApproval(null); }
    } catch (e) { if (current === form.current) setError(e.message); }
    finally { setBusy(false); }
  }
  async function undo() {
    setBusy(true); setError("");
    try { await api.revertProject(result.project_id, { group_id: result.group_id }); await refresh(); }
    catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }
  return <section className="ot-card" style={{ padding: 12 }} aria-label={tx("Workflow project preview")}>
    <h4>{tx("Preview:")}{" "}{workflow.name}</h4>
    <p>{workflow.approval_available ? tx("Review the exact changes, approve them, then apply them. Approval expires after 15 minutes.") : tx("This preview cannot apply changes.")}{" "}{tx("Check this project's specifications and inputs before every preview.")}</p>
    {workflow.approval_available && <p className="ot-help">{tx("Preview details and approvals stay in your private records until the draft expires or you delete it. Deleting learning records will not undo applied project edits.")}</p>}
    <fieldset disabled={busy || !!result} style={{ padding: 0, border: 0 }}>
      <label style={inputStyle}>{tx("Target project")}<select aria-label={tx("Target project")} className="ot-input" value={projectId} onChange={e => setProjectId(e.target.value)}>
        <option value="">{tx("Choose a project")}</option>{projects.map(p => <option key={p.id} value={p.id}>{p.name || p.id}</option>)}
      </select></label>
      {context?.truncated && <p>{tx("Only the first 200 conditions are listed.")}</p>}
      {context?.conditions.filter(c => c.trade === workflow.definition.trade).map(condition => {
        const selected = targets.includes(condition.id);
        return <div key={condition.id} style={{ borderTop: "1px solid var(--ink-faint)", padding: "8px 0" }}>
          <label><input type="checkbox" checked={selected} disabled={!selected && targets.length >= 20} onChange={e => change(() => {
            setTargets(old => e.target.checked ? [...old, condition.id] : old.filter(id => id !== condition.id));
            setTags(old => ({ ...old, [condition.id]: old[condition.id] ?? condition.finish_tag }));
          })} />{condition.finish_tag || condition.id}</label>
          {selected && rename && <label style={inputStyle}>{tx("New finish tag for")}{" "}{condition.finish_tag}<input className="ot-input" maxLength={80} value={tags[condition.id] || ""}
            onChange={e => change(() => setTags(old => ({ ...old, [condition.id]: e.target.value })))} /></label>}
          {selected && waste && <fieldset style={{ border: 0 }}><legend>{tx("Material rows to change")}</legend>{condition.rows.map(row => <label key={row.key} style={{ display: "block" }}>
            <input type="checkbox" checked={(rows[condition.id] || []).includes(row.key)} onChange={e => change(() => setRows(old => ({ ...old,
              [condition.id]: e.target.checked ? [...(old[condition.id] || []), row.key] : (old[condition.id] || []).filter(key => key !== row.key),
            })))} />{row.item}{" "}{tx("· current")}{" "}{row.waste_percent}%
          </label>)}</fieldset>}
        </div>;
      })}
      {waste && <label style={inputStyle}>{tx("Waste percentage for selected rows")}<input className="ot-input" type="number" min="0" max="100" value={percent} onChange={e => change(() => { setPercent(e.target.value); setMemoryReference(null); })} /></label>}
      {memoryAvailable && waste && workflow.definition.region !== "unspecified" && <div style={{ marginBottom: 12 }}>
        <button className="ot-btn" onClick={loadMemory}>{tx("Find remembered allowance")}</button>
        {remembered && <div><p className="ot-help">{remembered.notice}</p>
          {remembered.selected ? <><p>{remembered.selected.reference.kind === "company" ? tx("Company standard") : tx("Private preference")}{" "}{tx("· version")}{" "}{remembered.selected.reference.version}: {remembered.selected.value}%</p>
            <button className="ot-btn" onClick={() => change(() => { setPercent(String(remembered.selected.value)); setMemoryReference(remembered.selected.reference); })}>{tx("Use remembered allowance")}</button></>
            : <p>{tx("No remembered allowance for this exact trade and region.")}</p>}
        </div>}
        {memoryReference && <p>{tx("This preview will verify the selected memory version again before applying.")}</p>}
      </div>}
      <label style={{ display: "flex", alignItems: "flex-start", gap: 8 }}><input type="checkbox" checked={reviewed} onChange={e => change(() => setReviewed(e.target.checked))} />
        <Tx k={"I reviewed this project's specifications and the workflow's <0/> scope."} c={[workflow.definition.region]} /></label>
      <button className="ot-btn ot-btn-primary" style={{ marginTop: 10 }} disabled={!context || !targets.length || !reviewed || waste && percent === "" || !workflow.enabled} onClick={run}>{tx("Preview selected changes")}</button>
    </fieldset>
    {preview && <div role="status"><h5>{preview.id ? tx("Proposed changes") : tx("Proposed changes · preview only")}</h5>
      <p>{preview.operation_count}{" "}{tx("conditions would change.")}{" "}{preview.notice}</p>
      <ul>{preview.changes.map(c => <li key={c.condition_id}>{c.finish_tag}<ul>{c.fields.map((field, i) =>
        <li key={i}>{field.field === "waste_percent" ? tx("{{v1}} · waste", { v1: field.row_label || tx("Material row") }) : tx("Finish tag")}: {String(field.before)}{field.field === "waste_percent" ? '%' : ''} → {String(field.after)}{field.field === "waste_percent" ? '%' : ''}</li>)}</ul></li>)}</ul>
      <p className="ot-help"><Tx k={"Based on project revision <0/>. Refresh and preview again after edits."} c={[preview.project_seq]} /></p>
      {preview.id && !approval && <button className="ot-btn" disabled={busy} onClick={approve}>{tx("Approve these exact changes")}</button>}
      {approval && <div><p>{tx("Approved for this preview only. Applying will change the selected conditions.")}</p>
        <button className="ot-btn ot-btn-primary" disabled={busy} onClick={apply}>{tx("Apply approved changes")}</button></div>}
    </div>}
    {result && <div role="status"><p><Tx k={"Applied changes to <0/> conditions. Project revision"} c={[result.operation_count]} />{" "} {result.seq}.</p>
      <button className="ot-btn" disabled={busy} onClick={undo}>{tx("Undo this workflow")}</button>
      <p className="ot-help">{tx("Undo will refuse if later edits conflict with these changes.")}</p></div>}
    <Notice tone="danger">{error}</Notice>
    <div style={{ display: "flex", flexWrap: "wrap", gap: 8, marginTop: 10 }}>
      <button className="ot-btn" disabled={busy || !projectId} onClick={refresh}>{tx("Refresh project conditions")}</button>
      <button className="ot-btn" disabled={busy} onClick={onClose}>{tx("Close preview")}</button>
    </div>
  </section>;
}
