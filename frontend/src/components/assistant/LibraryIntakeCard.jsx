// A company file the assistant staged for the library (backend/library_intake.py): the person's own click imports
// it. The assistant can preview and draft; it can never commit, so the button lives here, not in the model's reply.
import { useState } from "react";
import { api } from "../../api.js";
import { Ico } from "./icons.jsx";
import { tx, appLocale } from "../../i18n/index.js";
import { Tx } from "../../i18n/Tx.jsx";

const KIND_LABEL = {
  items: "materials", labor_classes: tx("labor rates"), crews: "crews", equipment: "equipment",
  productivity: tx("productivity rates"), cost_codes: tx("cost codes"), taxes: tx("tax rates"),
};

export function LibraryImportCard({ link }) {
  const [state, setState] = useState({ phase: "ready" });
  const what = KIND_LABEL[link.import_kind] || "rows";
  const counts = [link.added && `${link.added} new`, link.changed && `${link.changed} changed`,
    link.unchanged && `${link.unchanged} unchanged`].filter(Boolean).join(" · ") || "nothing new";
  const run = async () => {
    setState({ phase: "busy" });
    try {
      const r = await api.libraryIntakeImport(link.intake_id, link.preview_id);
      setState({ phase: "done", text: r.applied ? tx("Imported {{v1}} new and {{v2}} changed {{what}}.", { v1: r.added || 0, v2: r.changed || 0, what }) : tx("Already imported.") });
    } catch (e) {
      setState({ phase: "error", text: e.message || tx("Import failed") });
    }
  };
  const blocked = !link.can_import;
  const questions = link.questions || [];
  const rows = link.rows || [];
  const [showRows, setShowRows] = useState(false);
  const status = state.text || (link.error_count ? tx("{{error_count}} row(s) need fixing before this can import", { error_count: link.error_count })
    : questions.length ? tx("{{counts}} · waiting on your answer: {{questions22}}", { counts, questions22: questions.join("; ").toLowerCase() }) : counts)
    + (!state.text && link.left_out ? " " + tx("· {{left_out}} subtotal, heading or note row(s) left out", { left_out: link.left_out }) : "");
  const money = (v) => (typeof v === "number" ? `$${v.toLocaleString(appLocale(), { minimumFractionDigits: 2, maximumFractionDigits: 4 })}` : tx("needs price"));
  return (
    <div className={`as-job as-job-${state.phase === "done" ? "ok" : state.phase === "error" ? "bad" : "idle"}`} data-library-import>
      <span className="as-job-ico">{state.phase === "done" ? Ico.check(16) : state.phase === "error" ? Ico.warn(16) : Ico.spark(16)}</span>
      <div className="as-job-body">
        <strong>{link.sheet}: {what}</strong>
        <small>{status}</small>
        {rows.length > 0 && <button type="button" className="as-btn as-btn-quiet as-lib-rows-toggle" aria-expanded={showRows}
          onClick={() => setShowRows(!showRows)}>{showRows ? tx("Hide the rows") : tx("Show the {{v1}} rows", { v1: rows.length + (link.rows_more || 0) })}</button>}
        {showRows && <table className="as-lib-rows" aria-label={tx("Rows to import")}><tbody>
          {rows.map((r, i) => <tr key={i}><td>{r.code || ""}</td><td>{r.name}</td><td>{String(r.unit || "").toUpperCase()}</td>
            <td data-num="">{money(r.unit_cost ?? r.base_wage ?? r.rate)}</td></tr>)}
          {link.rows_more > 0 && <tr><td colSpan={4}><Tx k={"…and <0/> more"} c={[link.rows_more]} /></td></tr>}
        </tbody></table>}
      </div>
      {state.phase !== "done" && (
        <button type="button" className="as-btn" disabled={blocked || state.phase === "busy"} onClick={run}
          title={blocked ? tx("Fix the rows the assistant listed, then ask it to preview again") : tx("Add these to your company library")}>
          {state.phase === "busy" ? tx("Importing…") : tx("Import")}
        </button>
      )}
    </div>
  );
}

export function LibraryAssembliesCard({ link }) {
  const [added, setAdded] = useState({});
  const [error, setError] = useState("");
  const add = async (index) => {
    setAdded((a) => ({ ...a, [index]: "busy" }));
    setError("");
    try {
      await api.libraryIntakeAddAssembly(link.intake_id, index);
      setAdded((a) => ({ ...a, [index]: "done" }));
    } catch (e) {
      setAdded((a) => ({ ...a, [index]: undefined }));
      setError(e.message || tx("Couldn't add that assembly"));
    }
  };
  return (
    <div className="as-job as-job-idle" data-library-assemblies>
      <span className="as-job-ico">{Ico.spark(16)}</span>
      <div className="as-job-body">
        <strong>{tx("Assembly drafts")}</strong>
        {link.drafts.map((d) => (
          <div key={d.index} style={{ display: "flex", alignItems: "center", gap: 8, marginTop: 4 }}>
            <small style={{ flex: 1 }}>{d.name}</small>
            {added[d.index] === "done"
              ? <small>{Ico.check(14)}{" "}{tx("Added")}</small>
              : <button type="button" className="as-btn as-btn-quiet" disabled={added[d.index] === "busy"} onClick={() => add(d.index)}>
                  {added[d.index] === "busy" ? tx("Adding…") : tx("Add")}</button>}
          </div>
        ))}
        {error && <small role="alert">{error}</small>}
      </div>
    </div>
  );
}
