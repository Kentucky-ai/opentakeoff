import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { api } from "../api.js";
import { useAuth } from "../auth.jsx";
import Notice from "./Notice.jsx";
import LearningWorkflows from "./LearningWorkflows.jsx";
import LearningMemory from "./LearningMemory.jsx";
import { tx, appLocale } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

const labels = {
  idle: "No completed edits for ten minutes.", lease_expired: "The connection stopped renewing this session.",
  duration_limit: "This session reached its 45-minute limit.", event_limit: "This session reached 100 actions.",
  project_changed: "You switched projects.", new_session: "A new session started.",
  company_disabled: "Your company paused learning.", learning_paused: "You paused learning.",
  learning_revoked: "You deleted your learning records.", record_limit: "Your saved action limit was reached.",
  pause: "You paused this demonstration.",
};

function useLearning() {
  const { user } = useAuth() || {};
  const [data, setData] = useState(null), [error, setError] = useState("");
  const key = user?.user_id || user?.email || user?.name;
  // a seat with no account identity (the local, single-person copy) has no learning record to read
  const allowed = ["precon_manager", "lead", "estimator", "owner"].includes(user?.role) && !!user?.user_id;
  const generation = useRef(0);
  const load = useCallback(async () => {
    const current = generation.current;
    try {
      const result = await api.learningSettings();
      if (current === generation.current) { setData(result); setError(""); }
      return result;
    } catch (e) { if (current === generation.current) setError(e.message); }
  }, []);
  useEffect(() => {
    generation.current += 1;
    setData(null); setError("");
    if (allowed) load();
    return () => { generation.current += 1; };
  }, [key, allowed, load]);
  return { data, error, setError, load, user };
}

