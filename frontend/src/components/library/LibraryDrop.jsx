// Library → the drop box (docs/library-import/design.md §1). One box takes every file with prices in it (price sheets,
// old bids, quotes, invoices, scans, exports, a colleague's price pack): each is uploaded through the chunked company-file
// intake, read into one drop record, and shown on this page — what was found, what needs a look, what the old bids taught,
// the items by trade, what was paid. Nothing is written until Accept; Accept is one batch with one Undo.
import { Fragment, useCallback, useEffect, useRef, useState } from "react";
import { api } from "../../api.js";
import { formatMoney, formatUnitMoney } from "../../lib/displayFormat.js";
import { toast } from "../../lib/toast.js";
import { takeLostFocus } from "../../lib/focusRescue.js";
import { priceAge, shortDay } from "../../lib/priceAge.js";
import { DROP_ACCEPT, MAX_DROPPED, beforePrice, doneWords, sortHolding, aiCostText, costWithout, countsNote, firstLooks, fixChange, foundOf, headlineOf, isReading, learnedGroups, lookFixes, lookItems, lookRows, pendingDrop, plural, priceChange, restoreAs, resumeAs, reviewGroup, reviewKept, rowFixes,
  categoryWord, repeatedNames, readDropped, rowsByTrade, splitDropped, useWith, withoutText } from "../../lib/libraryDrop.js";
import Notice from "../Notice.jsx";
import Stamp from "../set/Stamp.jsx";
import ListMore from "../ListMore.jsx";
import PaidFeatureLocked, { paidFeatureOf } from "../PaidFeatureLocked.jsx";
import { sourceLabelText } from "../../lib/storedWords.js";
import { tx, appLocale } from "../../i18n/index.js";
import "../CostImportWizard.css";

const POLL_MS = 1000;
const num = (n) => Number(n || 0).toLocaleString(appLocale());
const extLabel = (name) => (/\.([^.]+)$/.exec(String(name || ""))?.[1] || "file").slice(0, 4).toUpperCase();
const lineText = (x) => (typeof x === "string" ? x : String(x?.text || x?.label || x?.name || ""));

const LAST_KEY = "ot.library.lastDrop";   // the drop still open on this browser: being read, in review, or rows waiting for a look
const lastDrop = {
  get: () => { try { return globalThis.localStorage?.getItem(LAST_KEY) || ""; } catch { return ""; } },
  set: (id) => { try { if (id) globalThis.localStorage?.setItem(LAST_KEY, id); else globalThis.localStorage?.removeItem(LAST_KEY); } catch { /* storage blocked */ } },
};
// this tab's storage: the review it is in comes back where it was after a reload (lib/libraryDrop.js reviewKept)
const tabStore = () => { try { return globalThis.sessionStorage || null; } catch { return null; } };
const KEEP_PHASES = ["reading", "ready", "accepting"];
// the one label each fix action has; "cost" shows the cost the price becomes
const fixLabel = (fix, row, money) => {
  if (fix.label) return fix.label;   // the server words each fix for its reason
  if (fix.action === "use") return tx("Same item");
  if (fix.action === "new") return tx("Add as new");
  if (fix.action === "skip") return tx("Leave it out");
  if (fix.action === "cost") {
    const cost = row ? costWithout(row.unit_cost, fix.pct) : null;
    return cost == null ? tx("Take out {{pct}}%", { pct: fix.pct }) : tx("Take out {{pct}}% ({{cost}})", { pct: fix.pct, cost: money(cost) });
  }
  return tx("Keep it");
};
const groupLabel = (fix, n) => {
  if (fix.label) return tx("{{label}} (all {{n}})", { label: fix.label, n });
  if (fix.action === "cost") return tx("Take out {{pct}}% from all {{n}}", { pct: fix.pct, n });
  if (fix.action === "keep") return tx("Keep all as stated");
  if (fix.action === "skip") return tx("Leave all out");
  if (fix.action === "new") return tx("Add all as new");
  return tx("Keep all");
};
const stateWord = (state) => (state === "new" ? tx("New") : state === "update" ? tx("Update") : tx("Same"));
const GROUP_LABEL = () => ({ markups: tx("Markups"), labor: tx("Labor rates"), wording: tx("Inclusions, exclusions and terms"), outline: tx("Order of the proposal") });
const countWords = {
  price: (n) => (n === 1 ? tx("price") : tx("prices")),
  labor: (n) => (n === 1 ? tx("labor rate") : tx("labor rates")),
  paid: () => tx("paid prices"),
};

