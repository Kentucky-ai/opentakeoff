// Settings (redesign v2 §4): the project's own record — bid due, the working status (lifecycle states Sent / Won /
// Lost are recorded on the Proposal, after the readiness check), trades in this bid and where new takeoff goes, the team (a hosted
// workspace's only, lib/hostedWorkspace.js: the desktop app has no Team),
// this project's markups against the company defaults, how the documents are read, and archive / download / delete.
// One level (2026-10-31): compact titled blocks in two columns, no explanatory paragraphs — what a control does is
// said by its label, or its title on hover.
import { useState } from "react";
import { Link } from "react-router";
import { formatDay, formatRate } from "../../lib/displayFormat.js";
import { marginToMarkup } from "../../lib/setupModel.js";
import { Icon } from "../../brand/icons.jsx";
import ProjectNameField from "./ProjectNameField.jsx";
import { STATUS } from "../../lib/projectStatus.js";
import { READING_OPTIONS } from "./DocsTab.jsx";
import { pctDiffers, pctLabel } from "../../lib/setupModel.js";
import { tx } from "../../i18n/index.js";
import { Tx } from "../../i18n/Tx.jsx";
import { useHostedWorkspace } from "../../lib/hostedWorkspace.js";

// the working states a person sets by hand; Submitted / Won / Lost follow the bid going out (Proposal › Send, Track)
const WORKING = ["intake", "parsed", "in_review", "exported"];
const MARKUPS = [["labor_margin_pct", tx("Labor margin"), "%"], ["material_margin_pct", tx("Material margin"), "%"], ["overhead_pct", tx("Overhead"), "%"],
  ["profit_pct", tx("Profit"), "%"], ["tax_rate_pct", tx("Sales tax"), "%"], ["freight_rate_pct", tx("Materials handling"), "%"], ["bond_pct", tx("Bond"), "%"], ["contingency_pct", tx("Contingency"), "%"]];

function Block({ id, title, aside, children }) {
  return (
    <section className="pp-block ps-block" data-section={id} aria-labelledby={`ps-h-${id}`}>
      <div className="pp-block-head"><h3 id={`ps-h-${id}`} className="pp-block-h">{title}</h3>{aside && <div className="pp-block-act">{aside}</div>}</div>
      {children}
    </section>
  );
}

