// "This looks like a revision" (revisions plan 1.2, audit B26): an upload whose pages re-use sheet numbers the project
// already has. The file is held out of the plan set (staged) while the person decides: record it as an addendum /
// revision (Documents › Addenda opens with the form filled and the file ticked), or add its pages as new sheets.
// "Decide later" keeps it waiting in Documents › Addenda. The numbers are read free on this computer (revision-check).
import { useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import { NOT_DRAWINGS, announceRevision, prefillFor, reissued, reissueSentence, sendPrefill } from "../lib/revisionIntake.js";
import { tx } from "../i18n/index.js";

const KINDS = () => [["addendum", tx("Addendum")], ["revision", tx("Revision")], ["asi", tx("ASI")], ["bulletin", tx("Bulletin")], ["other", tx("Other")]];

export default function RevisionDetectDialog({ projectId, check, onClose, onRecord, onAdded }) {
  const r = reissued(check);
  const [choice, setChoice] = useState("record");
  const [form, setForm] = useState(() => prefillFor(r.files.map((f) => f.name)));
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const first = useRef(null);
  useEffect(() => { first.current?.focus(); }, []);
  if (!r.files.length) return null;
  const names = r.files.map((f) => f.name);

  async function go() {
    setBusy(true); setErr("");
    try {
      if (choice === "record") {
        sendPrefill(projectId, { ...form, files: names });
        onRecord?.(names);
      } else {
        await api.stageDocuments(projectId, names, false, "sheets");
        onAdded?.(names);
      }
      onClose?.();
    } catch (e) { setErr(String(e?.message || e)); }
    finally { setBusy(false); }
  }

  return (
    <div className="ot-overlay" style={{ zIndex: 80 }} onKeyDown={(e) => { if (e.key === "Escape") onClose?.(); }}>
      <div className="ot-dialog" role="dialog" aria-modal="true" aria-labelledby="rv-detect-title" data-revision-dialog style={{ width: "min(600px, 100%)" }}>
        <div className="ot-dialog-head">
          <div style={{ minWidth: 0 }}>
            <p style={{ margin: 0 }}>{names.join(", ")}</p>
            <h2 id="rv-detect-title" style={{ marginTop: 2 }}>{tx("This looks like a revision")}</h2>
          </div>
        </div>
        <div className="ot-dialog-body">
          <p style={{ marginTop: 0 }} data-reissue-sentence>{reissueSentence(check)}</p>
          <p className="ot-help" style={{ marginTop: 0 }}>{tx("It stays out of the plan set until you decide, so the set keeps one current copy of each sheet.")}</p>
          <fieldset style={{ border: 0, padding: 0, margin: "10px 0 0", display: "grid", gap: 10 }}>
            <legend className="ot-sr">{tx("What is this file?")}</legend>
            <label style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
              <input ref={first} type="radio" name="rv-choice" value="record" checked={choice === "record"} onChange={() => setChoice("record")} />
              <span>{tx("Record as")}</span>
              <select className="ot-input ot-input-sm" aria-label={tx("Kind")} value={form.kind} disabled={choice !== "record"}
                onChange={(e) => setForm({ ...form, kind: e.target.value })}>
                {KINDS().map(([k, l]) => <option key={k} value={k}>{l}</option>)}
              </select>
              <input className="ot-input ot-input-sm" style={{ width: 70 }} aria-label={tx("Number")} placeholder={tx("No.")} value={form.number}
                disabled={choice !== "record"} onChange={(e) => setForm({ ...form, number: e.target.value })} />
              <span>{tx("dated")}</span>
              <input type="date" className="ot-input ot-input-sm" aria-label={tx("Issue date")} value={form.date || ""} disabled={choice !== "record"}
                onChange={(e) => setForm({ ...form, date: e.target.value })} />
            </label>
            <label style={{ display: "flex", gap: 8, alignItems: "center" }}>
              <input type="radio" name="rv-choice" value="sheets" checked={choice === "sheets"} onChange={() => setChoice("sheets")} />
              <span>{tx("Add as new sheets")}</span><span className="ot-help" style={{ margin: 0 }}>{tx("(they join the plan set beside the sheets with the same numbers)")}</span>
            </label>
          </fieldset>
          {err && <p role="alert" style={{ color: "var(--c-danger)", fontSize: 13 }}>{err}</p>}
        </div>
        <div className="ot-dialog-foot">
          <button type="button" className="ot-btn" onClick={onClose} disabled={busy} title={tx("It waits in Documents › Addenda, out of the plan set")}>{tx("Decide later")}</button>
          <button type="button" className="ot-btn ot-btn-primary" onClick={go} disabled={busy} data-revision-go>
            {busy ? "…" : choice === "record" ? tx("Record it") : tx("Add as new sheets")}</button>
        </div>
      </div>
    </div>
  );
}

/** After an upload: which of the new plan files re-issue sheets. Stages them (out of the plan set) and announces it.
 * Returns the check when something re-issues sheets, else null. Never throws (a failed check is a plain upload). */
export async function checkUpload(projectId, newFiles, type = "") {
  if (NOT_DRAWINGS.has(type)) return null;          // specifications and reference documents are not re-issued sheets
  const names = (newFiles || []).filter((n) => /\.pdf$/i.test(n));
  if (!names.length) return null;
  try {
    const check = await api.revisionCheck(projectId, names);
    const r = reissued(check);
    if (!r.files.length) return null;
    await api.stageDocuments(projectId, r.files.map((f) => f.name), true);
    announceRevision(projectId, check);
    return check;
  } catch { return null; }
}
