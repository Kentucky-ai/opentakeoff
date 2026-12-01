import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import Notice from "./Notice.jsx";
import { findTrade, useTradeCatalog } from "../lib/tradeCatalog.js";
import { tx, appLocale } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

// The trades a preference can be saved for (backend learning_events.TRADES), offered only for General and the trades the
// company bids (owner 2026-10-31: nothing of a trade they did not pick shows). Catalog id -> learning key.
const LEARNING_TRADES = ["general", "flooring", "paint", "drywall", "ceiling", "wallcovering", "casework"];
const LEARNING_KEY = { "acoustical ceiling": "ceiling", "wall covering": "wallcovering" };
export function learningTrades(catalog, companyTrades) {
  const mine = (companyTrades || []).map((t) => { const id = findTrade(catalog, t)?.id || t; return LEARNING_KEY[id] || id; });
  return LEARNING_TRADES.filter((t) => t === "general" || mine.includes(t));
}
const style = { display: "grid", gap: 5, marginBottom: 10 };
const actions = { "condition.set_finish_tag": "Rename selected condition tags", "condition.set_waste": "Set waste on selected material rows" };
function Content({ content }) {
  return content?.definition ? <><ol>{content.definition.steps.map(step => <li key={step.action}>{actions[step.action]}</li>)}</ol>
    {content.definition.default_waste_percent != null && <p>{tx("Suggested waste percentage:")}{" "}{content.definition.default_waste_percent}%</p>}</>
    : <p>{tx("Waste allowance:")}{" "}{content?.value}%</p>;
}

export function ShareMemory({ kind, source, active, run }) {
  const [confirm, setConfirm] = useState(false), request = useRef(null);
  return <div style={{ marginTop: 8 }}>
    {!confirm ? <button className="ot-btn" disabled={!active} onClick={() => { request.current = crypto.randomUUID(); setConfirm(true); }}>{tx("Propose company standard")}</button>
      : <div role="alert"><p>{tx("Share this version's scope and settings with company administrators for review? This shares a frozen copy; private action history is excluded. Published copies remain if you delete your private source.")}</p>
        <button className="ot-btn" disabled={!active} onClick={async () => {
          if (await run(() => api.proposeCompanyStandard({ source_kind: kind, source_id: source.id, source_revision: source.revision, request_id: request.current }), tx("Snapshot submitted for manager review."))) setConfirm(false);
        }}>{tx("Submit for manager review")}</button>{" "}<button className="ot-btn" onClick={() => setConfirm(false)}>{tx("Cancel sharing")}</button></div>}
  </div>;
}