export default function SettingsStage({ project, model, onRename, team, priced, onStatus, tradeChips, aiSettings, setAiToggle, changeBidDate, toggleArchive, onDelete, onDownload, onGo, settings, canEdit }) {
  const sent = ["submitted", "won", "lost"].includes(project.status);
  const hosted = useHostedWorkspace();   // the Team block: a hosted workspace's only (the desktop app has no Team)
  const [editDue, setEditDue] = useState(false);
  const t = priced?.totals || {};
  const company = settings || {};
  const markupRows = MARKUPS.map(([k, label, unit]) => {
    const mine = t[k] ?? model?.[k];
    const theirs = company[`default_${k}`] ?? company[k];
    return { k, label, unit, mine, theirs, differs: pctDiffers(mine, theirs) };
  }).filter((r) => r.mine != null);
  // a company that types markups reads them as markups here too (stored as margins: 16.666667 % margin = 20 % markup)
  const asMarkup = (k, v) => (company.markup_basis === "markup" && /_margin_pct$/.test(k) && v != null && Number(v) < 100
    ? " " + tx("({{rate}} % markup)", { rate: formatRate(marginToMarkup(v)) }) : "");
  return (
    <div className="pw-settings ps">
      <div className="ps-col">
        <Block id="project" title={tx("The project")}>
          <div className="pp-grid">
            {/* the project's name, renamed in place (it used to be the project page's heading) */}
            {/* the project's name, typed in place (it used to be the project page's heading; a hover-only pencil read as not editable) */}
            <ProjectNameField id="ps-name" name={project.name} onRename={onRename} disabled={!canEdit}
              badge={project.archived ? <span className="ph-archived">{tx("Archived")}</span> : null} />
            {/* the date reads the app's one way ("Nov 14, 2026"); the browser's picker (its own locale format) opens on Change */}
            <div className="pp-field"><label htmlFor="ps-due">{tx("Bid due")}</label>
              {editDue || !project.bid_due_date
                ? <input id="ps-due" type="date" className="ot-input ot-input-sm" value={(project.bid_due_date || "").slice(0, 10)} autoFocus={editDue}
                    onChange={(e) => changeBidDate(e.target.value)} onBlur={() => setEditDue(false)} disabled={!canEdit}
                    title={tx("Shows on the projects calendar and the due-soon flags; the head counts down to it")} />
                : <p className="ps-due"><span>{formatDay(project.bid_due_date)}</span>
                    {canEdit && <button id="ps-due" type="button" className="ot-link" onClick={() => setEditDue(true)}>{tx("Change")}</button>}</p>}</div>
            <div className="pp-field"><label htmlFor="ps-status">{tx("Working status")}</label>
              {sent ? <p className="ps-sent"><span>{STATUS[project.status]?.[0] || project.status}</span><span aria-hidden="true">·</span>
                  <button type="button" className="ot-link" onClick={() => onGo("proposal", "track")}>{tx("Track the bid")}</button></p>
                : <select id="ps-status" className="ot-input ot-input-sm" value={WORKING.includes(project.status) ? project.status : "intake"} disabled={!canEdit}
                    title={tx("Sent, Won and Lost are recorded on the proposal once the bid goes out")} onChange={(e) => onStatus(e.target.value).catch?.(() => {})}>
                    {WORKING.map((s) => <option key={s} value={s}>{STATUS[s]?.[0] || s}</option>)}
                  </select>}</div>
          </div>
        </Block>

        <Block id="trades" title={tx("Trades in this bid")}>
          {tradeChips || <p className="pw-note">{tx("Loading the trades…")}</p>}
        </Block>

        {hosted && <Block id="team" title={tx("Team")} aside={team}>
          <p className="ps-line">{project.collaboration ? <>{tx("Shared")}</> : tx("Yours alone")}{project.owner ? " " + tx("· started by {{owner}}", { owner: project.owner }) : ""}</p>
        </Block>}

        <Block id="file" title={tx("Project file")}>
          <div className="pp-dl">
            <button type="button" className="ot-btn ot-btn-sm" onClick={onDownload} title={tx("Plans and takeoff in one file")}><Icon name="document" size={14} />{tx("Download (.otk)")}</button>
            <button type="button" className="ot-btn ot-btn-sm" onClick={toggleArchive}><Icon name="archive" size={14} />{project.archived ? tx("Restore from archive") : tx("Archive")}</button>
            <button type="button" className="ot-btn ot-btn-sm pw-danger" onClick={onDelete}><Icon name="trash" size={14} />{tx("Delete…")}</button>
          </div>
        </Block>
      </div>

      <div className="ps-col">
        <Block id="markups" title={tx("Markups")} aside={<>
          <Link className="ot-btn ot-btn-sm ot-btn-ghost" to="/library#company" title={tx("Company defaults apply to new bids")}>{tx("Company defaults")}</Link>
          <button type="button" className="ot-btn ot-btn-sm" onClick={() => onGo("estimate", "markups")}>{tx("Edit in the estimate")}</button></>}>
          {markupRows.length ? (
            <table className="set-table pw-markups" data-density="compact">
              <thead><tr><th scope="col">{tx("Step")}</th><th scope="col" data-num="">{tx("This project")}</th><th scope="col" data-num="">{tx("Company")}</th><th scope="col"><span className="ot-sr">{tx("Override")}</span></th></tr></thead>
              <tbody>{markupRows.map((r) => <tr key={r.k}><td>{r.label}</td><td data-num="">{pctLabel(r.mine)} {r.unit}{asMarkup(r.k, r.mine)}</td><td data-num="" data-muted="">{r.theirs == null ? tx("not set") : `${pctLabel(r.theirs)} ${r.unit}${asMarkup(r.k, r.theirs)}`}</td>
                <td>{r.differs ? <span className="pw-ovr">{tx("Overridden")}</span> : ""}</td></tr>)}</tbody>
            </table>
          ) : <p className="pw-note">{tx("Shown once the estimate is priced.")}</p>}
        </Block>

        <Block id="reading" title={tx("How the documents are read")}>
          <div className="pw-checks-form">
            {READING_OPTIONS.map(([k, label, help]) => (
              <label key={k} className="ot-check">
                <input type="checkbox" checked={!!aiSettings?.[k]} onChange={(e) => setAiToggle(k, e.target.checked)} disabled={!canEdit} />
                <span><span className="ot-check-title">{label}</span><span className="ot-help">{help}</span></span>
              </label>
            ))}
          </div>
        </Block>
      </div>
    </div>
  );
}
