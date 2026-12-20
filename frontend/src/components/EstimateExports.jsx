// Outputs (UI rewrite 2026-10-30, audit #72, #38): every file a contractor takes out of a project, in ONE place —
// Bid & proposal › Outputs. Four primary documents (Proposal, Bid sheet, Marked set, Estimate spreadsheet); every
// other format under "More formats". It used to be a flat wall of ~23 identical buttons mounted three times (Estimate
// › Bid settings, Bid & proposal, Audit); the other two places now show <OutputsLink/> (this file's default export,
// so their mounts did not have to change).
//
// Client-facing files (the proposal) go through the readiness panel (exportWithReadiness → components/ReadinessPanel.jsx).
// With an open blocker they download as an Internal draft, named as one. Files for the team (the estimate spreadsheet,
// bid sheet, bid summary, budget, takeoff data, the marked set, CAD, purchase orders) download directly. owner 2026-10-20: "make sure people can download thier estimates and proposals and takeoffs
// into pdf, csv whatever format they would use" — every format stays reachable.
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { api } from "../api.js";
import { Icon } from "../brand/icons.jsx";
import { INTERNAL_PREFIX, isClientDocument } from "../lib/clientReadiness.js";
import { toast } from "../lib/toast.js";
import Notice from "./Notice.jsx";
import { ProjectMenu } from "../pages/project/Workspace.jsx";
import "../styles/outputs.css";
import { tx } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

const profiles = [["generic", "Generic cost-code budget"], ["quickbooks", "QuickBooks Online"], ["sage", "Sage Intacct"], ["procore", "Procore"]];
const fields = ["project_id", "cost_code", "category", "description", "currency", "base_cost", "approved_co_cost", "cost_budget", "base_bid", "approved_co_bid", "bid_budget", "labor_hours", "account", "cost_type"];
const mapText = (value) => Object.entries(value || {}).map(([key, val]) => `${key}=${val}`).join("\n");
function parseMap(value) {
  return Object.fromEntries(value.split("\n").filter((line) => line.trim()).map((line) => {
    const split = line.indexOf("=");
    if (split < 1) throw new Error(tx("Enter one mapping per line: cost code=account or category=cost type."));
    return [line.slice(0, split).trim(), line.slice(split + 1).trim()];
  }));
}
const draftOpts = (internal) => (internal ? { prefix: INTERNAL_PREFIX } : {});
// the Estimate spreadsheet: the client copy prints the sell; the Internal draft also carries each line's direct cost and
// labor hours (backend takeoff_export internal) — it was the client file under another name (live test 2026-12-14)
const estimateOpts = (internal) => ({ view: "estimate", internal: !!internal, ...draftOpts(internal) });

/** Where the downloads went: a pointer to the one Outputs area, for the tabs that used to carry their own copy. */
export default function OutputsLink() {
  return (
    <div className="info-card" style={{ marginTop: "var(--sp-3)" }}>
      <div><Tx k={"Proposal, bid sheet, marked set, estimate spreadsheet and every other format are on <0>Bid & proposal › Outputs</0>"} c={[<b />]} />.</div>
      <Link className="ot-btn ot-btn-sm" to={{ hash: "#bid" }}><Icon name="document" size={14} />{tx("Open Outputs")}</Link>
    </div>
  );
}

/**
 * The Outputs area. `exportWithReadiness(document, run, { htmlFallback })` opens the readiness panel for a client
 * document; `run({ internal })` builds the file. Without it (a page outside the project) client files download
 * through the server's own gate (the proposal is an Internal draft while items are open).
 */
/**
 * The download actions every export button shares (the Files box, the Estimate's and Bid & proposal's Export menus,
 * Compose's Download PDF), so each file is built and gated one way. Client files go through `exportWithReadiness`
 * when the page has it (with open items they download as an Internal draft), else straight through the server's gate.
 */
