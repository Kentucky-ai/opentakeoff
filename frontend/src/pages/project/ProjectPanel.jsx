// The project panel (owner, 2026-12-09: "we want all these features but simple … time to value immediate"). A project
// opens on its canvas; everything else the old project page greeted you with waits here, behind the project's name in
// the canvas's top bar: who the bid is for and when it is due (typed right here), what is left before it goes out (the
// next open checks, each a click from its fix), and the project's other pages with where each stands. It is the set's
// one drawer (components/set Inspector), so it reads and behaves like the readiness checklist beside it.
import { useEffect, useState } from "react";
import { Link } from "react-router";
import { Inspector, StatusMark } from "../../components/set/index.js";
import ProjectNameField from "./ProjectNameField.jsx";
import { Icon } from "../../brand/icons.jsx";
import { checksDoneText, openChecks } from "../../lib/projectWorkspace.js";
import { tx } from "../../i18n/index.js";

const SHOWN_CHECKS = 3;

/**
 * @param {object} p
 * @param {Array<{id:string, icon:string, label:string, detail?:string, tone?:string, section?:string}>} p.pages  the project's pages, in order
 */
export default function ProjectPanel({ open, onClose, project, canEdit, onRename, onSaveInfo, onBidDate, checks, rsum, loading, sent, statusWord, pages, onGo, onCheck, onAllChecks }) {
  const [gc, setGc] = useState(project.gc || "");
  useEffect(() => { setGc(project.gc || ""); }, [project.gc, open]);
  const saveGc = () => { const v = gc.trim(); if (v !== (project.gc || "")) onSaveInfo({ gc: v }); };
  const todo = openChecks(checks);
  const go = (stage, section = "") => { onClose(); onGo(stage, section); };
  return (
    <Inspector open={open} onClose={onClose} placement="fixed" className="pw-project-panel" eyebrow={tx("Project")}
      title={project.name}
      subtitle={project.market || undefined} label={tx("{{name}} — project", { name: project.name })}
      footer={<Link className="ot-btn ot-btn-sm ot-btn-ghost" to="/"><Icon name="chevronLeft" size={14} />{tx("Back to projects")}</Link>}>
      {/* its name, who it is for, and when it is due: typed here, saved as you leave the box */}
      <div className="pp-grid" data-section="facts">
        <ProjectNameField id="pj-name" className="pp-field is-wide" name={project.name} onRename={onRename} disabled={!canEdit} />
        <div className="pp-field"><label htmlFor="pj-gc">{tx("Client / GC")}</label>
          <input id="pj-gc" className="ot-input ot-input-sm" value={gc} disabled={!canEdit} placeholder={tx("Add the GC")} autoComplete="off"
            onChange={(e) => setGc(e.target.value)} onBlur={saveGc} onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); }} /></div>
        <div className="pp-field"><label htmlFor="pj-due">{tx("Bid due")}</label>
          <input id="pj-due" type="date" className="ot-input ot-input-sm" value={(project.bid_due_date || "").slice(0, 10)} disabled={!canEdit || sent}
            onChange={(e) => onBidDate(e.target.value)} /></div>
      </div>

      {/* what is left before the bid goes out: the next few, each one click from its fix */}
      <section className="pj-block" aria-labelledby="pj-ready-h">
        <div className="ov-h-row">
          <div className="pj-h"><h3 className="ov-h" id="pj-ready-h">{sent ? tx("Bid status") : tx("Before the bid goes out")}</h3>
            {!sent && !loading && <span className="ov-h-n">{checksDoneText(rsum)}</span>}</div>
          {!sent && !loading && <button type="button" className="ot-btn ot-btn-sm ov-h-act" onClick={onAllChecks}>{tx("Step through them")}</button>}
        </div>
        {sent
          ? <ol className="ov-list"><li><button type="button" className="ov-item" onClick={() => go("proposal", "track")}>
              <StatusMark status="done" decorative /><span className="ov-item-text"><span className="ov-item-label">{statusWord}</span></span>
              <span className="ov-item-go">{tx("Track the bid")}<Icon name="chevronRight" size={14} /></span></button></li></ol>
          : loading ? <p className="ov-loading-text" role="status">{tx("Checking the estimate, questions and quantity checks…")}</p>
          : todo.length ? <ol className="ov-list">{todo.slice(0, SHOWN_CHECKS).map((c) => (
              <li key={c.id}><button type="button" className="ov-item" onClick={() => { onClose(); onCheck(c); }} title={c.detail || undefined}>
                <StatusMark status={c.blocking ? "needs" : "none"} decorative />
                <span className="ov-item-text"><span className="ov-item-label">{c.label}</span>
                  {c.detail && <span className="ov-item-detail">{c.blocking && <b>{tx("Blocks the bid ·")}{" "}</b>}{c.detail}</span>}</span>
                <span className="ov-item-go"><Icon name="chevronRight" size={14} /></span>
              </button></li>))}</ol>
          : <ol className="ov-list"><li><button type="button" className="ov-item" onClick={() => go("proposal", "send")}>
              <StatusMark status="done" decorative /><span className="ov-item-text"><span className="ov-item-label">{tx("Ready to send")}</span></span>
              <span className="ov-item-go">{tx("Send the proposal")}<Icon name="chevronRight" size={14} /></span></button></li></ol>}
      </section>

      {/* the project's other pages, each with where it stands; they open over the canvas */}
      <nav className="pj-block" aria-label={tx("Project")}>
        <ul className="ov-list">{pages.map((pg) => (
          <li key={pg.id}><button type="button" className="ov-item" data-page={pg.id} onClick={() => go(pg.id, pg.section || "")}>
            <Icon name={pg.icon} size={16} />
            <span className="ov-item-text"><span className="ov-item-label">{pg.label}</span>
              {pg.detail && <span className="ov-item-detail" data-tone={pg.tone || undefined}>{pg.detail}</span>}</span>
            <span className="ov-item-go"><Icon name="chevronRight" size={14} /></span>
          </button></li>))}</ul>
      </nav>
    </Inspector>
  );
}
