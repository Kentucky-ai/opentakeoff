// Files the Plan Indexer split when it indexed the set (its documents[], applied by backend document_split.py): one upload
// or email attachment that held both drawings and a project manual became "<name> - Drawings.pdf" and
// "<name> - Specifications.pdf", each read by its own reader. Says which pages went where, and puts the file back as it came in one click when the split is wrong.
import { useState } from "react";
import { api } from "../api.js";
import { Icon } from "../brand/icons.jsx";
import { tx } from "../i18n/index.js";

export function splitGroups(sources) {
  const groups = new Map();
  for (const s of sources || []) {
    const src = s?.split_from;
    if (!src?.sha256) continue;
    const g = groups.get(src.sha256) || { sha256: src.sha256, name: src.name, pages: src.pages, parts: [] };
    g.parts.push({ name: s.name, role: s.document_role, pagesHere: src.pages_here });
    groups.set(src.sha256, g);
  }
  return [...groups.values()];
}

// The one-line upload notice: "Bid Set.pdf held drawings and specifications: pages 1-436 → specs, 437-475 → drawings."
export function splitSummary(sources, names) {
  return splitGroups(sources).filter((g) => !names || names.includes(g.name)).map((g) => {
    const part = (role) => g.parts.find((p) => (role === "specification") === (p.role === "specification"));
    const d = part("drawing"), sp = part("specification");
    return tx("{{name}} held drawings and specifications, so it was split: pages {{pagesHere}} are the drawings, pages {{pagesHere2}} the specifications.", { name: g.name, pagesHere: d?.pagesHere, pagesHere2: sp?.pagesHere });
  }).join(" ");
}

export default function SplitNotices({ projectId, sources, canEdit, onChanged }) {
  const groups = splitGroups(sources);
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState("");
  if (!groups.length) return null;
  async function undo(g, keepAs) {
    const ok = window.confirm(tx("Put {{name}} back as one file ({{v1}})?", { name: g.name, v1: keepAs === "specification" ? "specifications" : keepAs === "drawing" ? tx("drawings") : tx("unclassified") }) + "\n\n"
      + tx("{{map2}} will be removed. Any takeoff drawn on them stays in the project but loses its sheet.", { map2: g.parts.map((p) => p.name).join(" and ") }));
    if (!ok) return;
    setBusy(g.sha256); setErr("");
    try { await api.unsplitDocument(projectId, g.sha256, keepAs); await onChanged?.(); }
    catch (e) { setErr(e.message); }
    setBusy("");
  }
  return (
    <section className="ot-split" aria-label={tx("Files split into drawings and specifications")}>
      {groups.map((g) => (
        <div key={g.sha256} className="ot-split-row">
          <span className="ot-split-ico" aria-hidden="true"><Icon name="sheets" size={16} /></span>
          <div className="ot-split-body">
            <strong>{g.name}{" "}{tx("was split into drawings and specifications")}</strong>
            <ul>
              {g.parts.map((p) => (
                <li key={p.name}><span className={`ot-badge no-dot ${p.role === "specification" ? "is-info" : ""}`}>{p.role === "specification" ? tx("Specs") : tx("Drawings")}</span>
                  {" "}{tx("pages")}{" "}{p.pagesHere}{g.pages ? ` of ${g.pages}` : ""} → <span className="ot-split-name">{p.name}</span></li>
              ))}
            </ul>
            <p>{tx("Each part is read by its own reader: the drawings for the takeoff, the specifications for cited lookup.")}</p>
            {err && busy === "" && <p role="alert" className="ot-split-err">{err}</p>}
          </div>
          {canEdit && (
            <details className="ot-split-undo">
              <summary className="ot-btn ot-btn-sm" aria-disabled={busy === g.sha256}>{busy === g.sha256 ? tx("Restoring…") : tx("Wrong? Keep as one file")}</summary>
              <div role="menu">
                <button type="button" role="menuitem" className="ot-btn ot-btn-sm ot-btn-ghost" onClick={() => undo(g, "drawing")}>{tx("Keep as one file of drawings")}</button>
                <button type="button" role="menuitem" className="ot-btn ot-btn-sm ot-btn-ghost" onClick={() => undo(g, "specification")}>{tx("Keep as one file of specifications")}</button>
                <button type="button" role="menuitem" className="ot-btn ot-btn-sm ot-btn-ghost" onClick={() => undo(g, "unknown")}>{tx("Keep as one unclassified file")}</button>
              </div>
            </details>
          )}
        </div>
      ))}
    </section>
  );
}