// The drop's state and actions, in one hook. The Library page holds one (so the drop keeps its place when the page
// switches to the full-width review and back); a LibraryDrop given no `flow` keeps its own.
export function useDropFlow({ canEdit, reloadBook, reloadBatches }) {
  const [uploads, setUploads] = useState([]);       // [{ name, progress, error }] while files go up
  const [drop, setDrop] = useState(null);           // the drop record from the server
  const [phase, setPhase] = useState("idle");       // idle | uploading | reading | ready | accepting | done
  const [done, setDone] = useState(null);           // the accept answer
  const [err, setErr] = useState("");
  const [skipped, setSkipped] = useState([]);
  const [locked, setLocked] = useState(null);
  const [busy, setBusy] = useState("");             // a row key, "ai", "undo" or "learned"
  const [paths, setPaths] = useState([]);           // each uploaded file's folder-relative path ("Old Bids/scan0017.pdf"), in upload order
  const [overCap, setOverCap] = useState(0);        // files left out past the 300 a drop takes
  const [finishing, setFinishing] = useState(false); // reopened from "Finish the rows": only the rows waiting for a look
  const [pending, setPending] = useState(null);     // an open drop found on load, offered to resume or cancel (pendingDrop)
  // the review this tab was in before a reload (read once, before any effect can change it), and the group it shows
  const keptAtLoad = useRef(undefined);
  if (keptAtLoad.current === undefined) keptAtLoad.current = reviewKept.get(tabStore());
  const [group, setGroup] = useState(() => keptAtLoad.current?.group || "");
  const forget = () => reviewKept.set(tabStore(), null);
  const alive = useRef(true);
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);
  const started = useRef(false);   // a drop started in this flow: the load-time restore no longer applies
  // while a drop is open in this tab, the tab keeps which drop, which group and whether it is the rows reopened after an
  // Accept: a reload brings the review back where it was (cleared by Cancel, Accept, Undo and starting over)
  useEffect(() => {
    if (drop?.id && KEEP_PHASES.includes(phase)) reviewKept.set(tabStore(), { id: drop.id, group, finishing });
  }, [drop?.id, phase, group, finishing]);
  // the drop still open comes back on its own: a review not accepted yet, or rows still waiting for a look. The drop is
  // stored on the server from the moment it is made, so a reload or another browser finds it (this tab's own first, then
  // this browser's last one, else the person's newest open drop)
  useEffect(() => {
    if (!canEdit) return;
    const kept = keptAtLoad.current;
    // what the load finds answers late when the server is busy (the plans being read): a drop the person started since
    // is theirs, and the load leaves it alone (it never puts its own phase or drop over it)
    const resume = (d) => {
      if (!alive.current || started.current) return false;
      const how = restoreAs(d, kept);
      if (!how) { if (kept?.id === d?.id) forget(); return false; }
      lastDrop.set(d.id);
      // a drop this tab was not working on (another tab or browser, an old one) waits as its own notice (Resume /
      // Cancel): it never takes the Library over by itself, so the items list loads and works whatever became of it
      // (lib/libraryDrop.js pendingDrop). This tab's own review comes back where it was.
      if (how === "pending") { setPending(d); return true; }
      setDrop(d);
      if (how === "reading" || how === "review") { setPhase(how === "reading" ? "reading" : "ready"); return true; }
      setDone({ held: lookRows(d).length, resumed: true });
      if (how === "finishing") { setFinishing(true); setPhase("ready"); } else setPhase("done");
      return true;
    };
    const fromServer = () => api.libraryDrops({ open: true })
      .then((r) => { const id = (r?.drops || [])[0]?.id; return id ? api.libraryDropGet(id).then(resume) : false; }).catch(() => false);
    const id = kept?.id || lastDrop.get();
    (id ? api.libraryDropGet(id).then(resume).catch(() => false) : Promise.resolve(false))
      .then((ok) => { if (!ok && !started.current) { lastDrop.set(""); return fromServer(); } return ok; });
  }, [canEdit]);
  // files still going up are on no server yet: leaving the page now loses them, so the browser asks first
  useEffect(() => {
    if (phase !== "uploading") return undefined;
    const warn = (e) => { e.preventDefault(); e.returnValue = ""; return ""; };
    globalThis.addEventListener?.("beforeunload", warn);
    return () => globalThis.removeEventListener?.("beforeunload", warn);
  }, [phase]);
  const fail = (e) => { if (alive.current) { const lock = paidFeatureOf(e); if (lock) setLocked(lock); else setErr(e?.message || tx("Something went wrong. Try again.")); } };
  const reloadAll = useCallback(() => Promise.all([reloadBook?.(), reloadBatches?.()]).catch(() => {}), [reloadBook, reloadBatches]);

  const reset = () => { forget(); setGroup(""); setPaths([]); setOverCap(0); setFinishing(false); setDrop(null); setUploads([]); setPhase("idle"); setDone(null); setErr(""); setSkipped([]); setLocked(null); setBusy(""); };

  // read each dropped file up, then one drop record from them
  async function start(list) {
    const { ok, skipped: bad, over } = splitDropped(list);
    setSkipped(bad.map((e) => e?.path || e?.file?.name || tx("A folder")));
    setOverCap(over);
    if (!ok.length) { if (bad.length) setErr(tx("OpenTakeoff cannot read that kind of file here.")); return; }
    started.current = true;
    setErr(""); setLocked(null); setDone(null); setDrop(null); setFinishing(false); setPending(null); setGroup(""); forget(); setPhase("uploading");
    setUploads(ok.map((e) => ({ name: e.path || e.file.name, progress: 0, error: "" })));
    setPaths(ok.map((e) => e.path || e.file.name));
    const patch = (i, fields) => alive.current && setUploads((u) => u.map((x, j) => (j === i ? { ...x, ...fields } : x)));
    const ids = [];
    for (let i = 0; i < ok.length; i++) {
      try { const meta = await api.libraryIntakeUpload(ok[i].file, (sent, total) => patch(i, { progress: total ? sent / total : 1 })); ids.push(meta.id); patch(i, { progress: 1 }); }
      catch (e) { patch(i, { error: e?.message || tx("The upload stopped") }); }
    }
    if (!alive.current) return;
    if (!ids.length) { setPhase("idle"); setErr(tx("None of the files could be uploaded.")); return; }
    try { const first = await api.libraryDrop(ids); lastDrop.set(first?.id || ""); if (alive.current) { setDrop(first); setPhase("reading"); } }
    catch (e) { setPhase("idle"); fail(e); }
  }

  // poll the record while it reads
  useEffect(() => {
    if (!drop?.id || !isReading(drop)) return undefined;
    let stop = false, misses = 0;
    const tick = async () => {
      try {
        const next = await api.libraryDropGet(drop.id); misses = 0;
        if (stop || !alive.current) return;
        setDrop(next);
        if (next.status === "failed") { forget(); setErr(next.error || tx("These files could not be read.")); setPhase("idle"); return; }
        if (!isReading(next)) { setPhase("ready"); return; }
      }
      catch (e) { if (++misses >= 4 && !stop) { fail(e); setPhase("idle"); return; } }
      if (!stop) timer = setTimeout(tick, POLL_MS);
    };
    let timer = setTimeout(tick, POLL_MS);
    return () => { stop = true; clearTimeout(timer); };
  }, [drop?.id, drop?.status]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (drop && !isReading(drop) && drop.status === "ready" && phase === "reading") setPhase("ready"); }, [drop, phase]);
  // once a drop is read, the lines the rules leave open (no trade words, weak or tied) are sorted by the company's
  // Kentucky AI model, free to the person; signed out, the rules' sorting stands and nothing is asked
  const sorted = useRef("");
  useEffect(() => {
    if (phase !== "ready" || !drop?.id || sorted.current === drop.id || drop.ai_sort) return;
    sorted.current = drop.id;
    api.libraryDropSort(drop.id).then((next) => { if (alive.current && next?.id) setDrop((cur) => (cur?.id === next.id ? next : cur)); }).catch(() => {});
  }, [phase, drop?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  async function change(changes, key = "") {
    setBusy(key || "rows"); setErr("");
    try { const next = await api.libraryDropRows(drop.id, changes); if (alive.current) setDrop(next); } catch (e) { fail(e); }
    if (alive.current) setBusy("");
  }
  // a row waiting for a look after the Accept, settled from the list under the done banner: the choice is saved and the
  // row comes in at once (a second Accept of just that row; one Undo still takes the whole drop back)
  async function settle(changes, key = "") {
    setBusy(key || "rows"); setErr("");
    try {
      await api.libraryDropRows(drop.id, changes);
      const r = await api.libraryDropAccept(drop.id); await reloadAll();
      if (alive.current) {
        if (r?.drop) setDrop(r.drop);
        if (!(Number(r?.held) > 0)) lastDrop.set("");
        setDone((d) => (d ? { ...d, added: (d.added || 0) + (r?.added || 0), updated: (d.updated || 0) + (r?.updated || 0), held: r?.held ?? d.held } : d));
      }
    } catch (e) { fail(e); }
    if (alive.current) setBusy("");
  }
  async function rateCompany(file, company) {
    setBusy("rates"); setErr("");
    try { const next = await api.libraryDropRateCompany(drop.id, file, company); if (alive.current) setDrop(next); } catch (e) { fail(e); }
    if (alive.current) setBusy("");
  }
  async function learn(id, on, dropWording) {
    setBusy("learned"); setErr("");
    try {
      const use = id ? useWith(drop.learned?.use, id, on) : useWith(drop.learned?.use, "markups", !!drop.learned?.use?.markups);
      const next = await api.libraryDropLearned(drop.id, use, dropWording);
      if (alive.current) setDrop(next);
    } catch (e) { fail(e); }
    if (alive.current) setBusy("");
  }
  async function readWithAi() {
    setBusy("ai"); setErr(""); setLocked(null);
    try { const next = await api.libraryDropAi(drop.id); if (alive.current) { setDrop(next); if (isReading(next)) setPhase("reading"); } } catch (e) { fail(e); }
    if (alive.current) setBusy("");
  }
  async function accept() {
    setPhase("accepting"); setErr("");
    try {
      const r = await api.libraryDropAccept(drop.id); await reloadAll();
      lastDrop.set(Number(r.held) > 0 ? drop.id : ""); forget();
      if (alive.current) {
        // the held rows are in the drop on the server: read it again so the list below is what is waiting now
        let next = drop; try { next = await api.libraryDropGet(drop.id); } catch { /* keep the one we have */ }
        if (alive.current) { setDrop(next); setDone(r); setFinishing(false); setPhase("done"); }
      }
    }
    catch (e) { if (alive.current) setPhase("ready"); fail(e); }
  }
  async function undo() {
    setBusy("undo"); setErr("");
    try { await api.libraryDropUndo(drop.id); lastDrop.set(""); await reloadAll(); toast.success(tx("Undone. Your Library is as it was.")); if (alive.current) reset(); }
    catch (e) { fail(e); if (alive.current) setBusy(""); }
  }
  // the open drop found on load: Resume reads it again (it may have finished, or stopped, since) and opens it where it
  // is; Cancel ends it on the server so it does not come back. Either way the items list was usable all along.
  async function resumePending() {
    const was = pending;
    if (!was) return;
    setPending(null); setErr("");
    let d = was; try { d = await api.libraryDropGet(was.id); } catch (e) { fail(e); return; }
    if (!alive.current) return;
    const how = resumeAs(d);
    if (d.status === "failed") { lastDrop.set(""); setErr(d.error || tx("These files could not be read.")); return; }
    if (!how) { lastDrop.set(""); return; }
    setDrop(d); setFinishing(false);
    if (how === "held") { setDone({ held: lookRows(d).length, resumed: true }); setPhase("done"); }
    else setPhase(how === "reading" ? "reading" : "ready");
  }
  async function cancelPending() {
    const was = pending;
    if (!was) return;
    setPending(null); lastDrop.set("");
    try { await api.libraryDropCancel(was.id); } catch (e) { fail(e); }
  }
  const finish = () => { setFinishing(true); setPhase("ready"); };
  const back = () => { forget(); setFinishing(false); setPhase("done"); };
  const cancel = () => {
    if (drop?.id && drop.status === "ready") api.libraryDropCancel(drop.id).catch(() => {});   // so it does not come back
    lastDrop.set(""); reset();
  };

  const held = lookRows(drop).length;                              // rows still waiting for a look
  return { canEdit, uploads, drop, phase, done, err, setErr, skipped, setSkipped, locked, setLocked, busy, paths, overCap, setOverCap, finishing,
    held, active: ACTIVE.includes(phase), start, change, settle, learn, rateCompany, readWithAi, accept, undo, reset, finish, back, cancel,
    pending, resumePending, cancelPending, group, setGroup };
}
const ACTIVE = ["uploading", "reading", "ready", "accepting"];

export default function LibraryDrop({ flow, ...props }) {
  return flow ? <DropView flow={flow} {...props} /> : <OwnDrop {...props} />;
}
function OwnDrop(props) {
  const flow = useDropFlow(props);
  return <DropView flow={flow} {...props} />;
}

// What the drop says at the top of the Library while it is read and checked (the title block's cells)
export function dropCells(flow) {
  const drop = flow?.drop;
  if (!flow || !(flow.active || flow.sorting) || !drop) return null;
  const head = headlineOf(drop);
  const files = (drop.files || []).length;
  return { items: head.items, trades: head.trades, files, held: flow.held, reading: flow.phase === "reading" || flow.phase === "uploading" };
}

function Notices({ flow }) {
  const { err, setErr, locked, setLocked, overCap, setOverCap, skipped, setSkipped } = flow;
  const open = flow.phase === "idle" ? pendingDrop(flow.pending) : null;
  return <>
    {open && <Notice tone="warn"><span data-testid="library-drop-pending">
      {open.reading ? tx("A price-list drop is still being read: {{files}}.", { files: open.files.join(", ") || tx("your files") })
        : tx("A price-list drop is waiting for your review: {{files}} (items read: {{n}}).", { files: open.files.join(", ") || tx("your files"), n: num(open.items) })}{" "}
      <button type="button" className="ot-btn ot-btn-sm" onClick={flow.resumePending}>{tx("Resume it")}</button>{" "}
      <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost" onClick={flow.cancelPending}>{tx("Cancel it")}</button></span></Notice>}
    {err && <Notice tone="danger" onClose={() => setErr("")}>{err}</Notice>}
    {locked && <PaidFeatureLocked feature="hosted_models" detail={locked} compact onClose={() => setLocked(null)} />}
    {overCap > 0 && <Notice tone="warn" onClose={() => setOverCap(0)}>{tx("A drop takes {{max}} files at a time. {{n}} more were left out; drop them again after this one.", { max: num(MAX_DROPPED), n: num(overCap) })}</Notice>}
    {skipped.length > 0 && <Notice tone="warn" onClose={() => setSkipped([])}>{tx("Left out, not a type OpenTakeoff reads: {{names}}", { names: skipped.join(", ") })}</Notice>}
  </>;
}

// the hidden file and folder inputs, and the drag-over state, of one drop box
function useFilePick(flow) {
  const [over, setOver] = useState(false);
  const fileRef = useRef(null), folderRef = useRef(null);
  const pick = (files) => { if (files?.length) flow.start(files); };
  const zone = {
    onDragOver: (e) => { e.preventDefault(); setOver(true); },
    onDragLeave: () => setOver(false),
    onDrop: (e) => { e.preventDefault(); setOver(false); readDropped(e.dataTransfer).then(pick); },
  };
  const inputs = <>
    <input ref={fileRef} type="file" hidden multiple accept={DROP_ACCEPT} aria-label={tx("Files with prices")} onChange={(e) => { pick(Array.from(e.target.files)); e.target.value = ""; }} />
    <input ref={folderRef} type="file" hidden multiple {...{ webkitdirectory: "", directory: "" }} aria-label={tx("A folder with prices")} onChange={(e) => { pick(Array.from(e.target.files)); e.target.value = ""; }} />
  </>;
  return { over, zone, inputs, chooseFiles: () => fileRef.current?.click(), chooseFolder: () => folderRef.current?.click() };
}

// `layout`: "compact" (the box inside a section, the review below it) or "flow" (the Library's full-width setup: the
// drop card, the sorting, the review with its groups on the left, the done banner). `idleOnly`: the box only (the
// Library shows the rest full width).
function DropView({ flow, layout = "compact", idleOnly = false, aside = null, currency = "USD", onWizard, onShowItems, onBuild }) {
  if (!flow.canEdit) return null;
  if (layout === "flow") return <FlowView flow={flow} aside={aside} currency={currency} onWizard={onWizard} onShowItems={onShowItems} onBuild={onBuild} />;
  if (idleOnly && flow.phase !== "idle") return null;
  return <CompactView flow={flow} currency={currency} onWizard={onWizard} onShowItems={onShowItems} onBuild={onBuild} />;
}

function CompactView({ flow, currency, onWizard, onShowItems, onBuild }) {
  const { drop, phase, done, busy, paths, uploads, finishing, held } = flow;
  const doneRef = useRef(null), headRef = useRef(null);
  const pickr = useFilePick(flow);
  // Accept's button is gone once the rows are saved: focus goes to what it saved (live test 2026-12-15: focus fell to the body)
  useEffect(() => { if (phase === "done") { doneRef.current?.scrollIntoView?.({ block: "start", behavior: "smooth" }); takeLostFocus(doneRef.current); } }, [phase]);
  const reviewReady = phase === "ready";
  useEffect(() => { if (reviewReady) headRef.current?.focus({ preventScroll: true }); }, [reviewReady]);   // the review is announced where it starts
  const money = (v, d) => formatMoney(v, currency, d);
  const head = headlineOf(drop);
  const ai = drop?.ai || drop?.totals?.ai || {};
  const aiNeeded = Number(ai.files_needing || 0);
  const ready = phase === "ready" || phase === "accepting";
  const now = Math.max(0, head.items - held);                      // what Accept writes now

  return (
    <section className="ldrop" aria-label={tx("Drop your price files")} data-testid="library-drop">
      <Notices flow={flow} />

      {phase === "idle" && (
        <div className={`ot-card ot-empty ot-drop lib-empty ${pickr.over ? "is-over" : ""}`} role="group" aria-label={tx("Drop box")} {...pickr.zone}
          onClick={(e) => { if (e.target === e.currentTarget || e.target.closest("h2, .small")) pickr.chooseFiles(); }}>
          <h2>{tx("Drop everything with your prices in it")}</h2>
          <div className="small">{tx("Price sheets, old bids, supplier quotes, invoices, scans, QuickBooks or other estimating exports, a price pack from a colleague. Any number of files. Nothing is saved until you accept.")}</div>
          <div className="ldrop-actions">
            <button type="button" className="ot-btn ot-btn-sm" onClick={pickr.chooseFiles}>{tx("Choose files")}</button>
            <button type="button" className="ot-btn ot-btn-sm" onClick={pickr.chooseFolder}>{tx("Choose a folder")}</button>
            {onWizard && <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost" onClick={() => onWizard("items")}>{tx("Map columns yourself")}</button>}
          </div>
          {pickr.inputs}
        </div>
      )}

      {phase === "uploading" && <Sending uploads={uploads} />}

      {phase === "reading" && drop && (
        <div className="ciw-done-head set-grid" data-framed="" role="status">
          <h3>{tx("Reading your files…")}</h3>
          <p>{tx("Each file is sorted and read on this computer. Prices appear below when it is done.")}</p>
        </div>
      )}

      {phase === "reading" && drop && <FilesTable files={drop.files} paths={paths} />}

      {ready && drop && (
        <>
          {/* the headline and Accept come first and stay in view while the review scrolls */}
          <div className="ldrop-bar" role="group" aria-label={tx("Accept")}>
            <h3 data-testid="ldrop-headline" tabIndex={-1} ref={headRef}><Headline flow={flow} /></h3>
            <AcceptButtons flow={flow} />
          </div>
          {!finishing && <p className="lib-muted-13"><AcceptNote drop={drop} held={held} now={now} /></p>}

          {!finishing && <FilesTable files={drop.files} paths={paths} />}

          {!finishing && <AiRead flow={flow} ai={ai} aiNeeded={aiNeeded} />}

          <NeedLook drop={drop} busy={busy} onChange={flow.change} money={money} />
          {!finishing && <RateQuestions drop={drop} busy={busy === "rates"} onAnswer={flow.rateCompany} />}
          {!finishing && <Learned drop={drop} busy={busy === "learned"} onUse={flow.learn} money={money} />}
          {!finishing && <LaborRates drop={drop} money={money} />}
          {!finishing && <ByTrade drop={drop} money={money} />}
          {!finishing && <AutoSkipped drop={drop} busy={busy} onChange={flow.change} money={money} />}
          {!finishing && <Paid drop={drop} money={money} />}
        </>
      )}

      {phase === "done" && done && (
        <>
          <div ref={doneRef} className="ldrop-bar ldrop-done" role="status" tabIndex={-1}>
            <div className="ldrop-done-text">
              <Stamp kind="reviewed" tone="accent" size="sm">{tx("Imported")}</Stamp>
              <DoneText flow={flow} />
            </div>
            <div className="ldrop-actions">
              {onBuild && <button type="button" className={`ot-btn${held > 0 ? "" : " ot-btn-primary"}`} onClick={() => onBuild(drop?.id || "")}>{tx("Make assemblies and conditions from these prices")}</button>}
              {held > 0 && <button type="button" className="ot-btn ot-btn-primary" onClick={flow.finish}>{tx("Finish the {{n}} row{{v1}}", { n: num(held), v1: plural(held) })}</button>}
              <button type="button" className="ot-btn" onClick={onShowItems || flow.reset}>{tx("View the items")}</button>
              {!done.resumed && <button type="button" className="ot-btn" disabled={busy === "undo"} onClick={flow.undo}>{busy === "undo" ? tx("Undoing…") : tx("Undo")}</button>}
              <button type="button" className="ot-btn ot-btn-ghost" onClick={flow.reset}>{tx("Drop more files")}</button>
            </div>
          </div>
          {held > 0 && <NeedLook drop={drop} busy={busy} onChange={flow.settle} money={money} waiting />}
        </>
      )}
    </section>
  );
}

function Sending({ uploads }) {
  const sent = uploads.filter((u) => u.progress >= 1 || u.error).length;
  const pct = uploads.length ? Math.round((uploads.reduce((n, u) => n + (u.error ? 1 : u.progress), 0) / uploads.length) * 100) : 0;
  return (
    <div className="ldrop-sending" role="status">
      <span>{tx("Sending {{n}} of {{total}} file{{v1}}", { n: num(Math.min(uploads.length, sent + 1)), total: num(uploads.length), v1: plural(uploads.length) })}</span>
      <span className="ot-progress ldrop-progress" role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100} aria-label={tx("Sending files")}><span style={{ width: `${pct}%` }} /></span>
      {uploads.some((u) => u.error) && <ul className="ldrop-lines">{uploads.filter((u) => u.error).map((u, i) => <li key={i}><b>{u.name}</b>{": "}{u.error}</li>)}</ul>}
    </div>);
}

function Headline({ flow }) {
  const { drop, finishing, held } = flow;
  const head = headlineOf(drop);
  if (finishing) return tx("{{n}} row{{v1}} waiting for a look.", { n: num(held), v1: plural(held) });
  const found = foundOf(drop);
  if (found.nothing) return tx("No prices found in these files.");
  if (head.items === 0) {
    // a labor-rates file (or invoices only): what it found, never "0 items"
    return [found.labor ? tx("Found {{n}} labor rate{{v1}}.", { n: num(found.labor), v1: plural(found.labor) }) : "",
      found.paid ? tx("Found {{n}} paid price{{v1}}.", { n: num(found.paid), v1: plural(found.paid) }) : ""].filter(Boolean).join(" ");
  }
  return <>{tx("Found {{items}} item{{v1}} across {{trades}} trade{{v2}}.", { items: num(head.items), v1: plural(head.items), trades: num(head.trades), v2: plural(head.trades) })}
    {head.needLook > 0 && <>{" "}{tx("{{n}} need{{v1}} a look.", { n: num(head.needLook), v1: head.needLook === 1 ? "s" : "" })}</>}</>;
}

function AcceptNote({ drop, held, now }) {
  return foundOf(drop).nothing ? tx("Nothing in these files reads as a price list, quote, invoice or bid. Drop other files, or open a file to check it has prices in it.")
    : held > 0 && now === 0 ? tx("Nothing is ready to accept yet: check the {{n}} row{{v1}} below first.", { n: num(held), v1: plural(held) })
    : held === 1 ? tx("Accept saves the {{now}} row{{v1}} ready now. The row to check is not saved: it waits in this drop until you choose. One Undo takes it all back.", { now: num(now), v1: plural(now) })
    : held > 0 ? tx("Accept saves the {{now}} row{{v1}} ready now. The {{held}} rows to check are not saved: they wait in this drop until you choose for each. One Undo takes it all back.", { now: num(now), v1: plural(now), held: num(held) })
    : tx("Nothing is saved until you accept. One Undo takes it all back.");
}

function AcceptButtons({ flow }) {
  const { drop, phase, busy, finishing, held } = flow;
  const head = headlineOf(drop);
  const now = Math.max(0, head.items - held);
  return (
    <div className="ldrop-actions">
      <button type="button" className="ot-btn" disabled={phase === "accepting"} onClick={finishing ? flow.back : flow.cancel}>{finishing ? tx("Back") : tx("Cancel")}</button>
      <button type="button" className="ot-btn ot-btn-primary" data-testid="ldrop-accept" title={finishing || !held ? undefined : held === 1 ? tx("The row to check is not saved by Accept") : tx("The {{n}} rows to check are not saved by Accept", { n: num(held) })} disabled={phase === "accepting" || !!busy || (!finishing && now + (drop.labor || []).length + (drop.paid || []).length === 0)} onClick={flow.accept}>
        {phase === "accepting" ? tx("Saving…") : finishing ? tx("Accept the rows you looked at") : held > 0 ? tx("Accept {{now}} · {{held}} to check", { now: num(now), held: num(held) }) : tx("Accept")}</button>
    </div>);
}

function AiRead({ flow, ai, aiNeeded }) {
  return <>
    {aiNeeded > 0 && (
      <div className="ldrop-ai" role="group" aria-label={tx("Read with AI")}>
        <span>{tx("{{n}} file{{v1}} need{{v2}} AI to read{{cost}}", { n: num(aiNeeded), v1: plural(aiNeeded), v2: aiNeeded === 1 ? "s" : "", cost: aiCostText(ai) ? ` (${tx("about {{usd}}", { usd: aiCostText(ai) })})` : "" })}</span>
        <button type="button" className="ot-btn ot-btn-sm" disabled={flow.busy === "ai"} onClick={flow.readWithAi}>{flow.busy === "ai" ? tx("Reading…") : tx("Read with AI")}</button>
      </div>)}
    {Number(ai.calls) > 0 && <p className="lib-muted-13">{tx("AI read this drop in {{n}} call{{v1}}, about {{usd}}.", { n: num(ai.calls), v1: plural(ai.calls), usd: formatUnitMoney(Number(ai.usd || 0), "USD", 3) })}</p>}
  </>;
}

function DoneText({ flow }) {
  const { done, held } = flow;
  if (done.resumed && held > 0) return <h3>{tx("{{n}} row{{v1}} waiting for a look.", { n: num(held), v1: plural(held) })}</h3>;
  const words = doneWords(done, held);   // leads with what happened, never "Added 0 new items" (retest 9)
  return <>
    <h3>{words.head}</h3>
    {words.detail && <p>{words.detail}</p>}</>;
}

// ── the full-width flow: drop card → sorting → review (groups left, the group right) → done banner ──────────────────
const DROP_KINDS = () => [tx("Price sheets"), tx("Old bids"), tx("Supplier quotes"), tx("Invoices"), tx("Scans & photos"), tx("QuickBooks"), tx("Other estimating exports"), tx("A colleague's price pack")];
const SORT_HOLD_MS = 1400;   // the sorted trades stay in view a moment before the review opens

function FlowView({ flow, aside, currency, onWizard, onShowItems, onBuild }) {
  const { phase, drop } = flow;
  // after the read, the sorting stays up a beat with every trade filled, then the review opens
  // The hold's timer is keyed on the hold alone (live test 2026-12-15: no Accept right after a drop, on the Library and in
  // the canvas's price-list dialog, until the review was left and resumed). It used to be armed in the phase effect, so
  // any phase change during the hold (a late load-time restore, a second read) cleared the timer without arming a new
  // one: the hold stayed on, the sorting screen stayed up and the review with its Accept never opened.
  const [holding, setHolding] = useState(false);
  const was = useRef(phase);
  useEffect(() => { const before = was.current; was.current = phase; setHolding((h) => sortHolding(before, phase, h)); }, [phase]);
  useEffect(() => {
    if (!holding) return undefined;
    const t = setTimeout(() => setHolding(false), SORT_HOLD_MS);
    return () => clearTimeout(t);
  }, [holding]);
  return (
    <section className="ldrop lm-flow" aria-label={tx("Drop your price files")} data-testid="library-drop" data-phase={holding ? "sorted" : phase}>
      <Notices flow={flow} />
      {phase === "idle" && <FlowIdle flow={flow} aside={aside} onWizard={onWizard} />}
      {(phase === "uploading" || phase === "reading" || (holding && drop)) && <Sorting flow={flow} />}
      {!holding && (phase === "ready" || phase === "accepting") && drop && <Review flow={flow} currency={currency} />}
      {phase === "done" && flow.done && <DoneBanner flow={flow} currency={currency} onShowItems={onShowItems} onBuild={onBuild} />}
    </section>
  );
}

function FlowIdle({ flow, aside, onWizard }) {
  const pickr = useFilePick(flow);
  return (
    <div className={aside ? "lm-choice" : "lm-choice lm-choice-one"}>
      <div className={`cv-drop-card lm-drop ${pickr.over ? "is-over" : ""}`} role="group" aria-label={tx("Drop box")} data-testid="lm-drop" {...pickr.zone}>
        <svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true"><path d="M12 15V4m0 0l-4 4m4-4l4 4M5 14v5h14v-5" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" /></svg>
        <span className="lm-eyebrow">{tx("Fastest")}</span>
        <h2 className="cv-drop-title">{tx("Drop everything with your prices in it")}</h2>
        <p className="cv-drop-sub">{tx("Any number of files, any mix. Each one is read, sorted into your trades, and shown to you before anything is saved.")}</p>
        <div className="lm-kinds" aria-hidden="true">{DROP_KINDS().map((k) => <span key={k} className="lm-kind">{k}</span>)}</div>
        <div className="cv-state-actions">
          <button type="button" className="ot-btn ot-btn-primary" onClick={pickr.chooseFiles}>{tx("Browse files")}</button>
          <button type="button" className="ot-btn" onClick={pickr.chooseFolder}>{tx("Choose a folder")}</button>
          {onWizard && <button type="button" className="ot-btn ot-btn-ghost" onClick={() => onWizard("items")}>{tx("Map columns yourself")}</button>}
        </div>
        <p className="cv-drop-note">{tx("Spreadsheets are read on this computer. PDFs, pictures and Word files use your company's 200 pages a month and need a card on file. Nothing is saved until you accept, and one Undo takes it all back.")}</p>
        {pickr.inputs}
      </div>
      {aside}
    </div>
  );
}

function Sorting({ flow }) {
  const { drop, uploads, paths, phase } = flow;
  const files = drop?.files?.length ? drop.files.map((f) => ({ name: (paths.length === drop.files.length && paths[f.index]) || f.name, file: f }))
    : uploads.map((u) => ({ name: u.name, upload: u }));
  const groups = drop ? rowsByTrade(drop, tx("Other")).filter((g) => g.rows.length) : [];
  const top = Math.max(1, ...groups.map((g) => g.rows.length));
  const head = headlineOf(drop);
  const readN = files.filter((f) => f.file?.status === "read" || f.file?.status === "failed").length;
  const finished = phase !== "uploading" && phase !== "reading";
  const l = drop?.learned || {};
  const learnedN = (l.markups || []).length + (l.inclusions || []).length + (l.exclusions || []).length;
  return (
    <div className="lm-sort" role="status" aria-live="polite" data-testid="lm-sorting">
      {/* Foreman's chip and badge dock in this row (guide/chipPlace.js chipStrip), never over the files and trades below */}
      <div className="lm-sort-head" data-guide-dock="row">
        <h2>{finished ? tx("{{items}} items sorted into {{trades}} trades", { items: num(head.items), trades: num(head.trades) })
          : phase === "uploading" ? tx("Sending your files…") : tx("Reading and sorting…")}</h2>
        <span>{phase === "uploading" ? tx("{{n}} file{{v1}}", { n: num(files.length), v1: plural(files.length) }) : tx("{{n}} of {{total}} files read", { n: num(finished ? files.length : readN), total: num(files.length) })}</span>
      </div>
      <div>
        <div className="lm-col-h"><span>{tx("Files")}</span><span>{tx("Taken from it")}</span></div>
        <div className="lm-files">{files.map((f, i) => {
          const st = f.file?.status || (f.upload?.error ? "failed" : "waiting");
          const pct = f.file ? (st === "read" || st === "failed" ? 100 : st === "waiting" ? 6 : 55) : Math.round((f.upload?.progress || 0) * 40);
          const counts = st === "read" ? countsNote(f.file, countWords) : "";
          return (
            <div key={i} className="lm-file" data-done={st === "read" || st === "failed" ? "" : undefined}>
              <span className="lm-ext">{extLabel(f.name)}</span>
              <div><b title={f.name}>{f.name}</b>
                <small>{st === "failed" ? <span className="lib-needs">{f.file?.error || f.upload?.error || tx("Could not be read")}</span> : f.file?.kind_label ? <i>{f.file.kind_label}</i> : st === "waiting" ? tx("Waiting") : tx("Reading…")}</small>
                <div className="lm-bar"><i style={{ width: `${pct}%` }} /></div></div>
              <span className="lm-file-n">{counts || (st === "read" ? tx("Nothing to take") : "")}</span>
            </div>);
        })}</div>
      </div>
      <div>
        <div className="lm-col-h"><span>{tx("Your trades")}</span><span>{tx("Items")}</span></div>
        <div className="lm-trades">{groups.length ? groups.map((g) => (
          <div key={g.trade || "none"} className="lm-trade" data-on="">
            <span>{g.label}</span><span className="lm-trade-bar"><i style={{ width: `${Math.round((g.rows.length / top) * 100)}%` }} /></span><b>{num(g.rows.length)}</b>
          </div>)) : <div className="lm-trade"><span>{tx("Sorting into trades…")}</span><span className="lm-trade-bar"><i /></span><b /></div>}</div>
      </div>
      {finished && (head.needLook > 0 || learnedN > 0 || (drop?.paid || []).length > 0) && (
        <div className="lm-also" data-on="">
          {head.needLook > 0 && <span><b>{num(head.needLook)}</b> {tx("need a quick look")}</span>}
          {learnedN > 0 && <span><b>{num(learnedN)}</b> {tx("markups and terms from your old bids")}</span>}
          {(drop?.paid || []).length > 0 && <span><b>{num(drop.paid.length)}</b> {tx("paid prices from invoices")}</span>}
        </div>)}
    </div>
  );
}

function Review({ flow, currency }) {
  const { drop, busy, paths, finishing, held } = flow;
  const money = (v, d) => formatMoney(v, currency, d);
  const head = headlineOf(drop);
  const groups = rowsByTrade(drop, tx("Other")).filter((g) => g.rows.length);
  const l = drop.learned || {};
  const learnedN = learnedGroups(l).length ? (l.markups || []).length + (l.labor_rates || []).length + (l.inclusions || []).length + (l.exclusions || []).length + (l.terms || []).length + ((l.outline || []).length ? 1 : 0) : 0;
  const ai = drop?.ai || drop?.totals?.ai || {};
  const aiNeeded = Number(ai.files_needing || 0);
  const laborN = (drop.labor || []).length;
  const first = held > 0 || finishing ? "need" : learnedN ? "learned" : groups[0] ? `t:${groups[0].trade || "none"}` : laborN ? "labor" : "files";
  // the group this tab's review showed before a reload, while the review still has it (lib/libraryDrop.js reviewGroup)
  const ids = finishing ? ["need"] : ["need", ...(learnedN ? ["learned"] : []), ...(laborN ? ["labor"] : []), ...((drop.paid || []).length ? ["paid"] : []), "files",
    ...groups.map((x) => `t:${x.trade || "none"}`), ...(autoSkipped(drop).length ? ["skipped"] : [])];
  const [current, setShown] = useState(() => reviewGroup(flow.group, ids, first));
  const setCurrent = (id) => { setShown(id); flow.setGroup?.(id); };
  const headRef = useRef(null);
  useEffect(() => { headRef.current?.focus({ preventScroll: true }); }, []);   // the review is announced where it starts
  const now = Math.max(0, head.items - held);
  const g = (id, label, n, extra = {}) => (
    <button key={id} type="button" className="lm-g" aria-current={current === id ? "true" : undefined} onClick={() => setCurrent(id)} {...extra}>
      <span>{label}</span><b>{n === "" ? "" : num(n)}</b></button>);
  const trade = current.startsWith("t:") ? groups.find((x) => `t:${x.trade || "none"}` === current) : null;
  return (
    <div className="lm-review-wrap" data-testid="lm-review">
      <div className="lm-review-bar" role="group" aria-label={tx("Accept")} data-guide-dock="row">
        <div>
          <h2 data-testid="ldrop-headline" tabIndex={-1} ref={headRef}><Headline flow={flow} /></h2>
          {!finishing && <p><AcceptNote drop={drop} held={held} now={now} /></p>}
        </div>
        <span className="lm-sp" />
        <AcceptButtons flow={flow} />
      </div>
      <div className="lm-review">
        <nav className="lm-groups" data-guide-room="" aria-label={tx("What was found")}>
          <h4>{tx("First")}</h4>
          {g("need", tx("Need a look"), held, held ? { "data-warn": "" } : { "data-ok": "" })}
          {!finishing && <>
            <h4>{tx("Also found")}</h4>
            {learnedN > 0 && g("learned", tx("From your old bids"), learnedN)}
            {laborN > 0 && g("labor", tx("Labor rates"), laborN)}
            {(drop.paid || []).length > 0 && g("paid", tx("Paid prices"), drop.paid.length)}
            {g("files", tx("Files"), (drop.files || []).length, aiNeeded ? { "data-warn": "" } : {})}
            {groups.length > 0 && <h4>{tx("Items by trade")}</h4>}
            {groups.map((x) => g(`t:${x.trade || "none"}`, x.label, x.rows.length))}
            {autoSkipped(drop).length > 0 && <><h4>{tx("Left out")}</h4>{g("skipped", tx("Left out on their own"), autoSkipped(drop).length)}</>}
          </>}
        </nav>
        <div className="lm-main" data-guide-room="">
          {current === "need" && (held > 0
            ? <NeedLook drop={drop} busy={busy} onChange={flow.change} money={money} />
            : <div className="lm-allclear" role="status"><i aria-hidden="true" />{finishing ? tx("Every row has had its look. Accept them to add them.") : tx("Nothing needs a look. Everything found is ready to add.")}</div>)}
          {current === "learned" && <RateQuestions drop={drop} busy={busy === "rates"} onAnswer={flow.rateCompany} />}
          {current === "learned" && <Learned drop={drop} busy={busy === "learned"} onUse={flow.learn} money={money} />}
          {current === "labor" && <LaborRates drop={drop} money={money} />}
          {current === "paid" && <Paid drop={drop} money={money} />}
          {current === "skipped" && <AutoSkipped drop={drop} busy={busy} onChange={flow.change} money={money} />}
          {current === "files" && <><AiRead flow={flow} ai={ai} aiNeeded={aiNeeded} /><FilesTable files={drop.files} paths={paths} /></>}
          {trade && <section aria-label={trade.label}><h2 className="set-h">{trade.label}<span className="lib-list-n">{num(trade.rows.length)}</span></h2>
            <TradeTable key={current} group={trade} money={money} open flat /></section>}
        </div>
      </div>
    </div>
  );
}

function DoneBanner({ flow, currency, onShowItems, onBuild }) {
  const { drop, done, busy, held } = flow;
  const money = (v, d) => formatMoney(v, currency, d);
  const ref = useRef(null), said = useRef(null);
  // Accept's button is gone once the rows are saved: focus goes to what it saved, so the next Tab reaches Undo and the
  // next steps (live test 2026-12-15: focus fell to the body)
  useEffect(() => { ref.current?.scrollIntoView?.({ block: "start", behavior: "smooth" }); takeLostFocus(said.current); }, []);
  return (
    <div ref={ref} className="lm-done-wrap" data-testid="lm-done">
      <div ref={said} className="lm-done" role="status" tabIndex={-1}>
        <i aria-hidden="true" />
        <div className="lm-done-text"><DoneText flow={flow} /></div>
        {!done.resumed && <button type="button" className="ot-btn" disabled={busy === "undo"} onClick={flow.undo}>{busy === "undo" ? tx("Undoing…") : tx("Undo")}</button>}
        <button type="button" className="ot-btn ot-btn-ghost" onClick={flow.reset} aria-label={tx("Close")}>{tx("Close")}</button>
      </div>
      <div className="lm-next" role="group" aria-label={tx("Next")}>
        {held > 0 && <button type="button" data-primary="" onClick={flow.finish}><b>{tx("Finish the {{n}} row{{v1}}", { n: num(held), v1: plural(held) })}</b>{tx("They wait for you. One click each.")}</button>}
        {onBuild && <button type="button" data-primary={held > 0 ? undefined : ""} data-testid="lm-next-build" onClick={() => onBuild(drop?.id || "")}><b>{tx("Build your assemblies")}</b>{tx("Tick the assemblies you price; they are made from these items.")}</button>}
        <button type="button" onClick={onShowItems || flow.reset}><b>{tx("Look over your items")}</b>{tx("Every item, by trade, with where its price came from.")}</button>
        <button type="button" onClick={flow.reset}><b>{tx("Drop more files")}</b>{tx("Another quote or an old bid. They are matched to what you have.")}</button>
      </div>
      {held > 0 && <NeedLook drop={drop} busy={busy} onChange={flow.settle} money={money} waiting />}
    </div>
  );
}


function FilesTable({ files = [], paths = [] }) {
  if (!files.length) return null;
  return (
    <section aria-label={tx("Files")}>
      <h2 className="set-h">{tx("Files")}<span className="lib-list-n">{files.length}</span></h2>
      <div className="set-table-wrap" style={{ "--set-table-min": "620px" }}>
        <table className="set-table" data-density="compact">
          <thead><tr><th>{tx("File")}</th><th>{tx("What it is")}</th><th>{tx("Taken from it")}</th></tr></thead>
          <tbody>{files.map((f) => {
            const counts = f.status === "read" ? countsNote(f, countWords) : "";
            return (
              <tr key={f.index ?? f.name}>
                <td data-wrap=""><b>{(paths.length === files.length && paths[f.index]) || f.name}</b></td>
                <td title={f.because || undefined}>{f.kind_label || tx("Reading…")}</td>
                <td data-wrap="">{f.status === "failed" ? <span className="lib-needs">{f.error || tx("Could not be read")}</span>
                  : f.status === "read" ? <>{counts || (!f.note && tx("Nothing to take"))}{f.note && f.note !== counts && <span className="lib-sub">{f.note}</span>}</>
                  : <span className="ciw-muted">{f.status === "waiting" ? tx("Waiting") : tx("Reading…")}</span>}</td>
              </tr>);
          })}</tbody>
        </table>
      </div>
    </section>
  );
}

const CATEGORY_WORD = () => ({ labor: tx("Labor"), material: tx("Material"), equipment: tx("Equipment"), subcontract: tx("Subcontract") });
const NameTag = ({ row, repeated }) => { const c = categoryWord(row, repeated); return c ? <> <span className="lib-tag">{CATEGORY_WORD()[c] || c}</span></> : null; };

// A row's reason in words: the look's title (bold) and its sentence, never the raw reason key
const Why = ({ look }) => (look.title || look.text ? <span className="lib-sub"><b>{look.title}</b>{look.title && look.text ? " " : ""}{look.text}</span> : null);

export function NeedLook({ drop, busy, onChange, money, waiting = false }) {
  const all = lookItems(drop);
  // after the Accept the rows waiting sit above the Items list: the first few, the rest behind "Show more"
  const [limit, setLimit] = useState(WAITING_PAGE);
  const repeated = repeatedNames(all.flatMap((i) => (i.kind === "group" ? i.rows : [i.row])));
  if (!all.length) return null;
  const n = all.reduce((t, i) => t + (i.kind === "group" ? i.rows.length : 1), 0);
  const { items, shown } = waiting ? firstLooks(all, limit) : { items: all, shown: n };
  const run = (fix, rows, key) => onChange(rows.map((r) => fixChange(r, fix)).filter(Boolean), key);
  return (
    <section aria-label={waiting ? tx("Waiting for a look") : tx("Need a look")}>
      <h2 className="set-h">{waiting ? tx("Waiting for a look") : tx("Need a look")}<span className="lib-list-n">{n}</span></h2>
      <div className="set-table-wrap" style={{ "--set-table-min": "700px" }}>
        <table className="set-table" data-density="compact">
          <thead><tr><th>{tx("Item")}</th><th>{tx("Unit")}</th><th data-num="">{tx("Price")}</th><th aria-label={tx("What to do")} /></tr></thead>
          <tbody>{items.map((it) => it.kind === "group" ? (
            <Fragment key={it.key}>
              <tr data-group="">
                <td colSpan={4} data-wrap="">
                  <div className="ldrop-grouphead">
                    <div><b>{it.title}</b>{it.text && <span className="lib-sub">{it.text}</span>}{it.fileName && <span className="lib-sub">{it.fileName}</span>}</div>
                    <span className="ldrop-fixes">{it.fixes.map((f) => (
                      <button key={f.action} type="button" className="ot-btn ot-btn-sm" disabled={busy === it.key} onClick={() => run(f, it.allRows || it.rows, it.key)}>{groupLabel(f, (it.allRows || it.rows).length)}</button>))}</span>
                  </div>
                </td>
              </tr>
              {it.rows.map((r) => (
                <tr key={r.key}>
                  <td data-wrap=""><b>{r.name}</b><NameTag row={r} repeated={repeated} />{r.note && <span className="lib-sub">{r.note}</span>}{r.look[0].text && r.look[0].text !== it.text && <span className="lib-sub">{r.look[0].text}</span>}{it.fileNames && r.fileName && <span className="lib-sub">{r.fileName}</span>}</td>
                  <td>{r.unit || (r.look || []).some((l) => l.why === "missing_unit") ? (r.unit || <span className="lib-muted-13">ea</span>) : <span className="lib-needs">{tx("No unit")}</span>}</td>
                  <td data-num=""><PriceBox row={r} money={money} disabled={busy === it.key || busy === r.key} onChange={onChange} /></td>
                  <td className="lib-row-act"><span className="ldrop-fixes">{rowFixes(it, r).map((f) => (
                    <button key={f.action} type="button" className="ot-btn ot-btn-sm" disabled={busy === it.key || busy === r.key} onClick={() => run(f, [r], r.key)}>{fixLabel(f, r, money)}</button>))}</span></td>
                </tr>))}
            </Fragment>
          ) : (
            <tr key={it.key}>
              <td data-wrap=""><b>{it.row.name}</b><NameTag row={it.row} repeated={repeated} />{it.row.note && <span className="lib-sub">{it.row.note}</span>}{it.row.look.map((l, i) => <Why key={i} look={l} />)}{it.fileName && <span className="lib-sub">{it.fileName}</span>}</td>
              <td>{it.row.unit || (it.row.look || []).some((l) => l.why === "missing_unit") ? (it.row.unit || <span className="lib-muted-13">ea</span>) : <span className="lib-needs">{tx("No unit")}</span>}</td>
              <td data-num=""><PriceBox row={it.row} money={money} disabled={busy === it.row.key} onChange={onChange} /></td>
              <td className="lib-row-act"><span className="ldrop-fixes">{lookFixes(it.row).map((f) => (
                <button key={f.action} type="button" className="ot-btn ot-btn-sm" disabled={busy === it.row.key} onClick={() => run(f, [it.row], it.row.key)}>{fixLabel(f, it.row, money)}</button>))}</span></td>
            </tr>))}</tbody>
        </table>
        {waiting && <ListMore shown={shown} total={n} page={WAITING_PAGE} onLimit={setLimit} noun={tx("rows")} />}
      </div>
    </section>
  );
}
const WAITING_PAGE = 5;

// the price editable in place: Enter or leaving the box saves a changed number; text that is not one amount is refused
function PriceBox({ row, money, disabled, onChange }) {
  const [bad, setBad] = useState(false);
  const shown = row.unit_cost == null ? "" : String(row.unit_cost);
  const commit = (el) => {
    const text = el.value.trim();
    if (text === shown) { setBad(false); return; }
    const c = priceChange(row, text);
    if (c.error) { setBad(true); return; }
    setBad(false); onChange([c], row.key);
  };
  return (
    <input key={`${row.key}:${shown}`} className="ot-input ot-input-sm ldrop-price" inputMode="decimal" defaultValue={shown} disabled={disabled} aria-invalid={bad || undefined}
      aria-label={tx("Price for {{name}}", { name: row.name })} placeholder={tx("Needs price")}
      onBlur={(e) => commit(e.target)} onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); commit(e.target); } if (e.key === "Escape") { e.target.value = shown; setBad(false); } }} />
  );
}