export default function LearningMemory({ settings, reload }) {
  const [preferences, setPreferences] = useState([]), [standards, setStandards] = useState([]), [pending, setPending] = useState([]), [review, setReview] = useState([]), [candidates, setCandidates] = useState([]);
  const catalog = useTradeCatalog(api.trades);
  const trades = learningTrades(catalog.trades, catalog.company.trades);
  const [trade, setTrade] = useState("general"), [region, setRegion] = useState(""), [value, setValue] = useState("");
  const [source, setSource] = useState(null), [error, setError] = useState(""), [notice, setNotice] = useState(""), [busy, setBusy] = useState(false);
  const generation = useRef(0), request = useRef(null);
  const active = settings.memory_available && settings.company_enabled && settings.state === "ENABLED";
  const load = useCallback(async () => {
    const current = ++generation.current;
    try {
      const [prefs, company, requests, queue, patterns] = await Promise.all([api.learningPreferences(), api.learningCompanyStandards(), api.learningPublications(),
        settings.can_manage ? api.learningCompanyReview() : Promise.resolve({ requests: [] }),
        active ? api.learningPatterns() : Promise.resolve({ patterns: [] })]);
      if (generation.current !== current) return;
      setPreferences(prefs.preferences); setStandards(company.standards); setPending(requests.requests); setReview(queue.requests);
      setCandidates(patterns.patterns.filter(p => p.steps.filter(s => s.action === "condition.waste_changed").length === 1));
    } catch (e) { if (generation.current === current) setError(e.message); }
  }, [settings.can_manage, active]);
  useEffect(() => { load(); return () => { generation.current += 1; }; }, [load, settings]);
  async function run(fn, message) {
    setBusy(true); setError(""); setNotice("");
    try { await fn(); await load(); await reload(); setNotice(message); return true; }
    catch (e) { setError(e.message); return false; }
    finally { setBusy(false); }
  }
  function change(fn) { fn(); setSource(null); request.current = null; }
  if (!settings.memory_available && !preferences.length && !standards.length && !pending.length) return null;
  return <section aria-labelledby="learning-memory-title" style={{ display: "grid", gap: 12 }}>
    <h3 id="learning-memory-title">{tx("Private preferences and company standards")}</h3>
    <p className="ot-help">{tx("These remembered settings help prepare a reviewed workflow. They never change existing conditions or replace your current waste defaults. Project specifications come first; an approved company allowance takes precedence over a private preference for the same trade and region.")}</p>
    {active && <details><summary>{tx("Remember a waste preference")}</summary>
      <fieldset disabled={busy} style={{ border: 0, padding: "12px 0" }}>
        <label style={style}>{tx("Preference trade")}<select aria-label={tx("Preference trade")} className="ot-input" value={trade} onChange={e => change(() => setTrade(e.target.value))}>{trades.map(t => <option key={t}>{t}</option>)}</select></label>
        <label style={style}>{tx("Preference region")}<input className="ot-input" value={region} placeholder={tx("US-KY")} maxLength={16} onChange={e => change(() => setRegion(e.target.value))} /></label>
        <label style={style}>{tx("Remembered waste percentage")}<input className="ot-input" type="number" min="0" max="100" value={value} onChange={e => change(() => setValue(e.target.value))} /></label>
        <p className="ot-help">{tx("Choose the exact region yourself. This is a personal preference, not a building-code determination.")}</p>
        {source && <p>{tx("From a reviewed repeated pattern. Nothing is saved until you confirm below.")}</p>}
        <button className="ot-btn" disabled={value === "" || !/^[A-Z]{2}(?:-[A-Z0-9]{1,8})?$/.test(region)} onClick={() => {
          request.current ||= crypto.randomUUID();
          run(() => api.saveLearningPreference({ trade, region, value: Number(value), request_id: request.current,
            ...(source ? { pattern_id: source.id, pattern_revision: source.revision } : {}) }), tx("Private preference saved."));
        }}>{tx("Save private preference")}</button>
        {candidates.map(pattern => {
          const step = pattern.steps.find(s => s.action === "condition.waste_changed");
          return <div key={pattern.id} style={{ marginTop: 10 }}><p><Tx k={"Repeated <0/> waste setting: <1/>% across <2/> projects and <3/> work windows."} c={[step.trade, step.waste_percent, pattern.project_count, pattern.occurrence_count]} /></p>
            <button className="ot-btn" onClick={() => { setTrade(step.trade); setValue(String(step.waste_percent)); setRegion(""); setSource(pattern); request.current = null; }}>{tx("Review this preference suggestion")}</button></div>;
        })}
      </fieldset>
    </details>}
    {preferences.map(preference => <Preference key={`${preference.id}:${preference.revision}`} preference={preference} active={active && !busy} run={run} />)}
    {pending.filter(p => p.state === "PENDING").map(p => <article className="ot-card" key={p.id} style={{ padding: 12 }}>
      <p><Tx k={"Pending company review: <0/> · <1/> · <2/> · source revision"} c={[p.name, p.trade, p.region]} />{" "} {p.source_revision}</p>
      <button className="ot-btn" disabled={busy} onClick={() => run(() => api.withdrawLearningPublication(p.id, p.revision), tx("Publication request withdrawn."))}>{tx("Withdraw request")}</button>
    </article>)}
    <h4>{tx("Published company standards")}</h4>
    {!standards.length && <p>{tx("No published company standards.")}</p>}
    {standards.map(standard => <Standard key={`${standard.id}:${standard.revision}`} standard={standard} manager={settings.can_manage} active={active && !busy} busy={busy} run={run} />)}
    {settings.can_manage && <><h4>{tx("Company review queue")}</h4>
      <p className="ot-help">{tx("Requests contain deliberately shared snapshots. Personal action history is not included. Source edits do not change a submitted snapshot.")}</p>
      {review.map(item => <Review key={item.id} item={item} standards={standards} active={active && !busy} run={run} />)}
      {!review.length && <p>{tx("No pending company reviews.")}</p>}</>}
    <Notice tone="positive">{notice}</Notice><Notice tone="danger">{error}</Notice>
  </section>;
}

function Preference({ preference: p, active, run }) {
  const [value, setValue] = useState(String(p.value)), [remove, setRemove] = useState(false);
  return <article className="ot-card" aria-label={tx("Private preference {{trade}} {{region}}", { trade: p.trade, region: p.region })} style={{ padding: 12 }}>
    <h4>{p.trade} · {p.region}{" "}{tx("· private waste preference")}</h4>
    <p><Tx k={"Revision <0/>. Expires"} c={[p.revision]} />{" "} {new Date(p.expires_at).toLocaleDateString(appLocale())}.</p>
    <label style={style}>{tx("Private waste percentage")}<input className="ot-input" type="number" min="0" max="100" value={value} disabled={!active} onChange={e => setValue(e.target.value)} /></label>
    <button className="ot-btn" disabled={!active || value === "" || Number(value) === p.value} onClick={() => run(() => api.editLearningPreference(p.id, { revision: p.revision, value: Number(value) }), tx("Private preference updated."))}>{tx("Save preference changes")}</button>
    <ShareMemory kind="preference" source={p} active={active} run={run} />
    <details><summary>{tx("Preference history")}</summary>{p.versions?.map(v => <p key={v.revision}>{tx("Revision")}{" "}{v.revision}: {v.value}% · {v.source_kind}</p>)}</details>
    <button className="ot-btn" onClick={() => setRemove(true)}>{tx("Delete preference")}</button>
    {remove && <div role="alert"><p>{tx("Delete this preference and its private history? Pending sharing requests will be cancelled.")}</p>
      <button className="ot-btn" onClick={() => run(() => api.deleteLearningPreference(p.id, p.revision), tx("Private preference deleted."))}>{tx("Confirm preference deletion")}</button></div>}
  </article>;
}

