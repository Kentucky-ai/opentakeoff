// The project workspace (redesign v2 §4, 2026-10-31): a title-block header (project, client, bid due with its
// countdown, bid total, readiness N / M, lifecycle), a sheet index of numbered stages — 00 Overview · 01 Documents ·
// 02 Takeoff · 03 Estimate · 04 Proposal — then Questions · Purchasing · Settings, and one readiness drawer. It
// replaced the flat tab row. Where everything moved:
//   Home → 00 Overview (with team activity and comments) · Docs → 01 Documents (now with addenda and specifications)
//   Scope + Materials → 02 Takeoff (with the canvas entry) · Estimate → 03 Estimate (bid settings at its foot)
//   Bid & proposal → 04 Proposal (Compose · Send · Track); Audit's exports, versions, share link and Mark as won → Track
//   Decisions + RFIs → Questions · Purchasing + Change orders + purchase orders → Purchasing
//   Trade chips, project status record, AI reading options, bid due → Settings
// State logic below (live sync, write queue, conflicts, pricing) is unchanged; only the shell around it is new.
import SheetPicker from "../components/assistant/SheetPicker.jsx";
import { useActionLocks } from "../hooks/useActionLocks.js";
import usePlanIndex from "../hooks/usePlanIndex.js";
import PlanIndexProgress from "../components/PlanIndexProgress.jsx";
import { splitSummary } from "../components/SplitNotices.jsx";
import { tabViews } from "../lib/tabViewEvents.js";
import { acquireProjectSync } from "../lib/liveSync.js";
import { applyModelOps, applyProjectOps, changeActors, modelLists, modelMaps } from "../lib/modelOps.js";
import { queuedEstimateApi, requestDraftResets } from "../lib/estimateQueue.js";
import { pricedSequencer } from "../lib/pricedSequence.js";
import { LiveDraftContext } from "./project/DraftField.jsx";
import OverviewStage from "./project/HomeTab.jsx";
import StatusSlot from '../components/StatusSlot.jsx';
import { toast, clearToast } from '../lib/toast.js';
import { confirmDialog, promptDialog } from '../lib/dialogs.js';
import { checkProjectName, keepEditingWords } from '../lib/projectNameDupes.js';
import { awardProblem, lostReasonProblem, parseAward } from '../lib/bidResult.js';
import { CANVAS_TAB, CLOSE_SHEET, STAGES, UTILITIES, panelFromHash, personRfis, projectPath, rememberTab, sheetCloseStage, sheetEscape, stageFromHash } from '../lib/projectNav.js';
import ProjectPanel from "./project/ProjectPanel.jsx";
import { publishAssistantContext } from '../lib/assistantContext.js';
import TakeoffStage from "./project/TakeoffStage.jsx";
import ProposalStage from "./project/BidTab.jsx";
import QuestionsStage from "./project/DecisionsTab.jsx";
import PurchasingStage from "./project/PurchasingStage.jsx";
import SettingsStage from "./project/SettingsStage.jsx";
import DocumentsStage from "./project/DocsTab.jsx";
import EstimateTab from "./project/EstimateTab.jsx";
import ReadinessDrawer from "./project/ReadinessDrawer.jsx";
import { useSectionReveal } from "./project/Workspace.jsx";
import { GlassBar, GlassButton } from "../components/set/index.js";
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router";
import { api as baseApi, onModelRevisions } from "../api.js";
import { announceArchived, announceRename } from "../lib/projectName.js";
import { useAuth } from "../auth.jsx";
import { usePaidFeatures } from "../hooks/useKentuckyExtensions.js";
import { hostedModelsReady } from "../lib/kaAccess.js";
import { conditionFingerprint, dirtyConditionIds, removedScopeItems, sendToastText } from "../lib/dirty.js";
import { isBidLocked, isLockedError } from "../lib/bidLock.js";
import useProjectCapabilities from '../hooks/useProjectCapabilities.js';
import TradeChips from '../components/TradeChips.jsx';
import { packagesWith, packagesWithout } from '../lib/projectPackages.js';
import { incomingModel, modelFromWrite, ownRevisions, refreshAction, versionedEstimateApi, conflictRetryArgs, estimateWriteArgs, tabModelWrites } from "../lib/modelSync.js";
import EditFlagsTray, { useEditFlags } from "../components/EditFlagsTray.jsx";
import ModelConflictDialog from "../components/ModelConflictDialog.jsx";
import RfiEmailDialog from "../components/RfiEmailDialog.jsx";
import ProjectTeam from "../components/ProjectTeam.jsx";
import { useProjectPresence } from "../hooks/useProjectPresence.js";
import { useProjectVisit } from "../hooks/useProjectVisit.js";
// EstimateProposals (the assistant's raw suggested-change list) is not shown: removed from the UI at the owner's request, 2026-10-31
import Notice from "../components/Notice.jsx";
import MaterialPicker from "../components/MaterialPicker.jsx";
import ConfirmDeleteProjectDialog from "../components/ConfirmDeleteProjectDialog.jsx";
import { ReadinessDialog, useClientReadiness } from "../components/ReadinessPanel.jsx";
import { useProjectLibrary } from "../components/LibraryPicker.jsx";
import { Icon } from "../brand/icons.jsx";
import "../styles/project.css";
import "./project/workspace.css";
import { companyNameChanged } from "../lib/companyName.js";
import { LOCKED_PROMPT } from "../lib/lockedRetry.js";
import { suiteOn } from "../lib/projectPackages.js";
import { formatMoney } from "../lib/displayFormat.js";
import { publishPriced } from "../lib/pricedFeed.js";
import { ackKey, loadAcks, saveAcks, addressConflict, bidTotalState, questionCounts, countdown, figuresPending, lifecycle, questionLineFlags, readinessChecks, readinessSummary, stageStatuses, hasEstimateRows, estimateFlushKey } from "../lib/projectWorkspace.js";
import { homeChecklist } from "../lib/projectNav.js";
import { pendingByCondition, reviewLink } from "../lib/estimateReviewQueue.js";
import { plural } from "../lib/vocabulary.js";
import { scrollBehavior } from "../lib/motion.js";
import { tx, appLocale } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";
import { refusalKind, refusalWords } from "../lib/uploadRefusals.js";

const fmtDue = (iso) => {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(iso || ""));
  return m ? new Date(Date.UTC(+m[1], +m[2] - 1, +m[3])).toLocaleDateString(appLocale(), { month: "short", day: "numeric", year: "numeric", timeZone: "UTC" }) : "";
};

/**
 * The project's pages, mounted beside the canvas (pages/ProjectWorkspace.jsx). `base`: the tab on screen, "canvas" or
 * "estimate" (the Estimate lies over the canvas, under the top bar). `sheet`: the page open as a sheet over that tab
 * ("documents", "proposal", …), or "". While neither shows, the pages keep their state and stay quiet. `top`: the height
 * of the canvas's top bar, which stays above everything here. `request`: the top bar asked for the project panel or
 * the readiness checklist (lib/projectSummary.js).
 */
