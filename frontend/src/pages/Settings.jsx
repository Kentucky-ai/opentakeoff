// Settings — sections, picked by the URL hash so the account menu can deep-link. Redesign v2 (R4): the page wears the
// set's frame — a title block (who is signed in, the workspace, the look, the plan) and the sections as the page's own
// index on the left (the canvas's pearl column), so a section is one click from any other. R1 owns the Company
// section's contents (CompanyTab, SuitesCard); this frame and the other sections are R4's.
//   #account-ai  FIRST: the Kentucky AI account (sign in / sign out, the company, "No key needed"), the AI model (the
//             company's Marketplace LLMs) and connecting your own AI agent through MCP (components/AccountAiTab.jsx).
//             There is no key in the app: everything runs through the signed-in account.
//   #account  every seat: profile, theme, language (shared with the Kentucky AI account), my waste default, password.
//   #company  admin seat: company profile + logo, estimating and proposal defaults
//             (backend settings.py keys only — nothing here invents a setting).
//   #contacts every seat: the GCs, subs and vendors the Inbox and projects name (pages/Contacts.jsx).
//   #ai       what AI runs on (Kentucky AI; there is no key to add) and backups.
import { useEffect, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router";
import Contacts from "./Contacts.jsx";
import { setTourHidden, tourHidden } from "../lib/tourPref.js";
import { api } from "../api.js";
import AccountAiTab from "../components/AccountAiTab.jsx";
import { useAuth } from "../auth.jsx";
import { useProduct } from "../product.jsx";
import { Icon } from "../brand/icons.jsx";
import Notice from "../components/Notice.jsx";
import { LearningSettings } from "../components/LearningControls.jsx";
import { MyDefaultsReset, MyJobAlerts, MyMentionEmail, MyWasteDefault } from "../components/MySettings.jsx";
import MailboxSettings from "../components/MailboxSettings.jsx";
import CompanyArea from "./Setup/CompanyArea.jsx";
import { useAppearance, followsSystem } from "../lib/workspaceAppearance.js";
import { PageFrame, StatusMark } from "../components/set/index.js";
import { sheetIndexItems } from "../lib/setupModel.js";
import { useSetup } from "./Setup/setupStore.js";
import { downloadWorkspace, formatBytes, pickSaveTarget } from "../lib/workspaceExport.js";
import PaidFeatureLocked from "../components/PaidFeatureLocked.jsx";
import { COMPANY_SECTIONS } from "./Setup/CompanyArea.jsx";
import { scrollBehavior } from "../lib/motion.js";
import { storageText } from "../lib/teamStatus.js";
import { useHostedWorkspace } from "../lib/hostedWorkspace.js";
import { tx, appLocale } from "../i18n/index.js";
import LanguagePicker from "../components/LanguagePicker.jsx";
import { Tx } from "../i18n/Tx.jsx";
import { useAccount } from "../lib/account.js";

const ROLE_LABEL = { precon_manager: tx("Admin"), estimator: tx("Estimator"), lead: tx("Lead"), owner: tx("Owner") };
const initials = (s) => String(s || "").split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0].toUpperCase()).join("") || "?";

function Card({ icon, title, sub, children, foot, id }) {
  return (
    <section className="ot-card" aria-labelledby={id}>
      <div className="ot-card-head">
        {icon && <span className="ot-card-ico"><Icon name={icon} size={18} /></span>}
        <div style={{ minWidth: 0 }}><h2 id={id}>{title}</h2>{sub && <p>{sub}</p>}</div>
      </div>
      <div className="ot-card-body">{children}</div>
      {foot && <div className="ot-card-foot">{foot}</div>}
    </section>
  );
}

function Field({ id, label, opt, help, children }) {
  return (
    <div className="ot-field">
      <label className="ot-label" htmlFor={id}>{label}{opt && <span className="ot-opt">{tx("optional")}</span>}</label>
      {children}
      {help && <p className="ot-help">{help}</p>}
    </div>
  );
}

// ── Company ──────────────────────────────────────────────────────────────────────────
// Company setup lives in one place: the setup sheets (pages/Setup/*), shown here as Settings › Company with the same
// sheet index, plus More settings and the Setup checklist (redesign v2 §2).
function CompanyTab() {
  return <CompanyArea />;
}

// ── Kentucky AI Teams: seats, who you are to the team, and the team's shared projects to join (backend teams_api.py) ──────────
function TeamsSection() {
  const nav = useNavigate();
  const [t, setT] = useState(null);
  const [email, setEmail] = useState("");
  const [busy, setBusy] = useState("");
  const [msg, setMsg] = useState({});
  const load = () => api.teams().then(setT).catch((e) => setT({ on: false, error: e.message }));
  useEffect(() => { load(); }, []);
  if (!t) return null;
  if (!t.on) {
    if (t.storage?.text && ["read_only", "deleted"].includes(t.storage.state)) return <Notice tone="warning">{storageText(t.storage)}</Notice>;
    return <p className="ot-help">{tx("Teams is not on for this account yet. Check again once it is added on Kentucky AI.")}</p>;
  }
  const join = async (p) => {
    setBusy(p.project); setMsg({});
    try { const r = await api.teamJoin(p.project); nav(`/projects/${r.project_id}`); }
    catch (e) { setMsg({ tone: "danger", text: e.message }); }
    setBusy("");
  };
  const saveEmail = async (e) => {
    e.preventDefault();
    try { await api.teamsSetMe(email.trim()); setMsg({ tone: "positive", text: tx("Saved.") }); load(); }
    catch (e2) { setMsg({ tone: "danger", text: e2.message }); }
  };
  const needsEmail = /email/i.test(t.error || "");
  return (
    <div className="ot-teams" style={{ marginTop: 14 }}>
      <h3 style={{ margin: "0 0 6px", font: "600 14px/1.4 var(--f-body)" }}><Tx k={"Teams · <0/> seat"} c={[t.seats]} />{t.seats === 1 ? "" : "s"}</h3>
      {t.storage?.text && <p className="ot-help" style={{ margin: "0 0 8px", color: t.storage.over_bytes ? "var(--c-warning)" : undefined }} data-testid="team-storage">
        {tx("Cloud storage:")}{" "}{storageText(t.storage)}
      </p>}
      {needsEmail && <form onSubmit={saveEmail} style={{ display: "flex", gap: 8, flexWrap: "wrap", marginBottom: 8 }}>
        <input className="ot-input" type="email" placeholder="you@company.com" aria-label={tx("Your email for Teams")} value={email}
          onChange={(e) => setEmail(e.target.value)} style={{ flex: "1 1 220px", minWidth: 0 }} />
        <button className="ot-btn" type="submit" disabled={!email.trim()}>{tx("Save my email")}</button>
      </form>}
      {t.error && !needsEmail && <Notice tone="danger">{t.error}</Notice>}
      {t.to_join?.length ? <ul style={{ listStyle: "none", margin: 0, padding: 0, display: "grid", gap: 6 }}>
        {t.to_join.map((p) => <li key={p.project} style={{ display: "flex", alignItems: "center", gap: 10, padding: "8px 10px", border: "1px solid var(--divider-soft)", borderRadius: 8 }}>
          <span style={{ flex: 1, minWidth: 0 }}><b>{p.name}</b> <span className="ot-help" style={{ margin: 0 }}>{tx("shared by")}{" "}{p.shared_by}</span></span>
          <button className="ot-btn ot-btn-sm ot-btn-primary" type="button" disabled={!!busy} onClick={() => join(p)}>{busy === p.project ? tx("Joining…") : tx("Join")}</button>
        </li>)}
      </ul> : <p className="ot-help"><Tx k={"No team projects to join. Open a project and use <0>Share with team</0> on its plans."} c={[<b />]} /></p>}
      <Notice tone={msg.tone || "info"} onClose={() => setMsg({})}>{msg.text}</Notice>
    </div>
  );
}

