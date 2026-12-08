// My settings — the per-estimator rung of the waste ladder (lib/waste.js).
//
// Each estimator keeps ONE number here: the waste their new conditions start at.
// Blank = none of my own, the company default applies. It is stamped when a condition is
// minted and never re-applied to an existing one — a bid priced yesterday does not move
// because this did. `MyWasteDefault` is the panel (Settings → My account); the default
// export wraps it in a dialog for quick access.
import { useEffect, useState } from "react";
import { api } from "../api.js";
import Notice from "./Notice.jsx";
import { useSuite } from "../lib/suites.js";
import { flipMentionEmail, mentionToggleState } from "../lib/mentionEmailPref.js";
import { tx } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";
import { confirmDialog } from "../lib/dialogs.js";
import { RESET_SCOPE, resetMyDefaults } from "../lib/myDefaultsReset.js";

// Reset my settings to defaults (the open-source "Reset profile to defaults", scoped to what is mine: the company's
// conditions, materials, assemblies and stamps stay). One button under My estimating defaults.
export function MyDefaultsReset({ onDone }) {
  const [msg, setMsg] = useState("");
  async function reset() {
    const ok = await confirmDialog({
      title: "Reset my settings to defaults?",
      body: <div><p style={{ margin: "0 0 6px" }}>{tx("This clears:")}</p><ul style={{ margin: 0, paddingLeft: 18 }}>{RESET_SCOPE.map((t) => <li key={t}>{t}</li>)}</ul>
        <p style={{ margin: "8px 0 0" }}>{tx("Your company's conditions, materials, assemblies and stamps stay, and no project takeoff changes.")}</p></div>,
      confirmLabel: "Reset my settings", tone: "danger",
    });
    if (!ok) return;
    const r = await resetMyDefaults(api);
    setMsg(r.waste ? "Your settings are back to the defaults. Company libraries and takeoffs are unchanged."
      : "Your report settings are back to the defaults; your default waste could not be cleared here.");
    onDone?.();
  }
  return (
    <div className="ot-field" data-reset-my-defaults="">
      <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
        <button type="button" className="ot-btn ot-btn-ghost" onClick={reset}
          title={tx("Clear your own settings — report templates, theme, columns and your default waste. The company's libraries and every takeoff stay.")}>{tx("Reset my settings to defaults")}</button>
      </div>
      <Notice tone="positive" onClose={() => setMsg("")}>{msg}</Notice>
    </div>
  );
}

export function MyWasteDefault() {
  const flooringCo = useSuite("flooring");   // roll goods: a flooring company's words only
  const [prefs, setPrefs] = useState(null);
  const [draft, setDraft] = useState("");
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");
  useEffect(() => {
    api.myPrefs().then((p) => { setPrefs(p); setDraft(p.default_waste_pct == null ? "" : String(p.default_waste_pct)); })
      .catch((e) => setErr(e.message));
  }, []);
  async function save(v) {
    setErr(""); setMsg("");
    try {
      const p = await api.saveMyPrefs({ default_waste_pct: v === "" ? null : Number(v) });
      setPrefs(p); setDraft(p.default_waste_pct == null ? "" : String(p.default_waste_pct));
      setMsg(p.source === "estimator" ? tx("Saved — your new conditions start at {{effective_waste_pct}}% waste.", { effective_waste_pct: p.effective_waste_pct })
        : tx("Cleared — your new conditions take the company default, {{v1}}%.", { v1: p.company_default_waste_pct }));
    } catch (e) { setErr(e.message); }
  }
  const dirty = prefs && draft !== (prefs.default_waste_pct == null ? "" : String(prefs.default_waste_pct));
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
      <div className="ot-field">
        <label className="ot-label" htmlFor="my-default-waste">{tx("My default waste")}</label>
        <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          <div className="ot-input-wrap" style={{ width: 150 }}>
            <input id="my-default-waste" name="my-default-waste" className="ot-input" type="number" min="0" max="100" step="0.5" value={draft} disabled={!prefs}
              placeholder={prefs ? tx("{{v1}} (company)", { v1: prefs.company_default_waste_pct }) : ""}
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); save(draft); } }} style={{ paddingRight: 32 }} />
            <span style={{ position: "absolute", right: 12, color: "var(--ink-muted)", pointerEvents: "none" }}>%</span>
          </div>
          <button type="button" className="ot-btn ot-btn-primary" onClick={() => save(draft)} disabled={!dirty}>{tx("Save")}</button>
          {prefs?.default_waste_pct != null && (
            <button type="button" className="ot-btn ot-btn-ghost" onClick={() => save("")} title={tx("Use the company default instead of my own")}>{tx("Use company default")}</button>
          )}
          {prefs && <span className="ot-badge no-dot" style={{ marginLeft: "auto" }}>{tx("Now")}{" "}{prefs.effective_waste_pct}% · {prefs.source === "estimator" ? tx("mine") : tx("company")}</span>}
        </div>
        <p className="ot-help">
          <Tx k={"New conditions you create start here — the chip beside a condition's waste reads <0>mine</0>. Blank uses the company default (<1/>). A number typed on a condition is that condition's own<2/>. Changing this never re-prices an existing condition."} c={[<b />, prefs ? `${prefs.company_default_waste_pct}%` : "…", flooringCo ? tx(", and roll goods take their cut plan") : ""]} />
        </p>
      </div>
      <Notice tone="positive" onClose={() => setMsg("")}>{msg}</Notice>
      <Notice tone="danger" onClose={() => setErr("")}>{err}</Notice>
    </div>
  );
}