export function LearningSettings() {
  const { data, error, setError, load, user } = useLearning();
  const [busy, setBusy] = useState(false), [agreed, setAgreed] = useState(false);
  const [remove, setRemove] = useState(false), [removeCompany, setRemoveCompany] = useState(false), [message, setMessage] = useState("");
  const [companyAllowed, setCompanyAllowed] = useState(false), [days, setDays] = useState(30);
  useEffect(() => {
    if (data) { setCompanyAllowed(data.company_enabled); setDays(data.retention_days); }
  }, [data]);
  async function act(work, success) {
    setBusy(true); setError(""); setMessage("");
    try { await work(); setMessage(success); await load(); setAgreed(false); setRemove(false); }
    catch (e) { setError(e.message); await load(); }
    finally { setBusy(false); }
  }
  const change = state => act(() => api.setLearningSettings({ state, revision: data.revision,
    ...(state === "ENABLED" ? { consent_version: data.consent_version } : {}) }),
    state === "REVOKED" ? tx("Your private learning records were deleted. Learning is off.") : tx("Learning settings saved."));
  if (!data?.available) return error ? <Notice tone="danger">{error}</Notice> : null;
  const enabled = data.state === "ENABLED", limited = data.event_count >= data.event_limit;
  return <section className="ot-card" aria-labelledby="learning-title">
    <div className="ot-card-head"><div><h2 id="learning-title">{tx("Private workflow learning")}</h2>
      <p>{tx("Remember useful work patterns while you estimate. Participation is optional.")}</p></div></div>
    <div className="ot-card-body" style={{ display: "grid", gap: 14 }}>
      <p style={{ margin: 0 }} role="status">{!data.recording_available ? tx("Recording is disabled for this workspace.") : !data.company_enabled ? tx("Your company has not permitted learning.") :
        limited ? tx("Recording paused: your saved action limit has been reached.") : enabled ? tx("Learning is on.") : tx("Learning is off.")}
        {" " + tx("{{event_count2}} of {{event_limit2}} actions retained for up to {{retention_days}} days.", { event_count2: data.event_count.toLocaleString(appLocale()), event_limit2: data.event_limit.toLocaleString(appLocale()), retention_days: data.retention_days })}</p>
      <p className="ot-help" style={{ margin: 0 }}>{data.consent_text}</p>
      {data.agent_available && <p className="ot-help">{tx("When you ask the assistant about saved workflows, it can read your workflow names, supported actions and scoped allowances through your company's configured AI provider. Your chat follows the existing chat history settings. Review and approval stay in this app.")}</p>}
      {data.can_manage && <fieldset style={{ padding: 12, border: "1px solid var(--ink-faint)" }}>
        <legend>{tx("Company permission")}</legend>
        <label style={{ display: "flex", alignItems: "center", gap: 8 }}><input type="checkbox" checked={companyAllowed}
          disabled={busy} onChange={e => setCompanyAllowed(e.target.checked)} />{tx("Allow employees to opt in individually")}</label>
        <label style={{ display: "flex", gap: 8, alignItems: "center", margin: "12px 0" }}>{tx("Keep action records for")}
          <select className="ot-input" style={{ width: "auto" }} value={days} disabled={busy} onChange={e => setDays(Number(e.target.value))}>
            {[7, 30, 90].map(n => <option key={n} value={n}>{n}{" "}{tx("days")}</option>)}
          </select></label>
        <button className="ot-btn" disabled={busy || !data.recording_available || companyAllowed === data.company_enabled && days === data.retention_days}
          onClick={() => act(() => api.setLearningPolicy({ enabled: companyAllowed, retention_days: days,
            revision: data.policy_revision }), tx("Company permission saved. Each estimator still chooses whether to participate."))}>{tx("Save company permission")}</button>
        {data.policy_revision > 0 && <div style={{ marginTop: 12 }}>
          <button className="ot-btn" disabled={busy} onClick={() => act(async () => {
            const summary = await api.companyLearningExport();
            const url = URL.createObjectURL(new Blob([JSON.stringify(summary, null, 2)], { type: "application/json" }));
            const a = document.createElement("a"); a.href = url; a.download = "company-learning-summary.json"; a.click();
            setTimeout(() => URL.revokeObjectURL(url), 1000);
          }, tx("Company totals exported. Individual action histories stay private."))}>{tx("Export company summary")}</button>{" "}
          <button className="ot-btn" disabled={busy} onClick={() => setRemoveCompany(true)}>{tx("Delete company learning records")}</button>
          {removeCompany && <div role="alert"><p>{tx("Delete everyone's learning actions, preferences, private workflows, pending requests and published company standards, and disable company learning? Estimates and drawings stay intact.")}</p>
            <button className="ot-btn" disabled={busy} onClick={() => act(async () => {
              await api.deleteCompanyLearning(data.policy_revision); setRemoveCompany(false);
            }, tx("Company learning records deleted. Everyone must opt in again before recording resumes."))}>{tx("Confirm company deletion")}</button>{" "}
            <button className="ot-btn" disabled={busy} onClick={() => setRemoveCompany(false)}>{tx("Cancel")}</button>
          </div>}
        </div>}
      </fieldset>}
      {!enabled && user?.role !== "owner" && data.company_enabled && data.recording_available && <>
        <label style={{ display: "flex", alignItems: "flex-start", gap: 8 }}><input type="checkbox" checked={agreed} disabled={busy}
          onChange={e => setAgreed(e.target.checked)} />{tx("I agree to the private action recording described above.")}</label>
        <button className="ot-btn ot-btn-primary" disabled={busy || !agreed} onClick={() => change("ENABLED")}>{tx("Enable private learning")}</button>
      </>}
      <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
        {enabled && <button className="ot-btn" disabled={busy} onClick={() => change("PAUSED")}>{tx("Pause learning")}</button>}
        <button className="ot-btn" disabled={busy} onClick={() => act(async () => {
          const saved = await api.learningExport();
          const url = URL.createObjectURL(new Blob([JSON.stringify(saved, null, 2)], { type: "application/json" }));
          const a = document.createElement("a"); a.href = url; a.download = "my-learning-records.json";
          a.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
        }, tx("Your private records were downloaded."))}>{tx("Export my records")}</button>
        <button className="ot-btn" disabled={busy} onClick={() => setRemove(true)}>{tx("Delete my records and turn off")}</button>
      </div>
      {remove && <div role="alert" style={{ border: "1px solid var(--ink-faint)", padding: 12 }}>
        <p>{tx("Delete your saved learning actions, preferences, private workflows and pending publication requests? Published company standards remain until a manager withdraws them or they expire. Your drawings, estimates and ordinary edit history stay intact.")}</p>
        <button className="ot-btn" disabled={busy} onClick={() => change("REVOKED")}>{tx("Confirm deletion")}</button>{" "}
        <button className="ot-btn" disabled={busy} onClick={() => setRemove(false)}>{tx("Cancel")}</button>
      </div>}
      <p className="ot-help" style={{ margin: 0 }}>{tx("Demonstration drafts expire after seven days. Nothing is shared with other companies. Recording does not train a model or automatically change an estimate.")}</p>
      <LearningPatterns data={data} reload={load} />
      <LearningMemory settings={data} reload={load} />
      <LearningWorkflows settings={data} reloadSettings={load} />
      <Notice tone="positive">{message}</Notice><Notice tone="danger">{error}</Notice>
    </div>
  </section>;
}