// ── Download everything ─────────────────────────────────────────────────────────────────
// The whole company workspace as one zip (backend workspace_export.py): every project, plan, takeoff, estimate,
// version, bid, change order and chat, the company libraries and settings. Admin and owner seats only.
function WorkspaceExportCard() {
  const [state, setState] = useState(null);   // {phase, received, estimate, percent} while running
  const [msg, setMsg] = useState({});
  const [abort, setAbort] = useState(null);
  const running = state && state.phase !== "done";
  async function start() {
    setMsg({});
    let target = null;
    try { target = await pickSaveTarget(); }
    catch (e) { if (e?.name === "AbortError") return; target = null; }   // picker dismissed: nothing to do
    const controller = new AbortController();
    setAbort(controller);
    try {
      const result = await downloadWorkspace({ signal: controller.signal, target, onProgress: setState });
      setMsg({ tone: "positive", text: tx("Saved {{name}} ({{bytes}}{{v1}}). Seat passwords and mailbox connections are never included.", { name: result.name, bytes: formatBytes(result.bytes), v1: result.files ? tx(", {{files2}} files", { files2: result.files.toLocaleString(appLocale()) }) : "" }) });
    } catch (e) {
      setState(null);
      setMsg(controller.signal.aborted ? { tone: "info", text: tx("Download cancelled.") } : { tone: "danger", text: e.message });
    }
    setAbort(null);
  }
  const line = !state ? "" : state.phase === "preparing" ? tx("Taking a consistent copy of the workspace…")
    : state.phase === "done" ? tx("Done.")
    : `${state.percent != null ? `${state.percent}% · ` : ""}${formatBytes(state.received)}${state.estimate ? " " + tx("of about {{bytes}}", { bytes: formatBytes(state.estimate) }) : ""}`;
  return (
    <Card id="set-export" icon="archive" title={tx("Download everything")}
      sub={tx("One zip of the whole company workspace: every project with its plans, takeoffs, estimates, versions, bids, change orders and chats, plus the company libraries, settings, contacts and inbox.")}>
      <div style={{ display: "flex", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
        <button type="button" className="ot-btn ot-btn-primary" onClick={start} disabled={!!running}>
          <Icon name="archive" size={14} />{running ? tx("Preparing download…") : tx("Download everything")}</button>
        {running && abort && <button type="button" className="ot-btn ot-btn-ghost" onClick={() => abort.abort()}>{tx("Cancel")}</button>}
      </div>
      {running && (
        <div style={{ marginTop: 12 }}>
          <div className={`ot-progress${state.percent == null ? " is-indeterminate" : ""}`} role="progressbar" aria-label={tx("Workspace download")}
            {...(state.percent != null ? { "aria-valuenow": state.percent, "aria-valuemin": 0, "aria-valuemax": 100 } : {})}>
            <span style={state.percent != null ? { width: `${state.percent}%` } : undefined} />
          </div>
          <p className="ot-help" aria-live="polite">{line}</p>
        </div>
      )}
      <p className="ot-help">{tx("Includes a manifest with a checksum for every file. Never included: passwords, mailbox connections, sign-in sessions and billing records.")}</p>
      <Notice tone={msg.tone || "info"} onClose={() => setMsg({})}>{msg.text}</Notice>
    </Card>
  );
}

// ── Cloud Backup (paid add-on) ───────────────────────────────────────────────────────────
// A nightly copy of the whole workspace on the company's Kentucky AI account (backend cloud_backup.py), and Back up now.
// Offered, not hidden, when it is off: nothing leaves this computer unless it is on. Shows the last backup, the space used
// against the quota, and, when a backup failed, what happened and when it tries again.
const when = (t) => (t ? new Date(typeof t === "number" ? t * 1000 : t).toLocaleString(appLocale()) : "");
// a Cloud Backup in a list: whose app uploaded it (the platform keeps each person's, so an owner sees teammates' too), then when
// — "Pat · Nov 25, 2026, 4:46 PM", "You · …"; an older backup the platform names no one for is just its time
const backupLabel = (b) => {
  const at = b.created ? new Date(b.created).toLocaleString(appLocale(), { dateStyle: "medium", timeStyle: "short" }) : "";
  return b.by ? `${b.by.you ? tx("You") : b.by.name} · ${at}` : at;
};

// ── Back up to my own folder (free, self-hosted; backend folder_backup.py) ─────────────────
// Owner 2026-11-21: people can host it themselves for free, or pay for the hosted Cloud Backup (a Marketplace item).
function FolderBackupCard() {
  const [s, setS] = useState(null);
  const [folder, setFolder] = useState("");
  const [keep, setKeep] = useState(7);
  const [msg, setMsg] = useState(null);
  const [busy, setBusy] = useState(false);
  const load = () => api.folderBackup().then((v) => { setS(v); setFolder(v.folder || ""); setKeep(v.keep || 7); }).catch((e) => setMsg({ tone: "danger", text: e.message }));
  useEffect(() => { load(); }, []);
  const save = async () => {
    setBusy(true); setMsg(null);
    try { setS(await api.folderBackupSave({ folder: folder.trim(), keep: Number(keep) || 7 })); setMsg({ tone: "positive", text: folder.trim() ? tx("Saved. A copy goes to that folder every night.") : tx("Folder backup turned off.") }); }
    catch (e) { setMsg({ tone: "danger", text: e.message }); }
    setBusy(false);
  };
  const runNow = async () => {
    setBusy(true); setMsg(null);
    try { const r = await api.folderBackupRun(); setMsg({ tone: "positive", text: tx("Backed up to {{file}}", { file: r.file }) }); load(); }
    catch (e) { setMsg({ tone: "danger", text: e.message }); }
    setBusy(false);
  };
  return (
    <Card id="set-folder-backup" icon="archive" title={tx("Back up to my own folder")}
      sub={tx("Free. A full copy every night to a folder you choose: Dropbox, OneDrive, iCloud, a network drive or an external disk. Nothing goes through Kentucky AI.")}>
      <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
        <Field id="fb-folder" label={tx("Folder")}>
          <input id="fb-folder" className="ot-input" placeholder="/Users/you/Dropbox/OpenTakeoff backups" value={folder} onChange={(e) => setFolder(e.target.value)} />
        </Field>
        <Field id="fb-keep" label={tx("Copies to keep")}>
          <input id="fb-keep" className="ot-input" type="number" min={1} max={90} value={keep} onChange={(e) => setKeep(e.target.value)} style={{ width: 100 }} />
        </Field>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          <button type="button" className="ot-btn ot-btn-sm ot-btn-primary" disabled={busy} onClick={save}>{tx("Save")}</button>
          <button type="button" className="ot-btn ot-btn-sm" disabled={busy || !s?.folder} onClick={runNow}>{busy ? tx("Working…") : tx("Back up now")}</button>
        </div>
        {s?.last_ok && <p className="ot-help" style={{ margin: 0 }}>{tx("Last backup")}{" "}{new Date(s.last_ok).toLocaleString(appLocale())} · {s.last_file}</p>}
        {s?.last_error && <p className="ot-help" role="alert" style={{ margin: 0 }}>{tx("Last try failed:")}{" "}{s.last_error}</p>}
        {msg && <Notice tone={msg.tone}>{msg.text}</Notice>}
      </div>
    </Card>
  );
}

// "Help improve Kentucky AI models": its own switch, on by default, independent of sync (backend cloud_backup.py; the
// account's /api/ka/app/data-preferences). It says what it does and what turning it off does.
function TrainingSwitch({ s, onChange }) {
  const a = useAccount();
  const privacy = a.terms?.privacy_url || "https://kentucky-ai.com/privacy";
  if (!s.sync) return null;
  return (
    <div data-cloud-training="">
      <label style={{ display: "flex", gap: 8, alignItems: "center" }}>
        <input type="checkbox" checked={s.sync.training !== false} onChange={(e) => onChange(e.target.checked)} data-cloud-training-toggle="" />
        <span>{tx("Help improve Kentucky AI models")}</span>
      </label>
      <p className="ot-help" style={{ marginTop: 2 }} data-cloud-training-help="">
        <Tx k={"When on, your synced workspace, including drawings, takeoffs, specs and Assistant conversations, may be used to train and improve Kentucky AI models. Turn it off any time: new data is then excluded, and on request Kentucky AI deletes what was already collected from training data within 30 days (<0>Privacy Policy</0>). Sync keeps working either way."}
          c={[<a href={privacy} target="_blank" rel="noopener noreferrer" />]} />
        {" "}{tx("Names, emails, phone numbers and addresses are removed or masked, though a name typed into free text may not always be caught.")}
        {s.sync.training_pending ? " " + tx("Saved here; it reaches Kentucky AI when it can be sent.") : ""}
      </p>
    </div>
  );
}

function CloudBackupCard() {
  const [s, setS] = useState(null);
  const [err, setErr] = useState("");
  const [locked, setLocked] = useState(null);
  const load = () => api.cloudBackupStatus().then((v) => { setS(v); return v; }).catch((e) => { setErr(e.message); return null; });
  useEffect(() => { load(); }, []);
  useEffect(() => {
    if (!s?.running && s?.phase !== "preparing" && s?.phase !== "uploading" && s?.phase !== "verifying") return undefined;
    const t = setInterval(load, 2500);
    return () => clearInterval(t);
  }, [s?.running, s?.phase]);
  async function setSync(enabled) {
    setErr("");
    setS((v) => ({ ...v, sync: { ...v.sync, enabled } }));      // the switch moves at once; a failed save puts it back
    try { await api.setCloudSync(enabled); await load(); } catch (e) { setErr(e.message); await load(); }
  }
  async function setTraining(enabled) {
    setErr("");
    setS((v) => ({ ...v, sync: { ...v.sync, training: enabled } }));
    try { await api.setCloudTraining(enabled); await load(); } catch (e) { setErr(e.message); await load(); }
  }
  async function backUp() {
    setErr(""); setLocked(null);
    try { await api.cloudBackupRun(); await load(); }
    catch (e) { if (e.paidFeature) setLocked(e.paidFeature); else setErr(e.message); }
  }
  if (!s) return err ? <Card id="set-cloud-backup" icon="archive" title={tx("Cloud Backup")}><Notice tone="danger" onClose={() => setErr("")}>{err}</Notice></Card> : null;
  if (s.available === false) return null;           // a hosted workspace: its operator keeps the backups
  const sub = tx("Your whole workspace syncs to your Kentucky AI account every night and after changes, checked and kept there. Restore from it below.");
  if ((!s.active && s.mode !== "read_only") || locked) {
    // no Cloud Backup add-on: a signed-in workspace still syncs its latest copy to the account (restore it below);
    // Cloud Backup adds the history of nightly copies
    const syncing = !!s.sync?.available;
    const busy = s.running || ["preparing", "uploading", "verifying"].includes(s.phase);
    return (
      <Card id="set-cloud-backup" icon="archive" title={tx("Workspace sync")}
        sub={syncing ? tx("Your workspace syncs its latest copy to your Kentucky AI account every night and after changes. You can download or restore it below.")
          : tx("Signed in to Kentucky AI, your workspace syncs its latest copy to your account, to download or restore.")}>
        {syncing && (
          <div data-cloud-sync-free="">
            <p style={{ margin: 0 }} data-cloud-backup-status="">
              {busy ? <span className="ot-badge is-info">{tx("Syncing…")}</span>
                : s.error ? <span className="ot-badge is-danger">{tx("The last sync did not finish")}</span>
                : s.last_success ? <span className="ot-badge is-positive">{tx("Last synced")}{" "}{when(s.last_success.at)}</span>
                : s.sync.enabled ? <span className="ot-badge is-info">{tx("First sync in a few minutes")}</span> : null}
            </p>
            {s.error && <Notice tone="danger"><span data-cloud-backup-error={s.error.code}>{s.error.message}{s.retry_at ? " " + tx("Next try {{when}}.", { when: when(s.retry_at) }) : ""}</span></Notice>}
            {s.latest && (
              <p className="ot-help" data-cloud-sync-latest="">{tx("Latest copy on your account:")}{" "}{when(s.latest.created)} · {formatBytes(s.latest.size)}{" "}
                <button type="button" className="ot-btn ot-btn-ghost" style={{ padding: "0 6px" }} data-cloud-sync-download=""
                  onClick={() => api.downloadCloudBackup("latest", s.latest.name).catch((e) => setErr(e.message))}>{tx("Download")}</button></p>
            )}
            <label style={{ display: "flex", gap: 8, alignItems: "center" }} data-cloud-sync="">
              <input type="checkbox" checked={!!s.sync.enabled} onChange={(e) => setSync(e.target.checked)} data-cloud-sync-toggle="" />
              <span>{tx("Sync this workspace to my Kentucky AI account (nightly and after changes)")}</span>
            </label>
            {!s.sync.enabled && <p className="ot-help" data-cloud-sync-off="">{tx("Sync is off: nothing is uploaded on a schedule. Sync now still sends a copy when you ask.")}</p>}
            <TrainingSwitch s={s} onChange={setTraining} />
            <button type="button" className="ot-btn" onClick={backUp} disabled={busy} data-cloud-backup-run="">{busy ? tx("Syncing…") : tx("Sync now")}</button>
          </div>
        )}
        {err && <Notice tone="danger" onClose={() => setErr("")}>{err}</Notice>}
        <PaidFeatureLocked feature="cloud_backup" detail={locked || s.locked} compact />
        <p className="ot-help" data-cloud-backup-locked=""><Tx k={"Cloud Backup is a paid add-on<0/>: it keeps a history of nightly copies to restore from. Download everything and Restore from a file stay free."} c={[s.price ? ` — ${s.price}` : ""]} /></p>
      </Card>
    );
  }
  const readOnly = s.mode === "read_only";
  const usage = s.remote?.usage;
  const pct = usage?.quota_bytes ? Math.min(100, Math.round((usage.used_bytes / usage.quota_bytes) * 100)) : null;
  const busy = s.running || ["preparing", "uploading", "verifying"].includes(s.phase);
  const prog = s.progress?.total ? Math.min(99, Math.floor((s.progress.sent / s.progress.total) * 100)) : null;
  return (
    <Card id="set-cloud-backup" icon="archive" title={tx("Cloud Backup")} sub={sub}>
      {readOnly && <Notice tone="warn"><span data-cloud-backup-readonly="">{s.read_only_message}</span></Notice>}
      {s.managed_by_admins && <p className="ot-help" data-cloud-backup-admins="">{tx("Backups are managed by your company admins. This computer still uploads its nightly backup.")}</p>}
      <p style={{ margin: 0 }} data-cloud-backup-status="" hidden={readOnly}>
        {busy ? <span className="ot-badge is-info">{s.phase === "preparing" ? tx("Preparing the copy…") : s.phase === "verifying" ? tx("Checking the copy…") : tx("Uploading{{v1}}", { v1: prog != null ? ` ${prog}%` : "…" })}</span>
          : s.error ? <span className="ot-badge is-danger">{tx("The last backup did not finish")}</span>
          : s.last_success ? <span className="ot-badge is-positive">{tx("Last backup")}{" "}{when(s.last_success.at)}</span>
          : <span className="ot-badge is-info" data-cloud-backup-first="">{s.next_run && !s.next_run_soon ? tx("First backup {{when}}", { when: when(s.next_run) }) : tx("First backup in a few minutes")}</span>}
      </p>
      {s.last_success && <p className="ot-help" data-cloud-backup-last="">{formatBytes(s.last_success.size)}{s.last_success.projects != null ? " " + tx("· {{projects}} project{{v1}}", { projects: s.last_success.projects, v1: s.last_success.projects === 1 ? "" : "s" }) : ""}{" "}{tx("· checked against its checksum.")}</p>}
      {s.error && !readOnly && <Notice tone="danger"><span data-cloud-backup-error={s.error.code}>{s.error.message}{s.retry_at ? " " + tx("Next try {{when}}.", { when: when(s.retry_at) }) : ""}</span></Notice>}
      {usage && usage.quota_bytes > 0 && (
        <div data-cloud-backup-usage="">
          <div className="ot-progress" role="progressbar" aria-label={tx("Cloud Backup space used")} aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}><span style={{ width: `${pct}%` }} /></div>
          <p className="ot-help">{formatBytes(usage.used_bytes)} {" "}<Tx k={"of <0/> used."} c={[formatBytes(usage.quota_bytes)]} />
            {usage.over_bytes > 0 && <span data-cloud-backup-over=""> {" "}<Tx k={"Over by <0/>: that adds $<1/> this month (billed $1 per extra 25 GB). Nothing is refused."} c={[formatBytes(usage.over_bytes), usage.extra_usd]} /></span>}</p>
        </div>
      )}
      {s.remote_error && <p className="ot-help">{s.remote_error}</p>}
      {!readOnly && s.sync && (
        <label style={{ display: "flex", gap: 8, alignItems: "center" }} data-cloud-sync="">
          <input type="checkbox" checked={!!s.sync.enabled} onChange={(e) => setSync(e.target.checked)} data-cloud-sync-toggle="" />
          <span>{tx("Sync this workspace to my Kentucky AI account (nightly and after changes)")}</span>
        </label>
      )}
      {!readOnly && s.sync && !s.sync.enabled && <p className="ot-help" data-cloud-sync-off="">{tx("Sync is off: nothing is uploaded on a schedule. Back up now still sends a copy when you ask.")}</p>}
      {!readOnly && <TrainingSwitch s={s} onChange={setTraining} />}
      {!readOnly && (
        <div style={{ display: "flex", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
          <button type="button" className="ot-btn ot-btn-primary" onClick={backUp} disabled={busy} data-cloud-backup-run="">{busy ? tx("Backing up…") : tx("Back up now")}</button>
          {!busy && s.next_run && <span className="ot-help" style={{ margin: 0 }}><Tx k={"Nightly, after <0/>:00 AM · next"} c={[s.nightly_hour]} />{" "} <span data-cloud-backup-next="">{s.next_run_soon ? tx("in a few minutes") : when(s.next_run)}</span></span>}
        </div>
      )}
      {err && <Notice tone="danger" onClose={() => setErr("")}>{err}</Notice>}
      {s.remote?.backups?.length > 0 && (
        <details style={{ marginTop: 8 }} open={readOnly}>
          <summary>{s.remote.backups.length} {" "}<Tx k={"backup<0/> in Cloud Backup"} c={[s.remote.backups.length === 1 ? "" : "s"]} /></summary>
          {s.remote.backups.slice(0, 40).map((b) => (
            <div key={b.id} className="ot-help" style={{ margin: 0, display: "flex", gap: 10, alignItems: "baseline" }}>
              <span data-cloud-backup-row={b.id}>{backupLabel(b)} · {formatBytes(b.size)}{b.kind === "monthly" ? ` · ${tx("monthly backup")}` : ""}</span>
              <button type="button" className="ot-btn ot-btn-ghost" style={{ padding: "0 6px" }} data-cloud-backup-download={b.id}
                onClick={() => api.downloadCloudBackup(b.id, b.name).catch((e) => setErr(e.message))}>{tx("Download")}</button>
            </div>
          ))}
        </details>
      )}
    </Card>
  );
}

// ── Restore from a backup ────────────────────────────────────────────────────────────────
// A "Download everything" zip put back from here (backend workspace_restore.py): read and checked first, then restored
// without overwriting anything. A project this workspace already has can be skipped or restored as a copy.
function RestoreBackupCard() {
  const hosted = useHostedWorkspace();   // "add your team in Team": only where there is a Team sheet
  const [stage, setStage] = useState("pick");      // pick | reading | review | writing | done
  const [preview, setPreview] = useState(null);
  const [mode, setMode] = useState({});           // project id -> "restore" | "copy" | "skip"
  const [company, setCompany] = useState({});     // company entry -> bool
  const [result, setResult] = useState(null);
  const [err, setErr] = useState("");
  const [source, setSource] = useState("file");       // file | cloud
  const [cloud, setCloud] = useState(null);           // GET /workspace/cloud-backup, loaded when Cloud Backup is chosen
  const [pick, setPick] = useState("");
  useEffect(() => { if (source === "cloud" && !cloud) api.cloudBackupStatus().then(setCloud).catch((e) => setErr(e.message)); }, [source, cloud]);
  async function read(file) {
    if (!file) return;
    return load(() => api.restorePreview(file));
  }
  async function readCloud() {
    if (!pick) return;
    return load(() => api.restorePreviewCloud(pick));
  }
  async function load(fetchPreview) {
    setErr(""); setStage("reading");
    try {
      const p = await fetchPreview();
      setPreview(p);
      setMode(Object.fromEntries(p.projects.map((x) => [x.id, x.exists_here ? "skip" : "restore"])));
      setCompany(Object.fromEntries(p.company.filter((c) => !c.exists_here).map((c) => [c.name, true])));
      setStage("review");
    } catch (e) { if (e.paidFeature) setCloud((c) => ({ ...(c || {}), active: false, locked: e.paidFeature })); setErr(e.message); setStage("pick"); }
  }
  async function write() {
    setStage("writing"); setErr("");
    try {
      const projects = Object.fromEntries(Object.entries(mode).filter(([, m]) => m !== "skip"));
      setResult(await api.restoreCommit(preview.token, projects, Object.keys(company).filter((k) => company[k])));
      setStage("done");
    } catch (e) { setErr(e.message); setStage("pick"); setPreview(null); }
  }
  function cancel() { if (preview?.token && stage === "review") api.restoreCancel(preview.token).catch(() => {}); setPreview(null); setResult(null); setStage("pick"); }
  const chosen = preview ? Object.values(mode).filter((m) => m !== "skip").length + Object.values(company).filter(Boolean).length : 0;
  return (
    <Card id="set-restore" icon="archive" title={tx("Restore from a backup")}
      sub={tx("Put back a Download everything zip. You see what is in it first; nothing you already have is overwritten.")}>
      {err && <Notice tone="danger" onClose={() => setErr("")}>{err}</Notice>}
      {(stage === "pick" || stage === "reading") && (
        <>
          <div role="radiogroup" aria-label={tx("Where the backup is")} style={{ display: "flex", gap: 16, marginBottom: 8 }}>
            <label><input type="radio" name="restore-source" checked={source === "file"} onChange={() => setSource("file")} data-restore-source="file" />{" "}{tx("A file")}</label>
            <label><input type="radio" name="restore-source" checked={source === "cloud"} onChange={() => setSource("cloud")} data-restore-source="cloud" />{" "}{tx("Cloud Backup")}</label>
          </div>
          {source === "file" && (
            <label className="ot-btn" style={{ display: "inline-flex", cursor: "pointer" }}>
              <Icon name="upload" size={14} />{stage === "reading" ? tx("Checking the backup…") : tx("Choose a backup (.zip)")}
              <input type="file" accept=".zip" hidden data-restore-file="" disabled={stage === "reading"}
                onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; read(f); }} />
            </label>
          )}
          {source === "cloud" && !cloud && <p className="ot-help">{tx("Looking at Cloud Backup…")}</p>}
          {source === "cloud" && cloud && cloud.available === false && <p className="ot-help">{tx("This workspace is hosted: its operator restores it.")}</p>}
          {source === "cloud" && cloud && cloud.available !== false && !cloud.active && cloud.mode !== "read_only" && (
            <div data-restore-cloud-locked="">
              {cloud.latest ? (
                <div data-restore-cloud-latest="" style={{ marginBottom: 8 }}>
                  <span className="ot-help">{tx("Your latest synced copy:")}{" "}{when(cloud.latest.created)} · {formatBytes(cloud.latest.size)}</span>{" "}
                  <button type="button" className="ot-btn" disabled={stage === "reading"} onClick={() => load(() => api.restorePreviewCloud("latest"))} data-restore-cloud-use-latest="">
                    {stage === "reading" ? tx("Downloading and checking…") : tx("Use the latest sync")}</button>
                </div>
              ) : cloud.sync?.available ? <p className="ot-help" data-restore-cloud-none="">{cloud.latest_error || tx("Nothing has synced yet. The first sync runs within minutes of signing in.")}</p> : null}
              <PaidFeatureLocked feature="cloud_backup" detail={cloud.locked} compact />
              <p className="ot-help">{tx("Older copies are Cloud Backup, a paid add-on. Restoring from a file is free.")}</p>
            </div>
          )}
          {source === "cloud" && cloud && (cloud.active || cloud.mode === "read_only") && cloud.managed_by_admins && (
            <p className="ot-help" data-restore-cloud-admins="">{tx("Backups are managed by your company admins. Ask one of them to restore, or restore from a file.")}</p>
          )}
          {source === "cloud" && (cloud?.active || cloud?.mode === "read_only") && !cloud.managed_by_admins && (
            cloud.remote?.backups?.length ? (
              <div data-restore-cloud="">
                <select className="ot-input" style={{ width: "auto", maxWidth: "100%" }} aria-label={tx("Which backup")} value={pick} onChange={(e) => setPick(e.target.value)} data-restore-cloud-pick="">
                  <option value="">{tx("Choose a backup…")}</option>
                  {cloud.remote.backups.map((b) => <option key={b.id} value={b.id}>{backupLabel(b)} · {formatBytes(b.size)}</option>)}
                </select>{" "}
                <button type="button" className="ot-btn" disabled={!pick || stage === "reading"} onClick={readCloud} data-restore-cloud-use="">
                  {stage === "reading" ? tx("Downloading and checking…") : tx("Use this backup")}</button>
              </div>
            ) : <p className="ot-help" data-restore-cloud-none="">{cloud.remote_error || tx("Cloud Backup has no backup yet. The first one runs tonight, or use Back up now above.")}</p>
          )}
        </>
      )}
      {stage === "review" && preview && (
        <div data-restore-review="">
          <p className="ot-help">{preview.source?.kind === "cloud" ? tx("From Cloud Backup ·") + " " : ""}<Tx k={"Backup taken <0/> · <1/> files, <2/> · every file checked against its checksum."} c={[preview.created ? new Date(preview.created).toLocaleString(appLocale()) : "", preview.files?.toLocaleString(appLocale()), formatBytes(preview.bytes)]} /></p>
          {preview.projects.map((p) => (
            <div key={p.id} data-restore-project={p.id} style={{ display: "flex", gap: 10, alignItems: "baseline", padding: "4px 0", borderBottom: "1px solid var(--ink-faint)" }}>
              <b>{p.name}</b>
              <span className="ot-help" style={{ margin: 0 }}>{p.plans}{" "}{tx("plan")}{p.plans === 1 ? "" : "s"}{p.has_estimate ? " · estimate" : ""}{p.archived ? " · archived" : ""}</span>
              {p.exists_here && <span className="ot-badge is-warning">{tx("you already have it")}</span>}
              <select className="ot-input" style={{ marginLeft: "auto", width: "auto" }} aria-label={tx("What to do with {{name}}", { name: p.name })} value={mode[p.id]}
                onChange={(e) => setMode((m) => ({ ...m, [p.id]: e.target.value }))}>
                {!p.exists_here && <option value="restore">{tx("Restore")}</option>}
                <option value="skip">{tx("Skip")}</option>
                <option value="copy">{tx("Restore as a copy")}</option>
              </select>
            </div>
          ))}
          {preview.company.length > 0 && <p style={{ marginBottom: 2 }}><b>{tx("Company data")}</b> <span className="ot-help">{tx("(only what you do not already have is restored)")}</span></p>}
          {preview.company.map((c) => (
            <label key={c.name} style={{ display: "block" }}>
              <input type="checkbox" disabled={c.exists_here} checked={!!company[c.name]} onChange={(e) => setCompany((x) => ({ ...x, [c.name]: e.target.checked }))} />{" "}
              {c.name}{c.kind === "folder" ? "/" : ""} {c.exists_here ? <span className="ot-help">{tx("— you have your own; kept as it is")}</span> : null}
            </label>
          ))}
          {hosted && <p className="ot-help">{tx("People and passwords are not restored: add your team in Team.")}</p>}
          <div style={{ display: "flex", gap: 8 }}>
            <button type="button" className="ot-btn ot-btn-primary" disabled={!chosen} onClick={write} data-restore-commit="">{tx("Restore")}{" "}{chosen ? `(${chosen})` : ""}</button>
            <button type="button" className="ot-btn ot-btn-ghost" onClick={cancel}>{tx("Cancel")}</button>
          </div>
        </div>
      )}
      {stage === "writing" && <p>{tx("Restoring…")}</p>}
      {stage === "done" && result && (
        <div data-restore-done="">
          {result.projects.map((p) => (
            <div key={p.id}>{p.ok && p.project_id ? <Link className="ot-link" to={`/projects/${p.project_id}`}><b>{p.name}</b></Link> : <b>{p.name || p.id}</b>} — {p.action}{p.error ? `: ${p.error}` : ""}</div>
          ))}
          {result.company.map((c) => <div key={c.name}>{c.name} — {c.action}{c.error ? `: ${c.error}` : ""}</div>)}
          <button type="button" className="ot-btn ot-btn-ghost" onClick={cancel}>{tx("Done")}</button>
        </div>
      )}
    </Card>
  );
}

// ── AI & data: what AI runs on, and backups ───────────────────────────────────────────
// Every in-app AI task runs through Kentucky AI, billed to the company: the account (Account & AI) picks the model.
function AiTab({ isAdmin, canExport }) {
  const [backup, setBackup] = useState(null);
  const [ai, setAi] = useState(null);
  useEffect(() => { if (isAdmin) api.backupStatus().then(setBackup).catch(() => setBackup(null)); }, [isAdmin]);
  useEffect(() => { api.assistantProviderStatus().then(setAi).catch(() => setAi({ configured: false })); }, []);
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 20 }}>
      <Card id="set-ai" icon="sparkle" title="AI" sub={tx("The Assistant, reading drawings and extraction run on Kentucky AI, billed to your company. There is no key to add.")}>
        <p className="ot-help" style={{ margin: 0 }}>{!ai ? tx("Checking…") : ai.configured ? tx("On.") : tx("Sign in to Kentucky AI to use AI features.")}{" "}
          <Link className="ot-link" to="/settings#account-ai">{tx("Account & AI")}</Link></p>
      </Card>
      {isAdmin && backup && (
        <Card id="set-backup" icon="shield" title={tx("Backups")} sub={tx("Your company's data is copied every night to an encrypted store that only your company's key opens.")}>
          <p style={{ font: "13.5px/1.5 var(--f-body)", margin: 0 }}>
            {!backup.enabled ? <span className="ot-badge is-warning">{tx("Backups are not set up for this workspace")}</span>
              : backup.last_ok === false ? <span className="ot-badge is-danger">{tx("The last backup failed")}{backup.last_success_utc ? " " + tx("· last good copy {{v12}}", { v12: new Date(backup.last_success_utc).toLocaleString(appLocale()) }) : ""}</span>
              : backup.last_success_utc ? <span className="ot-badge is-positive">{tx("Last backup")}{" "}{new Date(backup.last_success_utc).toLocaleString(appLocale())}</span>
              : <span className="ot-badge is-info">{tx("First backup runs tonight")}</span>}
          </p>
          {backup.enabled && <p className="ot-help"><Tx k={"Next run <0/>. Kept: <1/> daily and <2/> weekly copies."} c={[new Date(backup.next_run_utc).toLocaleString(appLocale()), backup.retention.daily, backup.retention.weekly]} /></p>}
        </Card>
      )}
      {canExport && <WorkspaceExportCard />}
      {isAdmin && <FolderBackupCard />}
      {isAdmin && <CloudBackupCard />}
      {isAdmin && <RestoreBackupCard />}
    </div>
  );
}