// a sheet that lists several companies' hourly rates side by side (a bid tabulation): one tap says which is yours
function RateQuestions({ drop, busy, onAnswer }) {
  const asks = drop.rate_questions || [];
  if (!asks.length) return null;
  return (
    <section aria-label={tx("Whose rates")}>
      {asks.map((q) => (
        <div key={q.file} className="ot-card ldrop-group">
          <b>{q.question}</b>
          <div className="ldrop-rate">{q.companies.map((c) => (
            <button key={c} type="button" className="ot-btn ot-btn-sm" disabled={busy} onClick={() => onAnswer(q.file, c)}>{c}</button>))}
            <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost" disabled={busy} onClick={() => onAnswer(q.file, "")}>{tx("None of these")}</button></div>
        </div>))}
    </section>
  );
}

function Learned({ drop, busy, onUse, money }) {
  const l = drop.learned || {};
  const groups = learnedGroups(l);
  const [off, setOff] = useState(() => l.drop_wording || []);   // inclusion and exclusion lines the person unticked
  if (!groups.length) return null;
  const label = GROUP_LABEL();
  const use = l.use || {};
  const sendUse = (id, on) => onUse(id, on, off);
  const toggleLine = (text, keep) => { const next = withoutText(off, text, keep); setOff(next); onUse(null, null, next); };
  const line = (x, tag, key) => { const text = lineText(x); return (
    <li key={key}><label className="ciw-check-line"><input type="checkbox" checked={!off.includes(text)} disabled={busy} onChange={(e) => toggleLine(text, e.target.checked)} /><span className="lib-tag">{tag}</span> <span>{text}</span></label></li>); };
  return (
    <section aria-label={tx("Learned from your old bids")}>
      <h2 className="set-h">{tx("Learned from your old bids")}</h2>
      <div className="ldrop-learned">
        {groups.map((g) => (
          <div key={g.id} className="ot-card ldrop-group">
            <label className="ciw-check-line"><input type="checkbox" checked={!!use[g.id]} disabled={busy} onChange={(e) => sendUse(g.id, e.target.checked)} />
              <span>{label[g.id]}: {tx("use these as my company defaults")}</span></label>
            <ul className="ldrop-lines">
              {g.id === "markups" && (l.markups || []).map((m, i) => <li key={i}><b>{m.label}</b> {m.value != null && <span>{m.value}%</span>}{m.evidence && <span className="lib-sub">{m.evidence}</span>}</li>)}
              {g.id === "labor" && (l.labor_rates || []).map((r, i) => <li key={i}><b>{lineText(r)}</b> {r.rate != null || r.value != null ? <span>{money(r.rate ?? r.value)}{tx("/hr")}</span> : null}{r.evidence && <span className="lib-sub">{r.evidence}</span>}</li>)}
              {g.id === "wording" && <>
                {(l.inclusions || []).map((x, i) => line(x, tx("Includes"), `i${i}`))}
                {(l.exclusions || []).map((x, i) => line(x, tx("Excludes"), `e${i}`))}
                {(l.terms || []).map((x, i) => <li key={`t${i}`}><span className="lib-tag">{tx("Terms")}</span> {lineText(x)}</li>)}
                {l.warranty && <li><span className="lib-tag">{tx("Warranty")}</span> {lineText(l.warranty)}</li>}
                {l.valid_days ? <li><span className="lib-tag">{tx("Valid for")}</span> {tx("{{n}} days", { n: l.valid_days })}</li> : null}
              </>}
              {g.id === "outline" && <li>{(l.outline || []).map(lineText).join(" → ")}</li>}
            </ul>
          </div>))}
      </div>
    </section>
  );
}

