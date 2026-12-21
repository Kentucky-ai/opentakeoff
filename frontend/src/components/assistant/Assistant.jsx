// The Assistant — a docked drawer on the right of the plan view, aware of the open
// project and the sheet on screen. Talk to it in plain words, by voice, or by
// showing it your screen; it answers as it thinks, shows each step it takes in
// plain words, and does the work: starts a project from the plans you drop on it,
// reads them, proposes takeoff (pencil — you Accept it on the canvas), builds and
// prices the estimate, exports the bid sheet and proposal, drafts RFIs. With no
// plan view open it stays available for estimating and library work. Long jobs (reading the plans) show a progress card and nudge
// when done. Conversations are kept per project (server side, private to you).
//
// The drawer sits in the shell's flex row, so pages narrow beside it instead of
// hiding under it; on a phone-width screen it covers the page. Cmd/Ctrl+J toggles
// it; open/width/read-aloud are remembered per person on this browser.
import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { useLocation, useNavigate } from "react-router";
import { useAuth } from "../../auth.jsx";
import { useProduct } from "../../product.jsx";
import { api } from "../../api.js";
import AgentCorrectionPermission from "../AgentCorrectionPermission.jsx";
import { AddFeatureAction } from "../PaidFeatureLocked.jsx";
import AddCardCard from "../AddCardCard.jsx";
import { cardFor, freeLeft, refreshBilling, useBilling } from "../../lib/billing.js";
import { useMarketplaceOpen } from "../../lib/marketplace.js";
import { refreshKentuckyExtensions, usePaidFeatures } from "../../hooks/useKentuckyExtensions.js";
import { hostedModelsReady } from "../../lib/kaAccess.js";
import { clampWidth, DEFAULT_W } from "../../lib/assistantFrame.js";
import { speakableText } from "../../lib/assistantMarkdown.js";
import { announceAgentSheet, getAssistantContext, getScheduleSelection, requestOpenSheet, requestOpenEvidence, subscribeAssistantContext } from "../../lib/assistantContext.js";
import { evidenceFocus, evidenceWalk } from "../../lib/planEvidence.js";
import { encodeFocus } from "../../lib/decisionFocus.js";
import {
  applyEvent, canvasHref, downloadPath, fromStored, newTurn, projectHref, STARTERS,
  stopTurn, TAKEOFF_ASK, turnLinks, wroteProject, frameBatcher,
} from "../../lib/assistantTurns.js";
import { introMessage, mb, nameFromFile, progressView, splitDropped, totalBytes, namesList } from "../../lib/assistantIntake.js";
import { uploadOutcome } from "../../lib/uploadRefusals.js";
import { openLauncher } from "../../lib/assistantRun.js";
import { browserStore, displayLabel, preparedLabel, rememberLabel } from "../../lib/assistantMemory.js";
import { toast } from "../../lib/toast.js";
import { setReadStarters } from "../../lib/setReadStarters.js";
import { assistantApi } from "./assistantApi.js";
import { forgetRun, pendingRun, rememberRun, runOwner, tabStorage } from "../../lib/assistantRunAnchor.js";
import Composer from "./Composer.jsx";
import { Ico } from "./icons.jsx";
import { ScanStar } from "../../brand/marks.jsx";
import { Icon } from "../../brand/icons.jsx";
import Turn from "./Turn.jsx";
import "./assistant.css";
import { createPortal } from "react-dom";
import { rightRail } from "../../lib/rightRail.js";
import { getAssistantSlot, subscribeAssistantSlot } from "../../lib/assistantSlot.js";
import { publishDockWidth } from "../../lib/rightDock.js";
import { DockGhost, FloatIcon, Grip, MoreIcon, ResizeEdges, useFloatPanel, useMenu } from "../useFloatPanel.jsx";
import { assistantRect, pageAssistantRect } from "../../lib/canvasPanels.js";
import { openCompanySetup } from "../CompanySetup.jsx";
import { tx, appLocale } from "../../i18n/index.js";
import { track, isIndexed } from "../../lib/track.js";

