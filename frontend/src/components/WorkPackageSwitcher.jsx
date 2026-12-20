import { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { api } from '../api.js';
import { activePackage, addedWorkPackage, projectActivePackageId } from '../lib/projectPackages.js';
import { useTradeCatalog } from '../lib/tradeCatalog.js';
import { tx } from "../i18n/index.js";
import { tradeLabelText } from "../lib/tradeWords.js";
// a package named after a catalog trade ("General", "Flooring", "Drywall & Framing") prints in the app's language; a name
// the company typed stays as typed
const catalogWord = tradeLabelText;

// The canvas status bar's trade picker. The project's trades are chosen in the Scope tab (TradeChips); the project
// header's Work package / Suites control was removed when Scope became one (2026-10-21).
// With `onPick` (the canvas), picking a trade changes only what THIS person's canvas shows (hooks/useViewTrade.js) —
// never the project's active package for everyone (three-user run 2026-11-01). Adding a package in Manage trades &
// suites is an explicit project change: it keeps the project's own active package and shows the new one here.
export default function WorkPackageSwitcher({ projectId, capabilities, refresh, onPick = null, compact = false }) {
  const catalog = useTradeCatalog(api.trades);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [suiteMenu, setSuiteMenu] = useState(false);
  const [adding, setAdding] = useState(false);
  const [packageName, setPackageName] = useState('');
  const [packageTrade, setPackageTrade] = useState('');
  const [responsibility, setResponsibility] = useState('contractor');
  useEffect(()=>{setAdding(false);setPackageName('');setPackageTrade('');setResponsibility('contractor');},[projectId]);
  // Manage trades & suites opens as the app's dialog (styles/feedback.css .ot-dialog, as lib/dialogs.js and Purchase setup
  // do): centred over a scrim, focus moved in and kept there, Escape or a click outside closes it, focus goes back to the
  // trade picker (live test 2026-12-15: it was an unstyled wide panel at the bottom-left)
  const box = useRef(null);
  const back = useRef(null);
  useEffect(() => {
    if (!suiteMenu) return;
    back.current = document.activeElement;
    const close = event => { if (event.key === 'Escape') setSuiteMenu(false); };
    window.addEventListener('keydown', close);
    box.current?.querySelector('button:not(:disabled), input, select')?.focus();
    return () => { window.removeEventListener('keydown', close); back.current?.focus?.(); back.current = null; };
  }, [suiteMenu]);
  const trapTab = event => {
    if (event.key !== 'Tab' || !box.current) return;
    const f = [...box.current.querySelectorAll('button, input, select, textarea, a[href]')].filter(n => !n.disabled);
    if (!f.length) return;
    const i = f.indexOf(document.activeElement);
    if (event.shiftKey && i <= 0) { event.preventDefault(); f[f.length - 1].focus(); }
    else if (!event.shiftKey && i === f.length - 1) { event.preventDefault(); f[0].focus(); }
  };
  const package_ = activePackage(capabilities);
  if (!package_) return null;
  const suite = capabilities.suites.find(s => s.id === package_.suite_id);
  const status = suite?.state === 'off' ? tx("Suite off · saved work remains available")
    : suite?.can_execute ? tx("{{label}} suite · assisted workflow", { label: package_.label })
    : tx("General measurement · company assemblies");
  async function change(id) {
    if (onPick) {
      onPick(id);
      // Owner 2026-12-04 (1.0.23): the canvas said Electrical while the server's active package stayed Flooring, and the
      // Assistant's takeoff was refused. Picking a trade on the canvas now also moves the project's active package (what
      // the Assistant and server tools read); the canvas view changes first and a refused write only says so.
      if (capabilities.core?.can_edit && id !== projectActivePackageId(capabilities)) {
        api.setWorkPackages(projectId, { work_packages: capabilities.work_packages,
          active_work_package_id: id, base_version: capabilities.version })
          .then(() => refresh?.())
          .catch(err => { setError(err.message); refresh?.()?.catch?.(() => {}); });
      }
      return;
    }
    setBusy(true); setError('');
    try {
      await api.setWorkPackages(projectId, { work_packages: capabilities.work_packages,
        active_work_package_id: id, base_version: capabilities.version });
      await refresh();
    } catch (err) {
      setError(err.message);
      await refresh().catch(() => {});
    } finally { setBusy(false); }
  }
  // Compact keeps the status bar on one line; its Suites dialog opens in a portal.
  return <div data-work-package-switcher style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: compact ? 'nowrap' : 'wrap', fontSize: compact ? 11 : 13, ...(compact ? { whiteSpace: 'nowrap' } : {}) }}>
    <label style={{ display: 'flex', alignItems: 'center', gap: 8, whiteSpace: 'nowrap' }}>
      {compact ? tx("Trade") : tx("Work package")}
      <select className={compact ? 'cv-status-select' : 'ot-input'} aria-label={tx("Active work package")}
        title={onPick ? tx("The trade your canvas shows and books new conditions to — yours only; teammates keep their own") : undefined}
        value={package_.id} disabled={busy || (!onPick && !capabilities.core.can_edit)} onChange={event => {
          // the strip's one trade control: its last entry opens the suites dialog (there is no separate Suites button)
          if (event.target.value === '__suites__') { setSuiteMenu(true); return; }
          change(event.target.value);
        }}>
        {capabilities.work_packages.map(p => <option key={p.id} value={p.id}>{catalogWord(p.label)}</option>)}
        {compact && <option value="__suites__">{tx("Manage trades & suites…")}</option>}
      </select>
    </label>
    {!compact && <span style={{ color: 'var(--ink-muted)' }}>{status}{tx(". All project documents stay available.")}</span>}
    {(!compact || suiteMenu) && (compact ? createPortal(<div className="ot-dialog-scrim" data-suites-dialog="" onMouseDown={event => { if (event.target === event.currentTarget) setSuiteMenu(false); }}>
      <div ref={box} className="ot-dialog" role="dialog" aria-modal="true" aria-label={tx("Project suites")} aria-labelledby="wps-suites-title" onKeyDown={trapTab}
        style={{ whiteSpace: 'normal', fontSize: 'var(--fs-m)' }}>
        <h2 id="wps-suites-title" className="ot-dialog-title">{tx("Project suites")}</h2>
        {suiteControls()}
        {error && <p role="alert" className="ot-dialog-problem" style={{ color: 'var(--danger, #a33a2b)', margin: 0 }}>{error}</p>}
        <div className="ot-dialog-actions"><button type="button" className="ot-btn" onClick={() => setSuiteMenu(false)}>{tx("Close suites")}</button></div>
      </div>
    </div>, document.body) : <details><summary>{tx("Suites")}</summary>{suiteControls()}</details>)}
    {error && <span role="alert">{error}</span>}
  </div>;

  function suiteControls() { return <div style={{padding:8}}><div style={{display:'flex',flexWrap:'wrap',gap:8}}>
      {/* only the suites of this project's own trades (owner 2026-10-31: nothing of a trade it did not pick shows);
          another trade joins through the Scope tab's trade chips or Add work package below */}
      {capabilities.suites.filter(s => s.opened || s.enabled || s.can_execute).map(s=><button type="button" className="ot-btn ot-btn-sm" key={s.id}
        disabled={busy || !capabilities.core.can_edit} aria-pressed={s.opened || s.can_execute}
        onClick={async()=>{setBusy(true);setError('');try {await api.openProjectSuite(projectId,s.id,!(s.opened || s.can_execute));await refresh();}catch(e){setError(e.message);}finally{setBusy(false);}}}>
        {(s.opened || s.can_execute) ? tx("Close") : tx("Open")} {s.label || s.id}{" "}{tx("suite")}
      </button>)}
      <button type="button" className="ot-btn ot-btn-sm" disabled={busy || !capabilities.core.can_edit} onClick={()=>setAdding(true)}>{tx("Add work package")}</button>
    </div>{adding && <form aria-label={tx("Add work package")} style={{display:'grid',gap:8,marginTop:12,minWidth:260}} onSubmit={async event=>{
      event.preventDefault();setBusy(true);setError('');
      try {
        const id='pkg-'+crypto.randomUUID().replaceAll('-','').slice(0,12);
        const work_packages=addedWorkPackage(capabilities.work_packages,{id,label:packageName,trade:packageTrade,scope_ownership:responsibility});
        await api.setWorkPackages(projectId,{work_packages,active_work_package_id:onPick?projectActivePackageId(capabilities):id,base_version:capabilities.version});
        await refresh();onPick?.(id);setAdding(false);setPackageName('');setPackageTrade('');setResponsibility('contractor');
      } catch(err) {setError(err.message);await refresh().catch(()=>{});} finally {setBusy(false);}
    }}>
      <label className="ot-dialog-field">{tx("Package name")}<input className="ot-input" aria-label={tx("New work package name")} required maxLength={120} disabled={busy} value={packageName} onChange={e=>setPackageName(e.target.value)}/></label>
      <label className="ot-dialog-field">{tx("Trade")}<input className="ot-input" aria-label={tx("New work package trade")} required maxLength={80} placeholder={tx("e.g. roofing")} list="wps-trades" disabled={busy} value={packageTrade} onChange={e=>setPackageTrade(e.target.value)}/>
        <datalist id="wps-trades">{catalog.trades.map(t=><option key={t.id} value={t.id}>{t.label}</option>)}</datalist></label>
      <label className="ot-dialog-field">{tx("Responsibility")}<select className="ot-input" aria-label={tx("New work package responsibility")} disabled={busy} value={responsibility} onChange={e=>setResponsibility(e.target.value)}>
        <option value="contractor">{tx("Contractor furnished and installed")}</option><option value="owner_furnished">{tx("Owner furnished materials")}</option><option value="by_others">{tx("By others")}</option><option value="unresolved">{tx("Unresolved")}</option>
      </select></label>
      <p className="ot-help">{tx("Adds and selects this package. Existing conditions and responsibilities stay as saved. Measurements and company assemblies are available; specialist suites are opened separately.")}</p>
      <div><button type="submit" className="ot-btn ot-btn-primary" disabled={busy}>{busy?tx("Saving…"):tx("Create work package")}</button> <button type="button" className="ot-btn" disabled={busy} onClick={()=>setAdding(false)}>{tx("Cancel")}</button></div>
    </form>}</div>; }
}