// Rows the server left out on its own (an old bid's lump sums): listed with the reason, and one click brings one in.
const fileOf = (drop, r) => ((drop?.files || []).find((f) => f.index === r.file) || (drop?.files || [])[r.file] || {}).name || "";
const autoSkipped = (drop) => (drop?.rows || []).filter((r) => r.state === "skip" && r.auto_skip);
function AutoSkipped({ drop, busy, onChange, money }) {
  const rows = autoSkipped(drop);
  if (!rows.length) return null;
  return (
    <section aria-label={tx("Left out on their own")}>
      <h2 className="set-h">{tx("Left out on their own")}<span className="lib-list-n">{num(rows.length)}</span></h2>
      <p className="lib-muted-13">{rows[0].auto_skip}</p>
      <div className="set-table-wrap" style={{ "--set-table-min": "600px" }}>
        <table className="set-table" data-density="compact">
          <thead><tr><th>{tx("Item")}</th><th>{tx("Unit")}</th><th data-num="">{tx("Price")}</th><th aria-label={tx("What to do")} /></tr></thead>
          <tbody>{rows.map((r) => (
            <tr key={r.key}>
              <td data-wrap=""><b>{r.name}</b>{r.auto_skip !== rows[0].auto_skip && <span className="lib-sub">{r.auto_skip}</span>}{fileOf(drop, r) && <span className="lib-sub">{fileOf(drop, r)}</span>}</td>
              <td>{r.unit}</td>
              <td data-num="">{r.unit_cost == null ? "" : money(r.unit_cost)}</td>
              <td className="lib-row-act"><button type="button" className="ot-btn ot-btn-sm" disabled={busy === r.key} onClick={() => onChange([{ key: r.key, action: "keep" }], r.key)}>{tx("Bring it in")}</button></td>
            </tr>))}</tbody>
        </table>
      </div>
    </section>
  );
}

