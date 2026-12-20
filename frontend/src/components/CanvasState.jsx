// The canvas's loading, empty and error states (UI rewrite 2026-10-30, audit #54): a real loader that says what is
// happening, an Upload link when the project has no plans, and Retry when a sheet will not open — announced, never a
// bare line of grey text ("Error: …") with nowhere to go. After the same sheet has failed REPEAT_FAILURES times in a row
// (`failures`), Try again steps back: the plain cause leads, with Open another sheet and Replace this file (the project's
// Documents tab) as the ways forward.
import { useEffect, useRef, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router";
import { projectPath } from "../lib/projectNav.js";
import { Icon } from "../brand/icons.jsx";
import { tx } from "../i18n/index.js";
import { api } from "../api.js";
import { REPEAT_FAILURES } from "../lib/sheetOpenFailures.js";
import { indexerNote, useBilling } from "../lib/billing.js";
import { sortBlankDrop } from "../lib/projectStart.js";
import { sendToPriceDrop } from "../lib/priceDropOffer.js";
import { toast } from "../lib/toast.js";
import { practiceAsked } from "../lib/practiceSet.js";
import { SAMPLE_PROJECT_ID } from "../lib/tourPref.js";

const plain = (err) => {
  const t = String(err || "").replace(/^Error:\s*/i, "").trim();
  if (!t) return tx("The sheet could not be opened.");
  if (/network|fetch|failed to fetch|timeout|timed out/i.test(t)) return tx("The connection dropped while the sheet was loading.");
  if (/password|encrypt/i.test(t)) return tx("This PDF is password-protected, so it can't be drawn.");
  if (/invalid pdf|corrupt|unexpected/i.test(t)) return tx("This PDF couldn't be read — it may be damaged.");
  return t.length > 160 ? `${t.slice(0, 157)}…` : t;
};

// A project with no plans is a blank canvas that takes them (owner, 2026-12-09: "Drop your plans and specs here"): drop
// the files, or choose them, and the sheets open right here. The card on the drafting grid follows the owner's new-project
// mock (2026-12-10): Browse files, or the setup guide's practice set (a fictional 11-sheet tenant fit-out) for someone
// with no plans to hand. `onUpload(files)` uploads them; `uploading` is its progress line while it runs, `uploadError`
// what went wrong.
export function BlankCanvas({ onUpload, uploading, uploadError }) {
  const [over, setOver] = useState(false);
  const [fetching, setFetching] = useState(false);
  const [practiceErr, setPracticeErr] = useState("");
  // the finished sample job (backend modules/demo_tour.py: a read set, a takeoff, an estimate, a proposal), offered here too: it
  // was only behind Setup > First bid (new-user walk 2026-12-18: the blank canvas offered only the practice set)
  const [sample, setSample] = useState(null);
  const [openingSample, setOpeningSample] = useState(false);
  const goTo = useNavigate();
  useEffect(() => {
    let live = true;
    api.demoSample().then((x) => { if (live) setSample(x); }).catch(() => {});
    return () => { live = false; };
  }, []);
  const openSample = async () => {
    setOpeningSample(true);
    try {
      const made = await api.resetDemo();
      if (!made?.ok) { toast(made?.message || tx("There is no sample project for your trades yet."), { tone: "warn" }); setOpeningSample(false); return; }
      goTo(`/projects/${SAMPLE_PROJECT_ID}`);
    } catch (e) { toast(e.message || String(e), { tone: "danger" }); setOpeningSample(false); }
  };
  const input = useRef(null);
  const billing = useBilling();
  const busy = !!uploading || fetching;
  // price lists dropped here are not plans (live test r30, item 15): they never make or name a project; they go to the
  // Library's price drop, one click away (lib/priceDropOffer.js sendToPriceDrop)
  const [prices, setPrices] = useState([]);
  // files that are neither plans nor price lists (a .txt, a .docx): never a project (retest G1); said, with what to drop
  const [others, setOthers] = useState([]);
  const take = (list) => {
    const { plans, prices: lists, others: rest } = sortBlankDrop(list);
    if (busy || (!plans.length && !lists.length && !rest.length)) return;
    setPrices(plans.length ? [] : lists);
    setOthers(plans.length ? [] : rest);
    if (plans.length) onUpload(plans);
    if (plans.length && rest.length) {
      toast(tx("Left out: {{names}}. Only plans (PDF, a planset .zip, DXF or images) start a project.", { names: rest.map((f) => f.name).join(", ") }),
        { tone: "info", key: "blank-drop-others", ms: 12000 });
    }
    // plans and a price list together (item 15b: the CSV went nowhere, without a word): the plans go up, and a toast,
    // which outlives the page turning into the project's canvas, says the price list was left out and offers it
    if (plans.length && lists.length) {
      toast(tx("Left out of the plans: {{names}}. Price lists go to the Library.", { names: lists.map((f) => f.name).join(", ") }),
        { tone: "info", key: "blank-drop-prices", ms: 20000, action: { label: tx("Send to the Library's price drop"), onClick: () => sendToPriceDrop(lists) } });
    }
  };
  const practice = async () => {
    setPracticeErr(""); setFetching(true);
    try { const file = await api.guidePracticeSet(); setFetching(false); onUpload([file]); }
    catch (e) { setFetching(false); setPracticeErr(tx("The practice set couldn't be loaded: {{why}}", { why: e.message || String(e) })); }
  };
  // Foreman's "Use the practice set" (lib/practiceSet.js goPractice) brings the request here: the set loads exactly as the
  // button below loads it, once per request; the request is cleared so a reload or Back does not load it again
  const loc = useLocation();
  const nav = useNavigate();
  const tookAsk = useRef("");
  const asked = practiceAsked(loc.state);
  useEffect(() => {
    if (!asked || tookAsk.current === asked) return;
    tookAsk.current = asked;
    nav(`${loc.pathname}${loc.search}${loc.hash}`, { replace: true, state: null });
    if (!busy) practice();   // plans already going up: they win
  }, [asked]);   // eslint-disable-line react-hooks/exhaustive-deps
  const err = uploadError || practiceErr;
  return (
    <div className="cv-state cv-state-drop set-grid" role="status" data-testid="canvas-drop" data-guide="canvas-drop" data-over={over ? "" : undefined} aria-busy={busy || undefined}
      onDragOver={(e) => { if (!e.dataTransfer?.types?.includes("Files")) return; e.preventDefault(); setOver(true); }}
      onDragLeave={() => setOver(false)}
      onDrop={(e) => { if (!e.dataTransfer?.files?.length) return; e.preventDefault(); setOver(false); take(e.dataTransfer.files); }}>
      <div className="cv-drop-card">
        {busy ? <span className="cv-state-spin" aria-hidden="true" /> : <Icon name="upload" size={24} />}
        <b className="cv-drop-title">{busy ? (uploading || tx("Loading the practice set…")) : tx("Drop your plans and specs here")}</b>
        {!busy && <span className="cv-drop-sub">{tx("PDFs, a zip, DXF or images. Any trade: drywall, doors, ceilings, MEP, concrete, roofing, flooring.")}</span>}
        {err && <span role="alert" className="cv-drop-err">{err}</span>}
        {!busy && others.length > 0 && <span role="alert" className="cv-drop-err" data-testid="canvas-drop-others">
          {tx("{{names}} isn't a plan file. Drop plans to start a project: PDFs, a planset .zip, DXF or images.", { names: others.map((f) => f.name).join(", ") })}
        </span>}
        {!busy && prices.length > 0 && <span role="alert" className="cv-drop-err" data-testid="canvas-drop-prices">
          {tx("Drop plans (PDF) to start a project; price lists go to the Library.")}{" "}
          <button type="button" className="ot-link" onClick={() => { sendToPriceDrop(prices); setPrices([]); }}>{tx("Send to the Library's price drop")}</button>
        </span>}
        {!busy && <span className="cv-state-actions">
          <button type="button" className="ot-btn ot-btn-primary" onClick={() => input.current?.click()}>{tx("Browse files")}</button>
          {sample?.available && <button type="button" className="ot-btn" data-testid="canvas-sample" disabled={openingSample} onClick={openSample}>{openingSample ? tx("Opening the sample…") : tx("Open the sample project")}</button>}
          <button type="button" className="ot-btn" data-testid="canvas-practice" onClick={practice}>{tx("Try the practice set: Suite 100")}</button>
        </span>}
        {/* what reading the upload costs stays in view while it uploads: the Plan Indexer starts on it as it lands */}
        <span className="cv-drop-note">{indexerNote(billing)}</span>
      </div>
      <input ref={input} type="file" multiple hidden accept=".pdf,.zip,.dxf,.png,.jpg,.jpeg,application/pdf" onChange={(e) => { take(e.target.files); e.target.value = ""; }} />
    </div>
  );
}

export default function CanvasState({ status, err, projectId, onRetry, onGallery, failures = 0, onUpload = null, uploading = "", uploadError = "" }) {
  if (status === "ready") return null;
  if (status === "loading" || status === "rendering") {
    return (
      <div className="cv-state" role="status" aria-live="polite">
        <span className="cv-state-spin" aria-hidden="true" />
        <b>{status === "loading" ? tx("Opening the plan set…") : tx("Drawing the sheet…")}</b>
        <span>{status === "loading" ? tx("Reading the list of sheets.") : tx("Large sheets take a few seconds the first time; they open faster after that.")}</span>
      </div>
    );
  }
  if (status === "empty" && onUpload) return <BlankCanvas onUpload={onUpload} uploading={uploading} uploadError={uploadError} />;
  if (status === "empty") {
    return (
      <div className="cv-state" role="status">
        <Icon name="upload" size={28} />
        <b>{tx("No plans on this project yet")}</b>
        <span>{tx("Upload the plan PDFs, then come back here to take off.")}</span>
        <Link className="ot-btn ot-btn-primary" to={projectPath(projectId, "documents")}>{tx("Upload plans")}</Link>
      </div>
    );
  }
  if (failures >= REPEAT_FAILURES) {
    return (
      <div className="cv-state" role="alert" data-repeat-failure="">
        <Icon name="warning" size={28} />
        <b>{tx("This sheet still didn't open")}</b>
        <span>{plain(err)}</span>
        <span>{onGallery ? tx("Trying again usually gives the same result. Open another sheet, or replace this file with a new copy.")
          : tx("Trying again usually gives the same result. Replace this file with a new copy.")}</span>
        <span className="cv-state-actions">
          {onGallery && <button type="button" className="ot-btn ot-btn-primary" onClick={onGallery}>{tx("Open another sheet")}</button>}
          <Link className={`ot-btn${onGallery ? "" : " ot-btn-primary"}`} to={projectPath(projectId, "documents")}>{tx("Replace this file")}</Link>
          <button type="button" className="ot-btn ot-btn-ghost" onClick={onRetry}><Icon name="refresh" size={14} />{tx("Try again")}</button>
        </span>
      </div>
    );
  }
  return (
    <div className="cv-state" role="alert">
      <Icon name="warning" size={28} />
      <b>{tx("This sheet didn't open")}</b>
      <span>{plain(err)}</span>
      <span className="cv-state-actions">
        <button type="button" className="ot-btn ot-btn-primary" onClick={onRetry}><Icon name="refresh" size={14} />{tx("Try again")}</button>
        {onGallery && <button type="button" className="ot-btn" onClick={onGallery}>{tx("All sheets")}</button>}
      </span>
    </div>
  );
}