// The project sub-page as a word the assistant can use ("estimate", "bid", "review" …), not a raw route.
function projectPage(pathname) {
  const m = /^\/projects?\/[^/]+\/?([^/?#]*)/.exec(pathname || "");
  let sub = "";
  try { sub = m && m[1] ? decodeURIComponent(m[1]).replace(/[-_]+/g, " ").slice(0, 30) : ""; } catch { sub = ""; }
  return sub ? `project ${sub}` : "project";
}

function currentProjectId(pathname) {
  const m = pathname.match(/^\/projects\/([^/]+)/);
  return m && m[1] !== "new" && m[1] !== "start" ? decodeURIComponent(m[1]) : null;
}

const prefsKey = (name) => `otp.assistant.v1:${name || "anon"}`;
function loadPrefs(name) {
  try { return { open: false, width: DEFAULT_W, readAloud: false, details: false, ...JSON.parse(localStorage.getItem(prefsKey(name)) || "{}") }; }
  catch { return { open: false, width: DEFAULT_W, readAloud: false, details: false }; }
}

const turnId = () => `t_${Math.random().toString(36).slice(2, 10)}${Date.now().toString(36).slice(-4)}`;

// a floor takeoff is running: the canvas shows the floor model's rooms the moment they come back (TakeoffCanvas
// floor preview), instead of 0 shapes for the minutes the takeoff then spends checking them (live 2026-10-26, Office Building)
// run_takeoff: the takeoff procedure runs floor_takeoff inside itself (live 2026-10-29: "Run a flooring takeoff" went
// through it, the canvas never asked for the preview and showed nothing for 3 minutes)
const FLOOR_TOOLS = new Set(["floor_takeoff", "process_floor_sheet", "floor_model_start", "floor_model_status", "run_takeoff"]);
const floorSignal = (ev, projectId) => {
  if (ev && ev.kind === "tool" && FLOOR_TOOLS.has(ev.tool) && projectId)
    window.dispatchEvent(new CustomEvent("otp:floor-preview", { detail: { projectId } }));
};

export default function Assistant() {
  const prod = useProduct();
  const { user, isManager } = useAuth();
  const owner = runOwner(user);
  const ownerRef = useRef(owner);
  ownerRef.current = owner;
  const loc = useLocation();
  const nav = useNavigate();
  const projectId = currentProjectId(loc.pathname);
  const onCanvas = /^\/projects\/[^/]+\/canvas/.test(loc.pathname);

  const [prefs, setPrefs] = useState(() => loadPrefs(user?.name));
  const [vw, setVw] = useState(() => window.innerWidth);
  const [turns, setTurns] = useState([]);
  const [convId, setConvId] = useState(null);
  const [convs, setConvs] = useState([]);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [restoring, setRestoring] = useState(false);   // busy only replaying a saved run: the composer still sends
  // In-app AI runs on Kentucky AI models only (GET /api/ka/account features.hosted_models). A turn the backend answers
  // no_key (its code for "no hosted models") marks them missing until the account is read again.
  const ka = usePaidFeatures();
  const [modelsRefused, setModelsRefused] = useState(false);
  useEffect(() => { setModelsRefused(false); }, [ka]);
  const billing = useBilling();
  // no card yet, free questions left (the starter allowance): the Assistant answers them on Kentucky AI's own model, with no
  // models added and nothing to set up
  const freeQs = freeLeft(billing, "questions");
  const keyState = !ka.loaded ? "unknown" : (hostedModelsReady(ka) || (ka.signed_in && freeQs > 0)) && !modelsRefused ? "ok" : "missing";   // unknown | ok | missing
  // no card on file and no free questions left (the platform says so): the "add a card" card instead of an input that would fail
  const marketOpen = useMarketplaceOpen();
  const cardMissing = keyState === "ok" && cardFor(billing, "questions");
  const free = keyState === "ok" && freeQs > 0 ? { left: freeQs, max: billing?.starter?.questions?.max_chars || 500 } : null;
  // a free question just finished: ask the platform how many are left (the count it keeps)
  const wasBusy = useRef(false);
  useEffect(() => {
    if (wasBusy.current && !busy && billing?.card_on_file === false) refreshBilling(true).catch(() => {});
    wasBusy.current = busy;
  }, [busy, billing?.card_on_file]);
  const [online, setOnline] = useState(() => navigator.onLine !== false);
  const [notice, setNotice] = useState("");
  const [speaking, setSpeaking] = useState(false);
  const [projectName, setProjectName] = useState("");
  const [where, setWhere] = useState(() => getAssistantContext());

  const [jobs, setJobs] = useState({});          // projectId → /parse-status job, for the progress cards
  const [nudge, setNudge] = useState(null);      // { projectId, ok, message } — a job finished
  const [dropping, setDropping] = useState(false);
  // plan files dropped on the panel: { files, mode: "add" | "start", name, stage: "offer" | "uploading" | "error",
  // progress, error, projectId } — uploaded straight to the project, never through the model
  const [intake, setIntake] = useState(null);
  // the sheets an AI takeoff run works on ride on every turn while the person stays on the sheet
  const [picked, setPicked] = useState([]);           // [{sheet_id, label}]
  const [editingLast, setEditingLast] = useState(false);  // ↑ in an empty composer: the next send replaces the last turn
  const [unread, setUnread] = useState(false);            // a run finished while the drawer was collapsed
  const [historyQuery, setHistoryQuery] = useState("");

  const composerRef = useRef(null);
  const intakesRef = useRef({ conv: null, list: [] });   // company files of this conversation (library intake)
  const followRef = useRef(null);     // a project the live turn just opened: keep the conversation on screen
  const jobsRef = useRef({});
  const scrollRef = useRef(null);
  const liveRef = useRef(null);       // { turnId, abort, scope } of the running turn
  const scopeRef = useRef(projectId); // which project's conversation is on screen
  scopeRef.current = projectId;
  // No sheet picker (owner 2026-10-20: "you don't have to pick a sheet, the agent already knows what sheet you're on"):
  // a run's sheets are the sheet on screen plus the sheets the assistant opens, and they start over on another
  // project or sheet, so an earlier sheet never locks a new takeoff to it.
  useEffect(() => { setPicked([]); }, [projectId, where?.sheetId]);
  useEffect(() => {
    // a real seat switch stops this seat's run; the seat resolving after a reload ("" → id) is not a switch
    if (liveRef.current && liveRef.current.owner && liveRef.current.owner !== owner) {
      liveRef.current.abort.abort();
      liveRef.current = null;
      setBusy(false); setNotice("");
    }
  }, [owner]);

  const available = !!projectId || loc.pathname.startsWith('/library');
  const pendingPromptRef = useRef(null);
  const selectionContextRef = useRef(null);
  const open = available && !!prefs.open;
  const openRef = useRef(open);
  openRef.current = open;
  useEffect(() => { if (open) setUnread(false); }, [open]);
  const speechAllowedRef = useRef(false);
  speechAllowedRef.current = !!prefs.readAloud && open;
  const narrow = vw < 760;
  const width = clampWidth(prefs.width, vw);
  // hold the header and drag it off the side to float the assistant; drag it back to the right edge to dock it
  // one assistant everywhere: a dark card floating over the page (lib/canvasPanels.js) — over the drawing on the
  // canvas, beside the page's content elsewhere; each context keeps its own placement once the person moves it
  const float = useFloatPanel(`otp.assistant.float.v4:${user?.name || "anon"}${onCanvas ? ":canvas" : ""}`, { enabled: !narrow, name: "assistant", open,
    defaultFloating: false, defaultRect: onCanvas ? assistantRect : pageAssistantRect });
  const dockW = float.floating ? 0 : width;   // a floating assistant takes no room from the page
  const headMenu = useMenu();
  const [permissionOpen, setPermissionOpen] = useState(false);
  const [helpOpen, setHelpOpen] = useState(false);
  const setPref = useCallback((patch) => setPrefs((p) => {
    const next = { ...p, ...patch };
    try { localStorage.setItem(prefsKey(user?.name), JSON.stringify(next)); } catch { /* private mode: session-only */ }
    return next;
  }), [user?.name]);

  useEffect(() => { setPrefs(loadPrefs(user?.name)); }, [user?.name]);
  useEffect(() => {
    const r = () => setVw(window.innerWidth);
    const on = () => setOnline(true), off = () => setOnline(false);
    window.addEventListener("resize", r); window.addEventListener("online", on); window.addEventListener("offline", off);
    return () => { window.removeEventListener("resize", r); window.removeEventListener("online", on); window.removeEventListener("offline", off); };
  }, []);
  useEffect(() => subscribeAssistantContext(setWhere), []);
  useEffect(() => { selectionContextRef.current = null; }, [projectId, loc.pathname, loc.hash]);
  useEffect(() => {
    if (open && pendingPromptRef.current && composerRef.current) {
      composerRef.current.setText(pendingPromptRef.current); pendingPromptRef.current = null; composerRef.current.focus();
    }
  }, [open]);

  // Project and Library work share the assistant, including pages without a drawing.
  useEffect(() => {
    const onKey = (e) => {
      if (!available) return;
      if (e.defaultPrevented || !(e.metaKey || e.ctrlKey) || e.shiftKey || e.altKey || e.key.toLowerCase() !== "j") return;
      e.preventDefault();
      setPrefs((p) => {
        const next = { ...p, open: !p.open };
        try { localStorage.setItem(prefsKey(user?.name), JSON.stringify(next)); } catch { /* ignore */ }
        return next;
      });
    };
    // Foreman's "ask it something" step opens the Assistant with a question typed in, not sent: the person presses Send
    const onOpen = (e) => {
      if (!available) return;
      const q = typeof e?.detail?.question === "string" ? e.detail.question.trim() : "";
      if (q) { if (composerRef.current && open) { composerRef.current.setText(q); composerRef.current.focus(); } else pendingPromptRef.current = q; }
      setPref({ open: true });
    };
    const onClose = () => setPref({ open: false });
    window.addEventListener("keydown", onKey);
    window.addEventListener("spline:ask-open", onOpen);
    window.addEventListener("spline:ask-close", onClose);
    return () => { window.removeEventListener("keydown", onKey); window.removeEventListener("spline:ask-open", onOpen); window.removeEventListener("spline:ask-close", onClose); };
  }, [setPref, user?.name, available, prefs.open]);
  useEffect(() => { if (open) setTimeout(() => composerRef.current?.focus(), 30); }, [open]);

  // Other fixed bottom-right chrome (the feedback button) moves left of the docked
  // drawer instead of sitting on top of the composer.
  useEffect(() => {
    const docked = open && !narrow && !float.floating;
    document.body.classList.toggle("as-docked", docked);
    publishDockWidth("assistant", docked ? width : 0);
    return () => document.body.classList.remove("as-docked");
  }, [open, narrow, width, float.floating]);

  // Read the Kentucky AI account again on project/Library entry and panel opening, so task buttons start in one click.
  useEffect(() => {
    if (available && open) refreshKentuckyExtensions();
  }, [open, available, owner]);

  // The project's name for the header chip.
  useEffect(() => {
    setProjectName("");
    if (!projectId) return;
    let live = true;
    api.getProject(projectId).then((p) => { if (live) setProjectName(p?.name || ""); }).catch(() => {});
    return () => { live = false; };
  }, [projectId]);

  // The project's sheet numbers, so a sheet an answer names opens on a click (audit #81): read once per project.
  const [sheetRefs, setSheetRefs] = useState(null);
  useEffect(() => {
    setSheetRefs(null);
    if (!projectId || !open) return undefined;
    let live = true;
    api.sheetGraph(projectId, { part: "sheets", limit: 1000 }).then((r) => {
      if (!live) return;
      const m = new Map();
      for (const s of r?.items || []) if (s.sheet_no && s.key && !m.has(s.sheet_no)) m.set(String(s.sheet_no), s.key);
      setSheetRefs(m.size ? m : null);
    }).catch(() => {});
    return () => { live = false; };
  }, [projectId, open]);

  // Switching project switches conversation: resume this project's most recent one.
  const conversationEpoch = useRef(0);
  // Replaying a saved run after a reload (restoreRun) must never block the person: a new message or New chat cancels the
  // replay and goes ahead (live 2026-10-17: ~10-20 s after every reload, sends and New chat were silently dropped). A
  // run that is really still working on the server keeps running there; its result is in the conversation history.
  const cancelRestore = () => {
    const live = liveRef.current;
    if (!live?.restoring) return false;
    live.abort.abort();
    liveRef.current = null;
    // the replay's placeholder turn would sit on "Thinking…" forever; its outcome is in the history
    setTurns((ts) => ts.filter((t) => t.id !== live.turnId));
    setBusy(false); setRestoring(false); setNotice("");
    return true;
  };
  const loadConversation = useCallback(async (cid) => {
    const epoch = ++conversationEpoch.current;
    const pid = scopeRef.current;
    const seat = ownerRef.current;
    try {
      const conv = await assistantApi.conversation(pid, cid);
      if (conversationEpoch.current !== epoch || scopeRef.current !== pid || ownerRef.current !== seat) return;
      setConvId(conv.id);
      // a prepared request shows the label it was sent under, never its long prompt (audit #59)
      setTurns((conv.turns || []).map(fromStored).map((t) => { const label = displayLabel(browserStore(), seat, t.id); return label ? { ...t, label } : t; }));
    } catch {
      if (conversationEpoch.current === epoch && scopeRef.current === pid && ownerRef.current === seat) { setConvId(null); setTurns([]); }
    }
  }, []);
  const refreshList = useCallback(async () => {
    const pid = scopeRef.current;
    const seat = ownerRef.current;
    try {
      const list = await assistantApi.conversations(pid);
      if (scopeRef.current === pid && ownerRef.current === seat) setConvs(list);
      return list;
    } catch { return []; }
  }, []);
  const restoreRun = useCallback(async (anchor, abort) => {
    const pid = anchor.project_id, seat = ownerRef.current;
    const current = () => scopeRef.current === pid && ownerRef.current === seat && !abort.signal.aborted;
    let cid = anchor.conversation_id;
    liveRef.current = { turnId: anchor.turn_id, abort, scope: pid, restoring: true, owner: seat };
    setBusy(true); setRestoring(true); setNotice(tx("Recovering the saved request…"));
    setTurns([newTurn({ id: anchor.turn_id, ask: "Recovered request" })]);
    const patch = ev => { if (current()) setTurns(ts => ts.map(t => t.id === anchor.turn_id ? applyEvent(t, ev) : t)); };
    try {
      const final = await assistantApi.recover(anchor.turn_id, ev => {
        if (!current()) return;
        if (ev.conversation_id) { cid = ev.conversation_id; setConvId(cid); }
        patch(ev);
        floorSignal(ev, pid);
        if (wroteProject(ev)) window.dispatchEvent(new CustomEvent("otp:assistant-wrote", { detail: { projectId: pid } }));
      }, abort.signal);
      patch(final);
      forgetRun(tabStorage(), seat, anchor.turn_id);
      if (current() && cid) await loadConversation(cid);
    } catch (e) {
      if (e.code !== "aborted") patch({ kind: "error", code: e.code || "run_interrupted", message: e.message });
      if (["forbidden", "not_found", "run_redacted"].includes(e.code)) forgetRun(tabStorage(), seat, anchor.turn_id);
      if (e.code === "run_redacted" && current() && cid) await loadConversation(cid);
    } finally {
      // the replayed run ended (or was set aside): whatever it wrote is refetched by an open canvas
      window.dispatchEvent(new CustomEvent("otp:assistant-wrote", { detail: { projectId: pid } }));
      if (liveRef.current?.abort === abort) {
        liveRef.current = null;
        if (ownerRef.current === seat) { setBusy(false); setNotice(""); }
      }
      if (!liveRef.current?.restoring) setRestoring(false);
    }
  }, [loadConversation]);
  useEffect(() => {
    if (!open || !user?.name) return;
    let live = true;
    const epoch = ++conversationEpoch.current;
    if (followRef.current && followRef.current === projectId) {
      // the assistant itself opened this project mid-turn: the conversation comes with us
      followRef.current = null;
      refreshList();
      return () => { live = false; };
    }
    // a turn the person just sent in this project is on screen: the seat resolving or the panel
    // re-opening after a reload must not wipe it (or load an older conversation over it)
    if (liveRef.current && !liveRef.current.restoring && liveRef.current.scope === projectId) {
      refreshList();
      return () => { live = false; };
    }
    setTurns([]); setConvId(null); setConvs([]); setHistoryOpen(false);
    const anchor = pendingRun(tabStorage(), owner, projectId);
    if (anchor && !liveRef.current) {
      const abort = new AbortController();
      restoreRun(anchor, abort);
      return () => { live = false; abort.abort(); };
    }
    refreshList().then((list) => { if (live && conversationEpoch.current === epoch && list[0]) loadConversation(list[0].id); });
    return () => { live = false; };
    // a running turn keeps streaming into the conversation it started in (server side)
  }, [projectId, open, owner, user?.name, refreshList, loadConversation, restoreRun]);

  // ── long jobs: reading the plans ──────────────────────────────────────────
  // One poller for every parse the panel has been told about (a start_parse link). It
  // lives here, not in the card, so it keeps going when the drawer is collapsed and can
  // nudge when a job lands. Same endpoint and cadence as the project page.
  const trackJob = useCallback((pid, fresh = false) => {
    if (!pid || jobsRef.current[pid]?.watching) return;
    // `fresh` = this panel just watched it start, so finishing is worth a nudge
    jobsRef.current = { ...jobsRef.current, [pid]: { ...(jobsRef.current[pid] || {}), watching: true, seenRunning: fresh, state: "running" } };
    setJobs(jobsRef.current);
  }, []);
  const watchKey = Object.entries(jobs).filter(([, j]) => j.watching).map(([pid]) => pid).sort().join(",");
  useEffect(() => {
    if (!watchKey) return undefined;
    let live = true;
    const tick = async () => {
      for (const pid of watchKey.split(",")) {
        const prev = jobsRef.current[pid] || {};
        if (!prev.watching) continue;
        try {
          const st = await api.parseStatus(pid);
          if (!live) return;
          const seenRunning = prev.seenRunning || st.state === "running";
          const settled = st.state === "done" || st.state === "error";
          // only a job we SAW run nudges — a stored conversation's old card just shows its state
          if (settled && seenRunning) {
            setNudge({ projectId: pid, ok: st.state === "done", mode: st.mode, message: st.message || "" });
            window.dispatchEvent(new CustomEvent("otp:assistant-wrote", { detail: { projectId: pid } }));
          }
          jobsRef.current = { ...jobsRef.current, [pid]: { ...st, seenRunning, watching: st.state === "running" } };
          setJobs(jobsRef.current);
        } catch { /* keep polling; the next tick tries again */ }
      }
    };
    tick();
    const t = setInterval(tick, 3000);
    return () => { live = false; clearInterval(t); };
  }, [watchKey]);
  // a conversation reloaded from the server: look at any reading its cards mention, once
  useEffect(() => {
    for (const t of turns) for (const l of turnLinks(t)) if (l.kind === "parse" && !jobsRef.current[l.project_id]) trackJob(l.project_id);
  }, [turns, trackJob]);

  // keep the newest words in view while streaming, unless the person scrolled up
  const pinned = useRef(true);
  const [awayFromEnd, setAwayFromEnd] = useState(false);
  const onScroll = () => {
    const el = scrollRef.current;
    if (!el) return;
    pinned.current = el.scrollHeight - el.scrollTop - el.clientHeight < 60;
    if (awayFromEnd === pinned.current) setAwayFromEnd(!pinned.current);
  };
  const jumpToEnd = () => {
    const el = scrollRef.current;
    if (el) { pinned.current = true; setAwayFromEnd(false); el.scrollTop = el.scrollHeight; }
  };
  useEffect(() => {
    const el = scrollRef.current;
    if (el && pinned.current) el.scrollTop = el.scrollHeight;
  }, [turns, open]);
  // the thread grows after a render too (a card loads its data, an image decodes): stay at the end while pinned, so a new
  // answer is never left below the fold behind "↓ Latest" (audit #81)
  const answerStart = useRef(null);
  useEffect(() => {
    const el = scrollRef.current;
    if (!el || typeof ResizeObserver !== "function") return undefined;
    const ro = new ResizeObserver(() => { if (pinned.current) el.scrollTop = el.scrollHeight; });
    for (const child of el.children) ro.observe(child);
    return () => ro.disconnect();
  }, [turns.length, open]);
  // a finished answer taller than the panel: show its start, not its last line
  const lastTurn = turns[turns.length - 1];
  useEffect(() => {
    const el = scrollRef.current;
    if (!el || !lastTurn || lastTurn.status === "running" || answerStart.current !== lastTurn.id || !pinned.current) return;
    answerStart.current = null;
    const reply = el.querySelector(`[data-turn-id="${CSS.escape(lastTurn.id)}"] .as-reply`);
    if (reply && reply.offsetHeight > el.clientHeight - 40) {
      el.scrollTop = Math.max(0, reply.offsetTop - el.offsetTop - 12);
      pinned.current = false; setAwayFromEnd(true);
    }
  }, [lastTurn?.status, lastTurn?.id]);   // eslint-disable-line react-hooks/exhaustive-deps

  // Screen readers hear the request's state through one polite status line, never the streaming words themselves
  // (a live region on the stream reads it token by token). The thread is a role="log" with live updates off.
  const [announce, setAnnounce] = useState("");
  const lastStatus = turns.length ? turns[turns.length - 1].status : "";
  useEffect(() => {
    const say = { running: "Working on your request", done: "Answer ready", stopped: "Stopped", error: tx("The request failed") }[lastStatus] || "";
    setAnnounce("");
    if (!say) return undefined;
    const t = setTimeout(() => setAnnounce(say), 60);
    return () => clearTimeout(t);
  }, [lastStatus, turns.length]);

  const speak = useCallback((md) => {
    if (!speechAllowedRef.current || !("speechSynthesis" in window)) return;
    const text = speakableText(md);
    if (!text) return;
    window.speechSynthesis.cancel();
    const u = new SpeechSynthesisUtterance(text.slice(0, 4000));
    u.onend = u.onerror = () => setSpeaking(false);
    setSpeaking(true);
    window.speechSynthesis.speak(u);
  }, []);
  useEffect(() => { if ((!prefs.readAloud || !open) && "speechSynthesis" in window) { window.speechSynthesis.cancel(); setSpeaking(false); } }, [prefs.readAloud, open]);
  useEffect(() => () => { speechAllowedRef.current = false; window.speechSynthesis?.cancel?.(); }, []);

  // ── a turn ────────────────────────────────────────────────────────────────
  const run = useCallback(async ({ text, label = "", attachments = [], replaceLast = false, projectOverride = null, approvalId = null, sheets = null, confirmedSpecInstructionId = null, mentions = [] }) => {
    if (!cancelRestore() && busy) {
      // sending while an answer is still coming: it waits its turn, and the person can see it waiting (audit #81)
      queuedSendRef.current = { text, label, attachments, mentions };
      setNotice(tx("Queued: “{{slice}}” sends when the current answer finishes.", { slice: (label || text || "").slice(0, 60) }));
      return;
    }
    if (!online) { setNotice(tx("You're offline — reconnect, then send.")); return; }
    // Company files stay in the conversation: a follow-up ("import the labor sheet too") carries the last few as
    // pointers again, since the server keeps only the text of earlier turns. A new conversation starts empty.
    const kept = intakesRef.current;
    if ((!convId && kept.conv) || (convId && kept.conv && convId !== kept.conv)) kept.list = [];
    kept.conv = convId || null;
    const attachedFiles = attachments.filter((a) => a.kind === "library_file" && a.intake_id);
    kept.list = [...attachedFiles, ...kept.list.filter((k) => !attachedFiles.some((a) => a.intake_id === k.intake_id))].slice(0, 3);
    const carried = kept.list.filter((k) => !attachedFiles.some((a) => a.intake_id === k.intake_id));
    const pid = projectOverride || projectId;
    ++conversationEpoch.current; // an old history response cannot replace a live turn
    if (projectOverride) scopeRef.current = projectOverride;   // the route has not re-rendered onto it yet
    const id = turnId();
    const images = attachments.filter((a) => a.kind === "image").map((a) => ({ thumb: a.thumb, name: a.name }))
      .concat(attachments.filter((a) => a.kind === "pdf" || a.kind === "library_file").map((a) => ({ thumb: "", name: a.name })));
    const t0 = { ...newTurn({ id, ask: text, images }), ...(label ? { label } : {}) };
    if (label) rememberLabel(browserStore(), owner, id, label);
    setTurns((ts) => (replaceLast ? [...ts.slice(0, -1), t0] : [...ts, t0]));
    setBusy(true); setNotice(""); setNudge(null); pinned.current = true; setAwayFromEnd(false); answerStart.current = id;
    const abort = new AbortController();
    const seat = owner;
    liveRef.current = { turnId: id, abort, scope: pid, owner: seat };
    rememberRun(tabStorage(), seat, { turn_id: id, project_id: pid, conversation_id: convId });
    let scope = pid;   // moves when the assistant opens or creates a project mid-turn
    const patch = (fn) => { if (scopeRef.current === scope && ownerRef.current === seat) setTurns((ts) => ts.map((t, i) => (i === ts.length - 1 ? fn(t) : t))); };
    // Streamed events fold into the turn at most once per frame (a long answer is hundreds of deltas).
    const batch = frameBatcher((events) => patch((t) => events.reduce(applyEvent, t)));
    try { track("assistant_question_asked", { has_selection: !!selectionContextRef.current, project_has_index: !!pid && isIndexed(pid) }); } catch { /* analytics never breaks the Assistant */ }
    const ctx = getAssistantContext();
    const body = {
      project_id: pid, message: text, turn_id: id, conversation_id: convId, replace_last: replaceLast,
      ...(approvalId ? { approval_id: approvalId } : {}),
      ...(confirmedSpecInstructionId ? { confirmed_spec_instruction_id: confirmedSpecInstructionId } : {}),
      attachments: [...attachments, ...carried].map(({ kind, media_type, data, name, thumb, intake_id }) => (kind === "library_file"
        ? { kind, name, intake_id } : { kind, media_type, data, name, thumb: thumb || "" })),
      where: { page: onCanvas ? (ctx && ctx.projectId === pid && ctx.planView === false ? "takeoff canvas (3D/gallery)" : "takeoff canvas") : ctx && (ctx.projectId === pid || !pid) ? ctx.page || projectPage(loc.pathname) : pid ? projectPage(loc.pathname) : loc.pathname,
               ...(ctx && (ctx.projectId === pid || !pid) ? { model_revision: ctx.modelRevision, work_package_id: ctx.workPackageId, library_section: ctx.librarySection } : {}),
               ...(selectionContextRef.current || {}),
               ...(() => { const sel = getScheduleSelection(pid); if (!sel) return {}; const { projectId: _p, ...schedule } = sel; return { schedule }; })(),
               ...(mentions.length ? { mentions } : {}),
               ...(ctx && ctx.projectId === pid ? { sheet_id: ctx.sheetId || "", sheet_label: ctx.sheetLabel || "",
                 selected_shapes: ctx.selectedShapes || [], selected_shape_count: ctx.selectedShapeCount || 0,
                 active_condition_id: ctx.activeConditionId || "", active_condition_tag: ctx.activeConditionTag || "",
                 calibration: ctx.calibration || "", pending_on_sheet: ctx.pendingOnSheet || 0, shapes_on_sheet: ctx.shapesOnSheet || 0,
                 ...(ctx.viewport && ctx.viewport() ? { viewport_norm: ctx.viewport() } : {}),
                 ...(ctx.runPoints && ctx.runPoints.length >= 2 ? { run_points: ctx.runPoints } : {}),
                 ...(ctx.runPoints && ctx.runPoints.length >= 2 && ctx.runMeasured ? { run_measured: ctx.runMeasured } : {}),
                 canvas_sequence: ctx.sequence || 0 } : {}),
               ...(picked.length && pid === projectId && !sheets ? { picked_sheet_labels: picked.slice(0, 40).map((x) => ({
                 sheet_id: String(x.sheet_id || "").slice(0, 200), label: String(x.label || "").slice(0, 60) })) } : {}) },
      ...(sheets ? { sheets } : picked.length && pid === projectId ? { sheets: picked.map((x) => x.sheet_id) } : {}),
    };
    try {
      const fin = await assistantApi.stream(body, (ev) => {
        if (ownerRef.current !== seat) return;
        if ((ev.kind === "start" || ev.kind === "recovered_run") && ev.conversation_id && scopeRef.current === scope) setConvId(ev.conversation_id);
        if (ev.kind === "project" && ev.project_id) {
          // the panel follows the project the assistant just opened or created
          scope = ev.project_id; liveRef.current.scope = scope; followRef.current = ev.project_id;
          scopeRef.current = scope;   // events keep landing before React re-renders on the new route
          nav(projectHref(ev.project_id));
        }
        if (ev.kind === "start" || ev.kind === "recovered_run" || ev.kind === "project")
          rememberRun(tabStorage(), seat, { turn_id: id, project_id: scope, conversation_id: ev.conversation_id || convId });
        if (ev.kind === "done_tool" && ev.link?.kind === "parse") trackJob(ev.link.project_id, true);
        if (ev.kind === "done_tool" && ev.link?.kind === "index_wait" && ev.link.project_id)
          setIndexWait({ projectId: ev.link.project_id, text, label, since: Date.now() });
        floorSignal(ev, scope);
        if (wroteProject(ev)) window.dispatchEvent(new CustomEvent("otp:assistant-wrote", { detail: { projectId: scope } }));
        if (ev.kind === "done_tool" && ev.ok && ev.link?.kind === "open_sheet" && ev.link.sheet_id && scopeRef.current === scope) {
          // the assistant opened a sheet for the run: it joins the picked sheets. The canvas does NOT move by itself
          // (live 2026-10-18, Office: it jumped to GI-011 mid-run); the sheet chip opens it when the person clicks.
          // page one is "file.pdf" on the canvas and "file.pdf#1" in the picker: one sheet, never listed twice (live
          // 2026-10-19: "AI takeoff on 2 sheets: A120, 08. 17..." for a one-page upload)
          const sid = ev.link.sheet_id, one = (k) => String(k || "").replace(/#1$/, "");
          setPicked((p) => (p.some((x) => one(x.sheet_id) === one(sid)) ? p : [...p, { sheet_id: sid, label: sid.replace(/\.pdf(#|$)/i, "$1") }]));
        }
        if (ev.kind === "done_tool" && ev.ok && (ev.link?.kind === "open_sheet" || ev.link?.kind === "canvas") && ev.link.sheet_id
            && scopeRef.current === scope) announceAgentSheet(scope, ev.link.sheet_id);
        // the assistant filled in company setup from the chat: open the walk-through pre-filled (an admin saves each step)
        if (ev.kind === "done_tool" && ev.ok && ev.link?.kind === "company_setup") openCompanySetup(ev.link.draft || {});
        batch.push(ev);
      }, abort.signal);
      batch.flush();
      patch((t) => applyEvent(t, fin));
      forgetRun(tabStorage(), seat, id);
      if (ownerRef.current === seat) {
        if (fin.reply && !fin.stopped) speak(fin.reply);
        setModelsRefused(false);
      }
    } catch (e) {
      batch.flush();
      if (ownerRef.current !== seat) return;
      if (e.code === "aborted") patch((t) => stopTurn(t));
      else if (e.code === "not_found" && convId) {
        // the conversation was deleted elsewhere: start fresh, keep the words
        setConvId(null);
        patch((t) => applyEvent(t, { kind: "error", code: "error", message: tx("That conversation no longer exists — send again to start a new one.") }));
      } else {
        if (e.code === "no_key" || e.code === "ai_unavailable" || e.paidFeature?.feature === "hosted_models") {
          setModelsRefused(true);
          refreshKentuckyExtensions();
        }
        const message = e.message;
        patch((t) => applyEvent(t, { kind: "error", code: e.code || "error", message }));
      }
    } finally {
      // the run ended, however it ended: an open canvas refetches everything it wrote (shapes on
      // any sheet, conditions in any work package), not only what the per-tool events announced
      window.dispatchEvent(new CustomEvent("otp:assistant-wrote", { detail: { projectId: scope } }));
      if (liveRef.current?.turnId === id) {
        liveRef.current = null;
        if (ownerRef.current === seat) { setBusy(false); refreshList(); if (!openRef.current) setUnread(true); }
      }
    }
  }, [busy, online, projectId, convId, onCanvas, loc.pathname, speak, refreshList, nav, trackJob, owner, picked]);

  useEffect(() => {
    const retry = (event) => {
      const attempt = event.detail;
      if(busy || (attempt.projectId && attempt.projectId !== projectId)) { setNotice(tx("Open the original project to run this takeoff again.")); return; }
      attempt.accepted=true;
      run({text:attempt.text,sheets:attempt.sheets});
    };
    window.addEventListener("otp:assistant-retry",retry);
    return()=>window.removeEventListener("otp:assistant-retry",retry);
  },[run,busy,projectId]);

  // An AI takeoff on a hosted workspace runs on the sheet on screen when the ask is about it; otherwise the assistant
  // opens the sheets the work is on itself (open_sheet joins them to the run). Nobody is asked to pick sheets.
  // any trade's work on the sheet, not only floors (owner 2026-10-31)
  const SHEET_WORK = /\b(floors?|flooring|finish(es)?|rooms?|carpet|tile|lvt|vct|base|walls?|ceilings?|paint|roof(s|ing)?|doors?|windows?|electrical|devices?|outlets?|receptacles?|lights?|fixtures?|plumbing|framing|studs?|symbols?|this sheet|this plan)\b/i;
  const send = useCallback((raw) => {
    if (!online) { setNotice(tx("You're offline — reconnect, then send.")); return false; }
    if (busy && !liveRef.current?.restoring) {
      // one message waits for the answer in progress, said where the person can see it (audit #81)
      queuedSendRef.current = raw;
      setNotice(tx("Queued: “{{slice}}” sends when the current answer finishes.", { slice: String(raw.label || raw.text || "").slice(0, 60) }));
      return true;
    }
    const args = editingLast ? { ...raw, replaceLast: true } : raw;
    if (editingLast) setEditingLast(false);
    // right after a reload the seat may not be known yet: a run started now would be dropped when it
    // resolves, so the message waits (shown in the notice) and goes the moment the panel is ready
    if (!ownerRef.current) { queuedSendRef.current = args; setNotice(tx("Sending as soon as the assistant is ready…")); return; }
    run(args);
  }, [busy, online, projectId, picked.length, run, where, editingLast]);  // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    const request = event => {
      if (!available) return;
      if ((busy && !liveRef.current?.restoring) || (liveRef.current && !liveRef.current.restoring)) { setNotice(tx("Finish or stop the current request before starting another.")); return; }
      selectionContextRef.current = event.detail?.context || null;
      const previous = composerRef.current?.getText?.() || '';
      const hasAttachments = composerRef.current?.hasAttachments?.();
      const prompt = String(event.detail?.prompt || '').slice(0, 10000);
      const label = preparedLabel(event.detail);
      setPref({ open: true });
      if (!previous.trim() && !hasAttachments && keyState === 'ok' && online) {
        pendingPromptRef.current = null;
        send({ text: prompt, label, attachments: [] });
        return;
      }
      setNotice(previous.trim() || hasAttachments ? tx("Your unsent draft is kept. Review and send the prepared request when ready.") : tx("Your request is prepared below. Connect AI if needed, then send it."));
      pendingPromptRef.current = [previous, prompt].filter(Boolean).join('\n\n').slice(0, 10000);
      setPref({ open: true });
      if (composerRef.current) { composerRef.current.setText(pendingPromptRef.current); pendingPromptRef.current = null; composerRef.current.focus(); }
    };
    window.addEventListener('otp:assistant-request', request);
    return () => window.removeEventListener('otp:assistant-request', request);
  }, [available, busy, setPref, send, keyState, online]);
  const queuedSendRef = useRef(null);
  useEffect(() => {
    if (!owner || busy || !queuedSendRef.current) return;
    const args = queuedSendRef.current;
    queuedSendRef.current = null;
    setNotice("");
    send(args);
  }, [owner, send, busy]);
  // A takeoff asked while the plans were still being read waited (backend assistant._wait_for_index): the request is
  // sent again, once, when the index reports every file read. The person can call it off.
  const [indexWait, setIndexWait] = useState(null);   // { projectId, text, label, since }
  useEffect(() => {
    if (!indexWait) return undefined;
    let live = true;
    const tick = async () => {
      try {
        const st = await api.planIndex(indexWait.projectId, false);
        if (!live) return;
        if (st?.state === "locked") {
          // no Plan Indexer: the drawings will not be read, so there is nothing to wait for
          setIndexWait(null);
          setNotice(tx("The drawings aren't read without the Plan Indexer. Add it in Settings › AI & data, or measure by hand."));
        } else if (st?.state === "ready") {
          setIndexWait(null);
          setNotice(tx("Drawings finished reading: starting your request."));
          send({ text: indexWait.text, label: indexWait.label, projectOverride: indexWait.projectId });
        } else if (Date.now() - indexWait.since > 30 * 60 * 1000) {
          setIndexWait(null);
          setNotice(tx("The drawings are still being read after 30 minutes. Check Documents, then ask again."));
        }
      } catch { /* keep waiting; the next tick tries again */ }
    };
    const t = setInterval(tick, 5000);
    return () => { live = false; clearInterval(t); };
  }, [indexWait, send]);

  const stop = useCallback(async () => {
    const live = liveRef.current;
    if (!live) return;
    const result = await assistantApi.stop(live.turnId);
    if (liveRef.current !== live) return;
    if (!result.stopped) {
      setNotice(tx("Couldn't confirm the assistant stopped. It may still be working; check its progress before retrying."));
      return;
    }
    // give the server a moment to settle the turn cleanly, then stop reading
    setTimeout(() => { if (liveRef.current === live) live.abort.abort(); }, 2500);
  }, []);

  const retry = useCallback(() => {
    const last = turns[turns.length - 1];
    if (!last || busy) return;
    // screenshots aren't kept at full size, so a picture-only ask can't be re-sent
    if (!last.ask || last.hadAttachments || last.images?.length) {
      setNotice(tx("Reattach the image or PDF (or share your screen) and send to retry with the same evidence.")); return;
    }
    run({ text: last.ask, attachments: [], replaceLast: true });
  }, [turns, busy, run]);

  // @ mentions: this project's sheets, schedules and conditions, read once per project when the person first types "@"
  const getMentionSources = useCallback(async () => {
    if (!projectId) return { sheets: [], schedules: [], conditions: [] };
    const [sheets, summary, ann] = await Promise.all([
      api.sheetGraph(projectId, { part: "sheets", limit: 1000 }).catch(() => null),
      api.sheetGraph(projectId, { part: "summary" }).catch(() => null),
      api.getAnnotations(projectId).catch(() => null),
    ]);
    // without the Plan Indexer the sheet graph answers 402: the plan index still lists every page, named by file and page
    const listed = sheets ? null : await api.planIndex(projectId, true).catch(() => null);
    return {
      sheets: sheets ? (sheets.items || []).map((s) => ({ key: s.key, sheet_no: s.sheet_no || "", title: s.evidence?.text || "" }))
        : (listed?.sheets || []).map((s) => ({ key: s.sheet_id, sheet_no: s.sheet_no || "", title: s.title || "" })),
      schedules: (summary?.tables || []).filter((t) => t.title).map((t) => ({ title: t.title, sheet: t.sheet })),
      conditions: (ann?.conditions || []).map((c) => ({ id: c.id, tag: c.finish_tag || c.tag || "" })).filter((c) => c.tag),
    };
  }, [projectId]);
  const editLast = useCallback(() => {
    const last = turns[turns.length - 1];
    if (!last || busy || !last.ask) return;
    if (last.hadAttachments || last.images?.length) { setNotice(tx("Reattach the image or PDF to edit that message.")); return; }
    composerRef.current?.setText(last.ask);
    setEditingLast(true);
  }, [turns, busy]);
  useEffect(() => { setEditingLast(false); }, [convId, projectId]);

  const newChat = () => {
    if (!cancelRestore() && busy) return;   // a replay is set aside even before its busy state renders
    ++conversationEpoch.current; // cancel both pending list and detail hydration
    setConvId(null); setTurns([]); setHistoryOpen(false);
    window.speechSynthesis?.cancel?.();
    setSpeaking(false);
    setTimeout(() => composerRef.current?.focus(), 0);
  };

  const deleteConv = async (cid) => {
    try { await assistantApi.deleteConversation(projectId, cid); } catch { /* already gone */ }
    if (cid === convId) { setConvId(null); setTurns([]); }
    refreshList();
  };

  const openCanvas = (sheetId) => {
    if (!projectId) return;
    if (onCanvas && requestOpenSheet(projectId, sheetId)) return;
    nav(canvasHref(projectId, sheetId));
    if (narrow) setPref({ open: false });
  };
  const openCitation = async (c, all = null, at = 0) => {
    const targetProject = c.project_id || projectId;
    const name = x => x.ref || x.text || tx("Agent source");
    const focus = all?.length > 1
      ? evidenceWalk(all.map(x => ({ citations: [x], title: name(x) })), at)
      : evidenceFocus([c], name(c));
    if (!focus || !targetProject) return;
    if (c.source_sha256) {
      try { await assistantApi.verifySourceVersion(targetProject,c.sheet_id,c.source_sha256); setNotice(""); }
      catch (error) { setNotice(tx("Couldn't open this source citation: {{message}}", { message: error.message })); return; }
    } else {
      setNotice(tx("This citation has no saved source version. Check the highlighted area against the current drawing before relying on it."));
    }
    if (!requestOpenEvidence(targetProject, focus)) nav(`/projects/${encodeURIComponent(targetProject)}/canvas?focus=${encodeFocus(focus)}`);
    // a cited schedule row is also selected in the Schedules workspace when it is open beside the drawing
    if (c.row_key) window.dispatchEvent(new CustomEvent("otp:schedules-focus", { detail: { projectId: targetProject, row_key: c.row_key,
      column: c.column || "", table_title: c.table_title || "", sheet_id: c.sheet_id || "" } }));
    if (narrow) setPref({ open: false });
  };
  const doDownload = async (l) => {
    const p = downloadPath(l.path);
    if (!p) return;
    try { await assistantApi.download(p, l.filename); }
    catch (e) { setNotice(tx("Couldn't download {{filename}}: {{message}}", { filename: l.filename, message: e.message })); }
  };
  const goSettings = () => { nav("/library#account-ai"); if (narrow) setPref({ open: false }); };

  const openProject = (pid) => { if (!pid) return; nav(projectHref(pid)); if (narrow) setPref({ open: false }); };
  // An AI takeoff starts from the canvas launcher, prefilled — the trade and sheets are on screen before anything runs,
  // and no chat message is spent (audit #19, #22)
  const launch = ({ trade = "", sheets = [], autostart = false } = {}) => {
    if (!projectId) return;
    const here = where && where.projectId === projectId && where.sheetId ? [where.sheetId] : [];
    const href = openLauncher({ projectId, trade, sheets: sheets.length ? sheets : here, autostart });
    if (href) nav(href);
    if (narrow) setPref({ open: false });
  };

  // ── drop plans on the panel ─────────────────────────────────────────────────
  // Plan sets are far too big for a chat message (20-300 MB, many PDFs), so a drop never goes through
  // the model: PDFs / a .zip are offered as "add to this project" or "start a project" and, on the
  // person's yes, uploaded straight to the project's documents (the Documents drop zone's own chunked
  // route, with its progress). Only afterwards does the assistant hear one short sentence about it.
  // Screenshots dropped here still go to the composer as chat attachments.
  const hasFiles = (e) => Array.from(e.dataTransfer?.types || []).includes("Files");
  const onPanelDragOver = (e) => { if (hasFiles(e)) { e.preventDefault(); if (!dropping) setDropping(true); } };
  const onPanelDragLeave = (e) => { if (!e.currentTarget.contains(e.relatedTarget)) setDropping(false); };
  const onPanelDrop = (e) => {
    if (!hasFiles(e)) return;
    e.preventDefault(); setDropping(false);
    const { plans, others } = splitDropped(e.dataTransfer.files);
    if (others.length) composerRef.current?.addFiles(others);
    if (!plans.length) return;
    if (intake?.stage === "uploading" || busy) { setNotice(tx("Wait for the current upload or answer to finish, then drop again.")); return; }
    setIntake({ files: plans, mode: projectId ? "add" : "start", name: nameFromFile(plans[0].name), stage: "offer", progress: null, error: "", projectId: null });
  };
  const runIntake = async (it) => {
    setIntake({ ...it, stage: "uploading", error: "", progress: null });
    // the sample project keeps its own set: plans dropped while it is open start a project of their own (customer
    // 2026-12-05: they were listed in the sample but never read, and the Assistant said they were not in the set)
    let pid = it.projectId || (it.mode === "add" && projectId !== "demo-tour" ? projectId : null);
    try {
      if (!pid) {
        const rec = await api.createProject({ name: (it.name || "").trim() || "New project" });
        pid = rec.id;
        // the panel follows the new project, keeping this conversation on screen
        followRef.current = pid; scopeRef.current = pid; nav(projectHref(pid));
        it = { ...it, projectId: pid };
        setIntake((x) => (x ? { ...x, projectId: pid } : x));
      }
      const r = await api.uploadDocuments(pid, it.files, (p) => setIntake((x) => (x ? { ...x, progress: p } : x)), it.documentType || 'unknown');
      // nothing stored (not a readable PDF, already in this project): the card says why instead of reading an empty set
      const outcome = uploadOutcome(r, it.files);
      if (!outcome.stored) throw new Error(outcome.message || tx("The upload failed."));
    } catch (err) {
      setIntake((x) => (x ? { ...x, stage: "error", error: err?.message || tx("The upload failed.") } : x));
      return;
    }
    window.dispatchEvent(new CustomEvent("otp:assistant-wrote", { detail: { projectId: pid } }));
    setIntake(null);
    run({ text: introMessage({ mode: it.mode, name: it.name, files: it.files, documentType:it.documentType || 'unknown' }), projectOverride: pid });
  };
  // A plan set picked or pasted into the composer (over the chat's PDF limit, several PDFs, a .zip) takes the same
  // chunked route as a panel drop. In an open project it uploads at once: the person already chose to send it here;
  // with no project open, the "Start a project" offer names it first.
  const onComposerPlans = (files) => {
    if (intake?.stage === "uploading") { setNotice(tx("Wait for the current upload to finish, then add these.")); return; }
    const it = { files, mode: projectId ? "add" : "start", name: nameFromFile(files[0].name), stage: "offer", progress: null,
                 error: "", projectId: null, documentType: "unknown" };
    if (projectId) runIntake(it);
    else setIntake(it);
  };

  // ── resize (drag the left edge) ─────────────────────────────────────────────
  const dragRef = useRef(null);
  const onResizeDown = (e) => {
    if (narrow || e.button !== 0) return;
    e.preventDefault();
    dragRef.current = { x: e.clientX, w: width };
    const move = (ev) => setPref({ width: clampWidth(dragRef.current.w + (dragRef.current.x - ev.clientX), window.innerWidth) });
    const up = () => { window.removeEventListener("pointermove", move); window.removeEventListener("pointerup", up); document.body.classList.remove("as-resizing"); };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
    document.body.classList.add("as-resizing");
  };
  const onResizeKey = (e) => {
    if (e.key === "ArrowLeft") { e.preventDefault(); setPref({ width: clampWidth(width + 24, vw) }); }
    if (e.key === "ArrowRight") { e.preventDefault(); setPref({ width: clampWidth(width - 24, vw) }); }
  };

  // the set's own schedules once the Plan Indexer has read it: what was read, shown without a question, and questions about
  // this set in place of the generic ones (lib/setReadStarters.js). Read once per project; nothing is charged until a click.
  const [setRead, setSetRead] = useState({ facts: [], starters: [] });
  useEffect(() => {
    if (!projectId) { setSetRead({ facts: [], starters: [] }); return undefined; }
    let live = true;
    api.scopeTables(projectId).then((d) => { if (live) setSetRead(setReadStarters(d)); }).catch(() => {});
    return () => { live = false; };
  }, [projectId]);
  const sheetLabel = where && where.projectId === projectId ? (where.sheetLabel || (where.sheetId || "").replace(/\.pdf(#|$)/i, "$1") || where.page || '') : '';
  const starters = !projectId ? [
    { title: tx("Bring my rates"), prompt: 'Help me import my company rates. Explain where to upload them and how to review the mapping and rejected rows. Read my current library before suggesting changes.' },
    { title: tx("Build an assembly"), prompt: 'Help me describe a reusable assembly. Explain how to start a draft in the Assemblies section and which inputs I need. Do not invent prices or production rates.' },
    { title: tx("First estimate"), prompt: 'Help me get to my first useful estimate using my existing rates and standard documents. Read my current setup and suggest the next useful step.' },
  ] : where?.page && !where?.sheetId ? [
    { title: tx("Explain the work"), prompt: 'Explain the saved work on this page and its unresolved inputs. Read current project records and cite evidence.' },
    // The card shows its prompt: plain words, never tool names (live 2026-10-20: "…with get_estimate_review_context…").
    // "pre-bid review" is what gives the turn its review tools (agent_runtime/tool_catalog.py).
    { title: tx("Check before bidding"), prompt: "Do a pre-bid review: read the current estimate and the source documents, and save each concern with its citation. Say what you checked and what you didn't. Don't change quantities or prices." },
  ] : setRead.starters.length ? setRead.starters : STARTERS;
  const noKey = keyState === "missing";
  const mac = useMemo(() => /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent || ""), []);
  const shortcut = mac ? "⌘J" : "Ctrl J";
  // the top bar's slot when the page has one; the right rail otherwise (the canvas, whose dock opens the assistant)
  const topSlot = useSyncExternalStore(subscribeAssistantSlot, getAssistantSlot);

  if (!available) return null;
  // no launcher in the page's top bar (owner 2026-12-21: "we dont need the assistant on that top bar anymore"); those
  // pages open it with the shortcut or their own Ask the assistant button, the canvas from its dock
  if (!open && topSlot) return null;
  if (!open) {
    return createPortal(
      <button type="button" data-tour="assistant" className={`as-launcher${topSlot ? " as-launcher-top" : ""}${nudge || unread || busy ? " has-nudge" : ""}`} onClick={() => setPref({ open: true })}
        title={`${prod.assistant} (${shortcut})${busy ? " " + tx("— still working") : unread ? " " + tx("— your answer is ready") : ""}`}
        aria-label={tx("Open {{assistant}}{{v1}}", { assistant: prod.assistant, v1: nudge ? " " + tx("— finished reading your plans") : unread ? " " + tx("— your answer is ready") : busy ? " " + tx("— still working") : "" })}>
        <span className="as-launcher-ico"><ScanStar size={18} working={busy} /></span>
        <span>{prod.assistant}</span>
        {(nudge || unread) && <span className="as-launcher-dot" aria-hidden="true" />}
        <kbd>{shortcut}</kbd>
      </button>,
      topSlot || rightRail(),
    );
  }

  return (
    <aside ref={float.panelRef} className={`as-panel ph-mask ot-panel-modern${narrow ? " as-panel-narrow" : (float.floating ? float.rect.w : width) < 400 ? " as-panel-slim" : ""}${float.floating ? " as-floating ot-floating" : ""}`}
      style={narrow ? undefined : float.floating ? float.style : { width }} aria-label={prod.assistant} {...float.windowProps}
      onDragOver={onPanelDragOver} onDragLeave={onPanelDragLeave} onDrop={onPanelDrop}>
      <DockGhost float={float} />
      <ResizeEdges float={float} />
      {dropping && (
        <div className="as-dropzone" aria-hidden="true">
          <div>{Ico.attach(22)}<strong>{projectId ? tx("Drop plans to add them to this project") : tx("Drop plans to start a project")}</strong><small>{tx("PDF plan sets of any size")}</small></div>
        </div>
      )}
      {!narrow && !float.floating && <div className="as-resize" role="separator" aria-orientation="vertical" aria-label={tx("Resize the assistant panel")} tabIndex={0}
        aria-valuenow={width} aria-valuemin={340} aria-valuemax={Math.max(340, Math.min(900, Math.floor(vw * 0.7)))}
        onPointerDown={onResizeDown} onKeyDown={onResizeKey} onDoubleClick={() => setPref({ width: DEFAULT_W })} />}

      <header className="as-head" onPointerDown={float.onHeaderPointerDown} onDoubleClick={float.onHeaderDoubleClick} data-float-handle={!narrow || undefined}
        title={narrow ? undefined : float.floating ? tx("Drag to move · double-click to minimize · drop on the right edge to dock") : tx("Drag off the side to float")}>
        {!narrow && <Grip />}
        <span className="as-head-mark"><ScanStar size={18} working={busy} /></span>
        <div className="as-head-title">
          <div className="as-head-name">{prod.assistant}</div>
          <div className="as-head-ctx" title={projectId ? `${projectName || tx("This project")}${sheetLabel ? ` · ${sheetLabel}` : ""}` : tx("No project open")}>
            {projectId ? <>{projectName || tx("This project")}{sheetLabel && <span className="as-ctx-sheet"> · {sheetLabel}</span>}</> : tx("Company Library · reviewed drafts")}
          </div>
        </div>
        <div className="as-head-tools">
          <button type="button" className="as-icon-btn" title={tx("New chat")} aria-label={tx("New chat")} onClick={newChat} disabled={busy}>{Ico.plus(16)}</button>
          <span className="ot-menu-wrap" ref={headMenu.ref}>
            <button type="button" className={`as-icon-btn${headMenu.open ? " is-on" : ""}`} aria-label={tx("More assistant options")} aria-haspopup="menu" aria-expanded={headMenu.open}
              title={tx("More")} onClick={() => headMenu.setOpen((v) => !v)}><MoreIcon /></button>
            {headMenu.open && (
              <div className="ot-menu ot-menu-modern" role="menu" aria-label={tx("Assistant options")}>
                <button type="button" role="menuitem" className="ot-menu-item" aria-label={tx("Conversations")} onClick={() => { headMenu.setOpen(false); setHistoryOpen((v) => !v); refreshList(); }}>
                  {Ico.history(15)}<span>{tx("Conversations")}</span></button>
                <button type="button" role="menuitemcheckbox" aria-checked={!!prefs.readAloud} className="ot-menu-item" aria-label={tx("Read answers aloud")} disabled={!("speechSynthesis" in window)}
                  onClick={() => setPref({ readAloud: !prefs.readAloud })}>{prefs.readAloud ? Ico.speaker(15) : Ico.speakerOff(15)}<span>{tx("Read answers aloud")}</span>{prefs.readAloud && <span className="ot-menu-hint">{tx("On")}</span>}</button>
                <button type="button" role="menuitemcheckbox" aria-checked={!!prefs.details} className="ot-menu-item" title={tx("Tool names, the model that answered, the trace and saved run evidence")}
                  onClick={() => setPref({ details: !prefs.details })}>{Ico.spark(15)}<span>{tx("Developer details")}</span>{prefs.details && <span className="ot-menu-hint">{tx("On")}</span>}</button>
                {projectId && <button type="button" role="menuitem" className="ot-menu-item" onClick={() => { headMenu.setOpen(false); setPermissionOpen(true); }}>
                  {Ico.key(15)}<span>{tx("Agent fixes to kept takeoff…")}</span></button>}
                {!narrow && <div className="ot-menu-sep" role="separator" />}
                {!narrow && <button type="button" role="menuitem" className="ot-menu-item" aria-label={float.floating ? tx("Dock the assistant") : tx("Float the assistant")}
                  onClick={() => { headMenu.setOpen(false); float.toggle(); }}><FloatIcon floating={float.floating} />
                  <span>{float.floating ? tx("Dock on the right") : tx("Float as a window")}</span><span className="ot-menu-hint">{tx("or drag the title")}</span></button>}
                {float.floating && <button type="button" role="menuitem" className="ot-menu-item" onClick={() => { headMenu.setOpen(false); float.toggleMinimized(); }}>
                  <FloatIcon floating={false} /><span>{float.minimized ? tx("Restore window") : tx("Minimize window")}</span><span className="ot-menu-hint">{tx("double-click title")}</span></button>}
                <div className="ot-menu-sep" role="separator" />
                <button type="button" role="menuitem" className="ot-menu-item" onClick={() => { headMenu.setOpen(false); setHelpOpen(true); }}>
                  <span className="as-menu-glyph" aria-hidden="true">?</span><span>{tx("Shortcuts, / requests and @ mentions")}</span></button>
              </div>
            )}
          </span>
          <button type="button" className="as-icon-btn" title={tx("Collapse ({{shortcut}})", { shortcut })} aria-label={tx("Collapse the assistant")} onClick={() => setPref({ open: false })}>{Ico.collapse(16)}</button>
        </div>
      </header>
      {projectId && <AgentCorrectionPermission projectId={projectId} open={permissionOpen} onOpenChange={setPermissionOpen} />}
      {helpOpen && (
        <div className="as-help" role="dialog" aria-label={tx("Shortcuts")}>
          <dl>
            <dt><kbd>/</kbd></dt><dd>{tx("Start with a ready request (take off, count, check a schedule, draft an RFI…)")}</dd>
            <dt><kbd>@</kbd></dt><dd>{tx("Point at a sheet, schedule or condition")}</dd>
            <dt><kbd>↑</kbd></dt><dd>{tx("Edit your last message (sending replaces it)")}</dd>
            <dt><kbd>{tx("Enter")}</kbd> · <kbd>{tx("Shift")}</kbd>+<kbd>{tx("Enter")}</kbd></dt><dd>{tx("Send · new line")}</dd>
            <dt><kbd>{mac ? "⌘" : "Ctrl"}</kbd>+<kbd>{tx("J")}</kbd></dt><dd>{tx("Show or hide the assistant")}</dd>
            <dt><kbd>{tx("Esc")}</kbd></dt><dd>{tx("Close a list or a preview")}</dd>
          </dl>
          <button type="button" className="as-help-close" onClick={() => setHelpOpen(false)}>{tx("Close")}</button>
        </div>
      )}

      {historyOpen && (
        <div className="as-history" role="dialog" aria-label={tx("Conversations")}>
          <div className="as-history-head">{projectId ? tx("Conversations in this project") : tx("Library conversations")}</div>
          {convs.length > 3 && <input className="as-history-search" type="search" aria-label={tx("Search conversations")} placeholder={tx("Search conversations…")}
            value={historyQuery} onChange={(e) => setHistoryQuery(e.target.value)} />}
          {convs.length === 0 && <div className="as-history-empty">{tx("Nothing saved yet.")}</div>}
          {convs.length > 0 && historyQuery && !convs.some((c) => String(c.title || "").toLowerCase().includes(historyQuery.toLowerCase())) &&
            <div className="as-history-empty">{tx("No conversation title matches “")}{historyQuery}”.</div>}
          {convs.filter((c) => !historyQuery || String(c.title || "").toLowerCase().includes(historyQuery.toLowerCase())).map((c) => (
            <div key={c.id} className={`as-history-row${c.id === convId ? " is-current" : ""}`}>
              <button type="button" onClick={() => { setHistoryOpen(false); loadConversation(c.id); }} disabled={busy}>
                <span className="as-history-title">{c.title}</span>
                <span className="as-history-meta">{c.turns}{" "}{tx("message")}{c.turns === 1 ? "" : "s"} · {new Date((c.updated || 0) * 1000).toLocaleDateString(appLocale(), { month: "short", day: "numeric" })}</span>
              </button>
              <button type="button" className="as-icon-btn" aria-label={tx("Delete {{title}}", { title: c.title })} title={tx("Delete")} onClick={() => deleteConv(c.id)} disabled={busy}>{Ico.trash(14)}</button>
            </div>
          ))}
        </div>
      )}

      {projectId === "demo-tour" && (
        // the sample's answers are recorded (modules/demo_tour.py seed_sample_chat): say so, and offer the real thing on the
        // person's own plans (onboarding 2026-12-02: estimators judge AI on their own drawings)
        <div className="as-banner as-banner-sample" data-testid="assistant-sample-banner">
          <span>{tx("Sample project: these answers were recorded from the sample's sheets.")}</span>
          <button type="button" className="as-btn as-btn-quiet" onClick={() => nav("/projects/start")}>{tx("Try it on your own plans")}</button>
        </div>
      )}
      {!online && <div className="as-banner as-banner-warn">{Ico.offline(14)}{" "}{tx("You're offline. The assistant needs a connection; manual takeoff keeps working.")}</div>}

      <div className="ot-sr" role="status" aria-live="polite" aria-atomic="true">{announce}</div>
      <div className="as-scroll" ref={scrollRef} onScroll={onScroll} role="log" aria-live="off" aria-label={tx("Conversation")} aria-busy={busy || undefined}>
        {turns.length === 0 && (
          <div className="as-empty">
            {cardMissing || (noKey && ka.signed_in && marketOpen) ? (
              <div className="as-nokey as-nocard" data-testid="assistant-needs-card">
                <AddCardCard kind={cardMissing ? "assistant" : "models"} />
                <p className="as-muted">{tx("Have your own AI subscription? Connect your agent to OpenTakeoff's MCP server instead.")}</p>
                {projectId && <button type="button" className="as-btn as-btn-quiet" onClick={() => launch({})}>{tx("Open AI takeoff")}</button>}
              </div>
            ) : noKey ? (
              <div className="as-nokey">
                <ScanStar size={40} reach={2.4} rows={15} working className="as-hello-star" title={tx("OpenTakeoff assistant")} />
                {ka.signed_in ? <>
                  <h3>{tx("Add Kentucky AI models")}</h3>
                  <p>{tx("The assistant runs on your company's Kentucky AI models. There is no key to add.")}</p>
                </> : <>
                  <h3>{tx("Sign in to Kentucky AI")}</h3>
                  <p>{tx("Sign in to Kentucky AI to use AI features. The assistant runs on your company's Kentucky AI account; there is no key to add.")}</p>
                </>}
                <AddFeatureAction feature="hosted_models" className="as-btn as-btn-primary" />
                <p className="as-muted">{tx("Have your own AI subscription? Connect your agent to OpenTakeoff's MCP server instead.")}</p>
                <p className="as-muted">{tx("Measuring on the canvas, conditions, estimates and exports work without it.")}</p>
                {projectId && <button type="button" className="as-btn as-btn-quiet" onClick={() => launch({})}>{tx("Open AI takeoff")}</button>}
              </div>
            ) : (
              <>
                <div className="as-hello">
                  <ScanStar size={44} reach={2.4} rows={15} working className="as-hello-star" />
                  <h3>{projectId ? tx("What should we work on?") : tx("Let’s set up your estimating library")}</h3>
                  <p>
                    {projectId
                      ? tx("Ask about this page, trace a requirement, or review your estimate. I’ll read current records, cite evidence and keep changes available for your review.")
                      : tx("Upload rates in Cost items or Labor & crews, and bid sheets in their own section. Plans and specifications stay in your project. I can help with mapping, errors and assembly drafts.")}
                  </p>
                  {projectId && setRead.facts.length > 0 && (
                    <ul className="as-muted" data-set-read>{setRead.facts.map((f) => <li key={f}>{f}</li>)}</ul>
                  )}
                </div>
                <div className="as-starters">
                  {starters.map((s) => (
                    <button key={s.title} type="button" className="as-starter" disabled={busy && !s.launch}
                      onClick={() => (s.launch ? launch(s.launch) : s.prompt.endsWith(" ") ? composerRef.current?.setText(s.prompt) : send({ text: s.prompt, label: s.title }))}>
                      <strong>{s.title}</strong>
                      <span>{s.prompt.trim()}{s.prompt.endsWith(" ") ? "…" : ""}</span>
                    </button>
                  ))}
                </div>
              </>
            )}
          </div>
        )}
        {turns.map((t, i) => (
          <Turn key={t.id || i} turn={t} details={!!prefs.details} isLast={i === turns.length - 1} busy={busy} jobs={jobs}
            projectId={projectId} conversationId={convId}
            onRetry={retry} onChip={(request) => run(typeof request === "string" ? { text: request } : request)} onOpenCanvas={openCanvas} onOpenProject={openProject}
            onDownload={doDownload} onSettings={goSettings} canSettings={isManager} onOpenCitation={openCitation} who={owner} sheetRefs={sheetRefs} />
        ))}
      </div>

      {awayFromEnd && turns.length > 0 && <button type="button" className="as-jump" onClick={jumpToEnd}>{busy ? tx("↓ Follow the answer") : "↓ Latest"}</button>}
      {nudge && (
        <div className={`as-offer as-offer-${nudge.ok ? "ok" : "bad"}`} role="status">
          <span className="as-offer-text">{nudge.mode === "index" ? (nudge.ok ? tx("Documents indexed.") : tx("Indexing stopped.")) : (nudge.ok ? tx("Done reading your plans.") : tx("Reading your plans stopped."))}{nudge.message ? ` ${nudge.message}` : ""}</span>
          <span className="as-offer-actions">
            {/* the next step acts in the app: open the sheets and the takeoff launcher, or the documents to see what
                stopped — no chat message (audit #22) */}
            {nudge.projectId === projectId
              ? nudge.ok
                ? <button type="button" className="as-btn as-btn-primary" onClick={() => { setNudge(null); launch({}); }}>{tx("Start AI takeoff")}</button>
                : <button type="button" className="as-btn as-btn-primary" onClick={() => { setNudge(null); nav(`${projectHref(projectId)}#docs`); }}>{tx("See what stopped")}</button>
              : <button type="button" className="as-btn as-btn-primary" onClick={() => { openProject(nudge.projectId); setNudge(null); }}>{tx("Open project")}</button>}
            <button type="button" className="as-icon-btn" aria-label={tx("Dismiss")} onClick={() => setNudge(null)}>{Ico.close(12)}</button>
          </span>
        </div>
      )}

      {intake && (
        <div className={`as-offer as-intake${intake.stage === "error" ? " as-offer-bad" : ""}`} role="group" aria-label={tx("Plans to upload")}>
          {intake.stage === "offer" && (
            <>
              <span className="as-offer-text">
                {intake.mode === "add"
                  ? tx("Add these {{length}} plan{{v1}} to {{v2}}?", { length: intake.files.length, v1: intake.files.length === 1 ? "" : "s", v2: projectName || tx("this project") })
                  : tx("Start a project from {{v1}}?", { v1: intake.files.length === 1 ? tx("this plan") : tx("these {{length}} plans", { length: intake.files.length }) })}
                <small>{namesList(intake.files, 3)} · {mb(totalBytes(intake.files))}{" "}{tx("MB")}</small>
              </span>
              {intake.mode === "start" && (
                <input className="as-intake-name" aria-label={tx("Project name")} value={intake.name} maxLength={120}
                  onChange={(e) => setIntake((x) => ({ ...x, name: e.target.value }))}
                  onKeyDown={(e) => { if (e.key === "Enter" && intake.name.trim()) runIntake(intake); }} />
              )}
              <label>{tx("Upload as")}{" "}<select aria-label={tx("Upload document type")} value={intake.documentType || 'unknown'}
                onChange={e=>setIntake(x=>({...x,documentType:e.target.value}))}>
                <option value="unknown">{tx("Unclassified documents")}</option><option value="specification">{tx("Specifications")}</option>
                <option value="drawing">{tx("Drawings")}</option><option value="reference">{tx("Reference")}</option>
              </select></label>
              <span className="as-offer-actions">
                <button type="button" className="as-btn as-btn-primary" disabled={intake.mode === "start" && !intake.name.trim()} onClick={() => runIntake(intake)}>
                  {intake.mode === "add" ? tx("Add plans") : tx("Start project")}</button>
                <button type="button" className="as-btn as-btn-quiet" onClick={() => setIntake(null)}>{tx("Cancel")}</button>
              </span>
            </>
          )}
          {intake.stage === "uploading" && (() => {
            const v = progressView(intake.progress, intake.files);
            return (
              <div className="as-intake-prog" role="status">
                <span className="as-offer-text">{intake.projectId || intake.mode === "add" ? tx("Uploading your plans") : tx("Starting the project")}<small>{v.label}</small></span>
                <div className="as-job-bar as-job-bar-det" role="progressbar" aria-valuenow={v.pct} aria-valuemin={0} aria-valuemax={100}><span style={{ width: `${v.pct}%` }} /></div>
              </div>
            );
          })()}
          {intake.stage === "error" && (
            <>
              <span className="as-offer-text">{tx("The upload didn't finish.")}<small>{intake.error}</small></span>
              <span className="as-offer-actions">
                <button type="button" className="as-btn as-btn-primary" onClick={() => runIntake(intake)}>{Ico.retry(13)}{" "}{tx("Retry")}</button>
                <button type="button" className="as-btn as-btn-quiet" onClick={() => setIntake(null)}>{tx("Cancel")}</button>
              </span>
            </>
          )}
        </div>
      )}

      {indexWait && (
        <div className="as-notice" role="status" data-index-wait>
          <span>{tx("Waiting for the drawings to finish reading. Your request runs as soon as they're done.")}</span>
          <button type="button" className="as-link-btn" onClick={() => setIndexWait(null)}>{tx("Don't run it")}</button>
        </div>
      )}
      {notice && (
        <div className="as-notice" role="status">
          <span>{notice}</span>
          {queuedSendRef.current && <button type="button" className="as-link-btn" onClick={() => { queuedSendRef.current = null; setNotice(""); }}>{tx("Don't send it")}</button>}
          <button type="button" aria-label={tx("Dismiss")} onClick={() => setNotice("")}>{Ico.close(12)}</button>
        </div>
      )}

      <Composer ref={composerRef} free={free} busy={busy && !restoring} disabled={!online} noKey={noKey ? { signedOut: !ka.signed_in } : cardMissing ? { needsCard: true } : null} speaking={speaking} holdVoice={!open} dropping={dropping}
        placeholder={projectId ? tx("Ask about this project — / for requests, @ for a sheet") : tx("Ask about rates, imports or assemblies…")}
        onSend={({ text, attachments, mentions }) => send({ text, attachments, mentions })} onStop={stop} onNotice={setNotice}
        getMentionSources={projectId ? getMentionSources : null} onEditLast={editLast} editing={editingLast} onPlanFiles={onComposerPlans}
        onCancelEdit={() => { setEditingLast(false); composerRef.current?.setText(""); }} />
    </aside>
  );
}
