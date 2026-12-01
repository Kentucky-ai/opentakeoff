// G-009 Team: list the people who should bid with you. This server keeps its own seats, so nobody can be invited from
// the app (the server's operator adds seats): the sheet says so and writes the request to send them instead of
// leaving a button that goes nowhere (audit area 1 #16).
//
// The sheet ticks only when the work is real (e2e P1-3): someone else can sign in, people were invited (or their seats
// requested), or the admin says plainly that it is just them for now — never because the sheet was passed through.
import { useState } from "react";
import { toast } from "../../lib/toast.js";
import { ChoiceCards, SetupSheet, SheetFoot } from "./parts.jsx";
import { refreshSetup, saveSettings } from "./setupStore.js";
import { tx } from "../../i18n/index.js";

const ROLES = [
  { id: "admin", label: tx("Admin"), body: tx("Everything an estimator does, plus company setup, prices and people.") },
  { id: "estimator", label: tx("Estimator"), body: tx("Takes off, prices and sends bids on the projects they work on.") },
  { id: "reviewer", label: tx("Reviewer"), body: tx("Reads and checks bids; the company's prices and setup are read-only.") },
];

export default function TeamSheet({ flow }) {
  const people = flow.view?.counts?.people ?? 1;
  // the people listed before are kept with the company (settings.setup_team_people), so Continue never drops them
  const kept = Array.isArray(flow.settings?.setup_team_people) ? flow.settings.setup_team_people : [];
  const [rows, setRows] = useState(() => (kept.length ? kept.map((p) => ({ role: "estimator", ...p })) : [{ name: "", email: "", role: "estimator" }]));
  const said = flow.settings?.setup_team || "";
  const [who, setWho] = useState(said === "solo" ? "solo" : "team");
  const [busy, setBusy] = useState(false);
  async function answer(value) {   // the admin's own word: "solo" or "requested"
    await saveSettings({ setup_team: value });
    await refreshSetup();
  }
  const filled = rows.filter((r) => r.name.trim() || r.email.trim());
  const request = `Please add ${filled.length === 1 ? "this person" : "these people"} to OpenTakeoff:\n` +
    filled.map((r) => `- ${r.name.trim() || tx("(name)")} <${r.email.trim() || "email"}>, ${ROLES.find((x) => x.id === r.role)?.label}`).join("\n");

  async function copy() {
    if (!filled.length) { toast(tx("Add a name or email first."), { tone: "warn" }); return; }
    try { await navigator.clipboard.writeText(request); await answer("requested").catch(() => {}); toast(tx("Request copied. Send it to whoever runs this copy."), { tone: "positive" }); }
    catch { toast(tx("Copy was blocked by the browser. Select the text and copy it."), { tone: "warn" }); }
  }
  // Continue: "just me" is recorded as such; otherwise the sheet is passed through and stays open until people come
  async function next() {
    // a typed person is saved with the request, never silently dropped (e2e4); an email that can't be one stops here
    const bad = who !== "solo" ? filled.find((r) => r.email.trim() && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(r.email.trim())) : null;
    if (bad) { toast(tx("Check the email for {{v1}}: “{{email2}}” is not an address.", { v1: bad.name.trim() || tx("the person you added"), email2: bad.email.trim() }), { tone: "warn", key: "setup-save" }); return; }
    setBusy(true);
    try {
      if (who === "solo") await answer("solo");
      else if (filled.length || kept.length) {
        await saveSettings({ setup_team_people: filled.map((r) => ({ name: r.name.trim(), email: r.email.trim(), role: r.role })), ...(filled.length ? { setup_team: "requested" } : said === "solo" ? { setup_team: "" } : {}) });
        if (filled.length) toast(tx("Saved {{v1}} to request. Copy the request from this sheet any time.", { v1: filled.length === 1 ? tx("1 person") : `${filled.length} people` }), { tone: "positive", key: "setup-team" });
      }
      else if (said === "solo") await saveSettings({ setup_team: "" });
      if (flow.mode === "setup") await flow.done("team"); else { await refreshSetup(); toast(tx("Saved."), { tone: "positive", key: "setup-save" }); }
    } catch (e) { toast(e.message, { tone: "danger", key: "setup-save" }); }
    setBusy(false);
  }
  const preview = (
    <div className="setup-preview-stack">
      <dl className="set-fields">
        <dt>{tx("People who can sign in")}</dt><dd data-num="">{people}</dd>
      </dl>
      <ul className="setup-roles">{ROLES.map((r) => <li key={r.id}><b>{r.label}</b><span>{r.body}</span></li>)}</ul>
    </div>
  );
  return (
    <SetupSheet flow={flow} id="team" preview={preview} previewLabel={tx("Roles")}
      foot={flow.mode === "setup" ? <SheetFoot flow={flow} id="team" busy={busy} label={who === "solo" ? tx("Continue on my own") : tx("Continue")}
        onSave={next} hint={who === "solo" ? "" : people > 1 ? "" : tx("Stays open until someone joins.")} />
        : <SheetFoot flow={flow} id="team" busy={busy} onSave={next} dirty={(who === "solo") !== (said === "solo") || JSON.stringify(filled.map((r) => [r.name.trim(), r.email.trim(), r.role])) !== JSON.stringify(kept.map((r) => [r.name, r.email, r.role || "estimator"]))}
          hint={tx("Seats are added by whoever runs this copy.")} />}>
      {people <= 1 && <ChoiceCards name="g9" label={tx("Who bids with you")} value={who} onChange={setWho} options={[
        { value: "team", title: tx("Others will join"), body: tx("List who should get a seat and send the request.") },
        { value: "solo", title: tx("Just me for now"), body: tx("Nothing to invite. You can add people any time from Settings.") },
      ]} />}
      {who === "solo" && people <= 1 ? null : <>
      <>
        <p className="setup-p">{tx("People sign in with seats that whoever runs this copy adds; OpenTakeoff can't send invites from here. List who you want and copy the request to send them.")}</p>
        <div className="set-table-wrap" style={{ "--set-table-min": "520px" }}>
          <table className="set-table team-table" data-fixed="">
            {/* the email gets the room (e2e4: ~160 px clipped "ridgeline.example.invalid") */}
            <colgroup><col style={{ width: "25%" }} /><col /><col style={{ width: 136 }} /></colgroup>
            <thead><tr><th>{tx("Name")}</th><th>{tx("Email")}</th><th>{tx("Role")}</th></tr></thead>
            <tbody>{rows.map((r, i) => (
              <tr key={i}>
                <td><input className="ot-input" aria-label={tx("Person {{v1}} name", { v1: i + 1 })} placeholder={tx("Name")} value={r.name} onChange={(e) => setRows((rs) => rs.map((x, j) => (j === i ? { ...x, name: e.target.value } : x)))} /></td>
                <td><input className="ot-input" type="email" aria-label={tx("Person {{v1}} email", { v1: i + 1 })} placeholder={tx("Email")} value={r.email} onChange={(e) => setRows((rs) => rs.map((x, j) => (j === i ? { ...x, email: e.target.value } : x)))} /></td>
                <td><select className="ot-input" aria-label={tx("Person {{v1}} role", { v1: i + 1 })} value={r.role} onChange={(e) => setRows((rs) => rs.map((x, j) => (j === i ? { ...x, role: e.target.value } : x)))}>
                  {ROLES.map((x) => <option key={x.id} value={x.id}>{x.label}</option>)}</select></td>
              </tr>))}</tbody>
          </table>
        </div>
        <div className="setup-callout-actions">
          <button type="button" className="ot-btn ot-btn-sm" onClick={() => setRows((rs) => [...rs, { name: "", email: "", role: "estimator" }])}>{tx("Add a person")}</button>
          <button type="button" className="ot-btn ot-btn-sm" onClick={copy} disabled={!filled.length}>{tx("Copy the request")}</button>
        </div>
      </>
      </>}
    </SetupSheet>
  );
}