// "Email me when I'm mentioned" — one switch, saved the instant it flips (works for every seat,
// including the read-only owner seat). Hidden when this tenant has no mention storage.
export function MyMentionEmail() {
  const [prefs, setPrefs] = useState(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { api.myMentionEmail().then(setPrefs).catch((e) => setErr(e.message)); }, []);
  const { visible, on } = mentionToggleState(prefs);
  async function flip() {
    setBusy(true); setErr("");
    const r = await flipMentionEmail(api, prefs, setPrefs);
    setPrefs(r.prefs); setErr(r.error); setBusy(false);
  }
  if (!visible) return err ? <Notice tone="danger" onClose={() => setErr("")}>{err}</Notice> : null;
  return (
    <div className="ot-field">
      <label style={{ display: "flex", gap: 10, alignItems: "flex-start", cursor: "pointer" }}>
        <input id="my-mention-email" name="my-mention-email" type="checkbox" role="switch" checked={on} disabled={busy} onChange={flip} />
        <span><span className="ot-label" style={{ display: "block" }}>{tx("Email me when I'm mentioned")}</span>
          <span className="ot-help" style={{ display: "block", margin: 0 }}>
            {tx("Mentions always show in the bell. Every mention email also has an unsubscribe link.")}
          </span></span>
      </label>
      <Notice tone="danger" onClose={() => setErr("")}>{err}</Notice>
    </div>
  );
}

// Job email alerts: four switches, each saved the instant it flips, and the morning summary's time. Every alert email
// also carries a one-click unsubscribe for its own kind.
const ALERTS = [
  ["bid_due", tx("Bid due soon"), tx("The day before a bid is due and the morning of.")],
  ["plans", tx("Plans and specs read, takeoff ready"), tx("When a project's plans and spec books finish reading (including a bid invite auto-imported from email), and when the automatic takeoff is ready to review.")],
  ["inbox", tx("Quotes and replies"), tx("A vendor or sub quote, an RFI answer, an award or a PO landed in the Inbox.")],
  ["summary", tx("Daily summary"), tx("One morning email: bids due this week, what came in, what's waiting on you. Skipped when there's nothing to say.")],
];

export function MyJobAlerts() {
  const [prefs, setPrefs] = useState(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState("");
  useEffect(() => { api.myAlerts().then(setPrefs).catch((e) => setErr(e.message)); }, []);
  async function save(patch, key) {
    setBusy(key); setErr("");
    try { setPrefs(await api.saveMyAlerts(patch)); }
    catch (e) { setErr(e.message); }
    setBusy("");
  }
  if (!prefs) return err ? <Notice tone="danger" onClose={() => setErr("")}>{err}</Notice> : null;
  if (!prefs.available) return <p className="ot-help" style={{ margin: 0 }}>{tx("Your seat has no email address, so job alerts show in the bell only.")}</p>;
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
      {ALERTS.map(([key, label, help]) => (
        <div className="ot-field" key={key}>
          <label style={{ display: "flex", gap: 10, alignItems: "flex-start", cursor: "pointer" }}>
            <input id={`my-alert-${key}`} name={`my-alert-${key}`} type="checkbox" role="switch" checked={!!prefs[key]}
              disabled={busy === key} onChange={(e) => save({ [key]: e.target.checked }, key)} />
            <span><span className="ot-label" style={{ display: "block" }}>{label}</span>
              <span className="ot-help" style={{ display: "block", margin: 0 }}>{help}</span></span>
          </label>
        </div>
      ))}
      <label htmlFor="my-alert-time" style={{ display: "flex", alignItems: "center", gap: 10, font: "13.5px var(--f-body)" }}>
        {tx("Send my summary at")}
        <input id="my-alert-time" className="ot-input" type="time" step="900" value={prefs.summary_time || "07:00"}
          disabled={!prefs.summary || busy === "time"} style={{ maxWidth: 130 }}
          onChange={(e) => e.target.value && save({ summary_time: e.target.value }, "time")} />
        <span className="ot-help" style={{ margin: 0 }}>{tx("company time")}</span>
      </label>
      <Notice tone="danger" onClose={() => setErr("")}>{err}</Notice>
    </div>
  );
}

export default function MySettings({ onClose }) {
  useEffect(() => {
    const onKey = (e) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <div className="ot-overlay" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="ot-dialog" role="dialog" aria-modal="true" aria-labelledby="ot-mysettings-title">
        <div className="ot-dialog-head"><div><h2 id="ot-mysettings-title">{tx("My settings")}</h2><p>{tx("Defaults that apply only to the conditions you create.")}</p></div></div>
        <div className="ot-dialog-body"><MyWasteDefault /></div>
        <div className="ot-dialog-foot"><button type="button" className="ot-btn" onClick={onClose}>{tx("Close")}</button></div>
      </div>
    </div>
  );
}