const stepLabels = {
  "condition.created": tx("Create a condition"),
  "condition.finish_changed": tx("Choose its finish"),
  "condition.waste_changed": tx("Set its waste percentage"),
  "condition.assembly_changed": tx("Choose its assembly"),
};

function LearningPatterns({ data, reload }) {
  const [patterns, setPatterns] = useState([]), [error, setError] = useState("");
  const [busy, setBusy] = useState(false), [notice, setNotice] = useState("");
  const [suggestionChoice, setSuggestionChoice] = useState(data.suggestions_enabled);
  useEffect(() => setSuggestionChoice(data.suggestions_enabled), [data]);
  const generation = useRef(0);
  const load = useCallback(async () => {
    const current = ++generation.current;
    try {
      const result = await api.learningPatterns();
      if (current === generation.current) { setPatterns(result.patterns); setError(""); }
    } catch (e) { if (current === generation.current) setError(e.message); }
  }, []);
  useEffect(() => { load(); return () => { generation.current += 1; }; }, [load, data.revision]);
  async function run(work, message) {
    setBusy(true); setError(""); setNotice("");
    try { await work(); await reload(); await load(); setNotice(message); return true; }
    catch (e) {
      const latest = await reload();
      setSuggestionChoice(latest?.suggestions_enabled ?? data.suggestions_enabled);
      await load(); setError(e.message); return false;
    }
    finally { setBusy(false); }
  }
  const canSave = data.recording_available && data.company_enabled && data.state === "ENABLED";
  return <section aria-labelledby="learning-patterns-title" style={{ display: "grid", gap: 12 }}>
    <h3 id="learning-patterns-title">{tx("Private pattern suggestions")}</h3>
    <label style={{ display: "flex", gap: 8, alignItems: "flex-start" }}>
      <input type="checkbox" checked={suggestionChoice} disabled={busy || !data.suggestions_enabled && !canSave}
        onChange={async e => {
          const enabled = e.target.checked;
          setSuggestionChoice(enabled);
          await run(() => api.setLearningSuggestions({ enabled, revision: data.revision }), tx("Suggestion preference saved."));
        }} />
      {tx("Suggest repeated work patterns from my private action records")}
    </label>
    <p className="ot-help" style={{ margin: 0 }}>{tx("Checks run daily while learning and suggestions are on. At least three separate work windows across two projects are required. You receive at most one suggestion per week. Supported patterns currently cover condition finish, waste and assembly edits.")}</p>
    {data.analysis_status === "needs_retry" && <Notice tone="danger">{tx("Pattern checks stopped after repeated errors. Turn suggestions off and on to retry.")}</Notice>}
    {patterns.length === 0 && <p style={{ margin: 0 }}>{tx("No pattern suggestions yet.")}</p>}
    {patterns.map(pattern => <article className="ot-card" key={pattern.id} aria-label={tx("Private pattern suggestion")} style={{ padding: 12 }}>
      <h4 style={{ marginTop: 0 }}>{pattern.state === "SAVED_DRAFT" ? tx("Saved private pattern draft") : tx("Repeated condition edits")}</h4>
      <p>{pattern.explanation}</p>
      <ol>{pattern.steps.map((step, index) => <li key={index}>{stepLabels[step.action] || tx("Review condition edit")}
        {step.waste_percent !== undefined ? " " + tx("({{waste_percent}}%, confirm before future use)", { waste_percent: step.waste_percent }) : ""} — {step.trade}</li>)}</ol>
      <p className="ot-help">{pattern.limitations}{" "}{tx("Expires")}{" "}{new Date(pattern.expires_at).toLocaleDateString(appLocale())}.</p>
      <details><summary><Tx k={"Review supporting work (<0/> windows, <1/> projects)"} c={[pattern.occurrence_count, pattern.project_count]} /></summary>
        <ul>{pattern.evidence.filter((event, index, all) => all.findIndex(e => e.occurrence === event.occurrence) === index).map(event =>
          <li key={event.occurrence}><Link to={`/projects/${encodeURIComponent(event.project_id)}/canvas`}>{tx("Open project for window")}{" "}{event.occurrence + 1}</Link>
            {` · ${new Date(event.occurred_at).toLocaleString(appLocale())}`}</li>)}</ul>
      </details>
      {pattern.state === "SUGGESTED" && <button className="ot-btn" disabled={busy || !canSave}
        onClick={() => run(() => api.decideLearningPattern(pattern.id, "save", pattern.revision), tx("Saved as a private draft. It cannot run or change estimates."))}>{tx("Save private draft")}</button>}{" "}
      {pattern.state === "SUGGESTED" && <button className="ot-btn" disabled={busy}
        onClick={() => run(() => api.decideLearningPattern(pattern.id, "dismiss", pattern.revision), tx("Suggestion dismissed. Its cooldown respects your company's record-retention limit."))}>{tx("Dismiss suggestion")}</button>}
    </article>)}
    <Notice tone="positive">{notice}</Notice><Notice tone="danger">{error}</Notice>
    {error && <button className="ot-btn" disabled={busy} onClick={load}>{tx("Retry pattern list")}</button>}
  </section>;
}