function ByTrade({ drop, money }) {
  const groups = rowsByTrade(drop, tx("Other"));
  if (!groups.length) return null;
  return (
    <section aria-label={tx("Items by trade")}>
      <h2 className="set-h">{tx("Items by trade")}</h2>
      {groups.map((g, i) => <TradeTable key={g.trade || "none"} group={g} money={money} open={i === 0 && groups.length === 1} />)}
    </section>
  );
}

// the other files a repeated item was in, by the name each file goes by (its source label), each once
const dupeFiles = (dupes) => [...new Set((dupes || []).map((d) => sourceLabelText(typeof d === "string" ? d : d?.label || "")).filter(Boolean))].join(", ") || tx("other files");

function TradeTable({ group, money, open, flat = false }) {
  const [limit, setLimit] = useState(flat ? 100 : 25);
  const today = new Date();
  const repeated = repeatedNames(group.rows);
  const Wrap = flat ? "div" : "details";
  // one old supplier sheet makes every row old: said once at the top, not as a badge on each of its rows
  const allOld = group.rows.length > 1 && group.rows.every((r) => priceAge(r, today).old);
  const oldBadge = <span className="ot-badge is-warning no-dot">{tx("Old price")}</span>;
  return (
    <Wrap className={flat ? "ldrop-trade-flat" : "ldrop-trade"} open={flat ? undefined : open || undefined}>
      {!flat && <summary><b>{group.label}</b> <span className="lib-list-n">{num(group.rows.length)}</span>{allOld && <> {oldBadge}</>}</summary>}
      {flat && allOld && <div className="ldrop-allold">{oldBadge}</div>}
      <div className="set-table-wrap" style={{ "--set-table-min": "700px" }}>
        <table className="set-table" data-density="compact">
          <thead><tr><th>{tx("Item")}</th><th>{tx("Unit")}</th><th data-num="">{tx("Price")}</th><th>{tx("Where it came from")}</th><th>{tx("State")}</th></tr></thead>
          <tbody>{group.rows.slice(0, limit).map((r) => {
            const age = priceAge(r, today);
            return (
              <tr key={r.key}>
                <td data-wrap=""><b>{r.name}</b><NameTag row={r} repeated={repeated} />{(r.dupes || []).length > 0 && <span className="lib-sub">{tx("Also in {{files}}; the newest price is kept.", { files: dupeFiles(r.dupes) })}</span>}
                  {r.hours_per_unit != null && r.hours_per_unit !== "" && <span className="lib-sub">{tx("{{hours}} labor hours per {{unit}}", { hours: num(r.hours_per_unit), unit: r.unit || "ea" })}</span>}</td>
                <td>{r.unit}</td>
                <td data-num="" title={r.note || undefined}>{r.unit_cost == null ? <span className="lib-needs">{tx("Needs price")}</span> : money(r.unit_cost, Math.abs(r.unit_cost) < 1 ? 5 : 2)}</td>
                <td data-wrap="">{age.label}{age.old && !allOld && <> {oldBadge}</>}</td>
                <td><span className="ciw-state" data-state={r.state === "new" ? "added" : r.state === "update" ? "changed" : "same"}>{r.state === "update" && r.before?.unit_cost != null ? tx("Update from {{price}}", { price: beforePrice(r, money) }) : stateWord(r.state)}</span></td>
              </tr>);
          })}</tbody>
        </table>
        <ListMore shown={Math.min(limit, group.rows.length)} total={group.rows.length} page={50} onLimit={setLimit} noun="items" />
      </div>
    </Wrap>
  );
}