function Standard({ standard: s, manager, active, busy, run }) {
  const [version, setVersion] = useState(s.current_version), [enabled, setEnabled] = useState(s.enabled), request = useRef(null);
  const selected = s.versions.find(v => v.version === version);
  return <article className="ot-card" aria-label={tx("Company standard {{name}} {{region}}", { name: s.name, region: s.region })} style={{ padding: 12 }}>
    <h4>{s.name} · {s.trade} · {s.region}</h4><p>{s.enabled ? tx("Published") : tx("Withdrawn")} {" "}<Tx k={"· pinned version <0/> · revision <1/>. Expires"} c={[s.current_version, s.revision]} />{" "} {new Date(s.expires_at).toLocaleDateString(appLocale())}.</p>
    <Content content={s.content} />
    {s.kind === "workflow" && <button className="ot-btn" disabled={!active || !s.enabled} onClick={() => {
      request.current ||= crypto.randomUUID();
      run(() => api.adoptCompanyWorkflow(s.id, { revision: s.revision, request_id: request.current }), tx("Company version saved to your private workflow library. Choose a project and review before applying."));
    }}>{tx("Save this company workflow for me")}</button>}
    {manager && <details><summary>{tx("Review and pin a company version")}</summary>
      <label style={style}>{tx("Published version")}<select aria-label={tx("Published version")} className="ot-input" value={version} disabled={busy} onChange={e => setVersion(Number(e.target.value))}>{s.versions.map(v => <option key={v.version} value={v.version}>{tx("Version")}{" "}{v.version}</option>)}</select></label>
      <Content content={selected?.content} />
      <label><input type="checkbox" checked={enabled} disabled={busy} onChange={e => setEnabled(e.target.checked)} />{tx("Enable this company standard")}</label>
      <button className="ot-btn" disabled={busy || enabled && !active || version === s.current_version && enabled === s.enabled} onClick={() => run(() => api.pinCompanyStandard(s.id, { revision: s.revision, version, enabled }), tx("Company version pin saved. Existing project conditions were not changed."))}>{tx("Save company version")}</button>
    </details>}
    <details><summary>{tx("Company approval history")}</summary>{s.history.map(h => <p key={h.revision}><Tx k={"Revision <0/>: version"} c={[h.revision]} />{" "} {h.version} · {h.enabled ? 'enabled' : 'withdrawn'} · {new Date(h.changed_at).toLocaleString(appLocale())}</p>)}</details>
  </article>;
}

function Review({ item, standards, active, run }) {
  const choices = standards.filter(s => s.kind === item.source_kind && s.trade === item.trade && s.region === item.region);
  const [target, setTarget] = useState(item.source_kind === "preference" && choices.length ? choices[0].id : ""), [checked, setChecked] = useState(false);
  const request = useRef({}), selected = choices.find(s => s.id === target);
  function decide(decision) {
    request.current[decision] ||= crypto.randomUUID();
    run(() => api.decideCompanyStandard(item.id, { revision: item.revision, request_id: request.current[decision], decision,
      ...(target ? { standard_id: target, standard_revision: selected.revision } : {}) }), decision === "approve" ? tx("Company standard published.") : tx("Publication request rejected."));
  }
  return <article className="ot-card" aria-label={tx("Review {{name}} {{region}}", { name: item.name, region: item.region })} style={{ padding: 12 }}>
    <h5>{item.name} · {item.trade} · {item.region}{" "}{tx("· source revision")}{" "}{item.source_revision}</h5>
    <label style={style}>{tx("Publication target")}<select aria-label={tx("Publication target")} className="ot-input" value={target} disabled={!active} onChange={e => { setTarget(e.target.value); setChecked(false); request.current = {}; }}>
      <option value="">{tx("New company standard")}</option>{choices.map(s => <option key={s.id} value={s.id}>{s.name}{" "}{tx("· current version")}{" "}{s.current_version}</option>)}
    </select></label>
    {selected && <div><p>{tx("Current company setting:")}</p><Content content={selected.content} /></div>}
    <p>{tx("Proposed shared snapshot:")}</p><Content content={item.content} />
    <label><input type="checkbox" checked={checked} disabled={!active} onChange={e => setChecked(e.target.checked)} />{tx("I reviewed the shared scope and changes.")}</label>
    <div><button className="ot-btn" disabled={!active || !checked} onClick={() => decide("approve")}>{tx("Approve company standard")}</button>{" "}
      <button className="ot-btn" disabled={!active} onClick={() => decide("reject")}>{tx("Reject request")}</button></div>
  </article>;
}