// ── My account ───────────────────────────────────────────────────────────────────────
const LOOKS = [
  ["system", "System", "Follow your computer's setting", ["#eef1ef", "#0c0e0f"], "#1c7f88"],
  ["light", "Light", "Pearl surfaces, teal accents", ["#eef1ef", "#fafbfb"], "#1c7f88"],
  ["graphite", "Dark", "Easy on the eyes for long takeoffs", ["#111415", "#0c0e0f"], "#62d4dc"],
  ["hud", "Deep dark", "The darkest field, for dim rooms", ["#0c0e0f", "#08090a"], "#62d4dc"],
];
const lookName = (v) => (LOOKS.find(([k]) => k === v) || [])[1] || "Light";

// "Hide the tour and sample project": the Take-the-tour menu item, the first-visit tour and the sample project in the
// project list (lib/tourPref.js).
function HideTour() {
  const [hidden, setHidden] = useState(tourHidden);
  return (
    <label style={{ display: "flex", alignItems: "center", gap: 8, font: "13.5px var(--f-body)" }}>
      <input type="checkbox" checked={hidden} onChange={(e) => { setTourHidden(e.target.checked); setHidden(e.target.checked); }} />
      {tx("Hide the tour and sample project")}
    </label>
  );
}

function AccountTab() {
  const { user, logout } = useAuth();
  const [appearance, setAppearance] = useAppearance();
  const [, rerender] = useState(0);   // "System" can leave the resolved look unchanged — re-read followsSystem()
  const [resetTick, setResetTick] = useState(0);   // Reset my settings to defaults re-reads My default waste
  const current = followsSystem() ? "system" : appearance;
  const [pw, setPw] = useState({ current: "", next: "", confirm: "" });
  // Local mode (one person, no sign-in) has no password to replace (test 2026-11-21 ISSUE-03): the card is hidden there.
  const [local, setLocal] = useState(false);
  useEffect(() => { api.authConfig().then((c) => setLocal(c?.provider === "local")).catch(() => {}); }, []);
  const [show, setShow] = useState(false);
  const [msg, setMsg] = useState({});
  const [busy, setBusy] = useState(false);
  const mismatch = pw.confirm && pw.next !== pw.confirm;
  async function savePw(e) {
    e.preventDefault();
    if (pw.next !== pw.confirm) { setMsg({ tone: "danger", text: tx("The new passwords don't match.") }); return; }
    setBusy(true); setMsg({});
    try { await api.changePassword(pw.current, pw.next); setPw({ current: "", next: "", confirm: "" }); setMsg({ tone: "positive", text: tx("Password changed.") }); }
    catch (e2) { setMsg({ tone: "danger", text: e2.status === 403 ? tx("Your current password isn't right.") : e2.message }); }
    setBusy(false);
  }
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 20 }}>
      <section className="ot-card" style={{ padding: 20, display: "flex", alignItems: "center", gap: 16, flexWrap: "wrap" }}>
        <span className="ot-avatar" style={{ width: 52, height: 52, fontSize: 18 }} aria-hidden="true">{initials(user?.name)}</span>
        <div style={{ minWidth: 0, flex: 1 }}>
          <div style={{ font: "600 17px var(--f-body)" }}>{user?.name}</div>
          <div style={{ font: "13.5px var(--f-body)", color: "var(--ink-muted)", marginTop: 2 }}>{ROLE_LABEL[user?.role] || tx("Member")}{user?.role === "precon_manager" ? " " + tx("· manages seats, company settings and the Kentucky AI account", {  }) : ""}</div>
        </div>
        <button type="button" className="ot-btn" onClick={logout}><Icon name="logout" size={16} />{tx("Sign out")}</button>
      </section>

      <Card id="set-theme" icon="monitor" title={tx("Theme")} sub={tx("Applies to this browser. Plan sheets keep their own colors.")}>
        {/* each swatch is the look as the canvas wears it: the graphite bar on top in every look, the side column, the sheet */}
        <div role="radiogroup" aria-labelledby="set-theme" className="pf-theme">
          {LOOKS.map(([v, label, desc, [a, b], accent]) => (
            <label key={v} className="pf-theme-opt">
              <span className="pf-theme-swatch" aria-hidden="true" style={{ "--pf-swatch-accent": accent }}>
                <i />
                <span style={v === "system" ? { background: `linear-gradient(90deg, ${b} 50%, #0c0e0f 50%)` } : undefined}>
                  <i style={{ background: a }} /><i style={{ background: v === "system" ? "transparent" : b }} />
                </span>
              </span>
              <span style={{ display: "flex", gap: 8, alignItems: "flex-start" }}>
                <input type="radio" name="ot-theme" checked={current === v} onChange={() => { setAppearance(v); rerender((n) => n + 1); }} />
                <span><span className="pf-theme-title">{label}</span><span className="pf-theme-body">{desc}</span></span>
              </span>
            </label>
          ))}
        </div>
      </Card>

      <Card id="set-language" icon="spec" title={tx("Language")} sub={tx("The app's words, dates and numbers. Applies here and on the Kentucky AI platform.")}>
        <LanguagePicker />
      </Card>

      <Card id="set-waste" icon="sliders" title={tx("My estimating defaults")} sub={tx("Only affects conditions you create.")}>
        <MyWasteDefault key={resetTick} />
        <MyDefaultsReset onDone={() => setResetTick((n) => n + 1)} />
      </Card>

      <Card id="set-tour" icon="sparkle" title={tx("Tour and sample project")} sub={tx("Applies to this browser.")}>
        <HideTour />
      </Card>
      <LearningSettings />

      <Card id="set-notify" icon="rfq" title={tx("Notifications")} sub={tx("Which job updates email you. Every email has its own unsubscribe link.")}>
        <MyJobAlerts />
        <MyMentionEmail />
      </Card>

      <Card id="set-mailbox" icon="inbox" title={tx("My mailbox")} sub={tx("Job mail comes into the Inbox on its own; RFIs and RFQs go out from your own address.")}>
        <MailboxSettings scope="mine" />
      </Card>

      {!local && <Card id="set-pw" icon="key" title={tx("Password")} sub={tx("Replace the one-time password you were given. At least 10 characters.")}>
        <form onSubmit={savePw} style={{ display: "flex", flexDirection: "column", gap: 14 }}>
          <input type="text" autoComplete="username" value={user?.name || ""} readOnly hidden />
          <Field id="pw-cur" label={tx("Current password")}>
            <input id="pw-cur" className="ot-input" type={show ? "text" : "password"} autoComplete="current-password" value={pw.current} onChange={(e) => setPw({ ...pw, current: e.target.value })} />
          </Field>
          <div className="ot-grid-2">
            <Field id="pw-new" label={tx("New password")} help={pw.next && pw.next.length < 10 ? tx("{{v1}} more character{{v2}}", { v1: 10 - pw.next.length, v2: 10 - pw.next.length === 1 ? "" : "s" }) : tx("At least 10 characters.")}>
              <input id="pw-new" className="ot-input" type={show ? "text" : "password"} autoComplete="new-password" value={pw.next} onChange={(e) => setPw({ ...pw, next: e.target.value })} />
            </Field>
            <Field id="pw-confirm" label={tx("Confirm new password")} help={mismatch ? tx("Doesn't match yet.") : " "}>
              <input id="pw-confirm" className="ot-input" type={show ? "text" : "password"} autoComplete="new-password" value={pw.confirm} onChange={(e) => setPw({ ...pw, confirm: e.target.value })} aria-invalid={!!mismatch} />
            </Field>
          </div>
          <div style={{ display: "flex", gap: 12, alignItems: "center", flexWrap: "wrap" }}>
            <button className="ot-btn ot-btn-primary" type="submit" disabled={busy || !pw.current || pw.next.length < 10 || pw.next !== pw.confirm}>{busy ? tx("Saving…") : tx("Change password")}</button>
            <label className="ot-check"><input type="checkbox" checked={show} onChange={(e) => setShow(e.target.checked)} />{tx("Show passwords")}</label>
          </div>
          <Notice tone={msg.tone || "info"} onClose={() => setMsg({})}>{msg.text}</Notice>
        </form>
      </Card>}
    </div>
  );
}