// the labor rates a drop read (a rate sheet, a union scale): shown to check before Accept saves them as labor classes
function LaborRates({ drop, money }) {
  const rates = drop.labor || [];
  if (!rates.length) return null;
  return (
    <section aria-label={tx("Labor rates")}>
      <h2 className="set-h">{tx("Labor rates")}<span className="lib-list-n">{num(rates.length)}</span></h2>
      <p className="lib-muted-13">{tx("Saved as your labor classes when you accept. A rate with the same name is updated.")}</p>
      <div className="set-table-wrap" style={{ "--set-table-min": "640px" }}>
        <table className="set-table" data-density="compact">
          <thead><tr><th>{tx("Labor class")}</th><th data-num="">{tx("Base wage")}</th><th data-num="">{tx("Burden %")}</th><th data-num="">{tx("Fringe /hr")}</th><th>{tx("State")}</th></tr></thead>
          <tbody>{rates.map((l) => (
            <tr key={l.key || l.name}>
              <td data-wrap=""><b>{l.name}</b>{l.evidence && <span className="lib-sub">{l.evidence}</span>}{fileOf(drop, l) && <span className="lib-sub">{fileOf(drop, l)}</span>}</td>
              <td data-num="">{l.base_wage == null ? "" : `${money(l.base_wage)}${tx("/hr")}`}</td>
              <td data-num="">{l.burden_pct ? num(l.burden_pct) : ""}</td>
              <td data-num="">{l.fringe ? money(l.fringe) : ""}</td>
              <td><span className="ciw-state" data-state={l.state === "new" ? "added" : l.state === "update" ? "changed" : "same"}>{l.state === "update" && l.before?.base_wage != null ? tx("Update from {{price}}", { price: money(l.before.base_wage) }) : stateWord(l.state)}</span></td>
            </tr>))}</tbody>
        </table>
      </div>
    </section>
  );
}