export function useOutputActions(projectId, exportWithReadiness) {
  const [busy, setBusy] = useState(""), [error, setError] = useState("");
  const pending = useRef(false);
  // an internal file: straight download, its own busy label, the result as a toast
  const direct = async (key, action) => {
    if (pending.current) return;
    pending.current = true; setBusy(key); setError("");
    try { const out = await action(); if (out?.name) toast.success(tx("Downloaded {{name}}.", { name: out.name }), { key: "outputs" }); }
    catch (e) { setError(e.message); }
    finally { pending.current = false; setBusy(""); }
  };
  // a client file (the proposal): through the readiness panel (or, outside a project page, the server's gate); a file for
  // the team (estimate, bid sheet, bid summary, budget, takeoff data) downloads directly (lib/clientReadiness.js)
  const client = (key, document, run, extra) => {
    setError("");
    if (exportWithReadiness && isClientDocument(document)) { exportWithReadiness(document, run, extra); return; }
    direct(key, () => run({ internal: false }));
  };
  const proposal = (format) => client(`proposal-${format}`, "proposal", ({ internal, open }) => api.exportProposal(projectId, format, { draft: internal, open }),
    format === "pdf" ? { htmlFallback: ({ internal, open } = {}) => api.exportProposalHtml(projectId, { draft: internal, open }) } : undefined);
  const estimate = (format) => client(`estimate-${format}`, "estimate", ({ internal }) => api.exportTakeoff(projectId, format, "bid", estimateOpts(internal)));
  const bidSheet = () => client("bidsheet", "bid_sheet", ({ internal }) => api.exportBidSheet(projectId, draftOpts(internal)));
  const markedSet = () => direct("marked", () => api.downloadMarkedSet(projectId));
  return { busy, error, setError, direct, client, proposal, estimate, bidSheet, markedSet };
}

/**
 * Export ▾ — the main files from wherever you are (owner 2026-12-04: "I couldn't find an export button for estimate
 * or proposals"): Proposal PDF / Word, Estimate XLSX / CSV, Bid sheet, Marked set, and "Every format…" to the Files box.
 */
export function ExportMenu({ projectId, exportWithReadiness, onMore }) {
  const out = useOutputActions(projectId, exportWithReadiness);
  useEffect(() => { if (out.error) toast.error(out.error, { key: "outputs" }); }, [out.error]);
  const items = [
    { label: tx("Proposal · PDF"), icon: "document", run: () => out.proposal("pdf") },
    { label: tx("Proposal · Word"), icon: "document", run: () => out.proposal("docx") },
    "sep",
    { label: tx("Estimate · Excel (XLSX)"), icon: "list", run: () => out.estimate("xlsx") },
    { label: tx("Estimate · CSV"), icon: "list", run: () => out.estimate("csv") },
    "sep",
    { label: tx("Bid sheet · Excel (XLSX)"), icon: "takeoff", run: out.bidSheet },
    { label: tx("Marked set · PDF"), icon: "sheets", run: out.markedSet },
    onMore && "sep",
    onMore && { label: tx("Every format…"), icon: "external", run: onMore },   // accounting, CAD, by room, purchase orders
  ];
  return <ProjectMenu items={items} trigger={{ label: out.busy ? tx("Building…") : tx("Export"), icon: "download", testid: "export-menu",
    title: tx("Download the proposal, estimate, bid sheet or marked set") }} />;
}

