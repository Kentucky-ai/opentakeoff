// The one question "Confirm all printed scales" asks for the whole set (owner 2026-12-05): each sheet the server could not
// settle by itself, why, and a one-click button per view it prints. A click confirms that scale on that sheet (the same
// confirm-scale a person's pick on the canvas uses); the list stays open for the next sheet.
import { useState } from "react";
import { api } from "../api.js";
import { tx } from "../i18n/index.js";

const WHY = {
  views: () => tx("several views, each boxed at its own printed scale"),
  several: () => tx("several views at different scales"),
  conflict: () => tx("the note and the dimensions disagree"),
  unchecked: () => tx("not a plan view; nothing checked it"),
  nts: () => tx("not to scale"),
  none: () => tx("no scale printed"),
};

export default function ScaleAskList({ projectId, ask, onSet = null }) {
  const [done, setDone] = useState({});
  const [busy, setBusy] = useState("");
  const pick = async (a, c) => {
    const k = `${a.sheet_id}|${c.label}`;
    setBusy(k);
    try {
      await api.confirmScale(projectId, a.sheet_id, c.label);
      setDone((d) => ({ ...d, [a.sheet_id]: c.label }));
      onSet?.(a.sheet_id);
    } catch (e) {
      setDone((d) => ({ ...d, [a.sheet_id]: `! ${e?.message || e}` }));
    } finally { setBusy(""); }
  };
  const confirmViews = async (a) => {
    setBusy(a.sheet_id);
    try {
      const r = await api.autoScales(projectId, true, [a.sheet_id], true);
      const got = (r?.applied || [])[0];
      setDone((d) => ({ ...d, [a.sheet_id]: got ? tx("{{n}} views set, each at its own scale", { n: (got.views || []).length }) : `! ${tx("Not set")}` }));
      if (got) onSet?.(a.sheet_id);
    } catch (e) {
      setDone((d) => ({ ...d, [a.sheet_id]: `! ${e?.message || e}` }));
    } finally { setBusy(""); }
  };
  return (
    <ul className="cv-scale-ask" data-testid="scale-ask" style={{ listStyle: "none", padding: 0, margin: 0, maxHeight: 360, overflow: "auto" }}>
      {ask.map((a) => (
        <li key={a.sheet_id} style={{ padding: "6px 0", borderBottom: "1px solid var(--line, #e5e5e5)" }}>
          <div><b>{a.sheet}</b> <span style={{ opacity: 0.75 }}>· {(WHY[a.reason] || (() => a.why || ""))()}</span></div>
          {done[a.sheet_id] ? <div>{done[a.sheet_id].startsWith("!") || a.views ? done[a.sheet_id] : tx("Set to {{label}}", { label: done[a.sheet_id] })}</div> : (
            <div style={{ display: "flex", flexWrap: "wrap", gap: 6, marginTop: 4 }}>
              {(a.views || []).length > 0 && (
                <button type="button" className="ot-btn ot-btn-sm" disabled={!!busy} onClick={() => confirmViews(a)}
                  title={(a.views || []).map((v) => `${v.title || tx("view")}: ${v.label}`).join("\n")}>
                  {tx("Confirm the {{n}} view scales ({{labels}})", { n: a.views.length, labels: [...new Set(a.views.map((v) => v.label))].join(", ") })}
                </button>)}
              {a.reason === "several" && <span style={{ opacity: 0.75 }}>{tx("Box each view on the sheet: Scale menu, Viewport scale. One value never covers a sheet with several scales.")}</span>}
              {!(a.views || []).length && a.reason !== "several" && (a.choices || []).map((c) => (
                <button key={`${c.label}|${c.title}`} type="button" className="ot-btn ot-btn-sm" disabled={!!busy}
                  onClick={() => pick(a, c)}>{c.title ? tx("{{label}} ({{title}})", { label: c.label, title: c.title }) : c.label}</button>
              ))}
              {!(a.choices || []).length && a.reason !== "several" && <span style={{ opacity: 0.75 }}>{tx("Calibrate it on the sheet (Scale menu).")}</span>}
            </div>)}
        </li>
      ))}
    </ul>
  );
}