function Paid({ drop, money }) {
  const paid = drop.paid || [];
  if (!paid.length) return null;
  return (
    <section aria-label={tx("Paid prices")}>
      <h2 className="set-h">{tx("Paid prices")}<span className="lib-list-n">{paid.length}</span></h2>
      <p className="lib-muted-13">{tx("What you actually paid. An item's price is updated when the invoice is newer than the price it has.")}</p>
      <div className="set-table-wrap" style={{ "--set-table-min": "640px" }}>
        <table className="set-table" data-density="compact">
          <thead><tr><th>{tx("Item")}</th><th>{tx("Supplier")}</th><th>{tx("Date")}</th><th data-num="">{tx("Paid")}</th><th data-num="">{tx("Quantity")}</th></tr></thead>
          <tbody>{paid.slice(0, 50).map((p, i) => (
            <tr key={i}><td data-wrap=""><b>{p.name}</b>{p.ref && <span className="lib-sub">{p.ref}</span>}</td><td>{p.vendor}</td><td>{shortDay(p.date)}</td>
              <td data-num="">{p.unit_price == null ? "" : `${money(p.unit_price)}${p.unit ? `/${p.unit}` : ""}`}</td><td data-num="">{p.qty ?? ""}</td></tr>))}</tbody>
        </table>
      </div>
    </section>
  );
}