export function LearningToolbar({ projectId, readOnly }) {
  const { data, error, setError, load } = useLearning();
  const [busy, setBusy] = useState(false);
  const current = data?.sessions.find(s => s.project_id === projectId);
  const active = data?.sessions.find(s => s.state === "RECORDING");
  const latest = useRef(null);
  const pendingStart = useRef(null);
  latest.current = active;
  useEffect(() => {
    pendingStart.current = null;
    // Leaving this project or hiding/closing the tab stops renewing its lease.
    // The server enforces expiry even if the browser cannot deliver this pause.
    const pause = () => {
      const session = latest.current;
      if (session?.project_id === projectId) api.teachSession(session.id, "pause", projectId).catch(() => {});
    };
    const visibility = () => {
      const session = latest.current;
      if (document.hidden && session?.project_id === projectId) {
        api.teachSession(session.id, "pause", projectId).then(load).catch(() => {});
      }
    };
    document.addEventListener("visibilitychange", visibility);
    return () => { document.removeEventListener("visibilitychange", visibility); pause(); };
  }, [projectId, load]);
  useEffect(() => {
    if (!active) return;
    if (active.project_id !== projectId) {
      api.teachSession(active.id, "pause", active.project_id).then(load).catch(e => setError(e.message));
      return;
    }
    const timer = setInterval(() => {
      if (!document.hidden) api.teachSession(active.id, "heartbeat", projectId).then(load).catch(e => setError(e.message));
    }, 20000);
    return () => clearInterval(timer);
  }, [active?.id, active?.project_id, projectId, load, setError]);
  if (!data?.available || readOnly) return null;
  const on = data.recording_available && data.company_enabled && data.state === "ENABLED" && data.event_count < data.event_limit;
  async function action(kind) {
    setBusy(true); setError("");
    try {
      if (kind === "start" && !pendingStart.current) pendingStart.current = crypto.randomUUID();
      await api.teachSession(kind === "start" ? pendingStart.current : current.id, kind, projectId);
      pendingStart.current = null;
      await load();
    }
    catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }
  return <div aria-label={tx("Workflow learning")} style={{ display: "flex", alignItems: "center", flexWrap: "wrap", gap: 8,
    padding: "5px 14px", borderBottom: "1px solid var(--ink-faint)", flexShrink: 0, background: "var(--paper-bright)", fontSize: 12 }}>
    <Link to="/settings#account">{on ? tx("Private learning on") : tx("Private learning off")}</Link>
    {on && <button className="ot-btn" disabled={busy || current?.state === "RECORDING"} onClick={() => action("start")}>{tx("Teach workflow")}</button>}
    {current && <span role="status">{current.state === "RECORDING" ? tx("Recording demonstration") : current.state === "FINISHED_DRAFT" ? tx("Demonstration draft saved") : tx("Demonstration paused")}
      {" " + tx("· {{action_count}}/100 actions", { action_count: current.action_count })}{current.stop_reason && labels[current.stop_reason] ? ` · ${labels[current.stop_reason]}` : ""}</span>}
    {current && ["RECORDING", "PAUSED_AUTO"].includes(current.state) && <>
      {current.state === "PAUSED_AUTO" && on && <button className="ot-btn" disabled={busy} onClick={() => action("resume")}>{tx("Resume demonstration")}</button>}
      <button className="ot-btn" disabled={busy} onClick={() => action("finish")}>{tx("Save demonstration draft")}</button>
      <button className="ot-btn" disabled={busy} onClick={() => action("discard")}>{tx("Discard demonstration")}</button>
      <span>{tx("Discard removes the demonstration; delete private action history in Settings.")}</span>
    </>}
    {error && <span role="alert">{error}</span>}
  </div>;
}