export function OutputsPanel({ projectId, isManager = false, exportWithReadiness, bare = false, extra = null }) {
  const { busy, error, setError, direct, client, proposal } = useOutputActions(projectId, exportWithReadiness);
  const [prices, setPrices] = useState("none"), [profile, setProfile] = useState("generic"), [preset, setPreset] = useState(null);
  const [accounts, setAccounts] = useState(""), [types, setTypes] = useState("");
  const [savedPreset, setSavedPreset] = useState(null);
  const dirty = !!preset && (JSON.stringify(preset) !== JSON.stringify(savedPreset)
    || accounts !== mapText(savedPreset?.account_map) || types !== mapText(savedPreset?.cost_type_map));
  const button = (key, label, onClick, { primary = false, blocked = false, title } = {}) => (
    <button type="button" className={`ot-btn ot-btn-sm${primary ? " ot-btn-primary" : ""}`} disabled={!!busy || blocked} title={title} onClick={onClick}>
      {busy === key ? tx("Building…") : label}
    </button>
  );
  const showPreset = (value) => { setPreset(value); setSavedPreset(value); setAccounts(mapText(value.account_map)); setTypes(mapText(value.cost_type_map)); };
  const changeColumn = (i, value) => setPreset((old) => ({ ...old, columns: old.columns.map((col, j) => (j === i ? value : col)) }));

  // bare (Proposal › Track, 2026-10-31): the documents as one line each — name, then its formats — with no card and no
  // descriptions (each button's title says what it holds); "More formats" stays one disclosure below
  const primary = bare ? (
    <ul className="out-lines">
      <li><span>{tx("Proposal")}</span>{button("proposal-pdf", "PDF", () => proposal("pdf"), { title: tx("What the GC reads: price, scope, inclusions and exclusions, terms and signature") })}{button("proposal-docx", "Word", () => proposal("docx"), { title: tx("An editable Word copy of the same proposal") })}</li>
      <li><span>{tx("Bid sheet")}</span>{button("bidsheet", "XLSX", () => client("bidsheet", "bid_sheet", ({ internal }) => api.exportBidSheet(projectId, draftOpts(internal))), { title: tx("Your company's bid-sheet template (Library), filled from this bid") })}</li>
      <li><span>{tx("Marked set")}</span>{button("marked", "PDF", () => direct("marked", () => api.downloadMarkedSet(projectId)), { title: tx("The drawings with the takeoff drawn on them and a legend per sheet") })}</li>
      <li><span>{tx("Estimate")}</span>{button("estimate-xlsx", "XLSX", () => client("estimate-xlsx", "estimate", ({ internal }) => api.exportTakeoff(projectId, "xlsx", "bid", estimateOpts(internal))), { title: tx("Every line with its quantity, unit price, extension and status, and the bid totals") })}
        {button("estimate-csv", "CSV", () => client("estimate-csv", "estimate", ({ internal }) => api.exportTakeoff(projectId, "csv", "bid", estimateOpts(internal))))}</li>
      {extra}
    </ul>
  ) : null;
  return (
    <section className={bare ? "out-bare" : "ot-card"} aria-labelledby={bare ? undefined : "outputs-title"} aria-label={bare ? tx("Files") : undefined} id="bid-outputs">
      {!bare && <>
      <div className="ot-card-head">
        <div style={{ minWidth: 0 }}>
          <h2 id="outputs-title">{tx("Outputs")}</h2>
          <p>{tx("The documents built from this bid as it stands. Client documents are checked first; with open items they download as an Internal draft.")}</p>
        </div>
      </div></>}
      <div className={bare ? "out-bare-body" : "ot-card-body"} style={bare ? undefined : { display: "grid", gap: "var(--sp-4)" }}>
        {primary || <div className="out-primary">
          <article className="out-doc" aria-labelledby="out-proposal">
            <h3 id="out-proposal">{tx("Proposal")}</h3>
            <p>{tx("What the GC reads: price, scope, inclusions and exclusions, terms and signature.")}</p>
            <div className="out-row">
              {button("proposal-pdf", <><Icon name="document" size={14} />{tx("Proposal PDF")}</>, () => proposal("pdf"), { primary: true })}
              {button("proposal-docx", "Word", () => proposal("docx"), { title: tx("An editable Word copy of the same proposal") })}
            </div>
          </article>
          <article className="out-doc" aria-labelledby="out-bidsheet">
            <h3 id="out-bidsheet">{tx("Bid sheet")}</h3>
            <p>{tx("Your company's bid-sheet template (Library), filled from this bid.")}</p>
            {button("bidsheet", <><Icon name="takeoff" size={14} />{tx("Bid sheet XLSX")}</>, () => client("bidsheet", "bid_sheet", ({ internal }) => api.exportBidSheet(projectId, draftOpts(internal))))}
          </article>
          <article className="out-doc" aria-labelledby="out-marked">
            <h3 id="out-marked">{tx("Marked set")}</h3>
            <p>{tx("The drawings with the takeoff drawn on them and a legend per sheet.")}</p>
            {button("marked", <><Icon name="document" size={14} />{tx("Marked set PDF")}</>, () => direct("marked", () => api.downloadMarkedSet(projectId)))}
          </article>
          <article className="out-doc" aria-labelledby="out-estimate">
            <h3 id="out-estimate">{tx("Estimate spreadsheet")}</h3>
            <p>{tx("Every line with its quantity, unit price, extension and status, and the bid totals.")}</p>
            <div className="out-row">
              {button("estimate-xlsx", <><Icon name="list" size={14} />{tx("Estimate XLSX")}</>, () => client("estimate-xlsx", "estimate", ({ internal }) => api.exportTakeoff(projectId, "xlsx", "bid", estimateOpts(internal))))}
              {button("estimate-csv", "CSV", () => client("estimate-csv", "estimate", ({ internal }) => api.exportTakeoff(projectId, "csv", "bid", estimateOpts(internal))))}
            </div>
          </article>
        </div>}

        <details className="ot-disclosure">
          <summary>{tx("More formats")}</summary>
          <div className="ot-disclosure-body out-more">
            <div role="group" aria-label={tx("Proposal and bid documents")} className="out-row">
              <strong>{tx("Bid documents")}</strong>
              {button("proposal-html", tx("Proposal HTML"), () => proposal("html"))}
              {button("summary-pdf", tx("Bid summary PDF"), () => client("summary-pdf", "bid_summary", ({ internal }) => api.exportBidSummary(projectId, "pdf", draftOpts(internal))), { title: tx("For your team: costs, markup stack, cost codes and readiness") })}
              {button("summary-html", tx("Bid summary HTML"), () => client("summary-html", "bid_summary", ({ internal }) => api.exportBidSummary(projectId, "html", draftOpts(internal))))}
            </div>
            <div role="group" aria-label={tx("Takeoff")} className="out-row">
              <strong>{tx("Takeoff")}</strong>
              {button("rooms-xlsx", tx("By room XLSX"), () => direct("rooms-xlsx", () => api.exportRooms(projectId)))}
              {button("rooms-csv", tx("By room CSV"), () => direct("rooms-csv", () => api.exportRooms(projectId, "csv")))}
              {button("conditions", tx("Condition report XLSX"), () => direct("conditions", () => api.exportConditionReport(projectId)))}
              {button("dxf", tx("CAD (DXF)"), () => direct("dxf", () => api.exportDxf(projectId)))}
            </div>
            <div role="group" aria-label={tx("Takeoff data")} className="out-row">
              <strong>{tx("Takeoff data")}</strong>
              <label className="out-row">{tx("All fields, for integrations, with")}
                <select className="ot-input ot-input-sm" aria-label={tx("Takeoff data prices")} value={prices} disabled={!!busy} onChange={(e) => setPrices(e.target.value)}>
                  <option value="none">{tx("quantities only")}</option><option value="cost">{tx("direct costs")}</option><option value="bid">{tx("bid prices")}</option>
                </select></label>
              {["csv", "xlsx", "json"].map((format) => <span key={format}>{button(`data-${format}`, format.toUpperCase(), () => (prices === "bid"
                ? client(`data-${format}`, "estimate", ({ internal }) => api.exportTakeoff(projectId, format, prices, draftOpts(internal)))
                : direct(`data-${format}`, () => api.exportTakeoff(projectId, format, prices))))}</span>)}
            </div>
            <div role="group" aria-label={tx("Purchasing")} className="out-row">
              <strong>{tx("Purchasing")}</strong>
              {button("po-xlsx", tx("Purchase orders XLSX"), () => direct("po-xlsx", () => api.exportPO(projectId)))}
              {button("po-csv", tx("Purchase orders CSV"), () => direct("po-csv", () => api.exportPO(projectId, "csv")))}
            </div>
            <div role="group" aria-label={tx("Accounting")} className="out-row">
              <strong>{tx("Accounting")}</strong>
              <label className="out-row">{tx("Profile")}
                <select className="ot-input ot-input-sm" aria-label={tx("Accounting profile")} value={profile} disabled={!!busy || dirty} onChange={(e) => { setProfile(e.target.value); setPreset(null); setSavedPreset(null); }}>
                  {profiles.map(([key, label]) => <option key={key} value={key}>{label}</option>)}
                </select></label>
              {button("acct-csv", tx("Budget CSV"), () => client("acct-csv", "accounting", ({ internal }) => api.exportAccounting(projectId, profile, "csv", draftOpts(internal))), { blocked: dirty })}
              {button("acct-xlsx", tx("Budget XLSX"), () => client("acct-xlsx", "accounting", ({ internal }) => api.exportAccounting(projectId, profile, "xlsx", draftOpts(internal))), { blocked: dirty })}
              {button("preset", isManager ? tx("Edit column preset") : tx("View column preset"), () => direct("preset", async () => { showPreset(await api.accountingPreset(profile)); return null; }), { blocked: dirty })}
            </div>
            <p className="rd-note">{tx("Accounting files use the saved bid plus approved change orders; check them against your import template. 3D pictures: open the 3D view on the takeoff canvas and use Export PNG.")}</p>
            {preset && <section className="ot-card" aria-label={tx("Accounting column preset")}>
              <div className="ot-card-head"><h3>{preset.title}</h3></div>
              <fieldset disabled={!!busy || !isManager} className="ot-card-body" style={{ display: "grid", gap: "var(--sp-2)", border: 0, margin: 0, minWidth: 0 }}>
                <p className="ot-help">{preset.note}</p>
                {preset.source && <a className="ot-link" href={preset.source} target="_blank" rel="noreferrer">{tx("Vendor import instructions")}</a>}
                {preset.columns.map((col, i) => <div key={i} className="out-row">
                  <input className="ot-input" aria-label={tx("Column {{v1}} header", { v1: i + 1 })} value={col.header} disabled={!isManager} onChange={(e) => changeColumn(i, { ...col, header: e.target.value })} />
                  <select className="ot-input" aria-label={tx("Column {{v1}} value", { v1: i + 1 })} value={col.field || "constant"} disabled={!isManager} onChange={(e) => changeColumn(i, e.target.value === "constant" ? { header: col.header, constant: "" } : { header: col.header, field: e.target.value })}>
                    {fields.map((field) => <option key={field} value={field}>{field.replaceAll("_", " ")}</option>)}<option value="constant">{tx("Fixed value")}</option>
                  </select>
                  {!col.field && <input className="ot-input" aria-label={tx("Column {{v1}} fixed value", { v1: i + 1 })} value={col.constant ?? ""} disabled={!isManager} onChange={(e) => changeColumn(i, { header: col.header, constant: e.target.value })} />}
                  {isManager && <button type="button" className="ot-btn ot-btn-sm" onClick={() => setPreset({ ...preset, columns: preset.columns.filter((_, j) => j !== i) })}>{tx("Remove")}</button>}
                </div>)}
                {isManager && <button type="button" className="ot-btn ot-btn-sm" onClick={() => setPreset({ ...preset, columns: [...preset.columns, { header: "New column", constant: "" }] })}>{tx("Add column")}</button>}
                <label>{tx("Accounts · one cost code=account per line")}<textarea className="ot-input" aria-label={tx("Account mappings")} value={accounts} disabled={!isManager} onChange={(e) => setAccounts(e.target.value)} /></label>
                <label>{tx("Cost types · one category=cost type per line")}<textarea className="ot-input" aria-label={tx("Cost type mappings")} value={types} disabled={!isManager} onChange={(e) => setTypes(e.target.value)} /></label>
                {dirty && <p role="status" className="ot-help">{tx("Save or discard preset changes before switching profiles, closing the preset or exporting accounting files.")}</p>}
              </fieldset>
              <div className="out-row" style={{ padding: "0 var(--sp-5) var(--sp-5)" }}>
                {isManager && button("preset-save", tx("Save company preset"), () => direct("preset-save", async () => {
                  showPreset(await api.saveAccountingPreset(profile, { ...preset, account_map: parseMap(accounts), cost_type_map: parseMap(types) }));
                  toast.success(tx("Company preset saved."), { key: "outputs" });
                  return null;
                }))}
                {isManager && dirty && <button type="button" className="ot-btn ot-btn-sm" disabled={!!busy} onClick={() => { showPreset(savedPreset); setError(""); }}>{tx("Discard preset changes")}</button>}
                <button type="button" className="ot-btn ot-btn-sm" disabled={!!busy || dirty} onClick={() => setPreset(null)}>{tx("Close preset")}</button>
              </div>
            </section>}
          </div>
        </details>
        {error && <Notice tone="danger" onClose={() => setError("")}>{error}</Notice>}
      </div>
    </section>
  );
}
