// The project's head (integration round, 2026-10-31 — the owner: "all of the projects screens are messy"). It replaces
// four stacked layers (app bar, a boxed title block, a second sidebar of stages, a 48 px "00 Overview" heading with a
// sentence and a rule) with ONE compact head:
//   row 1 — the job: name, where, who for, when due; on the right the two figures that matter (readiness, bid total)
//           and the project's people and ⋯ menu;
//   row 2 — the stages as tabs across the page (Overview … Proposal, then Questions, Purchasing, Settings), each with
//           its △ count, and the open stage's ONE next action at the right end.
// No stage repeats its own name under the tabs: the tab says where you are.
import { StatusMark } from "../../components/set/index.js";
import InlineName from "../../components/InlineName.jsx";
import { tx } from "../../i18n/index.js";


function Tab({ item, active, onSelect }) {
  const st = item.status;
  return (
    <button type="button" role="tab" id={`ph-tab-${item.id}`} aria-selected={active} aria-controls={active ? "pw-stage-panel" : undefined} className="ph-tab" data-active={active ? "" : undefined}
      onClick={() => onSelect(item.id)} title={item.title || undefined}>
      <span>{item.label}</span>
      {/* a mark says what it means (e2e3 #78: three bare dots): the count is what needs you, the dot what is done;
          a stage whose "done" carries nothing new passes no doneWord and shows no dot */}
      {st === "needs" && item.count ? <span className="ph-tab-n" title={`${item.count} need${item.count === 1 ? "s" : ""} attention`}><StatusMark status="needs" decorative size="sm" />{item.count}<span className="ot-sr">{" "}{tx("need attention")}</span></span>
        : st === "done" && item.doneWord ? <span className="ph-tab-done" title={item.doneWord}><StatusMark status="done" decorative size="sm" /><span className="ot-sr">{item.doneWord}</span></span> : null}
    </button>
  );
}

/**
 * @param {object} p
 * @param {{name:string, market?:string}} p.project
 * @param {Array<{label:string, value:string, tone?:string, onClick?:Function, title?:string}>} p.facts  where · GC · due
 * @param {{label:string, value:string, note?:string, tone?:string, onClick?:Function, title?:string}} p.ready
 * @param {{label:string, value:string, note?:string, tone?:string, onClick?:Function, title?:string}} p.total
 * @param {Array} p.stages / p.utilities  [{id,label,status,count}]
 */
export default function ProjectHeader({ project, facts, ready, total, actions, stages, utilities, active, onSelect, action, archived, onRename }) {
  const figure = (f, cls) => {
    const body = <>
      <span className="ph-fig-label">{f.label}</span>
      <span className="ph-fig-value" data-tone={f.tone || undefined}>{f.tone === "needs" && <StatusMark status="needs" decorative size="sm" />}{f.value}</span>
      {f.note && <span className="ph-fig-note">{f.note}</span>}
    </>;
    return f.onClick
      ? <button type="button" className={`ph-fig ${cls}`} onClick={f.onClick} title={f.title}>{body}</button>
      : <div className={`ph-fig ${cls}`} title={f.title}>{body}</div>;
  };
  return (
    <header className="ph" aria-label={tx("{{name}} — project", { name: project.name })}>
      <div className="ph-top">
        <div className="ph-job">
          <h1 className="ph-name">{onRename
            ? <InlineName value={project.name} onSave={onRename} label={tx("Rename project")}>{project.name}</InlineName>
            : project.name}{archived && <span className="ph-archived">{tx("Archived")}</span>}</h1>
          <p className="ph-facts">
            {facts.filter(Boolean).map((f, i) => (
              <span key={f.label} className="ph-fact">
                {i > 0 && <span className="ph-dot" aria-hidden="true">·</span>}
                {f.onClick
                  ? <button type="button" className="ph-fact-btn" data-tone={f.tone || undefined} onClick={f.onClick} title={f.title}><span className="ot-sr">{f.label}: </span>{f.value}</button>
                  : <span data-tone={f.tone || undefined}><span className="ot-sr">{f.label}: </span>{f.value}</span>}
              </span>
            ))}
          </p>
        </div>
        <div className="ph-figs">
          {figure(ready, "ph-ready")}
          {figure(total, "ph-total")}
          <div className="ph-actions">{actions}</div>
        </div>
      </div>
      <div className="ph-bar">
        <nav className="ph-tabs" role="tablist" aria-label={tx("Project stages")}>
          {stages.map((s) => <Tab key={s.id} item={s} active={s.id === active} onSelect={onSelect} />)}
          <span className="ph-tabs-sep" aria-hidden="true" />
          {utilities.map((s) => <Tab key={s.id} item={s} active={s.id === active} onSelect={onSelect} />)}
        </nav>
        <div className="ph-stage-act">
          {action}
        </div>
      </div>
    </header>
  );
}

