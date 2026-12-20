import { useEffect, useState } from 'react';
import { Link } from 'react-router';
import { api } from '../api.js';
import { Icon } from '../brand/icons.jsx';
import { setupProgress } from '../lib/libraryNav.js';
import '../styles/estimatingWorkspace.css';
import { tx } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

// Project mode fetches its own workflow; the Library passes the setup it already loaded as
// `setup` (one request for the nav status and the Setup section) and handles step clicks in
// place through `onStep(step, event)` — call event.preventDefault() to stay on the page.
// `revision === null` means "not known yet": no request until it is, so a page that is still
// loading its own data does not fetch twice. A refetch keeps the previous steps on screen.
export default function EstimatingWorkflow({ projectId, revision, library = false, setup, onStep, linkState }) {
  const [fetched, setFetched] = useState(null), [error, setError] = useState(''), [retry, setRetry] = useState(0);
  const external = setup !== undefined;
  useEffect(() => {
    if (external || revision === null) return undefined;
    let active = true;
    setError('');
    (library ? api.estimatingSetup() : api.estimatingWorkflow(projectId)).then(value => { if (active) setFetched(value); })
      .catch(e => { if (active) setError(e.message); });
    return () => { active = false; };
  }, [projectId, library, revision, retry, external]);
  useEffect(() => {
    if (external) return undefined;
    const refresh = e => { if (library || !e.detail?.projectId || e.detail.projectId === projectId) setRetry(v => v + 1); };
    window.addEventListener('otp:estimate-reviewed', refresh);
    return () => window.removeEventListener('otp:estimate-reviewed', refresh);
  }, [projectId, library, external]);
  const data = external ? setup : fetched;
  if (error && !data) return <div className="ot-notice is-warning" role="status">{tx("Setup progress could not load.")}{" "}{error} <button className="ot-btn ot-btn-sm" onClick={() => setRetry(v => v + 1)}>{tx("Retry setup progress")}</button></div>;
  if (!data) return library
    ? <div className={"skeleton ew-setup-skeleton"} role="status" aria-label={tx("Checking your estimating setup")} />
    : <p className="ot-help" role="status">{tx("Checking your estimating workflow…")}</p>;
  const { done, next } = setupProgress(data.steps);
  const stepLink = (step, children, props = {}) => <Link to={step.href} state={linkState} onClick={e => onStep?.(step, e)} {...props}>{children}</Link>;
  const steps = <ol className="ew-steps">{data.steps.map((step, i) => <li key={step.id} className={`${step.done ? 'is-done' : ''} ${step.id === next?.id ? 'is-next' : ''}`}>
    {stepLink(step, <>
      <span className="ew-step-number" aria-hidden="true">{step.done ? <Icon name="check" size={15} /> : String(i + 1).padStart(2, '0')}</span>
      <span className="ew-step-copy"><strong>{step.label}</strong>{step.detail && <span className="ew-step-detail">{step.detail}</span>}</span>
      <span className={`ew-step-state ${step.done ? 'is-done' : ''}`}>{step.done ? step.id === 'outputs' ? tx("Ready") : tx("Saved") : step.optional ? tx("Optional") : tx("Next")}<Icon name="chevronRight" size={14} /></span>
    </>, { 'aria-current': step.id === next?.id ? 'step' : undefined })}
  </li>)}</ol>;
  return <section className={`ew-workflow ${library ? 'ew-setup' : ''}`} aria-label={library ? tx("Estimating setup") : tx("Estimate workflow")}>
    {library ? <>
      <div className="ew-setup-intro">
        <p className="ot-eyebrow"><Icon name="library" size={15} />{" "}{tx("Estimating essentials")}</p>
        <h2>{tx("Your first useful estimate")}</h2>
        <p>{next ? tx("Your Library holds the rates and documents every project prices from. Work down the list; each step opens its section here.") : tx("Your company defaults are in place. Every new project prices from them.")}</p>
        <div className="ew-setup-meter"><span>{done} {" "}<Tx k={"of <0/> ready"} c={[data.steps.length]} /></span><span>{tx("Company setup")}</span></div>
        <progress className="ew-setup-progress" value={done} max={data.steps.length} aria-label={tx("Company setup progress")} />
        {next ? stepLink(next, <>{next.label}<Icon name="arrowRight" size={16} /></>, { className: 'ot-btn ot-btn-primary' })
          : <Link className="ot-btn ot-btn-primary" to="/projects/start">{tx("Start a project")}<Icon name="arrowRight" size={16} /></Link>}
        <p className="ot-help">{tx("You can start with unit rates and standard documents. Add crews and assemblies as you need them.")}</p>
        {data.can_edit === false && <p className="ot-help">{tx("A company admin manages shared rates. You can continue with project rates.")}</p>}
      </div>
      <div className="ew-setup-checklist"><div className="ew-checklist-head"><span className="ot-label">{tx("Your company defaults")}</span><Link to="/projects/start" className="ot-link">{tx("Start a project")}{" "}<Icon name="arrowRight" size={14} /></Link></div>{steps}</div>
    </> : <details className="ew-progress" open={!data.scope_count}>
      <summary><span className="ew-progress-icon"><Icon name="takeoffs" size={17} /></span><span className="ew-progress-title">{tx("Estimate workflow")}{" "}<small>{next ? tx("Next: {{label}}", { label: next.label }) : tx("Review and export")}</small></span><span className="ew-progress-count">{done}/{data.steps.length}{" "}{tx("ready")}</span><Icon name="chevronDown" size={15} /></summary>
      <div className="ew-project-steps">{steps}<Link className="ot-link" to={`/library?project=${encodeURIComponent(projectId)}&tab=cost_items`}>{tx("Company rates & assemblies")}{" "}<Icon name="arrowRight" size={14} /></Link></div>
    </details>}
  </section>;
}