// Local seats: the server's own seat list, which nobody can edit from the app — said plainly, with the
// pages that do help (who is working on what; each person's AI share) rather than silently showing My account.
function LocalMembers() {
  const { isManager } = useAuth();
  return (
    <Card id="set-members" icon="team" title={tx("Members")} sub={tx("Who can sign in to this workspace.")}>
      <p style={{ margin: 0, font: "13.5px/1.55 var(--f-body)" }}>
        {tx("This workspace's seats are created by whoever runs this copy: they add or remove people and give each a first password. Ask them to add someone; the new person signs in with their work email and replaces the password under My account.")}
      </p>
      {isManager && <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
        <Link className="ot-btn" to="/dashboard"><Icon name="team" size={15} />{tx("See who is working on what")}</Link>
      </div>}
    </Card>
  );
}

export default function Settings() {
  const { isManager, isOwner } = useAuth();
  const prod = useProduct();
  const loc = useLocation();
  const nav = useNavigate();
  const isAdmin = isManager;
  // Teams (the Teams section, the Team sheet) is a hosted workspace's only (lib/hostedWorkspace.js); off in the desktop app
  const hosted = useHostedWorkspace();
  const tabs = [
    ["account-ai", "Account & AI", "sparkle"],
    ["account", "My account", "user"],
    ...(isAdmin ? [["company", "Company", "building"]] : []),
    ["contacts", "Contacts", "team"],
    ["ai", "AI & data", "key"],
  ];
  const raw = (loc.hash || "").slice(1);
  // #team (the sidebar's Team, old links) is the same place as #members (e2e4: it opened My account)
  // #aa-agent (the MCP error messages and docs name "Connect your own AI agent") is a section of Account & AI: that tab, scrolled to it
  const aaSection = /^aa-[a-z-]+$/.test(raw) ? raw : "";
  const want0 = aaSection ? "account-ai" : raw.startsWith("/") || raw === "team" ? "members" : raw;
  // one "Team" (e2e: Settings listed both Team and Members): on this server's own seats an old #members link opens the
  // company's Team sheet, which says how seats are added
  const localTeam = want0 === "members" && isAdmin && hosted;
  const want = localTeam ? "company" : want0;
  // the company area reads its sheet from ?section=: send #team / #members there, so the Team sheet itself opens
  useEffect(() => {
    if (localTeam) nav({ search: "?section=team", hash: "company" }, { replace: true, state: loc.state });
  }, [localTeam]); // eslint-disable-line react-hooks/exhaustive-deps
  const tab = tabs.some(([k]) => k === want) ? want : (!want ? "account-ai" : "account");
  useEffect(() => {
    if (!aaSection || tab !== "account-ai") return undefined;
    // the section renders once the account state has loaded: look for it for a moment
    let tries = 0;
    const timer = setInterval(() => {
      const el = document.getElementById(aaSection);
      if (el) { el.scrollIntoView({ block: "start" }); clearInterval(timer); } else if (++tries > 40) clearInterval(timer);
    }, 100);
    return () => clearInterval(timer);
  }, [aaSection, tab]);
  // Opened from a Library setup step: offer the way back to the same section.
  const back = typeof loc.state?.libraryReturn === "string" && loc.state.libraryReturn.startsWith("/library") ? loc.state.libraryReturn : "";
  const go = (k) => nav({ hash: k }, { replace: true, state: loc.state });
  const label = Object.fromEntries(tabs.map(([k, l]) => [k, l]));
  // ?focus=<section heading id> (e.g. set-mailbox from the Inbox): land on that card, not the top of the section
  const focus = new URLSearchParams(loc.search).get("focus") || "";
  useEffect(() => {
    if (!focus) return undefined;
    const t = setTimeout(() => {
      const el = document.getElementById(focus);
      const card = el?.closest("section") || el;
      if (!card) return;
      card.scrollIntoView({ block: "start", behavior: scrollBehavior() });
      card.setAttribute("data-focus", "");
      setTimeout(() => card.removeAttribute("data-focus"), 1800);
    }, 250);
    return () => clearTimeout(t);
  }, [focus, tab]);
  // ONE navigation layer (2026-10-31; it was a title block, Settings' own index and the company sheets' index across the
  // top — three): one list on the left, the company's sheets inside it under "Company", each with its ○ ◐ ● △ mark.
  const setup = useSetup(isAdmin);
  const section = localTeam ? "team" : new URLSearchParams(loc.search).get("section") || "company";
  const companyItems = isAdmin ? [
    ...sheetIndexItems(setup.view).filter((x) => COMPANY_SECTIONS.includes(x.id)),
    { id: "more", label: tx("More settings") },
    { id: "checklist", label: tx("Setup checklist"), ...(() => { const open = (setup.view?.checklist || []).filter((x) => !x.done).length; return { status: open ? "needs" : "done", count: open || undefined }; })() },
  ] : [];
  const goCompany = (id) => nav({ search: `?section=${id}`, hash: "company" }, { state: loc.state });
  const item = (k, l, current, onClick, mark) => (
    <li key={k}><button type="button" className="st-nav-item" aria-current={current ? "page" : undefined} onClick={onClick}>
      <span>{l}</span>{mark}</button></li>
  );
  const nav_ = (
    <nav className="st-nav" aria-label={tx("Settings sections")}>
      <ul>
        {item("account-ai", tx("Account & AI"), tab === "account-ai", () => go("account-ai"))}
        {item("account", tx("My account"), tab === "account", () => go("account"))}
        {isAdmin && <li className="st-group"><span className="st-group-h" id="st-company-h">{tx("Company")}</span>
          <ul aria-labelledby="st-company-h">{companyItems.map((x) => item(x.id, x.label, tab === "company" && section === x.id, () => goCompany(x.id),
            x.status && x.status !== "none" ? <StatusMark status={x.status} count={x.count} size="sm" label={x.label} /> : null))}</ul></li>}
        {item("contacts", "Contacts", tab === "contacts", () => go("contacts"))}
        {item("ai", tx("AI & data"), tab === "ai", () => go("ai"))}
      </ul>
      <div className="st-nav-foot">
        <span>{prod.tenant || prod.name}{" "}{tx("· on this computer")}</span>
      </div>
    </nav>
  );
  return (
    <PageFrame className="pf pf-settings st" mainLabel={tx("Settings")} heading={false} index={nav_}>
      <h1 className="ot-sr">{tx("Settings ·")}{" "}{label[tab]}</h1>
      <div className="pf-body">
        {back && <Link className="ot-btn ot-btn-sm ot-btn-ghost st-back" to={back}><Icon name="chevronLeft" size={14} />{tx("Back to Library")}</Link>}
        <div className={tab === "company" ? "pf-company" : "pf-narrow"} role="region" id={`set-panel-${tab}`} aria-label={label[tab]}>
          {tab === "account-ai" ? <AccountAiTab isAdmin={isAdmin} teams={<TeamsSection />} /> : tab === "company" ? <CompanyTab /> : tab === "members" ? <LocalMembers /> : tab === "contacts" ? <Contacts /> : tab === "ai" ? <AiTab isAdmin={isAdmin} canExport={isAdmin || isOwner} /> : <AccountTab />}
        </div>
      </div>
    </PageFrame>
  );
}