export default function ProjectDetail({ base = "canvas", sheet = "", closeTo = "", top = 0, request = null }) {
  const shown = base === "estimate" || !!sheet;
  const { id } = useParams();
  const { capabilities, refresh: refreshCapabilities } = useProjectCapabilities(id);
  const flooringOn = suiteOn(capabilities, 'flooring');
  // Trades in this bid (one Scope, 2026-10-21): the project's work packages, chosen at the top of the Scope tab.
  const [tradeChoices, setTradeChoices] = useState([]);
  const [tradeCatalog, setTradeCatalog] = useState([]);
  const [tradeBusy, setTradeBusy] = useState(false);
  const [tradeError, setTradeError] = useState('');
  useEffect(() => { api.tradePackages().then(r => { setTradeChoices(r.choices || []); setTradeCatalog(r.catalog || []); }).catch(() => {}); }, []);
  async function saveTrades(body) {
    setTradeBusy(true); setTradeError('');
    try { await api.setWorkPackages(id, body); await refreshCapabilities(); }
    catch (e) {
      setTradeError(/cannot be removed or reassigned/.test(e.message)
        ? tx("That trade has saved takeoff or estimate lines, so it stays in this bid. Remove those first.") : e.message);
      await refreshCapabilities().catch(() => {});
    } finally { setTradeBusy(false); }
  }
  const tradeChips = capabilities?.work_packages ? <TradeChips packages={capabilities.work_packages}
    activeId={capabilities.active_work_package_id} choices={tradeChoices} catalog={tradeCatalog} canEdit={!!capabilities.core?.can_edit}
    busy={tradeBusy} error={tradeError}
    onAdd={(p) => { try { saveTrades(packagesWith(capabilities, p)); } catch (e) { setTradeError(e.message); } }}
    onRemove={(pid) => { try { saveTrades(packagesWithout(capabilities, pid)); } catch (e) { setTradeError(e.message); } }}
    onActive={(pid) => saveTrades({ work_packages: capabilities.work_packages, active_work_package_id: pid, base_version: capabilities.version })} /> : null;
  const nav = useNavigate();
  const loc = useLocation();
  const [project, setProject] = useState(null);
  // the panel's and Settings' Project name field: saved, then told to every open view (the canvas's top bar, the shell).
  // A name another project has is asked about, never refused (P3); Keep editing leaves the typed name in the field.
  const renameProject = async (name) => {
    if (!(await checkProjectName(name, id, { list: api.listProjects, confirm: confirmDialog }))) throw new Error(keepEditingWords());
    const r = await api.renameProject(id, name);
    const named = r?.name || name;
    setProject((p) => (p ? { ...p, name: named } : p));
    announceRename(id, named);
  };
  useEffect(() => {   // a rename made elsewhere (the canvas naming a new project from its plans) reaches the header and panel
    const on = (e) => { const d = e?.detail; if (d?.id === id && d.name) setProject((p) => (p ? { ...p, name: d.name } : p)); };
    window.addEventListener("otp-project-renamed", on);
    return () => window.removeEventListener("otp-project-renamed", on);
  }, [id]);
  useEffect(() => {   // the tab says which job this is, and follows a rename
    if (!project?.name) return undefined;
    const before = document.title;
    document.title = `${project.name} · ${before.split(" · ").pop() || "OpenTakeoff"}`;
    return () => { document.title = before; };
  }, [project?.name]);
  const planIndex = usePlanIndex(id, (project?.source_files || []).map(f => `${f.name}:${f.sha256 || f.rev || ""}`).join("|"), !!project, false);
  const [model, setModelState] = useState(null);
  const modelRef = useRef(null);
  const pricedSeqRef = useRef(null);
  pricedSeqRef.current ??= pricedSequencer();   // a priced response older than what is on screen never lands (lib/pricedSequence.js)
  const modelRevRef = useRef(0);
  const modelSyncRef=useRef(null),modelOrderRef=useRef({}),applyPushRef=useRef(null),reloadPushRef=useRef(null);
  const [fieldResets,setFieldResets]=useState({});
  const [queueStatus,setQueueStatus]=useState({pending:0,paused:false});
  const [syncSeed,setSyncSeed]=useState(null),[fieldActors,setFieldActors]=useState({}),[liveSeq,setLiveSeq]=useState(0),[draftReset,setDraftReset]=useState(0);
  const focusRevRef = useRef(null);
  const writesRef = useRef(0);
  const pageRef = useRef(null);
  const panelRef = useRef(null), sheetRef = useRef(null);   // what scrolls: the Estimate under the top bar, or the page drawer over it while one is open
  const projectIdRef = useRef(id);
  // the drawer starts under the Estimate's row of tabs while that row is on screen, else at the top of the Estimate
  const [drawerBox, setDrawerBox] = useState({ top: 62, right: 24 });   // where the row of tabs puts it, before the Estimate has drawn
  // while a page is out, Foreman's badge steps aside (as in the mockup) unless his guide is open
  useEffect(() => {
    const on = !!sheet && base === "estimate"; document.body.toggleAttribute("data-project-drawer", on);
    return () => document.body.removeAttribute("data-project-drawer");
  }, [sheet, base]);
  useEffect(() => {
    if (!sheet || base !== "estimate") return undefined;
    // the Estimate may still be loading (its first panel is replaced once the project arrives): find it on every measure
    const measure = () => { const el = panelRef.current; if (!el) return; const row = el.querySelector(".es2-tabs"); const p = el.getBoundingClientRect();
      // lines up with the Estimate's cards: its top with theirs (16 px under the row of tabs), its right edge with the row's
      if (!row) return;   // keep the last place until the Estimate draws its row
      const r = row.getBoundingClientRect(), next = { top: Math.max(16, Math.round(r.bottom - p.top + 16)), right: Math.max(16, Math.round(p.right - r.right)) };
      setDrawerBox((b) => (b.top === next.top && b.right === next.right ? b : next)); };
    let raf = 0; const soon = () => { cancelAnimationFrame(raf); raf = requestAnimationFrame(measure); };
    measure(); window.addEventListener("scroll", soon, true); window.addEventListener("resize", soon);
    const mo = typeof MutationObserver !== "undefined" ? new MutationObserver(soon) : null;
    mo?.observe(pageRef.current?.parentElement || document.body, { childList: true, subtree: true });
    return () => { cancelAnimationFrame(raf); window.removeEventListener("scroll", soon, true); window.removeEventListener("resize", soon); mo?.disconnect(); };
  }, [sheet, base]);
  const conflictQueueRef = useRef([]);
  const conflictIdRef = useRef(0);
  const [remoteUpdate, setRemoteUpdate] = useState(null);
  const [modelConflict, setModelConflict] = useState(null);
  // Revisions this tab's own saves produced (X-Model-Revs). A response to our own write always
  // moves the baseline; only a revision somebody else made — another person, the assistant, an
  // agent acting for this same person, a second tab — can raise the "Updated by" banner.
  const ownRevsRef = useRef(ownRevisions());
  const focused = useCallback(() => pageRef.current?.contains(document.activeElement)
    && document.activeElement.matches("input, textarea, select, [contenteditable='true']"), []);
  const setModel = useCallback((update) => {
    if (projectIdRef.current !== id) return;
    const next = typeof update === "function" ? update(modelRef.current) : update;
    if (next?.project_id && next.project_id !== id) return;
    if (Number.isInteger(next?.rev)) {
      // live mode keeps a local draft and applies the change in place; polling mode banners instead
      const action = incomingModel({ localRev: modelRevRef.current, rev: next.rev, own: ownRevsRef.current,
        drafting: !modelSyncRef.current && focusRevRef.current !== null && focused()
          && document.activeElement.matches("input, textarea, [contenteditable='true']") });
      if (action === "ignore") return;
      if (action === "banner") { setRemoteUpdate({ rev: next.rev, updated_by: next.updated_by }); return; }
    }
    modelRef.current = next;
    modelRevRef.current = next?.rev ?? 0;
    setModelState(next);
    setRemoteUpdate((remote) => remote?.rev > modelRevRef.current ? remote : null);
  }, [id, focused]);
  const api = useMemo(() => pricedSeqRef.current.wrapApi(versionedEstimateApi(queuedEstimateApi(baseApi,{
    getSync:()=>modelSyncRef.current,
    getModel:()=>modelRef.current,
    onAcknowledged:async receipt=>{
      const sync=modelSyncRef.current;
      if(!sync||projectIdRef.current!==id)return;
      if(sync.mode!=='poll'&&sync.lastSeq<receipt.seq){
        await new Promise(resolve=>{
          const off=sync.subscribe('status',status=>{if(status.lastSeq>=receipt.seq||!status.online){clearTimeout(timer);off();resolve();}});
          const timer=setTimeout(()=>{off();resolve();},1000);
        });
      }
      if(sync.lastSeq<receipt.seq){const snapshot=await baseApi.getProjectState(id);if(projectIdRef.current===id){reloadPushRef.current(snapshot);sync.hydrate(snapshot.seq);}}
    },
    onRecovered:async()=>{const snapshot=await baseApi.getProjectState(id);reloadPushRef.current(snapshot);setDraftReset(value=>value+1);},
  }), {
    getRev: () => focusRevRef.current ?? ownRevsRef.current.advance(modelRevRef.current),
    // read once this tab's own writes in flight (the canvas's send included) have landed (lib/modelSync.js ownWrites)
    writes: tabModelWrites,
    onBusy: (delta) => { writesRef.current += delta; },
    onStale: (detail) => setRemoteUpdate({ rev: detail.current_rev, updated_by: "another editor" }),
    onConflict: (error, conflicts) => new Promise((resolve) => {
      const pending = { key: ++conflictIdRef.current, error, conflicts, resolve };
      conflictQueueRef.current.push(pending);
      if (conflictQueueRef.current.length === 1) setModelConflict(pending);
    }),
    onSaved: async (result) => {
      if (projectIdRef.current !== id) return;
      const saved = modelFromWrite(result) ?? await baseApi.getModel(id);
      if (projectIdRef.current === id) {
        if((result?._savedModelRev??saved?.rev)<modelRevRef.current&&result?._queuedRequest){
          const resets=requestDraftResets(result._queuedRequest.method,result._queuedRequest.args);
          setFieldResets(previous=>({...previous,...Object.fromEntries(Object.entries(resets).map(([key,expected])=>[key,{expected,version:(previous[key]?.version||0)+1}]))}));
        }
        setModel(saved);setPriced(null);
      }
    },
  })), [id]); // eslint-disable-line react-hooks/exhaustive-deps
  async function reloadModel() {
    try {
      const sync=modelSyncRef.current;
      if(sync){
        const snapshot=await baseApi.getProjectState(id);
        if(projectIdRef.current!==id)return;
        if(sync.lastConflict)for(const op of sync.lastConflict.item.ops)sync.discard(op.client_op_id);
        reloadPushRef.current(snapshot);setDraftReset(value=>value+1);sync.hydrate(snapshot.seq);
      }else {const saved=await baseApi.getModel(id);if(projectIdRef.current===id){setModel(saved);setPriced(null);}}
    }catch(error){setErr(error.message);}
  }
  async function resolveModelConflict(choices) {
    const pending = conflictQueueRef.current.shift();
    let currentSnapshot=null;
    setModelConflict(conflictQueueRef.current[0] || null);
    if(pending?.error.queuedOpId&&modelSyncRef.current){
      const snapshot=await baseApi.getProjectState(id);currentSnapshot=snapshot;
      modelSyncRef.current.discard(pending.error.queuedOpId);
      reloadPushRef.current(snapshot);modelSyncRef.current.hydrate(snapshot.seq);
    }
    if (!choices || choices.every((choice) => choice === "theirs")) { await reloadModel(); setDraftReset(value=>value+1); }
    if(pending?.restored&&choices?.some(choice=>choice==='mine')){
      const op=structuredClone(pending.restored);
      const {method,args}=op.fields;
      op.fields.args=conflictRetryArgs(method,args,pending.conflicts,choices);
      op.fields.args[estimateWriteArgs[method]]=currentSnapshot.model.rev;
      delete op.client_op_id;
      modelSyncRef.current.enqueue([op],currentSnapshot.seq);
    }
    pending?.resolve(choices);
  }
  useEffect(() => {
    projectIdRef.current = id;
    modelRef.current = null;
    modelRevRef.current = 0;
    focusRevRef.current = null;
    ownRevsRef.current.clear();
    setModelState(null);
    setRemoteUpdate(null);
    setSyncSeed(null);setFieldActors({});setLiveSeq(0);
    setModelKnown(false); { const t = stageFromHash(window.location.hash); setActive(t && t.stage !== CANVAS_TAB ? t.stage : null); }
    // the moment one of our saves lands, an open draft's baseline moves past it too: tabbing to the
    // next box before the save answered must not leave that box on the pre-save revision
    const unsubscribe = onModelRevisions((projectId, rev) => {
      if (projectId !== id || projectIdRef.current !== id) return;
      ownRevsRef.current.add(rev);
      if (focusRevRef.current !== null) focusRevRef.current = ownRevsRef.current.advance(focusRevRef.current);
    });
    return () => {
      unsubscribe();
      projectIdRef.current = null;
      for (const pending of conflictQueueRef.current.splice(0)) pending.resolve(null);
      setModelConflict(null);
    };
  }, [id]);
  const libState = useProjectLibrary(id);           // Company Library picks (bid sheet, templates)
  const [estimate, setEstimate] = useState(null);   // pre-run parse cost guardrail
  const ka = usePaidFeatures();   // in-app AI runs on Kentucky AI models (features.hosted_models)
  const [job, setJob] = useState(null);
  const [err, setErr] = useState("");
  const [versions, setVersions] = useState([]);
  const [exporting, setExporting] = useState(false);
  const [marking, setMarking] = useState(false);
  const [bsBusy, setBsBusy] = useState(false);
  const [crBusy, setCrBusy] = useState(false);
  const [prBusy, setPrBusy] = useState(false);
  // The hash names the stage and, optionally, the block in it (`#estimate/placeholder`, `#proposal/send`); every hash
  // the page ever linked still resolves (lib/projectNav.js stageFromHash). Without one the project opens on Overview.
  // Choosing a stage PUSHES a history entry, so the browser's Back returns to the stage you came from.
  const initialHash = stageFromHash(window.location.hash);
  const [active, setActive] = useState(() => (initialHash && initialHash.stage !== CANVAS_TAB ? initialHash.stage : null));
  const [section, setSection] = useState(() => initialHash?.section || "");
  const [navTick, setNavTick] = useState(0);
  // analytics: the stage on screen (the #hash is cleaned out of page views): tab_viewed, and estimate_viewed for the Estimate
  useEffect(() => { if (active && shown) tabViews.shown("project", active, id); else tabViews.left("project", id); }, [active, id, shown]);
  useEffect(() => () => tabViews.left("project", id), [id]);
  const [modelKnown, setModelKnown] = useState(false);
  useEffect(() => {
    if (!shown) return undefined;   // the canvas speaks for the page while it has the screen
    publishAssistantContext({ projectId: id, page: active || undefined, modelRevision: model?.rev, workPackageId: project?.active_work_package_id });
    return () => publishAssistantContext(null);
  }, [id, active, shown, model?.rev, project?.active_work_package_id]);
  const [presenceEditing,setPresenceEditing]=useState(null);
  const [projectChannel,setProjectChannel]=useState(null);
  const actionLocks=useActionLocks(id,projectChannel,!!project?.collaboration);
  const editFlags=useEditFlags(id,projectChannel,!!project?.collaboration);   // stale estimate edits that crossed a teammate's
  const actionBusy=actionLocks.length>0;
  // Follow the router's hash: the index, the readiness drawer, the tour and every in-page link move by hash.
  const scrollMemo = useRef({});
  const activeRef = useRef(active);
  activeRef.current = active;
  const scroller = () => (sheetRef.current && sheet && base === "estimate" ? sheetRef.current : panelRef.current);
  useEffect(() => {
    const target = panelFromHash(loc.hash);   // no hash (or #canvas) is the canvas: the page last open stays as it was, hidden
    if (!target) return;
    const el = scroller();
    if (el && activeRef.current && activeRef.current !== target.stage) scrollMemo.current[activeRef.current] = el.scrollTop;
    setActive(target.stage); setSection(target.section || ""); setNavTick((n) => n + 1);
  }, [loc.hash, loc.key, id, nav]);
  // One way to move: a page (and block) by hash, over the canvas; no hash is the canvas (lib/projectNav.js projectPath).
  // the open page's tab pressed again (CLOSE_SHEET) closes it to where it was opened from, like its close button
  const go = useCallback((stage, sec = "") => {
    if (stage === CLOSE_SHEET) { nav(projectPath(id, sheetCloseStage(closeTo))); return; }
    nav(projectPath(id, stage, sec));
  }, [id, nav, closeTo]);
  const [showPicker, setShowPicker] = useState(false);
  const [tplOpen, setTplOpen] = useState(false);
  const [templates, setTemplates] = useState([]);
  const [tplName, setTplName] = useState("");
  const [tplMsg, setTplMsg] = useState("");
  const [newRfi, setNewRfi] = useState({ title: "", rationale: "", priority: "high", sheet: "", detail: "", coordinate: "", spec: "" });
  const [showNewRfi, setShowNewRfi] = useState(false);
  const [rfiDraft, setRfiDraft] = useState(null);   // the RFI email being reviewed before it is sent
  const [rfiReplies, setRfiReplies] = useState({});  // RFI id → replies the Inbox collected for it
  const rfiCount = model?.rfis?.length || 0;
  useEffect(() => {
    if (!rfiCount) return undefined;
    let live = true;
    const load = () => api.projectInboxReplies(id).then((r) => { if (live) setRfiReplies(r.replies || {}); }).catch(() => {});
    load();
    const t = setInterval(load, 60000);
    return () => { live = false; clearInterval(t); };
  }, [id, rfiCount]);
  const [gcEmail, setGcEmail] = useState("");
  // The roster is who can sign a bid — the same list the login picker uses, so the
  // proposal can never be submitted by a name nobody on the team is (the endpoint refuses
  // one anyway; this keeps the field from offering it).
  const { roster, isManager, user } = useAuth();
  const [uploading, setUploading] = useState(false);
  const [uploadMsg, setUploadMsg] = useState("");
  const [walkOpen, setWalkOpen] = useState({ docs: true });
  const [takeoffBusy, setTakeoffBusy] = useState(false);
  const [priced, setPricedState] = useState(null);
  // every priced result shown here is the one the canvas top bar's Estimate total shows too, at once (lib/pricedFeed.js);
  // a cleared one tells it the total moved, so it reads again when nothing here re-prices (R4: a condition deleted)
  const setPriced = useCallback((value) => { if (pricedSeqRef.current.accept(value)) { setPricedState(value); publishPriced(projectIdRef.current, value); } }, []);
  // forward-only estimating rules (2026-09-27): recipe pricing retired, pattern waste as a Decision
  const [estRules, setEstRules] = useState(null);
  useEffect(() => {
    if (!id || !model) return;
    api.getEstimatingRules(id).then(setEstRules).catch(() => {});
  }, [id, model?.estimate_lines?.length, model?.questions?.length]); // eslint-disable-line react-hooks/exhaustive-deps
  const [pricedBusy, setPricedBusy] = useState(false);
  const [rfqOpen, setRfqOpen] = useState("");     // vendor_key whose editor is open
  const [rfqBusy, setRfqBusy] = useState(false);
  const [rfqDraft, setRfqDraft] = useState({});   // unsaved keystrokes, per vendor
  // A previous project's pending save must keep its own buffer and timer.
  const rfqBuffer = useMemo(() => ({ pending: {}, timer: null, flight: null }), [id]);
  const currentRfqBuffer = useRef(rfqBuffer);
  currentRfqBuffer.current = rfqBuffer;
  useEffect(() => { setRfqDraft({}); setRfqBusy(false); }, [rfqBuffer]);
  const [vendorDir, setVendorDir] = useState(null); // vendors.yaml directory, loaded on open
  const [settings, setSettings] = useState(null);      // company bid assumptions (set once)
  const [distBusy, setDistBusy] = useState(false);
  const [distMsg, setDistMsg] = useState("");
  const [suggestSaved, setSuggestSaved] = useState(false);
  const [scopeOpen, setScopeOpen] = useState(true);   // Scope is the bid's checklist by trade: open (2026-10-21, one Scope)
  const [removedOpen, setRemovedOpen] = useState(false);   // removed scope items — cleared from the screen, one click to reveal
  const activityFocusRef = useRef("");
  const [activityTargetMissing, setActivityTargetMissing] = useState(false);
  useEffect(() => {
    const params = new URLSearchParams(loc.search);
    const kind = params.get("activity_kind"), rowId = params.get("activity_id");
    if (!kind || !rowId) { setActivityTargetMissing(false); activityFocusRef.current = ""; return; }
    if (!project || (!model && !["project_meta", "member"].includes(kind)) || stageFromHash(loc.hash)?.stage !== active) return;
    if (kind === "scope_item" && active === "takeoff") {
      if (!scopeOpen) { setScopeOpen(true); return; }
      if (model.scope_items.find((row) => row.id === rowId)?.excluded && !removedOpen) { setRemovedOpen(true); return; }
    }
    const token = `${id}|${loc.key}|${kind}|${rowId}`;
    if (activityFocusRef.current === token) return;
    // only the open tab: tabs visited earlier stay mounted but hidden
    const target = [...(pageRef.current?.querySelectorAll("[data-activity-id]") || [])].find((node) => node.dataset.activityKind === kind && node.dataset.activityId === rowId && !node.closest("[hidden]"));
    setActivityTargetMissing(!target && !["model_setting", "annotation_setting"].includes(kind));   // a setting has no row to find; its tab is the destination
    if (target) {
      activityFocusRef.current = token;
      for (let node = target; node && pageRef.current?.contains(node); node = node.parentElement) { if (node.tagName === "DETAILS") node.open = true; }
      target.scrollIntoView({ block: "center", behavior: scrollBehavior() });
      target.animate?.([{ outline: "3px solid var(--cobalt)" }, { outline: "3px solid transparent" }], { duration: 1800 });
    }
  }, [id, loc.key, loc.search, loc.hash, active, project, model, priced, scopeOpen, removedOpen]);
  const [showCorrection, setShowCorrection] = useState(false);
  const [correction, setCorrection] = useState({ field: "", was: "", should_be: "", note: "" });
  const [correctionSaved, setCorrectionSaved] = useState(false);
  const [estView, setEstView] = useState(null);   // null = auto (imported when no recipe lines yet)
  // Estimate tab: per-condition drop-downs. Collapsed by default — a job with a
  // dozen conditions used to dump every build-up open at once and the tab was one
  // endless scroll. One set drives BOTH the Bid box and Assembly detail, so a
  // condition opened in one is open in the other. Session-local; never saved.
  const [openConds, setOpenConds] = useState(() => new Set());
  const toggleCond = (sid, want) => setOpenConds((prev) => { const n = new Set(prev); if (want ?? !n.has(sid)) n.add(sid); else n.delete(sid); return n; });
  const [explodeBusy, setExplodeBusy] = useState(false);
  const [shareUrl, setShareUrl] = useState("");
  const [shareCopied, setShareCopied] = useState(false);
  const pollRef = useRef(null);
  const docRef = useRef(null);
  const docTypeRef = useRef('unknown');
  const [walkRec, setWalkRec] = useState(false);
  const [walkMsg, setWalkMsg] = useState("");
  const [aiSettings, setAiSettings] = useState({ parser: false, rfi: true, risk: true, scale_read: true, schedule_reader: false, parse_all_pages: true });
  const audioRef = useRef(null);
  const walkRecRef = useRef(null);   // { mr, chunks, stream }

  useEffect(() => {
    let live = true, polling = false;
    const poll = async () => {
      if (modelSyncRef.current?.online && modelSyncRef.current.mode!=="poll") return;
      if (polling || document.visibilityState !== "visible" || !modelRef.current || (writesRef.current&&!modelSyncRef.current)) return;
      polling = true;
      try {
        const sync=modelSyncRef.current;
        if(sync){
          const packet=await baseApi.getProjectChanges(id,sync.lastSeq);
          if(!live)return;
          if(packet?.type==='ops'){
            applyPushRef.current(packet.ops,packet);sync.hydrate(packet.seq_to,{resume:!sync.lastConflict});
          }else if(packet?.type==='resync'){
            const snapshot=await baseApi.getProjectState(id);
            if(live){reloadPushRef.current(snapshot);sync.hydrate(snapshot.seq,{resume:!sync.lastConflict});}
          }
          return;
        }
        const remote = await baseApi.getModelRev(id);
        if (!live) return;
        const action = () => refreshAction({ localRev: modelRevRef.current, remote, own: ownRevsRef.current,
          focused: focused(), busy: writesRef.current > 0 || !!conflictQueueRef.current.length,
          visible: document.visibilityState === "visible" });
        if (action() === "banner") setRemoteUpdate(remote);
        if (action() === "refresh") {
          const saved = await baseApi.getModel(id);
          if (!live) return;
          if (action() === "refresh") {
            if(modelSyncRef.current){const snapshot=await baseApi.getProjectState(id);if(live){reloadPushRef.current?.(snapshot);modelSyncRef.current?.setLive(snapshot.live);modelSyncRef.current?.hydrate(snapshot.seq);}}
            else {setModel(saved);setPriced(null);}
          }
          else if (action() === "banner") setRemoteUpdate(remote);
        }
      } catch { /* keep the last edit baseline when offline */ }
      finally { polling = false; }
    };
    const timer = setInterval(poll, 5000);
    document.addEventListener("visibilitychange", poll);
    return () => { live = false; clearInterval(timer); document.removeEventListener("visibilitychange", poll); };
  }, [id]); // eslint-disable-line react-hooks/exhaustive-deps

  const startPolling = useCallback(() => {
    clearInterval(pollRef.current);
    pollRef.current = setInterval(async () => {
      try {
        const st = await api.parseStatus(id);
        setJob(st);
        if (st.state === "done") {
          clearInterval(pollRef.current);
          setModel(await api.getModel(id));
          api.getProject(id).then(setProject).catch(() => {});
        } else if (st.state === "error") {
          clearInterval(pollRef.current);
        }
      } catch { /* keep polling */ }
    }, 3000);
  }, [api, id, setModel]);

  useEffect(() => {
    let live = true;
    api.getProject(id).then((p) => {
      if (!live) return;
      setProject(p);
      if(p.collaboration){
        baseApi.getProjectState(id).then(snapshot=>{
          if(!live)return;
          modelOrderRef.current=snapshot.order_keys||{};
          setProject({...p,...snapshot.project,collaboration:p.collaboration,has_model:!!snapshot.model});
          setModel(snapshot.model);setLiveSeq(snapshot.seq);setSyncSeed({...snapshot,projectId:id});
        }).catch(error=>setErr(error.message)).finally(()=>{if(live)setModelKnown(true);});
      }else if (p.has_model !== false) api.getModel(id).then((m) => { if (live) setModel(m); }).catch(() => {}).finally(() => { if (live) setModelKnown(true); });
      else setModelKnown(true);
    }).catch((e) => setErr(e.message));
    api.parseStatus(id).then((st) => { setJob(st); if (st.state === "running") startPolling(); }).catch(() => {});
    api.listVersions(id).then(setVersions).catch(() => {});
    return () => { live = false; clearInterval(pollRef.current); };
  }, [id, api, setModel, startPolling]);

  reloadPushRef.current=(snapshot)=>{
    modelOrderRef.current=snapshot.order_keys||{};
    setModel(snapshot.model);setProject(previous=>({...previous,...snapshot.project,collaboration:previous.collaboration,has_model:!!snapshot.model}));
    setLiveSeq(snapshot.seq);setPriced(null);
  };
  applyPushRef.current=(ops,packet)=>{
    const focusedRow=document.activeElement?.closest('[data-activity-kind][data-activity-id]');
    if(focusedRow&&ops.some(op=>op.op==='delete'&&op.kind===focusedRow.dataset.activityKind&&op.id===focusedRow.dataset.activityId))setErr(tx("This row was removed by another editor. Your edit could not be saved."));
    const kinds=new Set(['model_meta','model_setting','model_audit_decision',...Object.values(modelLists).map(([kind])=>kind),...Object.values(modelMaps).map(([kind])=>kind)]);
    if(ops.some(op=>kinds.has(op.kind))){
      const next=applyModelOps(modelRef.current,ops,modelOrderRef.current);
      setModel(next);setPriced(null);setProject(previous=>({...previous,has_model:!!next}));
      setFieldActors(previous=>changeActors(previous,ops));
    }
    if(ops.some(op=>op.kind==='project_meta'))setProject(previous=>applyProjectOps(previous,ops));
    if(ops.some(op=>op.kind==='member'))baseApi.getProject(id).then(project=>{if(projectIdRef.current===id)setProject(project);}).catch(()=>{});
    setLiveSeq(packet.seq_to);
  };
  useEffect(()=>{
    const uid=user?.user_id;
    if(!syncSeed?.collab||syncSeed.projectId!==id||!uid)return;
    let stopped=false;
    const handle=acquireProjectSync({projectId:id,userId:uid,initialSeq:syncSeed.seq,live:syncSeed.live,
      onResync:async()=>{
        const snapshot=await baseApi.getProjectState(id);
        if(stopped)return;
        reloadPushRef.current(snapshot);handle.sync.setLive(snapshot.live);return snapshot;
      },onError:error=>{if(!stopped)setErr(error.message||tx("Your project access changed. Reload before editing."));}});
    modelSyncRef.current=handle.sync;
    setProjectChannel(handle.sync);
    const off=handle.sync.subscribe('*',(ops,packet)=>{if(!stopped)applyPushRef.current(ops,packet);});
    const offStatus=handle.sync.subscribe('status',status=>{if(!stopped)setQueueStatus(status);});
    const offAck=handle.sync.subscribe('ack',async()=>{
      if(handle.sync.mode==='poll'){
        const snapshot=await baseApi.getProjectState(id);
        if(!stopped){reloadPushRef.current(snapshot);handle.sync.hydrate(snapshot.seq);}
      }
    });
    if(handle.sync.lastConflict?.error.detail?.error==='field_conflict'){
      const error=handle.sync.lastConflict.error;
      error.queuedOpId=handle.sync.lastConflict.item.ops[0].client_op_id;
      const pending={key:++conflictIdRef.current,error,conflicts:error.detail.conflicts,restored:handle.sync.lastConflict.item.ops[0],resolve:()=>{}};
      conflictQueueRef.current.push(pending);setModelConflict(pending);
    }
    if(handle.sync.lastSeq!==syncSeed.seq)handle.sync.hydrate(syncSeed.seq,{resume:!handle.sync.lastConflict});
    return()=>{stopped=true;off();offStatus();offAck();handle.release();modelSyncRef.current=null;setProjectChannel(null);};
  },[id,syncSeed?.collab,syncSeed?.projectId,syncSeed?.live,syncSeed?.seq,user?.user_id]);
  const projectPresence=useProjectPresence(modelSyncRef,syncSeed,user?.user_id,{page:shown?active:undefined,...(shown?presenceEditing:null)});
  useProjectVisit(id, !!project?.collaboration);   // "since you left": one visit per open, a heartbeat while visible

  // The in-app Assistant wrote to this project (saved its plans, started or finished the read): re-pull
  // what it changed so the page never shows a stale "no documents".
  useEffect(() => {
    let timer = 0;
    const onWrote = (e) => {
      if (e.detail?.projectId !== id) return;
      clearTimeout(timer);
      timer = setTimeout(() => {
        api.getProject(id).then((p) => {
          setProject(p);
          // re-price too: pricing only re-runs when `priced` is cleared (live 2026-11-06, Coffee Shop run B: approved
          // price/waste changes saved, the Estimate and bid total kept the old figure until a reload)
          if (p.has_model !== false) api.getModel(id).then((m) => { setModel(m); setPriced(null); }).catch(() => {});
        }).catch(() => {});
        api.parseStatus(id).then((st) => { setJob(st); if (st.state === "running") startPolling(); }).catch(() => {});
      }, 400);
    };
    window.addEventListener("otp:assistant-wrote", onWrote);
    return () => { clearTimeout(timer); window.removeEventListener("otp:assistant-wrote", onWrote); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);

  // Pre-run cost estimate while the guide hasn't been generated yet.
  useEffect(() => {
    const n = (project?.source_files || []).filter((s) => s.kind !== "attachment").length;
    if (!model && n > 0) api.parseEstimate(id).then(setEstimate).catch(() => setEstimate(null));
    else setEstimate(null);
  }, [id, project, model, api]);

  // The open stage is remembered for the canvas's "← Project" link and the project lists (lib/projectNav.js).
  useEffect(() => { if (active) rememberTab(id, active); }, [id, active]);
  // Stages already opened stay mounted (hidden), so switching back neither refetches nor flashes, and filters, drafts
  // and the open inspector survive; each stage also keeps its own scroll position.
  const [visited, setVisited] = useState({ id, tabs: [] });
  useEffect(() => {
    if (!active) return;
    setVisited((v) => (v.id === id ? (v.tabs.includes(active) ? v : { id, tabs: [...v.tabs, active] }) : { id, tabs: [active] }));
  }, [id, active]);
  const bodyRef = useRef(null);
  useEffect(() => { scrollMemo.current = {}; }, [id]);
  // older callers: pickTab("rfis") / pickTab("decisions", "decision-Q-1") — a stage or an old tab name
  const pickTab = useCallback((tab, anchor) => {
    const target = stageFromHash(`#${tab}`) || { stage: tab, section: "" };
    go(target.stage, anchor ? anchor.replace(/^decision-/, "q/") : target.section);
  }, [go]);
  useLayoutEffect(() => {
    const el = scroller(), body = bodyRef.current;
    if (!el || !body || !active || section) return;
    const saved = scrollMemo.current[active];
    if (saved != null) el.scrollTop = saved;
    else el.scrollTop = 0;   // a stage not seen before opens at the top, title block in view
  }, [active]); // eslint-disable-line react-hooks/exhaustive-deps
  useSectionReveal(pageRef, shown ? active : null, section, navTick);
  // The Estimate tab opens PRICED — the dollars are the point of the tab. The overlay is runtime-only and cheap, so fetch it on entry; the
  // "Price it" button stays as a manual refresh. One try per visit (the ref), so a
  // down pricing feed shows its error once instead of hammering the endpoint.
  const autoPriceRef = useRef(false);
  // ── canvas changes reach the estimate on a click, never on load (redesign v2, audit S2) ──
  // Opening Estimate or Bid used to send every changed canvas condition to scope by itself, so the estimate moved
  // under the estimator between two page loads (5 → 6 scope rows, 10 → 13 lines) and a receipt stayed pinned on every
  // tab. Now the page READS what changed on the canvas (lib/dirty.js, the same rule as the canvas's Send) and shows it
  // as a reviewable change △ on Takeoff and Estimate; "Bring them in" sends them, with a confirmation that says what
  // moves. Nothing changes the estimate on its own.
  const [canvasState, setCanvasState] = useState(null);   // { unsent: [{ id, tag }], pending: count, sheets: [ids] }
  const [autoSendErr, setAutoSendErr] = useState("");
  const [sending, setSending] = useState(false);
  const [priceError, setPriceError] = useState("");
  const showPricing = useCallback(async () => {
    setPricedBusy(true); setPriceError("");
    try { setPriced(await api.pricedEstimate(id)); autoPriceRef.current = false; }
    catch (e) { setPriceError(e.message); }
    finally { setPricedBusy(false); }
  }, [api, id]);
  // The workspace is priced as soon as there are lines (the title block's bid total and the readiness checks read it),
  // and re-priced whenever the numbers went stale — a typed quantity, rounding, a rule or attic stock nulls them
  // (audit #33). A failure is not retried for the same estimate: the Estimate shows it with Retry.
  useEffect(() => {
    if (priced || pricedBusy) return;
    if (!hasEstimateRows(model)) return;
    if (autoPriceRef.current === model) return;
    autoPriceRef.current = model;
    showPricing();
  }, [model, priced, pricedBusy, showPricing]);
  // what the canvas holds that the estimate does not: suggestions nobody kept, and conditions changed since they were sent
  const readCanvas = useCallback(async () => {
    try {
      const ann = await api.getAnnotations(id);
      const conds = ann?.conditions || [], shapes = ann?.shapes || [];
      const dirty = dirtyConditionIds(conds, shapes);
      const pending = pendingByCondition(ann, planIndex?.sheets || []);
      let waiting = 0; const sheets = new Set();
      for (const row of pending.values()) { waiting += row.count; for (const s of row.sheets) if (row.count) sheets.add(s.id); }
      // ... and conditions deleted on the canvas whose quantities the estimate still prices
      setCanvasState({ unsent: [...conds.filter((c) => dirty.has(c.id)).map((c) => ({ id: c.id, tag: c.finish_tag || c.name || "untitled" })),
        ...removedScopeItems(model, conds, priced?.canvas_orphans)],
        pending: waiting, sheets: [...sheets], conditions: conds.length });
    } catch { setCanvasState(null); }
  }, [api, id, planIndex?.sheets, model, priced?.canvas_orphans]);
  useEffect(() => { if (project) readCanvas(); }, [project?.id, model?.rev, readCanvas]); // eslint-disable-line react-hooks/exhaustive-deps

  // `force` (Scope's Bring in, drywall trade test 2026-11-21): an item drawn on the canvas whose quantity is not in the
  // estimate is brought in even when no condition reads unsent (its condition was sent under another item before).
  const sendUnsent = async (opts) => {
    const force = !!opts?.force, auto = !!opts?.auto;
    setAutoSendErr("");
    // Save safety (2026-09-27): a submitted / won / lost bid's estimate never moves — it keeps the numbers that went out
    // (lib/bidLock.js; the server refuses with 423 too).
    if (isBidLocked(project) !== false) { toast.info(tx("This bid went out, so its estimate stays as sent."), { key: "send-canvas" }); return; }
    const unsent = canvasState?.unsent || [];
    if (!unsent.length && !force) return;
    const tags = unsent.length ? unsent.map((c) => c.tag) : (opts?.tags || []);
    const gone = unsent.filter((c) => c.removed).map((c) => c.tag);   // deleted on the canvas: they leave the estimate (doors)
    if (!auto && !(await confirmDialog({ title: tx("Bring {{plural}} into the estimate?", { plural: plural(tags.length, "canvas change") }),
      body: tx("The quantities of {{slice2}}{{v1}} replace what the estimate carries for them now. Their lines are re-priced and go back to Needs review.{{v2}}", { slice2: tags.slice(0, 8).join(", "), v1: tags.length > 8 ? " " + tx("and {{v1}} more", { v1: tags.length - 8 }) : "", v2: gone.length ? " " + tx("{{gone2}} {{v1}} deleted on the canvas: {{v2}} quantities leave the estimate.", { gone2: gone.join(", "), v1: gone.length === 1 ? "was" : "were", v2: gone.length === 1 ? "its" : "their" }) : "" }),
      confirmLabel: tx("Bring them in") }))) return;
    setSending(true);
    try {
      const ann = await api.getAnnotations(id);
      const conds = ann?.conditions || [], shapes = ann?.shapes || [];
      const dirty = dirtyConditionIds(conds, shapes);
      // Hand the server the fingerprints so it stamps `committed_fp` itself — the canvas stamps its own client-side and
      // saves the whole document after, which from here would clobber a canvas session open on the same project.
      const fps = {};
      for (const c of conds) if (dirty.has(c.id)) fps[c.id] = conditionFingerprint(c, shapes);
      await api.commitCanvas(id, fps);
      setModel(await api.getModel(id));
      setPriced(null);                 // the dollars on screen were the old quantities
      autoPriceRef.current = false;
      // a condition deleted on the canvas left the estimate: said so, not "brought in" (lib/dirty.js sendToastText)
      toast.success(sendToastText(unsent, opts?.tags), { key: "send-canvas",
        ...(unsent.some((c) => !c.removed) || !unsent.length ? { action: { label: tx("Review them"), onClick: () => go("estimate", "unreviewed") } } : {}) });
      readCanvas();
    } catch (e) {
      if (isLockedError(e)) return;
      setAutoSendErr(e.message);
    } finally { setSending(false); }
  };

  // the Estimate never prices quantities the canvas has since changed: opening it brings them in first
  const flushRef = useRef("");
  useEffect(() => {
    // only while the Estimate is on screen: while the canvas has the screen it sends its own work (lib/autosend.js)
    const key = estimateFlushKey({ stage: shown ? active : "", unsent: canvasState?.unsent || [], locked: isBidLocked(project) !== false, sending, last: flushRef.current });
    if (!key) return;
    flushRef.current = key;
    sendUnsent({ auto: true });
  }, [active, shown, canvasState, sending, project?.status]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (project) setGcEmail(project.gc_email || ""); }, [project]);
  useEffect(() => { api.getAiSettings(id).then(setAiSettings).catch(() => {}); }, [id, api]);

  async function exportVersion() {
    setExporting(true); setErr("");
    try {
      await api.exportVersion(id);
      setVersions(await api.listVersions(id));
      api.getProject(id).then(setProject).catch(() => {});
    } catch (e) { setErr(e.message); }
    setExporting(false);
  }
  // Every client-facing export goes through the in-app readiness panel (components/ReadinessPanel.jsx, audit #38):
  // a loading state, each open item linked to its fix, and the same server rules (backend/bid_gate.py) for the
  // proposal, bid sheet, estimate spreadsheet, bid summary and accounting files. It replaced a native window.confirm
  // that listed six stale lines for the proposal alone. With a blocker open, only an Internal draft is offered.
  // exportWithReadiness(document, run({ internal }) → { name, document }, { htmlFallback }) — the Outputs area, the
  // Estimate tab's Export proposal and the Bid tab all call it.
  const [readinessRequest, setReadinessRequest] = useState(null);
  const exportWithReadiness = useCallback((document, run, extra = {}) => {
    setReadinessRequest({ document, run, ...extra });
  }, []);
  useEffect(() => {
    setPrBusy(readinessRequest?.document === "proposal");
    setBsBusy(readinessRequest?.document === "bid_sheet");
  }, [readinessRequest]);
  function downloadBidSheet() {
    exportWithReadiness("bid_sheet", ({ internal }) => api.exportBidSheet(id, internal ? { prefix: "INTERNAL DRAFT - " } : {}));
  }
  function downloadProposal({ directWhenReady = false } = {}) {
    // No PDF renderer on the host → the panel says so and offers the printable HTML (never a raw error page).
    exportWithReadiness("proposal", ({ internal, open }) => api.exportProposal(id, "pdf", { draft: internal, open }),
      { directWhenReady, htmlFallback: ({ internal, open } = {}) => api.exportProposalHtml(id, { draft: internal, open }) });
  }
  async function downloadConditionReport() {
    setCrBusy(true); setErr("");
    try { await api.exportConditionReport(id); }
    catch (e) { setErr(tx("Condition report failed — {{message}}", { message: e.message })); }
    setCrBusy(false);
  }
  async function shareReport() {
    setErr("");
    try {
      const r = await api.shareLink(id);
      const url = window.location.origin + r.path;
      setShareUrl(url);
      try { await navigator.clipboard.writeText(url); setShareCopied(true); setTimeout(() => setShareCopied(false), 2000); } catch { /* clipboard blocked */ }
    } catch (e) { setErr(e.message); }
  }
  // ONE status setter (audit #39): the header Status select, Audit's Mark as won and the Send step's "Mark the bid
  // submitted" all come here, and the page reflects the new status (and the bid lock) at once. Won goes through
  // the award (asks the awarded total, freezes the bid) — the same path the client's online acceptance takes.
  async function markWon() {
    // Won only follows a bid that went out (redesign v2: the old Status select let "Won" be picked with nothing sent).
    if (!["submitted", "lost"].includes(project?.status)) {
      toast.warn(tx("Record the bid as sent first: a win follows a bid that went out."), { key: "bid-status", action: { label: tx("Open Send"), onClick: () => go("proposal", "send") } });
      return false;
    }
    const raw = await promptDialog({ title: tx("Mark this bid won"), label: tx("Awarded contract total, from the signed contract or LOI"),
      body: tx("Leave it blank to record the win now and add the amount later. The bid is frozen as awarded."), placeholder: "e.g. 48,250", confirmLabel: tx("Mark won"),
      validate: awardProblem, inputMode: "decimal" });
    if (raw === null) return false; // cancelled: not marked won
    const { value: award, error } = parseAward(raw);
    if (error) return false;   // the dialog refused it already
    setMarking(true); setErr("");
    try {
      await api.acceptBid(id, award);
      setProject(await api.getProject(id));
      toast.success(tx("Marked won. The bid is frozen as awarded."), { key: "bid-status" });
      return true;
    } catch (e) { setErr(e.message); return false; }
    finally { setMarking(false); }
  }
  async function markLost() {
    const reason = await promptDialog({ title: tx("Mark this bid lost"), label: tx("Why (price, scope, schedule, went to another sub…)"),
      body: tx("Kept with the project so the bid board can show why bids are lost."), placeholder: tx("e.g. Price — 6% over the low bid"), confirmLabel: tx("Mark lost"),
      validate: lostReasonProblem });
    if (reason === null) return false;
    setMarking(true); setErr("");
    try {
      setProject(await api.setProjectStatus(id, "lost", { reason: reason.trim() }));
      toast.info(tx("Marked lost."), { key: "bid-status", action: { label: tx("Undo"), onClick: () => api.setProjectStatus(id, project.status).then(setProject).catch((e) => setErr(e.message)) } });
      return true;
    } catch (e) { setErr(e.message); return false; }
    finally { setMarking(false); }
  }
  async function setBidStatus(s) {
    if (s === "won") return markWon();
    if (s === "lost") return markLost();
    const next = await api.setProjectStatus(id, s);   // throws: the caller shows its own error
    setProject(next);
    return true;
  }
  // "I sent it": goes through the readiness gate (POST /mark-submitted). Returns the refusal detail so the caller can
  // show the open items, or the saved project.
  async function markSubmitted(body = {}) {
    const next = await api.markSubmitted(id, body);
    setProject(next);
    api.listVersions(id).then(setVersions).catch(() => {});
    return next;
  }
  async function changeBidDate(v) {
    try { await api.setBidDate(id, v); setProject((p) => ({ ...p, bid_due_date: v })); }
    catch (e) { setErr(e.message); }
  }
  const [readPicker, setReadPicker] = useState(false);
  async function generate(confirm = false, sheets = null) {
    if (!sheets) { setReadPicker(true); return; }
    setErr("");
    try { const st = await api.parseProject(id, confirm, "extract", sheets); setJob(st); startPolling(); }
    catch (e) {
      if (e.status === 409 && e.detail?.needs_enable) { setErr(e.detail.message); return; }   // Parser toggled off
      // the company's model reads text only: say so with the model picker, as a stopped read does (DocsTab), no Try again
      if (e.status === 409 && e.detail?.code === "needs_image_model") { setJob({ state: "error", code: e.detail.code, message: e.detail.message, fix_path: e.detail.fix_path, retry: false }); return; }
      if (e.status === 409 && e.detail?.needs_confirm) {
        if (await confirmDialog({ title: tx("Read these pages with AI?"), body: e.detail.message, confirmLabel: tx("Read anyway") })) return generate(true, sheets);
        return;   // user declined the large parse
      }
      setErr(e.message);
    }
  }
  async function setAiToggle(key, val) {
    try { setAiSettings(await api.setAiSettings(id, { [key]: val })); }
    catch (e) { setErr(e.message); }
  }
  async function setSubstrate(value) {
    setErr("");
    try {
      const m = await api.updateGeneral(id, { substrate_type: value });
      setModel(m);
      const st = await api.reassess(id); setJob(st); startPolling();
    } catch (e) { setErr(e.message); }
  }
  async function editScope(scopeId, fields) {
    try {
      setModel(await api.edit(id, "scope_item", { id: scopeId, fields }));
      // excluding a scope / reassigning its type re-runs the takeoff → stale pricing
      if ("excluded" in fields || "flooring_type" in fields || "status" in fields) setPriced(null);
    } catch (e) { setErr(e.message); }
  }
  async function setContainerRounding(mode) {   // the Estimate tab's containers switch
    try {
      setModel(await api.setContainerRounding(id, mode)); setPriced(null);
      // the record now carries the switch + the snapshot banked before it (container_rounding_changes)
      api.getProject(id).then(setProject).catch(() => {});
    } catch (e) { estimateFailed(e, () => setContainerRounding(mode)); }
  }
  async function setEstimatingRule(rule, mode) {   // the Estimate tab's rules switch — one rule, on purpose
    try {
      const r = await api.setEstimatingRule(id, rule, mode);
      setEstRules(r.rules);
      if (r.model) setModel(r.model);
      setPriced(null);
    } catch (e) { estimateFailed(e, () => setEstimatingRule(rule, mode)); }
  }
  async function setAtticStock(body) {
    try { setModel(await api.setAtticStock(id, body)); setPriced(null); } catch (e) { estimateFailed(e, () => setAtticStock(body)); }
  }

  async function setScopeMeasure(scopeId, fields) {
    try {
      let next;
      try { next = await api.setScopeMeasure(id, scopeId, fields, false); }
      catch (e) {
        if (e?.status !== 423 || e?.detail?.code !== "bid_locked") throw e;
        next = (await confirmDialog({ title: tx("Change a sent bid's working estimate?"), body: LOCKED_PROMPT, confirmLabel: tx("Change it") })) ? await api.setScopeMeasure(id, scopeId, fields, true) : null;
      }
      if (next) { setModel(next); setPriced(null); }
    } catch (e) { estimateFailed(e, () => setScopeMeasure(scopeId, fields)); }
  }
  // Duplicate scope items — two rows naming ONE finish (`WT-1` and `wt-1`), left
  // behind by the old exact-string commit. Send to Scope can't create these any
  // more; this cleans up the ones a project already carries. Re-checked whenever
  // the model changes, so a merge immediately reflects.
  const [dupGroups, setDupGroups] = useState([]);
  const [merging, setMerging] = useState("");
  useEffect(() => {
    if (!model) return;
    api.scopeDuplicates(id).then((r) => setDupGroups(r.groups || [])).catch(() => setDupGroups([]));
  }, [id, model, api]);
  async function mergeScopeDupes(g) {
    setMerging(g.key);
    try {
      await api.mergeScope(id, g.keep_id, g.items.filter((x) => !x.keep).map((x) => x.id));
      setModel(await api.getModel(id));
      setPriced(null);   // quantities moved — any priced snapshot is stale
    } catch (e) { setErr(e.message); } finally { setMerging(""); }
  }
  // Project materials (the supporting materials chosen for this bid). They live on
  // project.json, so we keep the local `project` state in sync rather than refetch.
  async function addProjectMaterial(material) {
    const r = await api.addMaterial(id, material);   // throws → MaterialPicker shows it
    setProject((p) => ({ ...p, materials: [...(p.materials || []), r] }));
    return r;
  }
  async function updateProjectMaterial(matId, fields) {
    try {
      const m = await api.editMaterial(id, matId, fields);
      setProject((p) => ({ ...p, materials: (p.materials || []).map((x) => (x.id === matId ? m : x)) }));
    } catch (e) { setErr(e.message); }
  }
  async function removeProjectMaterial(matId) {
    try {
      const r = await api.deleteMaterial(id, matId);
      setProject((p) => ({ ...p, materials: r.materials || [] }));
    } catch (e) { setErr(e.message); }
  }
  async function saveMaterialToLibrary(m) {
    try { await api.saveToLibrary(m); setErr(""); setTplMsg(tx("Saved {{name}} to your library.", { name: m.name })); }
    catch (e) { setErr(e.message); }
  }
  // Project playbooks — opt-in save of this job's conditions + materials; reuse later.
  // (Terminology: a PLAY is one condition; a PLAYBOOK is a saved set. The
  //  backend keeps its /project-templates routes — rename here is the shipped language.)
  async function loadTemplates() {
    try { const r = await api.projectTemplates(); setTemplates(r.templates || []); } catch { /* none yet */ }
  }
  async function saveAsTemplate() {
    try {
      const r = await api.saveTemplate(id, tplName || project.name);
      setTplName(""); setTplMsg(tx("Saved “{{name}}” · {{conditions}} conditions · {{materials}} materials", { name: r.name, conditions: r.conditions, materials: r.materials }));
      loadTemplates();
    } catch (e) { setErr(e.message); }
  }
  async function applyTemplate(tid) {
    try {
      const r = await api.applyTemplate(id, tid);
      setProject(await api.getProject(id));
      if (r.added_conditions) setModel(await api.getModel(id));
      setTplMsg(tx("Pulled in {{added_materials}} materials · {{added_conditions}} conditions", { added_materials: r.added_materials, added_conditions: r.added_conditions }));
    } catch (e) { setErr(e.message); }
  }
  async function deleteTemplate(tid) {
    try { await api.deleteTemplate(tid); loadTemplates(); } catch (e) { setErr(e.message); }
  }
  async function buildEstimate() {
    setExplodeBusy(true);
    try { await api.buildEstimate(id); setModel(await api.getModel(id)); setPriced(null); setEstView("spline"); }
    catch (e) { setErr(e.message); }
    finally { setExplodeBusy(false); }
  }
  async function toggleWalkCheck(sid, idx) {
    const cur = { ...((model.walkthrough?.[sid]?.checks) || {}) };
    cur[idx] = !cur[idx];
    try { setModel(await api.edit(id, "walkthrough", { id: sid, fields: { checks: cur } })); } catch (e) { setErr(e.message); }
  }
  async function saveWalkNotes(sid, text) {
    if ((model.walkthrough?.[sid]?.notes || "") === text) return;
    try { setModel(await api.edit(id, "walkthrough", { id: sid, fields: { notes: text } })); } catch (e) { setErr(e.message); }
  }
  async function editRfi(rfiId, fields) {
    try { setModel(await api.edit(id, "rfi", { id: rfiId, fields })); } catch (e) { setErr(e.message); }
  }
  async function changeRfiStatus(rfiId, status) {
    setErr("");
    try {
      // 'resolved' lifts the guardrail + re-runs the takeoff server-side, so quantities
      // reappear; open/partial are plain status edits. Either way refresh pricing.
      if (status === "resolved") setModel(await api.resolveRfi(id, rfiId, { status }));
      else setModel(await api.edit(id, "rfi", { id: rfiId, fields: { status } }));
      setPriced(null);
    } catch (e) { setErr(e.message); }
  }
  async function removeRfi(rfiId) {
    if (!(await confirmDialog({ title: tx("Remove this RFI?"), body: tx("Any quantities it was holding back are restored to the estimate."), confirmLabel: tx("Remove RFI"), tone: "danger" }))) return;
    setErr("");
    try { setModel(await api.deleteRfi(id, rfiId)); setPriced(null); } catch (e) { setErr(e.message); }
  }
  // The RFI as a printable document through the project's RFI template. No headless
  // Chrome on the host → the endpoint 503s; open the HTML so the browser can print it.
  async function downloadRfiDoc(rfiId) {
    setErr("");
    try { await (rfiId ? api.exportRfiDocument(id, rfiId) : api.exportRfiPackageDocument(id)); }
    catch (e) {
      const url = rfiId ? `/api/projects/${id}/rfi/${rfiId}/document?format=html` : `/api/projects/${id}/rfi-package/document?format=html`;
      if (/503|headless|format=html/i.test(e.message)) window.open(url, "_blank");
      else setErr(tx("RFI document failed — {{message}}", { message: e.message }));
    }
  }
  // Email to GC opens an editable draft (RfiEmailDialog) the server sends — a mailto: link did nothing at all for
  // estimators whose mail is a browser tab (live 2026-10-19).
  async function sendRfiPackage() {
    setErr("");
    try {
      const eml = await api.rfiPackage(id);
      setRfiDraft({ ...eml, rfiId: null, title: tx("Email open RFIs to the GC") });
    } catch (e) { setErr(e.message); }
  }
  // Costs no measure implies — supervision, a deployment, the job that is simply a
  // pain to work. Typed, decision-logged like every other
  // estimator judgement, and re-priced live the way the rate dials are.
  // A failed estimate write says so where the person is looking, with Retry; the toast clears once a write succeeds.
  function estimateFailed(e, retry) {
    if (isLockedError(e)) { setErr(e.message); return; }
    toast.error(tx("Not saved: {{message}}", { message: e.message }), { key: "estimate-write", action: { label: tx("Retry"), onClick: () => { clearToast("estimate-write"); retry(); } } });
  }
  async function commitAddon(addonId, fields, { mint = false } = {}) {
    try {
      setModel(await api.edit(id, mint ? "addon_add" : "addon_update", { id: addonId, fields }));
      // a line added in the grid is priced at once, even the first one on an empty estimate
      setPriced(await api.pricedEstimate(id));
    } catch (e) { estimateFailed(e, () => commitAddon(addonId, fields, { mint })); }
  }
  async function deleteAddon(addonId) {
    try {
      setModel(await api.edit(id, "addon_delete", { id: addonId, fields: {} }));
      if (priced) setPriced(await api.pricedEstimate(id));
    } catch (e) { estimateFailed(e, () => deleteAddon(addonId)); }
  }
  // GC bid alternates — priced separately, never in the base bid. The label is the GC's own numbering; the
  // server mints the id, and every member (add-on, build-up row, condition, shape)
  // points at that id, so renaming a label never orphans anything.
  async function addAlternate() {
    const n = (model.alternates || []).length + 1;
    try {
      await api.upsertAlternate(id, { label: `ALT ${n}`, kind: "add", description: "" });
      setModel(await api.getModel(id));
      if (priced) setPriced(await api.pricedEstimate(id));
    } catch (e) { setErr(e.message); }
  }
  async function commitAlternate(altId, fields) {
    try {
      setModel(await api.edit(id, "alternate_update", { id: altId, fields }));
      if (priced) setPriced(await api.pricedEstimate(id));
    } catch (e) { estimateFailed(e, () => commitAlternate(altId, fields)); }
  }
  async function deleteAlternate(alt) {
    if (!(await confirmDialog({ title: tx("Remove {{v1}} from the alternates list?", { v1: alt.label || alt.id }), body: tx("Anything still assigned to it stays out of the base bid and shows as an unlisted alternate until you reassign it."), confirmLabel: tx("Remove alternate"), tone: "danger" }))) return;
    try {
      setModel(await api.edit(id, "alternate_delete", { id: alt.id, fields: {} }));
      if (priced) setPriced(await api.pricedEstimate(id));
    } catch (e) { estimateFailed(e, () => deleteAlternate(alt)); }
  }
  async function commitV2Rates(fields) {
    try { setModel(await api.edit(id, "markup", { fields })); if (priced) setPriced(await api.pricedEstimate(id)); }
    catch (e) { estimateFailed(e, () => commitV2Rates(fields)); }
  }
  async function commitRates(fields) {  // labor/material margin + tax/freight dials
    try {
      setModel(await api.edit(id, "margin", { fields }));
      if (priced) setPriced(await api.pricedEstimate(id));
    } catch (e) { estimateFailed(e, () => commitRates(fields)); }
  }
  async function commitFinishPrice(label, price) {  // manual finish material price from a rep's email quote
    try {
      setModel(await api.edit(id, "finish_price", { fields: { label, price } }));
      if (priced) setPriced(await api.pricedEstimate(id));
    } catch (e) { estimateFailed(e, () => commitFinishPrice(label, price)); }
  }
  async function commitPricing(target, fields) {  // installed_price {label, price} | pricing_method {value}
    try {
      setModel(await api.edit(id, target, { fields }));
      if (priced) setPriced(await api.pricedEstimate(id));
    } catch (e) { estimateFailed(e, () => commitPricing(target, fields)); }
  }
  async function commitProductivity(label, value) {  // per-install-type work/guy/day → scheduling only
    try { setSettings(await api.saveSettings({ productivity_by_type: { [label]: value } })); }
    catch (e) { setErr(e.message); }
  }
  async function commitLaborOverride(label, rate) {  // per-project labor rate override
    try {
      setModel(await api.edit(id, "labor_override", { fields: { label, rate } }));
      if (priced) setPriced(await api.pricedEstimate(id));
    } catch (e) { estimateFailed(e, () => commitLaborOverride(label, rate)); }
  }
  async function commitLaborOnly(val) {  // install-only bid — owner furnishes all material
    try {
      setModel(await api.edit(id, "labor_only", { fields: { value: val } }));
      if (priced) setPriced(await api.pricedEstimate(id));
    } catch (e) { estimateFailed(e, () => commitLaborOnly(val)); }
  }
  async function commitTravel(fields) {  // per-job travel inputs — carried at cost
    try {
      setModel(await api.edit(id, "travel", { fields }));
      if (priced) setPriced(await api.pricedEstimate(id));
    } catch (e) { estimateFailed(e, () => commitTravel(fields)); }
  }
  // Company assumptions load once; editing them re-prices (they drive travel cost).
  useEffect(() => { api.getSettings().then(setSettings).catch(() => setSettings(null)); }, [api]);
  async function commitSettings(fields) {  // company-wide bid assumptions
    try {
      const saved = await api.saveSettings(fields);
      setSettings(saved);
      if ("company_name" in fields) companyNameChanged(saved?.company_name);   // the sidebar chip follows
      if (priced) setPriced(await api.pricedEstimate(id));
    } catch (e) { setErr(e.message); }
  }
  async function saveAddress(address) {  // job-site address on the project record
    try { setProject(await api.setAddress(id, address).then(() => api.getProject(id))); }
    catch (e) { setErr(e.message); }
  }
  async function getDistance() {  // Google driving distance base → job (falls back to manual)
    setDistBusy(true); setDistMsg("");
    try {
      const r = await api.travelDistance(id);
      if (r.ok) { setModel(await api.getModel(id)); if (priced) setPriced(await api.pricedEstimate(id)); setDistMsg(`${r.miles} mi one-way`); }
      else setDistMsg(r.reason === "no_key" ? tx("Distance lookup isn't set up yet — enter miles manually below.") : r.reason === "missing_address" ? tx("Add a job address and a company home base first.") : tx("Lookup failed: {{reason}}", { reason: r.reason }));
    } catch (e) { setErr(e.message); }
    finally { setDistBusy(false); }
  }
  async function saveNotes(text) {
    try { setModel(await api.edit(id, "notes", { fields: { notes: text } })); } catch (e) { setErr(e.message); }
  }
  // Bid-document header fields (architect / building owner / plan date / expiration /
  // warranty / addenda) — partial update on the project RECORD, so they survive reparse.
  // true when saved: the Bid tab shows "Saved" beside the field. `throws`: the refusal goes back to the caller, which says
  // why beside its field (W10 h: an invalid GC email read "Not saved" with no reason; the page's own error was behind the drawer)
  async function saveProjectInfo(fields, { throws = false } = {}) {
    try { await api.setProjectInfo(id, fields); setProject((p) => (p ? { ...p, ...fields } : p)); return true; }
    catch (e) { if (throws) throw e; setErr(e.message); return false; }
  }
  async function fillProjectInfo() {  // from the cover sheet and title blocks; only empty fields, typed values win
    try {
      const out = await api.fillProjectInfoFromPlans(id);
      setProject((p) => (p ? { ...p, ...out.current } : p));
      return out;
    } catch (e) { setErr(e.message); return null; }
  }
  // inclusions/exclusions editors — one line per proposal item; whole-list decision
  async function saveList(target, text) {
    const lines = text.split("\n").map((s) => s.trim()).filter(Boolean);
    try {
      setModel(await api.edit(id, target, { fields: { [target]: lines } }));
      return true;
    } catch (e) { setErr(e.message); return false; }
  }
  async function saveSuggestions(text) {
    try {
      setModel(await api.edit(id, "suggestions", { fields: { suggestions: text } }));
      setSuggestSaved(true); setTimeout(() => setSuggestSaved(false), 2500);
    } catch (e) { setErr(e.message); }
  }
  async function submitCorrection() {
    if (!correction.field.trim() && !correction.note.trim()) { setErr(tx("Add at least a field or a note for the correction.")); return; }
    try {
      await api.trainingCorrection(id, correction);
      setCorrection({ field: "", was: "", should_be: "", note: "" });
      setShowCorrection(false);
      setCorrectionSaved(true); setTimeout(() => setCorrectionSaved(false), 2500);
    } catch (e) { setErr(e.message); }
  }
  async function buildRfq() {
    // a Rebuild re-derives from the takeoff; drop the local text buffer so the fresh
    // draft is what shows, not the keystrokes that were sitting on top of the old one
    if (Object.keys(rfqBuffer.pending).length && !await patchRfq({})) return;
    try { setModel(await api.buildRfq(id)); setRfqDraft({}); } catch (e) { setErr(e.message); }
  }
  // The estimator's edit to the RFQ. Routing changes (move a line to another vendor,
  // drop it) go straight through — they're one click and the rebuild is what shows the
  // result. Typed text is buffered locally and saved on a debounce: patching per
  // keystroke round-trips the whole model back and steals the caret mid-word.
  async function patchRfq(patch, { debounce = false } = {}) {
    // One timer serves all vendor fields. Keep every pending field, rather
    // than letting typing in the next box cancel the preceding box's save.
    for (const [field, values] of Object.entries(patch)) {
      rfqBuffer.pending[field] = { ...rfqBuffer.pending[field], ...values };
    }
    clearTimeout(rfqBuffer.timer);
    if (debounce) {
      rfqBuffer.timer = setTimeout(() => patchRfq({}), 700);
      return;
    }
    // Keep one request in flight so a slow older request cannot conflict
    // with this tab’s own newer edit under the server’s revision guard.
    if (rfqBuffer.flight) {
      if (!await rfqBuffer.flight) return false;
      return patchRfq({});
    }
    const pending = Object.fromEntries(Object.entries(rfqBuffer.pending).map(([field, values]) => [field, { ...values }]));
    if (!Object.keys(pending).length) return true;
    if (currentRfqBuffer.current === rfqBuffer) { setRfqBusy(true); setErr(""); }
    const flight = (async () => {
      try {
        const saved = await api.patchRfq(id, pending);
        if (currentRfqBuffer.current === rfqBuffer) setModel(saved);
        // A newer keystroke arriving during this request still needs saving.
        for (const [field, values] of Object.entries(pending)) {
          for (const [key, value] of Object.entries(values)) {
            if (rfqBuffer.pending[field]?.[key] === value) delete rfqBuffer.pending[field][key];
          }
          if (!Object.keys(rfqBuffer.pending[field] || {}).length) delete rfqBuffer.pending[field];
        }
        return true;
      }
      catch (e) { if (currentRfqBuffer.current === rfqBuffer) setErr(e.message); return false; }
      finally { if (currentRfqBuffer.current === rfqBuffer) setRfqBusy(false); }
    })();
    rfqBuffer.flight = flight;
    try { return await flight; }
    finally { if (rfqBuffer.flight === flight) rfqBuffer.flight = null; }
  }
  // vendor_key -> { subject, body, email } typed but not yet saved
  function rfqEdit(vendorKey, field, value, patchField) {
    setRfqDraft((d) => ({ ...d, [vendorKey]: { ...(d[vendorKey] || {}), [field]: value } }));
    patchRfq({ [patchField]: { [vendorKey]: value } }, { debounce: true });
  }
  // The email box. Picking one of the vendor's known contacts also greets them by name —
  // one patch keeps the selected contact and greeting together.
  function rfqEditEmail(d, value) {
    const hit = (d.vendor_contacts || []).find((c) => c.email.toLowerCase() === value.trim().toLowerCase());
    const acct = !!d.account_email && d.account_email.toLowerCase() === value.trim().toLowerCase();
    if (!hit && !acct) return rfqEdit(d.vendor_key, "email", value, "email_overrides");
    // back to the account rep = back to the generated name
    const name = hit ? hit.name : null;
    setRfqDraft((x) => ({ ...x, [d.vendor_key]: { ...(x[d.vendor_key] || {}), email: value, name: name ?? d.generated_name } }));
    patchRfq({ email_overrides: { [d.vendor_key]: value }, name_overrides: { [d.vendor_key]: name } }, { debounce: true });
  }
  async function generateSiteWalk() {
    try { setModel(await api.siteWalk(id)); } catch (e) { setErr(e.message); }
  }
  // Send a site-walk recording (live mic, or an uploaded DJI Mic 3 file) to the project.
  // The host transcribes locally and folds findings into the estimate; reuse parse polling.
  async function ingestWalkAudio(file) {
    setErr(""); setWalkMsg(tx("Uploading & transcribing on the host…"));
    try {
      const st = await api.ingestAudio(id, file);
      setJob(st); startPolling();
    } catch (e) { setErr(e.message); setWalkMsg(""); }
  }
  function uploadWalkFile(fileList) {
    const f = Array.from(fileList || []).find((x) => /^audio\//.test(x.type) || /\.(wav|m4a|mp3|aac|webm|mov)$/i.test(x.name));
    if (f) ingestWalkAudio(f);
  }
  async function recordWalk() {
    if (walkRec) { walkRecRef.current?.mr.stop(); return; }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const mr = new MediaRecorder(stream);
      const chunks = [];
      walkRecRef.current = { mr, chunks, stream };
      mr.ondataavailable = (e) => { if (e.data.size) chunks.push(e.data); };
      mr.onstop = () => {
        stream.getTracks().forEach((t) => t.stop());
        setWalkRec(false);
        const blob = new Blob(chunks, { type: mr.mimeType || "audio/webm" });
        if (blob.size) ingestWalkAudio(new File([blob], `walk-${Date.now()}.webm`, { type: blob.type }));
      };
      mr.start(); setWalkRec(true); setWalkMsg("");
    } catch { setErr(tx("Microphone unavailable — check browser permissions.")); }
  }
  async function saveGcContact() {
    try { const r = await api.setGcContact(id, { gc_email: gcEmail }); setProject((p) => ({ ...p, gc_email: r.gc_email })); }
    catch (e) { setErr(e.message); }
  }
  async function submitNewRfi() {
    if (!newRfi.title.trim()) { setErr(tx("RFI needs a question/title.")); return; }
    // One robust RFI template — compose the structured plan citation (sheet · detail ·
    // plan coordinate · spec section) into the single reference the GC sees.
    const reference = [
      newRfi.sheet && `Sheet ${newRfi.sheet}`,
      newRfi.detail && `Detail ${newRfi.detail}`,
      newRfi.coordinate && `Grid/coord ${newRfi.coordinate}`,
      newRfi.spec && `Spec ${newRfi.spec}`,
    ].filter(Boolean).join(" · ");
    try {
      setModel(await api.createRfi(id, { title: newRfi.title, rationale: newRfi.rationale, priority: newRfi.priority, reference }));
      setNewRfi({ title: "", rationale: "", priority: "high", sheet: "", detail: "", coordinate: "", spec: "" });
      setShowNewRfi(false);
    } catch (e) { setErr(e.message); }
  }
  async function sendRfi(rfiId) {
    setErr("");
    try {
      const eml = await api.rfiEmail(id, rfiId);
      setRfiDraft({ ...eml, rfiId, title: tx("Email {{v1}} to the GC", { v1: eml.number || "RFI" }) });
    } catch (e) { setErr(e.message); }
  }
  // "Send as RFI" on a Decision: the person makes the RFI draft from it, then the RFI email opens on the RFIs tab
  // (a draft in their own mailbox by default). Nothing becomes an RFI on its own (2026-10-21). Returns the
  // Decisions payload so the panel shows the link.
  async function sendQuestionAsRfi(q) {
    const r = await api.sendQuestionAsRfi(id, q.id);
    setModel(await api.getModel(id));
    pickTab("rfis");
    await sendRfi(r.rfi_id);
    return r;
  }
  async function uploadMore(fileList, documentType = 'unknown') {
    const picked = Array.from(fileList || []);   // any file type — PDFs are parsed; others are stored for reference
    if (docRef.current) docRef.current.value = "";
    if (!picked.length) { setErr(tx("Choose at least one file.")); return; }
    setUploading(true); setErr(""); setUploadMsg("");
    let notice = "";   // CO-1: a plan-revision upload leaves a PERSISTENT notice, not a transient progress line
    try {
      const r = await api.uploadDocuments(id, picked, (p) => setUploadMsg(
        // pct/MB matter: a big planset can be minutes on the wire, and a bare
        // "Uploading…" gives the estimator no way to tell moving from hung.
        tx("Uploading {{file}}{{v1}}{{v2}}{{v3}}", { file: p.file, v1: p.fileCount > 1 ? ` (${p.fileIndex + 1}/${p.fileCount})` : "", v2: p.chunks > 1 ? " " + tx("— part {{chunk}}/{{chunks}}", { chunk: p.chunk, chunks: p.chunks }) : "", v3: p.pct >= 100 ? " " + tx("— sent, storing the sheets…") : ` — ${p.pct}% of ${(p.total / 1048576).toFixed(1)}MB…` })
      ), documentType);
      if (r?.from_sample && r.project_id) {
        // plans dropped on the sample project start a project of their own (api.uploadDocuments): open it
        setUploading(false);
        setUploadMsg(tx("Your plans are in a new project of their own; the sample keeps its set."));
        nav(`/projects/${encodeURIComponent(r.project_id)}`);
        return;
      }
      setProject(await api.getProject(id));
      const revised = r?.revised || [];
      const marked = revised.filter((v) => v.marked);
      const line = (v) => tx("{{revises}} → {{name}} (rev {{rev}})", { revises: v.revises, name: v.name, rev: v.rev });
      if (marked.length) {
        notice = `Sheet changed under your markups: ${marked.map(line).join(", ")} — the earlier sheet is kept; your takeoff still references it. Re-check the affected takeoff on the canvas.`;
      } else if (revised.length) {
        notice = `${documentType === 'specification' ? 'Specification' : 'Plan'} revision stored: ${revised.map(line).join(", ")} — the earlier source is kept; review changed requirements.`;
      }
      // a file the server named and did not store says why (a DWG: export DXF or PDF)
      const skipped = r?.skipped || [];
      if (skipped.length) notice = [notice, ...skipped.map((k) => tx("Not stored: {{name}} — {{reason}}.", { name: k.name, reason: refusalKind(k) === "other" ? k.reason : refusalWords(k) }))].filter(Boolean).join(" ");
      if (documentType === 'specification') notice += ' Specifications saved. Local indexing is queued; check each source in the Specification library.';
      const split = splitSummary(r?.source_files, picked.map((f) => f.name));
      if (split) notice = [notice, split, "Each part is being read by its own reader."].filter(Boolean).join(" ");
    } catch (e) { setErr(e.message); }
    setUploading(false); setUploadMsg(notice);
  }
  async function uploadTakeoffPlans(fileList) {
    const picked = Array.from(fileList || []).filter((f) => /\.pdf$/i.test(f.name));
    if (!picked.length) { setErr(tx("Marked-up plans must be PDFs.")); return; }
    setTakeoffBusy(true); setErr("");
    try { await api.uploadTakeoffPlans(id, picked); setProject(await api.getProject(id)); }
    catch (e) { setErr(e.message); }
    setTakeoffBusy(false);
  }
  async function uploadTakeoffCsv(fileList) {
    const file = Array.from(fileList || []).find((f) => /\.csv$/i.test(f.name));
    if (!file) { setErr(tx("Choose an 'Item Cost By Type' CSV (.csv) export.")); return; }
    setTakeoffBusy(true); setErr("");
    try { await api.uploadTakeoffCsv(id, file); setProject(await api.getProject(id)); }
    catch (e) { setErr(e.message); }
    setTakeoffBusy(false);
  }
  async function toggleArchive() {
    try {
      const r = await api.archiveProject(id, !project.archived);
      setProject((p) => ({ ...p, archived: r.archived }));
      announceArchived(id, r.archived);   // the canvas's top bar shows (or drops) "Archived"
    } catch (e) { setErr(e.message); }
  }
  const [confirmDelete, setConfirmDelete] = useState(false);
  async function deleteProj() {
    try { await api.deleteProject(id); nav("/"); } catch (e) { setErr(e.message); }
  }

  // ── what the title block, the index marks and the readiness drawer read ─────────────────────────────────────
  const { gate, loading: gateLoading, error: gateError, refresh: refreshGate } = useClientReadiness(id, { enabled: !!project });
  const figuresSeen = useRef({ id: null, in: false });   // the readiness figures have loaded once for this project
  const gateTimer = useRef(0);
  useEffect(() => {   // re-check once things settle after an edit, a re-price or a status change
    if (!project) return undefined;
    clearTimeout(gateTimer.current);
    gateTimer.current = setTimeout(() => refreshGate(), 700);
    return () => clearTimeout(gateTimer.current);
  }, [model?.rev, priced?.totals?.bid_total, project?.status, project?.gc, project?.gc_email, canvasState?.pending]); // eslint-disable-line react-hooks/exhaustive-deps
  const [questions, setQuestions] = useState([]);
  const [questionsKnown, setQuestionsKnown] = useState(false);
  useEffect(() => { setQuestionsKnown(false); }, [id]);
  const loadQuestions = useCallback(() => api.listQuestions(id).then((d) => setQuestions(d?.questions || [])).catch(() => {})
    .finally(() => setQuestionsKnown(true)), [api, id]);
  useEffect(() => { if (model) loadQuestions(); }, [model?.rev, loadQuestions]); // eslint-disable-line react-hooks/exhaustive-deps
  const [addenda, setAddenda] = useState([]);
  const docSig = (project?.source_files || []).length;
  useEffect(() => { if (project) api.listAddenda(id).then((r) => setAddenda(r?.addenda || r?.records || [])).catch(() => setAddenda([])); }, [id, docSig, !!project]); // eslint-disable-line react-hooks/exhaustive-deps
  const [fromPlans, setFromPlans] = useState(null);
  useEffect(() => { if (planIndex?.state === "ready") api.projectInfoFromPlans(id).then(setFromPlans).catch(() => setFromPlans(null)); }, [id, planIndex?.state]); // eslint-disable-line react-hooks/exhaustive-deps
  const [drawer, setDrawer] = useState(false);
  // the project's name in the canvas's top bar opens the project panel, over whatever is on screen
  const [projPanel, setProjPanel] = useState(false);
  const requestN = request?.n || 0;
  useEffect(() => {
    if (!requestN) return;
    if (request.what === "readiness") setDrawer(true); else setProjPanel(true);
  }, [requestN]); // eslint-disable-line react-hooks/exhaustive-deps
  // a sheet closes back to the tab it was opened over (`closeTo`: the canvas when asked for from the canvas); Esc closes
  // it unless a drawer, menu or dialog is up (theirs first)
  const closeSheet = useCallback(() => nav(projectPath(id, sheetCloseStage(closeTo))), [id, closeTo, nav]);
  useEffect(() => {
    if (!sheet) return undefined;
    const onKey = (e) => {
      const what = sheetEscape({ key: e.key, defaultPrevented: e.defaultPrevented, otherOpen: !!document.querySelector(".set-insp, [data-tool-menu], [aria-modal='true']:not(.pcw-drawer), [role='menu']"),
        inField: !!e.target?.matches?.("input, textarea, select, [contenteditable='true']") });
      if (!what) return;
      if (what === "leave-field-and-close") e.target.blur();
      closeSheet();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [sheet, closeSheet]);
  // The canvas, beside these pages, saves and sends its own work: the estimate here follows the moment that lands
  // (api.js fires otp:estimate-changed after a canvas save or commit) instead of waiting for the next poll.
  useEffect(() => {
    let timer = 0;
    const changed = (e) => {
      if (e.detail?.projectId && e.detail.projectId !== id) return;
      clearTimeout(timer);
      timer = setTimeout(() => {
        if (projectIdRef.current !== id || modelSyncRef.current || writesRef.current) return;   // live sync brings it; never under a save of ours
        baseApi.getModel(id).then((m) => { if (projectIdRef.current === id && (m?.rev ?? 0) !== modelRevRef.current) { setModel(m); setPriced(null); } }).catch(() => {});
      }, 500);
    };
    window.addEventListener("otp:estimate-changed", changed);
    return () => { clearTimeout(timer); window.removeEventListener("otp:estimate-changed", changed); };
  }, [id]); // eslint-disable-line react-hooks/exhaustive-deps
  // after the drawer stepped aside for a fix, one small glass bar brings it back (and on to the next item)
  const [resume, setResume] = useState(false);
  // The index keeps its names at every desktop width (fix round F3, P1-14): below 1280 px the app sidebar rails to its
  // icons instead (components/Shell.jsx), so the room comes from there, not from turning the stages into bare numbers.
  // A phone gets a stage picker in place of the index (below).
  // A readiness item → the exact place that fixes it. The drawer steps aside so the target is visible and has the focus
  // (e2e 2026-10-31: the open drawer covered the GC email field and kept the focus, and hid the Material / Labor / Status
  // columns of the lines it sent you to review); a check that names a field lands in that field, highlighted.
  const focusField = useCallback((fid) => {
    let tries = 0;
    const step = () => {
      const el = document.getElementById(fid);
      if (!el || el.closest("[hidden]")) { if (tries++ < 90) requestAnimationFrame(step); return; }
      const reduce = matchMedia(tx("(prefers-reduced-motion: reduce)")).matches;
      el.scrollIntoView({ block: "center", behavior: reduce ? "auto" : "smooth" });
      el.focus({ preventScroll: true });
      const box = el.closest(".pp-field, .setup-field") || el;
      box.classList.remove("pw-arrived"); void box.offsetWidth; box.classList.add("pw-arrived");
    };
    requestAnimationFrame(step);
  }, []);
  const goToCheck = useCallback((c) => {
    const t = c?.target || {};
    setDrawer((open) => { if (open) setResume(true); return false; });
    if (t.canvas && t.review) { nav(`/projects/${encodeURIComponent(id)}/canvas?quantity_review=${encodeURIComponent(t.review)}`); return; }
    if (t.canvas) { nav(reviewLink(id, "all", canvasState?.sheets?.[0] || "")); return; }
    if (t.href) { nav(t.href); return; }
    go(t.stage || "estimate", t.section || "");
    if (t.focus) focusField(t.focus);
  }, [canvasState?.sheets, go, id, nav, focusField]);
  // The warnings the estimator has checked and acknowledged — one set for this project, shared by Proposal › Send and the
  // pre-download dialog (an acknowledgement covers the check as it reads now: a changed detail asks again).
  // the ticks are kept per project in this browser, so a reload keeps them (lib/projectWorkspace.js loadAcks)
  const [acked, setAcked] = useState(() => loadAcks(id));
  useEffect(() => { setAcked(loadAcks(id)); }, [id]);
  const onAck = useCallback((c, on) => setAcked((s) => {
    const n = new Set(s); if (on) n.add(ackKey(c)); else n.delete(ackKey(c));
    saveAcks(id, n);
    return n;
  }), [id]);
  // Can this server send email for this person? The Proposal's one primary action follows it: Send to the GC only when it
  // can; otherwise the realistic next step, downloading the proposal (e2e: "Send to the GC" on a server with no mail).
  const [mailReady, setMailReady] = useState(null);
  useEffect(() => { setMailReady(null); }, [id]);
  useEffect(() => {
    if (active !== "proposal" || mailReady != null || !project) return undefined;
    let live = true;
    api.proposalEmail(id).then((c) => { if (live) setMailReady(!!c?.available); }).catch(() => { if (live) setMailReady(false); });
    return () => { live = false; };
  }, [active, id, mailReady, !!project]); // eslint-disable-line react-hooks/exhaustive-deps

  // the sheet the pages sit on: over the canvas, under its top bar (styles/project.css .pcw-panel)
  const frame = (children) => (
    <div ref={panelRef} className="pcw-panel" data-project-panel="" hidden={!shown} style={{ top }}>{children}</div>
  );
  if (err && !project) return frame(
    <div className="ot-page ot-project">
      <Notice tone="danger">{err}</Notice>
      <div><Link to="/" className="ot-btn"><Icon name="chevronLeft" size={16} />{tx("Back to projects")}</Link></div>
    </div>
  );
  // the skeleton is the final layout (the page), so nothing jumps when the project arrives
  if (!project) return frame(
    <div className="pw ot-page ot-project" aria-busy="true">
      <div className="pw-body">
        <div className="pw-main"><div className="skeleton" style={{ height: 34, width: 280 }} /><div className="skeleton" style={{ height: 320, marginTop: 24 }} /></div>
      </div>
    </div>
  );

  const docs = project.source_files || [];
  const claudeReady = hostedModelsReady(ka);
  const running = job?.state === "running";
  const currency = priced?.currency || model?.currency || "USD";
  const money = (v) => formatMoney(v, currency);
  const total = bidTotalState(priced);
  // No readiness figure until every source it reads has arrived once (three-user run 2026-11-01: "6 of 12 · 1
  // blocking" for 6–15 s, then "5 of 13 · 3 blocking"); once in, later re-checks keep the last figures, never a flash.
  if (figuresSeen.current.id !== id) figuresSeen.current = { id, in: false };
  if (!figuresSeen.current.in && !figuresPending({ modelKnown, model, questionsKnown, gate, gateError, pricing: priced, priceError }))
    figuresSeen.current.in = true;
  const figuresLoading = !figuresSeen.current.in;
  const checks = readinessChecks({ project, model, pricing: priced, gate, questions, addenda, settings });
  const rsum = readinessSummary(checks);
  const flags = questionLineFlags(questions, priced?.lines || []);
  const unsent = canvasState?.unsent || [];
  const addendaOpen = checks.find((c) => c.id === "addenda" && !c.done)?.count || 0;
  const statuses = stageStatuses({ project, model, docs: docs.length, index: planIndex, pending: canvasState?.pending || 0, unsent: unsent.length,
    pricing: priced, checks, questions, flags: flags.size, flagged: flags, rfqDrafts: model?.vendor_rfq?.drafts?.length || 0, addendaOpen });
  const life = lifecycle(project);
  const due = countdown(project.bid_due_date);
  const conflict = addressConflict(project, fromPlans);
  const sent = ["submitted", "won", "lost"].includes(project.status);
  const parserOn = !!aiSettings.parser;
  const canGenerate = docs.length > 0 && !uploading && claudeReady && parserOn;
  const generateWhy = !docs.length ? tx("Upload the plan set first")
    : !claudeReady ? (ka.signed_in ? tx("Add Kentucky AI models first") : tx("Sign in to Kentucky AI to use AI features"))
    : !parserOn ? tx("Turn on “Draft scope from the drawings” under Reading options") : undefined;
  const panelTabs = [...STAGES, ...UTILITIES].map((s) => s.id).filter((key) => key === active || (visited.id === id && visited.tabs.includes(key)));
  const canEdit = ['estimator', 'lead', 'precon_manager'].includes(user?.role) && project.collaboration?.can_edit !== false;

  // Transient notices share one fixed-height slot under the title block (components/StatusSlot.jsx): newest on the line,
  // the rest one click away, so they never push the page down.
  const notices = [
    err && { id: "error", tone: "danger", text: err, onClose: () => setErr("") },
    activityTargetMissing && { id: "activity-missing", tone: "info", text: tx("This row was removed or is no longer in this view.") },
    queueStatus.paused && !modelConflict && { id: "queue-paused", tone: "warn", text: tx("An estimate edit needs review. Your pending change is kept in this tab."),
      action: <span style={{ display: "flex", gap: 6 }}><button type="button" className="ot-btn ot-btn-sm" onClick={() => { const s = modelSyncRef.current; if (s) s.hydrate(s.lastSeq); }}>{tx("Retry my change")}</button>
        <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost" onClick={reloadModel}>{tx("Discard my change")}</button></span> },
    queueStatus.pending > 0 && !queueStatus.paused && { id: "queue-saving", tone: "info", text: tx("Saving estimate changes…") },
    remoteUpdate && { id: "remote-update", tone: "info", text: tx("Updated by {{v1}}. Reload to see changes.", { v1: remoteUpdate.updated_by || tx("another editor") }),
      action: <button type="button" className="ot-btn ot-btn-sm" onClick={reloadModel} disabled={writesRef.current > 0}>{tx("Reload")}</button> },
    autoSendErr && { id: "send-canvas-error", tone: "warn", onClose: () => setAutoSendErr(""),
      text: <><Tx k={"Could not bring the canvas changes in — <0>the estimate still shows the last quantities sent</0>"} c={[<b />]} />. {autoSendErr}</>,
      action: <button type="button" className="ot-btn ot-btn-sm" onClick={() => sendUnsent()}>{tx("Try again")}</button> },
    actionBusy && { id: "action-lock", tone: "info", text: actionLocks[0].message },
    // shapes an OpenTakeoff import kept because their plan was not in the file (backend oss_import.restore_held)
    project.import_waiting > 0 && { id: "import-waiting", tone: "info",
      text: tx("{{plural}} {{v1}} waiting for {{v2}}. Upload the plans under their original file names, then bring them back.", { plural: plural(project.import_waiting, "imported shape"), v1: project.import_waiting === 1 ? "is" : "are", v2: project.import_waiting === 1 ? tx("its plan") : tx("their plans") }),
      action: <button type="button" className="ot-btn ot-btn-sm" data-restore-held="" onClick={async () => {
        try { const r = await api.restoreHeldShapes(id); setProject(await api.getProject(id));
          if (!r.restored) setErr(tx("None of the waiting shapes' plans are on this project yet.")); }
        catch (e) { setErr(e.message); } }}>{tx("Restore waiting shapes")}</button> },
  ].filter(Boolean);

  const stageProps = { id, project, model, priced, onGo: go, section, navTick, canEdit, currency };
  // the project panel's rows: the project's other pages, each with where it stands
  const openQs = statuses.questions?.status === "needs" ? statuses.questions.count || 0 : 0;
  const projectPages = [
    { id: "documents", icon: "document", label: tx("Documents"), detail: docs.length ? plural(docs.length, "file") : tx("Upload the plan set"), tone: docs.length ? undefined : "needs" },
    { id: "takeoff", icon: "takeoffs", label: tx("Scope"), detail: canvasState?.pending ? tx("{{plural}} waiting on the canvas", { plural: plural(canvasState.pending, "suggestion") }) : undefined },
    { id: "proposal", icon: "spec", label: tx("Proposal"), detail: sent ? life.word : undefined },
    { id: "questions", icon: "help", label: tx("Questions"), detail: openQs ? tx("{{n}} open of {{total}}", { n: openQs, total: questionCounts(questions).total }) : tx("Nothing waiting on an answer"), tone: openQs ? "needs" : undefined, count: openQs || undefined },
    { id: "purchasing", icon: "rfq", label: tx("Purchasing") },
    { id: "overview", icon: "audit", label: tx("Activity"), section: "activity" },
    { id: "settings", icon: "settings", label: tx("Settings") },
  ];
  const sheetLabel = projectPages.find((pg) => pg.id === sheet)?.label || "";
  const sheetDetail = projectPages.find((pg) => pg.id === sheet)?.detail || "";
  const panel = (key) => {
    switch (key) {
      case "overview": return <OverviewStage {...stageProps} docs={docs.length} planIndex={planIndex} indexReady={planIndex?.state === "ready"} checks={checks} rsum={rsum}
        onOpenReadiness={() => setDrawer(true)} onCheck={goToCheck} canvasState={canvasState} questions={questions} flags={flags} addenda={addenda}
        conflict={conflict} total={total} projectChannel={projectChannel} actionBusy={actionBusy} user={user} onSendUnsent={sendUnsent} sending={sending}
        loading={figuresLoading} />;
      case "documents": return <DocumentsStage {...stageProps} projectChannel={projectChannel} docs={docs} planIndex={planIndex} job={job} running={running} estimate={estimate}
        claudeReady={claudeReady} isManager={isManager} canGenerate={canGenerate} generateWhy={generateWhy} generate={generate}
        aiSettings={aiSettings} setAiToggle={setAiToggle} uploadMore={uploadMore} uploading={uploading} uploadMsg={uploadMsg}
        onProjectChanged={async () => setProject(await api.getProject(id))} libState={libState} actionBusy={actionBusy}
        onEstimateApplied={(next) => { setModel(next); go("estimate"); }} addenda={addenda} onAddenda={(list) => setAddenda(list)} />;
      case "takeoff": return <TakeoffStage {...stageProps} capabilities={capabilities} tradeChips={tradeChips} canvasState={canvasState} onImportedMarkups={readCanvas} onSendUnsent={sendUnsent} sending={sending}
        running={running} scope={{ dupGroups, editScope, mergeScopeDupes, merging, removedOpen, scopeOpen, setRemovedOpen, setScopeOpen, flooringOn, planIndex }}
        materials={{ actionBusy, applyTemplate, deleteTemplate, loadTemplates, removeProjectMaterial, saveAsTemplate, saveMaterialToLibrary, setShowPicker, setTplMsg, setTplName, setTplOpen, templates, tplMsg, tplName, tplOpen, updateProjectMaterial }} />;
      case "estimate": return <EstimateTab {...stageProps} pages={projectPages} openSheet={sheet} modelKnown={modelKnown} priceError={priceError} uploadTakeoffCsv={uploadTakeoffCsv} actionBusy={actionBusy} addAlternate={addAlternate} api={api}
        buildEstimate={buildEstimate} commitAddon={commitAddon} commitAlternate={commitAlternate} commitSettings={commitSettings} commitTravel={commitTravel} commitProductivity={commitProductivity}
        deleteAddon={deleteAddon} deleteAlternate={deleteAlternate} distBusy={distBusy} distMsg={distMsg} downloadProposal={downloadProposal} estRules={estRules} estView={estView}
        explodeBusy={explodeBusy} getDistance={getDistance} libState={libState} pricedBusy={pricedBusy} saveAddress={saveAddress} setAtticStock={setAtticStock}
        setContainerRounding={setContainerRounding} setEstimatingRule={setEstimatingRule} setEstView={setEstView} setModel={setModel} setPriced={setPriced} setScopeMeasure={setScopeMeasure}
        settings={settings} showPricing={showPricing} flooringOn={flooringOn} isManager={isManager} setErr={setErr}
        flags={flags} questions={questions} canvasState={canvasState} onSendUnsent={sendUnsent} sending={sending} running={running} docs={docs.length}
        checks={checks} onOpenReadiness={() => setDrawer(true)} exportWithReadiness={exportWithReadiness} />;
      case "proposal": return <ProposalStage {...stageProps} exportWithReadiness={exportWithReadiness} isManager={isManager} libState={libState} onStatus={setBidStatus}
        roster={roster} saveList={saveList} saveProjectInfo={saveProjectInfo} fillProjectInfo={fillProjectInfo} settings={settings}
        gate={gate} gateLoading={gateLoading} gateError={gateError} refreshGate={refreshGate} checks={checks} rsum={rsum} onCheck={goToCheck} onOpenReadiness={() => setDrawer(true)}
        questions={questions} addenda={addenda} conflict={conflict} fromPlans={fromPlans} markSubmitted={markSubmitted} markWon={markWon} markLost={markLost} marking={marking}
        versions={versions} exportVersion={exportVersion} exporting={exporting} crBusy={crBusy} downloadConditionReport={downloadConditionReport}
        shareReport={shareReport} shareUrl={shareUrl} shareCopied={shareCopied} actionBusy={actionBusy} total={total}
        acked={acked} onAck={onAck} downloadProposal={downloadProposal} aiReady={!!claudeReady} />;
      case "questions": return <QuestionsStage {...stageProps} api={api} onSendAsRfi={sendQuestionAsRfi} lines={priced?.lines || []} questions={questions} onQuestionsChanged={loadQuestions}
        rfis={{ rfiReplies, changeRfiStatus, downloadRfiDoc, editRfi, gcEmail, libState, newRfi, removeRfi, saveGcContact, sendRfi, sendRfiPackage, setGcEmail, setNewRfi, setShowNewRfi, showNewRfi, submitNewRfi }} />;
      case "purchasing": return <PurchasingStage {...stageProps} running={running}
        rfq={{ api, buildRfq, patchRfq, rfqBusy, rfqDraft, rfqEdit, rfqEditEmail, rfqOpen, setErr, setRfqDraft, setRfqOpen, setVendorDir, vendorDir }} />;
      case "settings": return <SettingsStage {...stageProps}
        onRename={canEdit ? renameProject : null}
        team={<ProjectTeam key={id} projectId={id} enabled={!!project.collaboration} people={projectPresence.people} selfId={user?.user_id||""}
          pageName={(pg) => [...STAGES, ...UTILITIES].find((st) => st.id === pg)?.label || ""} />}
        onStatus={(s) => setBidStatus(s).catch((e) => setErr(e.message))} tradeChips={tradeChips} capabilities={capabilities} aiSettings={aiSettings} setAiToggle={setAiToggle}
        changeBidDate={changeBidDate} saveProjectInfo={saveProjectInfo} toggleArchive={toggleArchive} onDelete={() => setConfirmDelete(true)}
        onDownload={() => api.downloadArchive(id).catch((e) => setErr(e.message))} api={api} setModel={setModel} setPriced={setPriced} settings={settings} />;
      default: return null;
    }
  };

  // ONE status line (components/StatusSlot.jsx) for a notice, on whichever of the two is on screen; with none it folds
  // away. The plan-reading progress stays mounted (hidden) so its end is still announced; the canvas shows the reading.
  const noticeBand = (
    <div className={`pw-notices${!notices.length ? " is-folded" : ""}`} data-status-band data-empty={notices.length ? undefined : ""}
      style={{ height: !notices.length ? 0 : 49, boxSizing: "border-box", flexShrink: 0 }}>
      {notices.length > 0 && <StatusSlot notices={notices} />}
      {docs.length > 0 && <div className="pw-progress" hidden style={{ padding: 0, border: 0, flex: 1, minWidth: 0 }}>
        <PlanIndexProgress index={planIndex} projectId={id} projectName={project.name} quietWhenReady compact hidden quietToast
          onOpen={() => go(CANVAS_TAB)} onReview={() => go("documents")} /></div>}
    </div>
  );
  return (
    <LiveDraftContext.Provider value={{enabled:!!syncSeed?.collab&&!!(user?.user_id),actors:fieldActors,fieldResets,seq:liveSeq,revision:model?.rev||0,reset:draftReset,people:projectPresence.people}}>
    {/* one element holds the pages and their dialogs (focus and draft tracking read it); it draws no box of its own */}
    <div ref={pageRef} style={{ display: "contents" }}
      onFocusCapture={(event) => {
        if (event.target.matches("input, textarea, select, [contenteditable='true']")) {
          focusRevRef.current = ownRevsRef.current.advance(modelRevRef.current);
          const row=event.target.closest('[data-activity-kind][data-activity-id]');
          setPresenceEditing(row?{kind:row.dataset.activityKind,entity_id:row.dataset.activityId,field:event.target.dataset.liveField||event.target.name||''}:null);
        }
      }}
      onBlur={() => { focusRevRef.current = null;setPresenceEditing(null); }}>
    {/* The Estimate: the project's second tab, over the canvas and under its top bar. */}
    <div ref={panelRef} className="pcw-panel" data-project-panel="" hidden={base !== "estimate"} style={{ top }} role="region" aria-label={tx("Estimate")}>
      <div className="pw ot-page ot-project" data-activity-kind="project_meta" data-activity-id="root">
        {noticeBand}
        <EditFlagsTray projectId={id} me={user?.user_id||""} setFlags={editFlags.setFlags}
          flags={editFlags.flags.filter((f)=>!["shape","condition","sheet","markup"].includes(f.target_kind))}
          onPutBack={(edit)=>api.edit(id,edit.target,{id:edit.id,fields:edit.fields})} />
        <div className="pw-body"><div ref={bodyRef} className="pw-main" id="pw-stage-panel">
          {/* stays mounted once opened, so its filters, drafts and scroll survive a flip to the canvas and back */}
          {(panelTabs.includes("estimate") || base === "estimate") && <section className="pw-stage ot-module" data-tab-panel="estimate" data-stage="estimate">{panel("estimate")}</section>}
        </div></div>
      </div>
    </div>
    {/* The project's other pages slide out from the right over the Estimate, under its row of tabs (owner 2026-12-11, as
        in the mockup): the Estimate stays where it is, the tab you clicked stays pressed, another tab swaps the drawer,
        the same tab, the close button or Esc slides it away. Never over the canvas. */}
    {/* While a page is out it is modal (aria-modal): lib/modalFocus.js moves focus into it, keeps Tab inside it, and on Esc
        or Close hands focus back to what opened it, the Proposal button (live test 2026-12-15: focus stayed behind and
        landed on a background money button). */}
    {/* the Estimate under the open page fades back (its tabs stay sharp and clickable); a click on it slides the page away */}
    {!!sheet && base === "estimate" && <div className="pcw-veil" aria-hidden="true" onClick={closeSheet}
      style={{ top: `calc(${typeof top === "number" ? `${top}px` : top || "0px"} + ${Math.max(0, drawerBox.top - 16)}px)` }} />}
    <aside className="pcw-drawer" data-project-sheet={sheet || undefined} hidden={!sheet || base !== "estimate"}
      style={{ top: `calc(${typeof top === "number" ? `${top}px` : top || "0px"} + ${drawerBox.top}px)`, right: drawerBox.right }}
      role="dialog" aria-modal={sheet && base === "estimate" ? "true" : "false"} aria-label={sheetLabel || undefined}>
      <header className="es2-head pcw-drawer-head">
        <div className="pcw-drawer-titles"><h2 className="es2-h">{sheetLabel}</h2>{sheetDetail && <p className="es2-sub">{sheetDetail}</p>}</div>
        <button type="button" className="set-insp-close" onClick={closeSheet} aria-label={tx("Close")} title={tx("Close (Esc)")}><Icon name="close" size={16} /></button>
      </header>
      <div ref={sheetRef} className="pcw-drawer-body">
        <div className="pw ot-page ot-project" data-activity-kind="project_meta" data-activity-id="root">
          <div className="pw-body"><div className="pw-main">
            {panelTabs.filter((key) => key !== "estimate").map((key) => (
              <section key={key} hidden={key !== sheet} className={`pw-stage${key === sheet ? " ot-module" : ""}`} data-tab-panel={key} data-stage={key}>
                {panel(key)}
              </section>
            ))}
          </div></div>
        </div>
      </div>
    </aside>
    <ProjectPanel open={projPanel} onClose={() => setProjPanel(false)} project={project} canEdit={canEdit}
      onRename={canEdit ? renameProject : null}
      onSaveInfo={saveProjectInfo} onBidDate={changeBidDate} checks={checks} rsum={rsum} loading={figuresLoading} sent={sent} statusWord={life.word}
      pages={projectPages} onGo={go} onCheck={goToCheck} onAllChecks={() => { setProjPanel(false); setDrawer(true); }} />

      {resume && shown && !drawer && rsum.done < rsum.total && !sent && (
        <GlassBar label={tx("Readiness")} floating className="pw-resume">
          <span className="set-glass-count"><Tx k={"Readiness <0/> of"} c={[rsum.done]} />{" "} {rsum.total}</span>
          <GlassButton primary onClick={() => { setResume(false); setDrawer(true); }}>{tx("Back to the checklist")}</GlassButton>
          <GlassButton onClick={() => setResume(false)} aria-label={tx("Hide")}><Icon name="close" size={14} /></GlassButton>
        </GlassBar>)}
      <ReadinessDrawer open={drawer} onClose={() => { setDrawer(false); setResume(false); }} checks={checks} loading={gateLoading} error={gateError}
        onRefresh={refreshGate} onGo={goToCheck} sent={sent} />
      {confirmDelete && <ConfirmDeleteProjectDialog project={project} onClose={() => setConfirmDelete(false)} onConfirm={deleteProj} />}
      {modelConflict && <ModelConflictDialog key={modelConflict.key} conflicts={modelConflict.conflicts} cas={!!modelConflict.error?.detail?.cas} onResolve={resolveModelConflict} />}
      {readPicker && <SheetPicker projectId={id} purpose="read" onClose={()=>setReadPicker(false)} onConfirm={picked=>{setReadPicker(false); generate(false,picked.map(row=>row.sheet_id));}} />}
      {rfiDraft && (
        <RfiEmailDialog draft={{ ...rfiDraft, to: rfiDraft.to || gcEmail || "" }} onClose={() => setRfiDraft(null)}
          onSend={async (body) => {
            const r = await (rfiDraft.rfiId ? api.sendRfiEmail(id, rfiDraft.rfiId, body) : api.sendRfiPackageEmail(id, body));
            api.getModel(id).then(setModel).catch(() => {});   // the RFI now reads Sent (or a draft in the mailbox)
            return r;
          }} />
      )}
      <MaterialPicker open={showPicker} onClose={() => setShowPicker(false)} onAdd={addProjectMaterial} />
      <ReadinessDialog request={readinessRequest} checks={checks} acked={acked} onAck={onAck} onCheck={goToCheck} gate={gate} loading={gateLoading} error={gateError}
        onRefresh={refreshGate} onClose={() => setReadinessRequest(null)} onFillFromPlans={fillProjectInfo} sent={sent} projectId={id} />
    </div>
    </LiveDraftContext.Provider>
  );
}
