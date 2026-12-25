// SheetGallery — the gallery-first plan-set view (thumbnail overview).
// Thumbnails of every sheet in the project; a card click opens the sheet, its
// checkbox (or ⌘/Ctrl-click, ⇧-click for a range) selects one or several (pick
// order = left-to-right), open as tabs or side-by-side. UI rewrite 2026-10-30
// (audit #48, #13): denser default cards, "No sheets match", an inline level
// field, an Unscaled badge and "Use detected scales" on the selected sheets. Thumbnails render
// lazily through the SAME pdf.js document cache the canvas uses (getDoc), one
// at a time, and yield while the canvas is rastering a full sheet.
import PageTools from "./PageTools.jsx";
import SheetTree from "./SheetTree.jsx";
import React, { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import SheetPreview from "./SheetPreview.jsx";
import PlanIndexChip from "./PlanIndexChip.jsx";
import { AvatarStack } from "./presence/Avatar.jsx";
import { Icon } from "../brand/icons.jsx";
import { parseSheetKey, MAX_GROUP, MAX_OPEN_AT_ONCE } from "../lib/sheets.js";
import { toast } from "../lib/toast.js";
import { scaleFromSuggestion, scaleFromIndexRow } from "../lib/servedPlanText.js";
import { api } from "../api.js";
import { freePlanReading } from "../lib/planContentGate.js";
import { thumbKey, getThumb, putThumb } from "../lib/thumbstore.js";
import { authedFetch } from "../authToken.js";
import { detectedScalePlan } from "../lib/scaleCheck.js";
import { classifySheet, formatDisciplineLabel, formatSheetTypeLabel } from "../lib/sheetClassifier.js";
import { tx } from "../i18n/index.js";
import { issueChip, matchByText } from "../lib/revisionText.js";
import { Tx } from "../i18n/Tx.jsx";
import { uploadOutcome } from "../lib/uploadRefusals.js";
import { platformShortcut } from "../lib/canvasFeedback.js";

const SIZE_KEY = "otp.gallery.size";
const readSize = () => { try { const v = localStorage.getItem(SIZE_KEY); return ["small", "medium", "large", "tree"].includes(v) ? v : "small"; } catch { return "small"; } };
// Persist extracted page text snippets across SheetGallery unmount/remount so reopening via "Sheets" or "Browse as pictures" keeps classifications instant.
const pageTextMemoryCache = new Map();

const THUMB_W = 640;
const SERVER_THUMB_TIMEOUT_MS = 100000;
const SERVER_RETRIES = 2;
// Rasterize at the card's DEVICE pixels (retina-crisp), clamped at 2× — the
// old 1× JPEG is why gallery linework read as mush on every retina display.
const thumbPixelWidth = () =>
  Math.round(THUMB_W * Math.min(Math.max(window.devicePixelRatio || 1, 1), 2));

export default function SheetGallery({
  sheets, order = null, getDoc, scales, scaleOrigins = {}, detectedScales, shapes, labels, onLabel, onDetect, presence = null,
  thumbCacheRef, busyRef, openTabs, onOpen, onClose, canClose,
  // stitches (OT #161 port): persisted match-line composites — created from a
  // 2..MAX_GROUP selection, reopened/deleted from the strip below the grid
  stitches = [], stitchBusy = false, onStitch, onOpenStitch, onDeleteStitch,
  levels = {}, onAssignLevel, onApplyScales,
  badgeFor = null,   // (key) => a claim/lock badge (components/SheetCoordination.jsx)
  // revisions P0: PAGE-level lineage from the addendum records ({sheet_id:
  // {sheet_no, rev, revises, superseded_by, addendum_label, status, confirmed}})
  // and the Addenda panel opener
  pageRevs = {}, onAddenda,
  // more plans for a project that already has a set: the canvas's own upload (the blank canvas's drop path); absent on a
  // read-only seat. addPlansNote: its progress or error, said beside the button
  onAddPlans = null, addPlansNote = "",
  // Find in drawings opener (components/PlanSearch.jsx)
  onFind, onOpenSchedule,
  // the project — the plan-set index (components/PlanIndexChip.jsx) is read for it
  projectId, planIndex,
  // PDF page tools (phase 5): (body) => Promise<server reply>; absent = no page tools (read-only seats)
  onPageTool = null,
  onRemoveFile = null,
}) {
  // what the backend's plan-set index read: sheet numbers and scales for every
  // page, before a single thumbnail is rasterized
  const indexed = React.useMemo(
    () => Object.fromEntries((planIndex?.sheets || []).map((s) => [s.sheet_id, s])), [planIndex]);
  // hand the canvas what the index read — tab labels and scale suggestions —
  // for sheets the thumbnails haven't reached yet (a thumbnail's own read still
  // wins: it fills labels/detectedScales first, and these only fill gaps)
  useEffect(() => {
    for (const s of planIndex?.sheets || []) {
      if (s.sheet_no && !labels[s.sheet_id]) onLabel?.(s.sheet_id, s.sheet_no);
      if (s.scale && !detectedScales[s.sheet_id]) onDetect?.(s.sheet_id, s.scale);
    }
    // labels/detectedScales are read as of this index, not re-run on each label
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [planIndex]);
  const [previewSheet, setPreviewSheet] = useState(null);
  // a project with no plans: its plan set can be picked right here, on the empty canvas (then the canvas reloads with it)
  const [planUpload, setPlanUpload] = useState("");
  const planPick = useRef(null);
  const uploadPlansHere = async (files) => {
    if (!files.length || !projectId) return;
    setPlanUpload(tx("Uploading…"));
    try {
      const r = await api.uploadDocuments(projectId, files, null, "unknown");
      // nothing stored (not a readable PDF, already in this project): say so, never reload onto the same empty gallery
      const outcome = uploadOutcome(r, files);
      if (!outcome.stored) { setPlanUpload(""); toast(outcome.message || tx("The upload didn't finish. Try again."), { tone: "danger", key: "canvas-plan-upload" }); return; }
      window.location.assign(`/projects/${encodeURIComponent(r?.project_id || projectId)}/canvas`);
    } catch (e) { setPlanUpload(""); toast(e.message || tx("The upload didn't finish. Try again."), { tone: "danger", key: "canvas-plan-upload" }); }
  };
  const previewOpenRef = useRef(false);
  previewOpenRef.current = !!previewSheet;
  const closePreview = useCallback(() => setPreviewSheet(null), []);
  const [previewSize, setPreviewSizeRaw] = useState(readSize);
  const setPreviewSize = (v) => { setPreviewSizeRaw(v); try { localStorage.setItem(SIZE_KEY, v); } catch { /* this tab only */ } };
  const [levelDraft, setLevelDraft] = useState(null);     // the inline level field (replaced window.prompt)
  const [scalePlan, setScalePlan] = useState(null);       // "Use detected scales" — one row per selected sheet
  const [pageTools, setPageTools] = useState(false);      // the page tools section (rotate / move / extract / delete / merge)
  const lastPickRef = useRef("");
  const [query, setQuery] = useState("");
  const [stitchError, setStitchError] = useState("");
  const [pages, setPages] = useState({});   // file -> numPages (as discovered)
  const [pageTexts, setPageTexts] = useState(() => {
    const init = {};
    const prefix = `${projectId || ""}:`;
    for (const [ck, val] of pageTextMemoryCache) {
      if (ck.startsWith(prefix)) init[ck.slice(prefix.length)] = val;
    }
    return init;
  });  // sheet_key -> extracted text snippet for local classification
  const setPageText = useCallback((key, snippet) => {
    if (!snippet) return;
    pageTextMemoryCache.set(`${projectId || ""}:${key}`, snippet);
    setPageTexts((prev) => (prev[key] === snippet ? prev : { ...prev, [key]: snippet }));
  }, [projectId]);
  const [sel, setSel] = useState([]);
  // A specs BOOK is not takeoff paper. A typical set carries 19 plan sheets and a 77-page
  // specification book, and the gallery rasterized all 96 — ~80% of the wait was thumbnails of
  // pages nobody measures. Specs stay one click away instead of in the critical path.
  const [showSpecs, setShowSpecs] = useState(false);
  const [, bump] = useState(0);
  const seqRef = useRef(0);
  const queueRef = useRef([]);
  const pumpingRef = useRef(false);
  const obsRef = useRef(null);
  const galleryRef = useRef(null);
  // pump() is captured once by the IntersectionObserver effect, so it reads
  // the CURRENT sheet manifest (for sha-addressed thumb keys) through a ref
  const sheetsRef = useRef(sheets);
  sheetsRef.current = sheets;
  // the shown pages in drawing order (set below), for the background fill, and
  // pages whose raster threw, so neither the fill nor the observer retries them
  const keysRef = useRef([]);
  const failedRef = useRef(new Set());
  const aliveRef = useRef(true);
  // pages whose picture came from the server, still to have their sheet number and scale read from the PDF text
  const textQueueRef = useRef([]);
  const inFlightRef = useRef(new Set());   // pages a worker is drawing now: the background fill does not draw them twice
  // server draws that answered "busy" (503 / no answer in time), per page: asked again later, behind the rest of the
  // queue, before the browser falls back to downloading and drawing the whole PDF itself
  const retriesRef = useRef(new Map());

  // enumerate: page counts come from the sheets manifest when the backend has
  // them (it backfills sha-cached counts after the first visit), so a warm
  // gallery lays out its full grid without opening a single PDF. Files the
  // manifest can't answer for fall back to the shared doc cache as before.
  useEffect(() => {
    const seq = ++seqRef.current;
    const known = {};
    const missing = [];
    for (const s of sheets) {
      if (s.pages > 0) known[s.name] = s.pages;
      else missing.push(s);
    }
    if (Object.keys(known).length) setPages((m) => ({ ...known, ...m }));
    (async () => {
      for (const s of missing) {
        try {
          const pdf = await getDoc(s.name);
          if (seq !== seqRef.current) return;
          setPages((m) => (m[s.name] ? m : { ...m, [s.name]: pdf.numPages || 1 }));
        } catch { if (seq === seqRef.current) setPages((m) => (m[s.name] !== undefined ? m : { ...m, [s.name]: 0 })); }
      }
    })();
    return () => { seqRef.current++; };
  }, [sheets, getDoc]);

  const isSpec = (sh) => (sh.kind || "") === "spec";
  const specSheets = sheets.filter(isSpec);
  const shownSheets = showSpecs ? sheets : sheets.filter((sh) => !isSpec(sh));
  const specPageCount = specSheets.reduce((n, sh) => n + (pages[sh.name] || 0), 0);
  // an addendum's narrative or form page is not a sheet of the set (B47): it stays in Documents › Addenda / All files
  const allKeys = shownSheets.flatMap((s) => {
    const n = pages[s.name];
    if (!n) return [];
    return Array.from({ length: n }, (_, i) => (i ? `${s.name}#${i + 1}` : s.name)).filter((k) => pageRevs[k]?.status !== "document");
  });
  keysRef.current = allKeys;

  // a one-sheet project has nothing to choose — open it
  const enumerated = shownSheets.length > 0 && shownSheets.every((s) => pages[s.name] !== undefined);
  useEffect(() => {
    if (enumerated && allKeys.length === 1 && openTabs.length === 0) onOpen([allKeys[0]], false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pages]);

  // sequential thumbnail worker — one raster in flight, paused while the
  // canvas itself is rendering a sheet
  const THUMB_CONCURRENCY = 3;
  const pump = async () => {
    if (pumpingRef.current) return;
    pumpingRef.current = true;
    const seq = seqRef.current;
    // A few in flight rather than strictly one. Each thumbnail is an independent pdf.js page
    // render, and the wait was the SUM of all of them; the cap stays small so the canvas's own
    // sheet render (which this still yields to) keeps the CPU it needs.
    // Yield to the canvas's own raster, but only for so long: a busy flag left at "rendering"
    // parked every worker forever and the cards stayed placeholders (walkthrough, Restaurant).
    let yielded = 0;
    const worker = async () => {
    while (queueRef.current.length) {
      if (seq !== seqRef.current || !aliveRef.current) break;
      if (busyRef.current === "rendering" && yielded < 5000) { yielded += 150; await new Promise((r) => setTimeout(r, 150)); continue; }
      const key = queueRef.current.shift();
      if (thumbCacheRef.current.has(key) || failedRef.current.has(key) || inFlightRef.current.has(key)) continue;
      inFlightRef.current.add(key);
      try {
        const { file, page } = parseSheetKey(key);
        const w = thumbPixelWidth();
        const sha = (sheetsRef.current.find((s) => s.name === file) || {}).sha256 || "";
        const tk = thumbKey(sha, page);
        // disk first (OT #335): a warm gallery paints without touching the
        // PDF. A record narrower than this screen wants re-rasters instead of
        // upscaling soft; the stored label/scale ride along so even the
        // title-block read is skipped.
        const rec = await getThumb(tk);
        if (seq !== seqRef.current) break;
        if (rec && rec.w >= w) {
          thumbCacheRef.current.set(key, URL.createObjectURL(rec.blob));
          bump((n) => n + 1);
          if (rec.label && !labels[key]) onLabel(key, rec.label);
          if (rec.det && !detectedScales[key]) onDetect(key, rec.det);
          if (rec.text) setPageText(key, rec.text);
          else textQueueRef.current.push({ key, file, page, tk, w, blob: rec.blob });
          continue;
        }
        // The server's rendering of the page (cached by content hash): no wait for the whole PDF to download and
        // rasterize here. The sheet number and scale are still read from the page text, after the pictures.
        const served = await serverThumb(file, page, w, sha);
        if (seq !== seqRef.current) break;
        if (served instanceof Blob) {
          retriesRef.current.delete(key);
          thumbCacheRef.current.set(key, URL.createObjectURL(served));
          bump((n) => n + 1);
          textQueueRef.current.push({ key, file, page, tk, w, blob: served });
          continue;
        }
        // The server is still drawing it, or its renderers are all busy with a big set: ask again after the rest of
        // the queue rather than pulling the whole PDF into the browser (on a 100-page set that download was the wait).
        const tries = retriesRef.current.get(key) || 0;
        if (served === "busy" && tries < SERVER_RETRIES) {
          retriesRef.current.set(key, tries + 1);
          queueRef.current.push(key);
          continue;
        }
        const pdf = await getDoc(file);
        const pg = await pdf.getPage(page);
        if (seq !== seqRef.current) break;
        const vp1 = pg.getViewport({ scale: 1 });
        const vp = pg.getViewport({ scale: w / vp1.width });
        const c = document.createElement("canvas");
        c.width = Math.ceil(vp.width); c.height = Math.ceil(vp.height);
        await pg.render({ canvasContext: c.getContext("2d"), viewport: vp }).promise;
        // WebP q0.9 beats the old JPEG q0.72 on linework at similar bytes;
        // toBlob answers null where WebP encode is missing — fall to JPEG
        const blob = await new Promise((res) => c.toBlob(res, "image/webp", 0.98))
          || await new Promise((res) => c.toBlob(res, "image/png"));
        if (seq !== seqRef.current) break;
        if (blob) thumbCacheRef.current.set(key, URL.createObjectURL(blob));
        else failedRef.current.add(key);
        bump((n) => n + 1);
        try {
          const tc = await pg.getTextContent();
          const rawTxt = (tc.items || []).map((it) => it.str || "").join(" ");
          if (rawTxt.trim()) {
            const snippet = rawTxt.length > 6000 ? rawTxt.slice(0, 3000) + " " + rawTxt.slice(-3000) : rawTxt;
            setPageText(key, snippet);
          }
        } catch { /* text layer optional */ }
        const { lbl, det } = await servedRead(key);
        if (blob) putThumb(tk, { blob, w, label: lbl, det });
      } catch (err) {
        // destroyed doc on unmount / render-cancel is expected; anything else marks the page so
        // its card says so instead of shimmering forever
        if (seq === seqRef.current && aliveRef.current) {
          failedRef.current.add(key);
          console.warn("[gallery] thumbnail failed", key, err);
          bump((n) => n + 1);
        }
      } finally {
        inFlightRef.current.delete(key);
      }
    }
    };
    await Promise.all(Array.from({ length: THUMB_CONCURRENCY }, worker));
    // Then the title-block read for the pages the server drew — the same read a local raster does, without the
    // raster — once every shown page has its picture. A card that comes into view first still jumps ahead of it.
    const pictureless = () => keysRef.current.some((k) => !thumbCacheRef.current.has(k) && !failedRef.current.has(k));
    while (!queueRef.current.length && !pictureless() && textQueueRef.current.length && seq === seqRef.current && aliveRef.current) {
      const { key, file, page, tk, w, blob } = textQueueRef.current.shift();
      try {
        if (seq !== seqRef.current) break;
        const { lbl, det } = await servedRead(key);
        let snippet = "";
        const idxRow = indexed[key];
        if (!idxRow?.sheet_types || idxRow.sheet_type === "unknown") {
          try {
            const pdf = await getDoc(file);
            const pg = await pdf.getPage(page);
            if (seq !== seqRef.current) break;
            const tc = await pg.getTextContent();
            const rawTxt = (tc.items || []).map((it) => it.str || "").join(" ");
            if (rawTxt.trim()) {
              snippet = rawTxt.length > 6000 ? rawTxt.slice(0, 3000) + " " + rawTxt.slice(-3000) : rawTxt;
              setPageText(key, snippet);
            }
          } catch { /* text layer optional */ }
        }
        putThumb(tk, { blob, w, label: lbl, det, ...(snippet ? { text: snippet } : {}) });
      } catch (err) {
        if (seq === seqRef.current && aliveRef.current) console.warn("[gallery] sheet text failed", key, err);
      }
    }
    pumpingRef.current = false;
    if (!aliveRef.current) return;
    // Keys left behind by a manifest refresh (seq bump) used to wait for the next scroll, and
    // cards scrolled past or jumped over were never queued at all. Once the visible cards are
    // done, fill the rest of the shown set in drawing order; the observer still jumps a card
    // that comes into view to the front of the queue.
    if (!queueRef.current.length) {
      queueRef.current = keysRef.current.filter((k) => !thumbCacheRef.current.has(k) && !failedRef.current.has(k));
    }
    if (queueRef.current.length || textQueueRef.current.length) setTimeout(pump, 0);
  };
  // A card's title-block number and printed scale: the summary row (the Plan Indexer's reads, or without it the free
  // open-source readers'), the scale from GET canvas/plan-scale when the row has none. The browser reads no page text.
  // Free (lib/planContentGate.js FREE_PLAN_READS).
  const servedRead = async (key) => {
    let lbl = null, det = null;
    if ((labels[key] && detectedScales[key]) || !(await freePlanReading())) return { lbl, det };
    const row = indexed[key];
    if (row?.sheet_no) { lbl = String(row.sheet_no); if (!labels[key]) onLabel(key, lbl); }
    det = scaleFromIndexRow(row);
    if (!det && projectId && !detectedScales[key]) {
      try { det = scaleFromSuggestion((await api.planScale(projectId, key))?.suggestion); } catch { det = null; }
    }
    if (det && !detectedScales[key]) onDetect(key, det);
    return { lbl, det };
  };
  // A Blob, "busy" (503 or no answer in time: ask again later) or null (draw it here). The wait outlasts the
  // server's own render timeout (sheet_thumbs.RENDER_TIMEOUT_S, 90 s): the old 30 s abort gave up on draws the server
  // went on to finish and cache, and every one of those pages then downloaded the whole PDF.
  const serverThumb = async (file, page, w, sha) => {
    if (!projectId) return null;
    try {
      const r = await authedFetch(`/api/projects/${encodeURIComponent(projectId)}/canvas/thumb/${encodeURIComponent(file)}?page=${page}&w=${w}${sha ? `&v=${sha}` : ""}`,
        { signal: AbortSignal.timeout(SERVER_THUMB_TIMEOUT_MS) });
      if (r.status === 503) return "busy";
      if (!r.ok || !(r.headers.get("content-type") || "").startsWith("image/")) return null;   // the page is drawn here instead
      const blob = await r.blob();
      return blob.size ? blob : null;
    } catch (err) { return err?.name === "TimeoutError" || err?.name === "AbortError" ? "busy" : null; }
  };
  // a card whose picture failed: clear it and draw it again
  const retryThumb = (key) => {
    failedRef.current.delete(key);
    retriesRef.current.delete(key);
    queueRef.current = [key, ...queueRef.current.filter((k) => k !== key)];
    bump((n) => n + 1);
    pump();
  };

  useEffect(() => {
    aliveRef.current = true;
    // root = the gallery's own scroller: with the viewport as root the scroller's clip hides the
    // margin, so nothing below the fold was ever prefetched
    obsRef.current = new IntersectionObserver((entries) => {
      for (const e of entries) {
        if (!e.isIntersecting) continue;
        const key = e.target.dataset.sheetkey;
        if (key && !thumbCacheRef.current.has(key) && !failedRef.current.has(key)) {
          queueRef.current = [key, ...queueRef.current.filter((k) => k !== key)];
        }
        obsRef.current?.unobserve(e.target);
      }
      pump();
    }, { root: galleryRef.current, rootMargin: "600px 0px" });
    return () => { aliveRef.current = false; obsRef.current?.disconnect(); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    const gallery = galleryRef.current;
    if (gallery) for (const el of gallery.querySelectorAll("[data-sheetkey]")) if (!thumbCacheRef.current.has(el.dataset.sheetkey)) obsRef.current?.observe(el);
  });
  useEffect(() => {
    // the gallery swallows keys so canvas shortcuts don't fire behind it — except
    // inside a dialog over it (Find in drawings) and ⌘F, which opens that dialog
    const onKey = (e) => {
      if (e.defaultPrevented || previewOpenRef.current || e.target?.closest?.('dialog[open], [role="dialog"]')) return;
      // typing in the gallery's own fields (search, the level field) reaches them; canvas shortcuts never read inputs
      if (e.target?.closest?.("input, textarea, select")) return;
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "f") return;
      e.stopPropagation(); if (e.key === "Escape" && canClose && !stitchBusy) onClose();
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [canClose, onClose, stitchBusy]);

  const toggle = (key) => { lastPickRef.current = key; setSel((g) => (g.includes(key) ? g.filter((k) => k !== key) : [...g, key])); };
  const rangeTo = (key, keys) => {
    const a = keys.indexOf(lastPickRef.current), b = keys.indexOf(key);
    if (a < 0 || b < 0) { toggle(key); return; }
    const span = keys.slice(Math.min(a, b), Math.max(a, b) + 1);
    setSel((g) => [...g, ...span.filter((k) => !g.includes(k))]);
    lastPickRef.current = key;
  };
  const shapeCount = (key) => shapes.reduce((n, s) => n + (s.sheet_id === key ? 1 : 0), 0);
  // suggestions waiting for review on the sheet (audit #25): a dashed "?N" badge, styles/review.css
  const pendingCount = (key) => shapes.reduce((n, s) => n + (s.sheet_id === key && s.origin?.reviewed === false ? 1 : 0), 0);
  // CO-1 revision lineage rides the sheets manifest (rev / superseded_by per file);
  // chips describe the FILE, so every page card of a revised file carries them
  const fileMeta = Object.fromEntries(sheets.map((s) => [s.name, s]));
  const revOf = (key) => fileMeta[parseSheetKey(key).file] || {};
  // page lineage wins over the file-level CO-1 chips when both exist — it says
  // WHICH page replaced which, not just that a same-named file came back
  const pageRev = (key) => pageRevs[key] || null;
  const labelOf = (key) => {
    if (labels[key]) return labels[key];
    if (pageRevs[key]?.sheet_no) return pageRevs[key].sheet_no;
    if (indexed[key]?.sheet_no) return indexed[key].sheet_no;
    // no Plan Indexer: the server names the page from its file and page number ("A-set p.3")
    if (indexed[key]?.named_from_file && indexed[key].title) return indexed[key].title;
    const t = parseSheetKey(key);
    const base = t.file.replace(/\.pdf$/i, "");
    return t.page > 1 ? `${base} · ${t.page}` : base;
  };
  // the title block's drawing title (FINISH FLOOR PLAN, ENLARGED RESTROOM PLAN), read by the plan-set index
  const titleOf = (key) => String(pageRevs[key]?.title || (indexed[key]?.named_from_file ? "" : indexed[key]?.title) || "").trim();
  // multi-floor: group by assigned level (natural sort), unassigned last; within a
  // group, order by the title-block label so A-sheets read in drawing order
  const cmp = (a, b) => String(a).localeCompare(String(b), undefined, { numeric: true });
  const levelNames = [...new Set(allKeys.map((k) => levels[k]).filter(Boolean))].sort(cmp);
  const groups = levelNames.length
    ? [...levelNames.map((lv) => ({ level: lv, keys: allKeys.filter((k) => levels[k] === lv) })),
       { level: "", keys: allKeys.filter((k) => !levels[k]) }].filter((g) => g.keys.length)
    : [{ level: null, keys: allKeys }];
  // Order by (file, page) — the drawing order of the set, and STABLE. This sorted on
  // labelOf(), but the title-block label is discovered per-thumbnail and pushed to parent
  // state, so the sort key changed up to 96 times while the estimator was scrolling: cards
  // reshuffled from filename order toward A-sheet order underneath the scroll position, which
  // reads exactly like being thrown back to the top. The label is still what each card SHOWS.
  // The canvas hands the set's one order (`order`, the sheet picker's), so the gallery and the picker list the sheets
  // alike (retest G17); keys it does not name follow in (file, page) order.
  const fileIdx = new Map(sheets.map((sh, i) => [sh.name, i]));
  const orderIdx = new Map((order || []).map((k, i) => [k, i]));
  const ord = (k) => { if (orderIdx.has(k)) return [-1, orderIdx.get(k)]; const t = parseSheetKey(k); return [fileIdx.get(t.file) ?? 1e6, t.page || 1]; };
  for (const g of groups) g.keys = [...g.keys].sort((a, b) => { const A = ord(a), B = ord(b); return A[0] - B[0] || A[1] - B[1]; });
  // the selection bar's Select all takes every card the search shows, in gallery order
  const classifications = React.useMemo(() => {
    const map = new Map();
    for (const k of allKeys) {
      const idxRow = indexed[k];
      const no = labelOf(k);
      const rawTitle = titleOf(k);
      const title = idxRow?.named_from_file ? "" : rawTitle;
      const text = pageTexts[k] || idxRow?.text || "";
      if (!text && idxRow?.sheet_types && idxRow.sheet_type !== "unknown") {
        map.set(k, idxRow);
      } else {
        map.set(k, classifySheet({
          sheetNo: no && no !== k ? no : (idxRow?.sheet_no || ""),
          title: title || (idxRow?.named_from_file ? "" : idxRow?.title || ""),
          text,
        }));
      }
    }
    return map;
  }, [allKeys, indexed, labelOf, titleOf, pageTexts]);
  const matchesQuery = (key) => {
    const q = query.trim().toLowerCase();
    if (!q) return true;
    const cls = classifications.get(key);
    const clsText = cls
      ? [
          cls.sheet_type,
          ...(cls.sheet_types || []).map((t) => `${t.type} ${formatSheetTypeLabel(t.type)}`),
          cls.discipline,
          formatDisciplineLabel(cls.discipline),
          ...(cls.trades || []),
        ].join(" ")
      : "";
    return `${labelOf(key)} ${titleOf(key)} ${key} ${clsText}`.toLowerCase().includes(q);
  };
  const visibleKeys = groups.flatMap((grp) => grp.keys).filter(matchesQuery);
  const allSelected = visibleKeys.length > 0 && visibleKeys.every((k) => sel.includes(k));
  // the one file whose every page is ticked (a one-page file is one tick)
  const selFiles = [...new Set(sel.map((k) => parseSheetKey(k).file))];
  const selPages = selFiles.length === 1 ? (pages[selFiles[0]] || sheets.find((sh) => sh.name === selFiles[0])?.pages || 0) : 0;
  const removableFile = selPages > 0 && sel.length >= selPages ? selFiles[0] : "";
  // Open all selected: at most MAX_OPEN_AT_ONCE new tabs per click (Select all on a 112-sheet set opened 112 tabs, and
  // that list came back on every open); the rest stay in the gallery, and the person is told so
  const openSelected = () => {
    const take = [], rest = [];
    let fresh = 0;
    for (const k of sel) {
      if (openTabs.includes(k)) take.push(k);
      else if (fresh < MAX_OPEN_AT_ONCE) { take.push(k); fresh += 1; }
      else rest.push(k);
    }
    if (rest.length) toast.info(tx("Opened {{opened}} of {{total}} selected sheets as tabs. The other {{rest}} stay in the sheet gallery (G).",
      { opened: take.length, total: sel.length, rest: rest.length }), { key: "open-selected-cap", ms: 8000 });
    onOpen(take, false);
  };
  const levelNames0 = [...new Set(Object.values(levels).filter(Boolean))].sort(cmp);
  const saveLevel = () => { if (levelDraft === null) return; onAssignLevel?.(sel, levelDraft.trim()); setLevelDraft(null); setSel([]); };
  // the Tree view: the sheet number alone (never the file-name fallback), a plain file · page label, and page tools
  // run straight from a drag or the row's rotate button
  const sheetNumberOf = (key) => labels[key] || pageRevs[key]?.sheet_no || indexed[key]?.sheet_no || null;
  const plainLabelOf = (key) => { const t = parseSheetKey(key); const b = t.file.replace(/\.pdf$/i, ""); return t.page > 1 ? `${b} · ${t.page}` : b; };
  const [treeMsg, setTreeMsg] = useState(null);
  const runTreeTool = async (body) => {
    setTreeMsg({ text: body.op === "reorder" ? "Moving the page…" : "Turning the page…", bad: false });
    try { await onPageTool(body); setTreeMsg({ text: body.op === "reorder" ? `Moved — ${body.file} has its pages in the new order (a new revision; the takeoff moved with its page).` : "Turned 90° clockwise — its takeoff turned with it.", bad: false }); }
    catch (e) { setTreeMsg({ text: String(e?.message || e), bad: true }); }
  };
  const openScalePlan = () => setScalePlan(detectedScalePlan(sel, { scales, detected: detectedScales }).map((r) => ({ ...r, on: r.apply })));
  const applyScalePlan = () => {
    const rows = (scalePlan || []).filter((r) => r.on && r.upp > 0);
    if (rows.length) onApplyScales?.(rows);
    setScalePlan(null); setSel([]);
  };

  return (
    <div style={{ position: "absolute", inset: 0, zIndex: 40, display: "flex", flexDirection: "column", background: "var(--paper-cream)" }}>
      <fieldset disabled={stitchBusy} style={{ display: "contents", border: 0, margin: 0, padding: 0, minWidth: 0 }}>
      <div style={{ display: "flex", alignItems: "center", gap: 10, padding: "12px 18px", borderBottom: "1px solid var(--ink)", background: "var(--paper-bright)" }}>
        <Icon name="sheets" size={18} />
        <strong style={{ fontFamily: "var(--f-display)", fontSize: 16, color: "var(--ink)" }}>{tx("Plan set")}</strong>
        <span style={{ fontFamily: "var(--f-body)", fontSize: 11.5, color: "var(--ink-muted)" }}>
          {allKeys.length || "…"}{" "}{tx("sheets · pick one or several — the order you pick is the left-to-right order")}
        </span>
        <div style={{ flex: 1 }} />
        <PlanIndexChip projectId={projectId} index={planIndex} labelOf={labelOf}
          onOpenSheet={(key) => onOpen([key], false)} onOpenSchedule={onOpenSchedule} />
        {onFind && (
          <button onClick={onFind} title={platformShortcut(tx("Find in drawings — search every sheet's text for a tag, room or note (⌘F)"))}
            style={{ display: "inline-flex", alignItems: "center", gap: 6, padding: "6px 10px", border: "1px solid var(--ink-faint)", background: "transparent", color: "var(--ink)", cursor: "pointer", fontFamily: "var(--f-mono)", fontSize: 10.5, letterSpacing: "0.08em", textTransform: "uppercase" }}>
            <Icon name="search" size={12} />{tx("Find")}
          </button>
        )}
        {onAddPlans && (
          <label data-add-plans title={tx("Add plans — upload more PDF sheets (or a ZIP, DXF or image) to this project")}
            style={{ display: "inline-flex", alignItems: "center", gap: 6, padding: "6px 10px", border: "1px solid var(--ink-faint)", background: "transparent", color: "var(--ink)", cursor: "pointer", fontFamily: "var(--f-body)", fontSize: 11.5 }}>
            <input type="file" multiple hidden accept=".pdf,.zip,.dxf,.png,.jpg,.jpeg,application/pdf"
              onChange={(e) => { const files = [...(e.target.files || [])]; e.target.value = ""; if (files.length) onAddPlans(files); }} />
            <Icon name="plus" size={12} />{tx("Add plans")}
          </label>
        )}
        {onAddPlans && addPlansNote && <span role="status" style={{ fontSize: 11.5, color: "var(--ink-muted)" }}>{addPlansNote}</span>}
        {onAddenda && (
          <button onClick={onAddenda} title={tx("Addenda — record an addendum and see which page replaced which, matched by title-block sheet number")}
            style={{ display: "inline-flex", alignItems: "center", gap: 6, padding: "6px 10px", border: "1px solid var(--ink-faint)", background: "transparent", color: "var(--ink)", cursor: "pointer", fontFamily: "var(--f-body)", fontSize: 11.5 }}>
            <Icon name="revisions" size={12} />{tx("Addenda")}{Object.values(pageRevs).some((n) => n.superseded_by) ? " " + tx("· {{length}} superseded", { length: Object.values(pageRevs).filter((n) => n.superseded_by).length }) : ""}
          </button>
        )}
        {specSheets.length > 0 && (
          <button onClick={() => setShowSpecs((v) => !v)} aria-pressed={showSpecs}
            title={showSpecs
              ? tx("Hide the specification book — it isn't takeoff paper, and its pages are the bulk of the thumbnail work")
              : tx("Show the specification book's pages in the gallery (they render only once shown)")}
            style={{ display: "inline-flex", alignItems: "center", gap: 6, padding: "6px 10px", border: `1px solid ${showSpecs ? "var(--cobalt)" : "var(--ink-faint)"}`, background: "transparent", color: showSpecs ? "var(--cobalt)" : "var(--ink-muted)", cursor: "pointer", fontFamily: "var(--f-body)", fontSize: 11.5 }}>
            {showSpecs ? tx("Hide specs") : tx("Show specs{{v1}}", { v1: specPageCount ? ` (${specPageCount})` : "" })}
          </button>
        )}
        {canClose && (
          <button onClick={onClose} title={tx("Back to the canvas (Esc)")} style={{ display: "inline-flex", alignItems: "center", gap: 6, padding: "6px 10px", border: "1px solid var(--ink-faint)", background: "transparent", color: "var(--ink)", cursor: "pointer", fontSize: 12.5 }}>
            <Icon name="close" size={12} />{tx("Close")}
          </button>
        )}
      </div>

      <div className="sheet-preview-controls"><input aria-label={tx("Find a sheet")} placeholder={tx("Find a sheet…")} value={query} onChange={e => setQuery(e.target.value)} /><label>{tx("Page previews")}</label>{["small", "medium", "large"].map(size => <button key={size} type="button" aria-pressed={previewSize === size} onClick={() => setPreviewSize(size)}>{size === "large" ? tx("Large") : size === "medium" ? tx("Medium") : tx("Compact")}</button>)}
        <button type="button" data-view="tree" aria-pressed={previewSize === "tree"} onClick={() => setPreviewSize("tree")}
          title={tx("Tree — each PDF as a folder of its pages with their title-block sheet numbers; drag a page onto another to move it")}>{tx("Tree")}</button></div>
      {/* SELECTION BAR — where sheets are picked, above the grid (it never scrolls away): the
          live count, Open all selected, and the 2–4 sheet side-by-side group. It used to sit in a
          footer nobody found (walkthrough #16). */}
      <div data-selection-bar role="toolbar" aria-label={tx("Selected sheets")} className={`sheet-selection-bar${sel.length ? " has-selection" : ""}`}>
        <button type="button" className="ssb-all" onClick={() => setSel(allSelected ? [] : visibleKeys)} disabled={!visibleKeys.length}
          title={allSelected ? tx("Clear the selection") : query.trim() ? tx("Select every sheet that matches the search") : tx("Select every sheet")}>
          <span className="ssb-box" aria-hidden="true">{allSelected ? "✓" : sel.length ? "–" : ""}</span>{allSelected ? tx("Clear all") : tx("Select all")}
        </button>
        <strong className="ssb-count" aria-live="polite">{sel.length}{" "}{tx("selected")}</strong>
        <span className="ssb-hint">
          {!sel.length ? tx("Tick sheets to open several at once, or group 2–4 side by side")
            : sel.length > MAX_GROUP ? tx("Group takes up to {{MAX_GROUP}} sheets — open these as tabs", { MAX_GROUP })
            : sel.length === 1 ? tx("Pick one more to group side by side") : tx("The order you picked is the left-to-right order")}
        </span>
        <button type="button" className="ssb-primary" disabled={!sel.length} onClick={openSelected}
          aria-label={sel.length ? tx("Open all selected ({{length}})", { length: sel.length }) : tx("Open all selected")} title={tx("Open every selected sheet as its own tab")}>
          <Icon name="sheets" size={14} />{tx("Open all selected")}{sel.length ? <span className="ssb-badge">{sel.length}</span> : null}
        </button>
        <button type="button" className="ssb-group" disabled={sel.length < 2 || sel.length > MAX_GROUP} onClick={() => onOpen(sel, true)}
          aria-label={tx("Group (max {{MAX_GROUP}}){{v1}}", { MAX_GROUP, v1: sel.length >= 2 ? tx(": {{length}} sheets", { length: sel.length }) : "" })}
          title={sel.length > MAX_GROUP ? tx("Side-by-side maxes at {{MAX_GROUP}} — open as tabs instead", { MAX_GROUP }) : tx("Group 2–{{MAX_GROUP}} sheets side by side; one pan/zoom moves the whole row", { MAX_GROUP })}>
          <Icon name="sideBySide" size={14} />{tx("Group (max")}{" "}{MAX_GROUP}){sel.length >= 2 ? <span className="ssb-badge">{sel.length}/{MAX_GROUP}</span> : null}
        </button>
        {onStitch && (
          <button type="button" className="ssb-quiet" disabled={sel.length < 2 || sel.length > MAX_GROUP} onClick={async () => {
            setStitchError("");
            try { setStitchError(await onStitch(sel) || ""); } catch (e) { setStitchError(e.message); }
          }}
            title={sel.length > MAX_GROUP ? tx("A stitch maxes at {{MAX_GROUP}} sheets", { MAX_GROUP }) : tx("Stitch — join a floor split at a match line into ONE working surface: the sheets butt edge-to-edge (no gap), you align the match line with two clicks, then a room crossing it traces as one shape")}>
            <Icon name="calibrate" size={14} />{stitchBusy ? tx("Stitching…") : tx("Stitch")}
          </button>
        )}
        {sel.length > 0 && onApplyScales && (
          <button type="button" className="ssb-quiet" onClick={openScalePlan} aria-expanded={!!scalePlan}
            title={tx("Set each selected sheet's scale from the scale printed on it — you confirm the list first")}>{tx("Use detected scales…")}</button>
        )}
        {sel.length > 0 && levelDraft === null && (
          <button type="button" className="ssb-quiet" onClick={() => setLevelDraft("")} title={tx("Group the selected sheets under a floor/level — the gallery sorts by it and tabs carry the label")}>{tx("Assign level…")}</button>
        )}
        {sel.length > 0 && levelDraft !== null && (
          <span className="ssb-level" role="group" aria-label={tx("Level for the selected sheets")}>
            <input autoFocus list="ssb-levels" value={levelDraft} onChange={(e) => setLevelDraft(e.target.value)} aria-label={tx("Level for the selected sheets")}
              placeholder={tx("e.g. L1, Level 2, Garage — empty clears")} onKeyDown={(e) => { if (e.key === "Enter") saveLevel(); if (e.key === "Escape") { e.stopPropagation(); setLevelDraft(null); } }} />
            <datalist id="ssb-levels">{levelNames0.map((l) => <option key={l} value={l} />)}</datalist>
            <button type="button" className="ssb-primary" onClick={saveLevel}>{levelDraft.trim() ? tx("Set level on {{length}}", { length: sel.length }) : tx("Clear level on {{length}}", { length: sel.length })}</button>
            <button type="button" className="ssb-quiet" onClick={() => setLevelDraft(null)}>{tx("Cancel")}</button>
          </span>
        )}
        {/* a whole file goes from here; Pages… edits pages inside one and cannot remove it (user report 2026-12-23) */}
        {onRemoveFile && removableFile && (
          <button type="button" className="ssb-quiet" data-remove-file onClick={async () => { if (await onRemoveFile(removableFile)) setSel([]); }}
            title={tx("Take this file out of the project (Undo puts it back)")}>{tx("Remove file")}</button>
        )}
        {sel.length > 0 && onPageTool && (
          <button type="button" className="ssb-quiet" onClick={() => setPageTools((v) => !v)} aria-expanded={pageTools}
            title={tx("Rotate, move, extract or delete the selected pages, or merge files — the original stays as a revision")}>{tx("Pages…")}</button>
        )}
        {sel.length > 0 && !allSelected && <button type="button" className="ssb-quiet" onClick={() => setSel([])}>{tx("Clear")}</button>}
      </div>
      {pageTools && onPageTool && sel.length > 0 && (
        <PageTools sel={sel} pageCounts={pages} onPageTool={onPageTool} labelOf={(k) => (pages[k] !== undefined ? k : labelOf(k))} files={shownSheets.filter((sh) => !revOf(sh.name).superseded_by).map((sh) => sh.name)}
          onDone={(r) => { if (r?.op !== "extract" && r?.moved) setSel((cur) => [...new Set(cur.map((k) => r.moved[k] || k))]); }} />
      )}
      {scalePlan && (
        <section className="ssb-scale-plan" aria-label={tx("Use detected scales")}>
          <strong><Tx k={"Use detected scales on <0/> of <1/> selected sheet"} c={[scalePlan.filter((r) => r.on).length, scalePlan.length]} />{scalePlan.length === 1 ? "" : "s"}</strong>
          <p>{tx("Each sheet takes the scale printed on it. Untick any you want to check first; a sheet with several scales (details drawn larger) starts unticked.")}</p>
          <ul>
            {scalePlan.map((r, i) => (
              <li key={r.key}>
                <label>
                  <input type="checkbox" checked={!!r.on} disabled={!r.upp || r.reason === tx("already scaled")}
                    onChange={() => setScalePlan((p) => p.map((x, j) => (j === i ? { ...x, on: !x.on } : x)))} />
                  <b>{labelOf(r.key)}</b> <span>{titleOf(r.key)}</span>
                  <em>{r.label ? `${r.label} — ${r.reason}` : r.reason}</em>
                </label>
              </li>
            ))}
          </ul>
          <div className="ssb-scale-actions">
            <button type="button" className="ot-btn ot-btn-primary ot-btn-sm" disabled={!scalePlan.some((r) => r.on)} onClick={applyScalePlan}><Tx k={"Set <0/> scale"} c={[scalePlan.filter((r) => r.on).length]} />{scalePlan.filter((r) => r.on).length === 1 ? "" : "s"}</button>
            <button type="button" className="ot-btn ot-btn-sm" onClick={() => setScalePlan(null)}>{tx("Cancel")}</button>
          </div>
        </section>
      )}
      <div ref={galleryRef} style={{ flex: 1, overflow: "auto", padding: 18 }}>
        {previewSize === "tree" && (
          <SheetTree keys={allKeys.filter((k) => revOf(k).superseded_reason !== "page_edit").slice().sort((a, b) => { const A = ord(a), B = ord(b); return A[0] - B[0] || A[1] - B[1]; })}
            current={openTabs[0] || null} labelOf={plainLabelOf} numberOf={sheetNumberOf} titleOf={titleOf} levels={levels}
            shapeCount={shapeCount} pageCounts={pages} query={query} onOpen={(key) => onOpen([key], false)}
            onReorder={onPageTool ? ({ file, order }) => runTreeTool({ op: "reorder", file, order }) : null}
            onRotate={onPageTool ? ({ file, page }) => runTreeTool({ op: "rotate", file, pages: [page], angle: 90 }) : null} />
        )}
        {treeMsg && previewSize === "tree" && <p role="status" className={treeMsg.bad ? "sg-tree-msg is-bad" : "sg-tree-msg"}>{treeMsg.text}</p>}
        {previewSize !== "tree" && groups.map((grp) => (
        <div key={grp.level ?? "__all"} style={{ marginBottom: grp.level !== null ? 22 : 0 }}>
        {grp.level !== null && (
          <div style={{ fontFamily: "var(--f-body)", fontSize: 11.5, color: "var(--ink-muted)", margin: "0 0 8px 2px" }}>
            {grp.level || tx("Unassigned")} · {grp.keys.length}
          </div>
        )}
        <div className="sheet-preview-grid" data-size={previewSize}>
          {grp.keys.filter(matchesQuery).map((key, _i, shownKeys) => {
            const idx = sel.indexOf(key);
            const isSel = idx >= 0;
            const thumb = thumbCacheRef.current.get(key);
            const cnt = shapeCount(key);
            const isOpenTab = openTabs.includes(key);
            return (
              <div key={key} data-sheetkey={key} ref={(el) => { if (el && !thumb) obsRef.current?.observe(el); }} className="sg-card" data-selected={isSel || undefined}
                onClick={(e) => { if (e.shiftKey) rangeTo(key, shownKeys); else if (e.metaKey || e.ctrlKey) toggle(key); else onOpen([key], false); }}>
                <button type="button" className="sg-check" role="checkbox" aria-checked={isSel} aria-label={tx("Select {{labelOf}}{{v1}}", { labelOf: labelOf(key), v1: titleOf(key) ? ` ${titleOf(key)}` : "" })}
                  onClick={(e) => { e.stopPropagation(); if (e.shiftKey) rangeTo(key, shownKeys); else toggle(key); }}>{isSel ? idx + 1 : ""}</button>
                <button type="button" className="sg-preview" onClick={(e) => { e.stopPropagation(); setPreviewSheet(key); }} aria-label={tx("Preview {{labelOf}}", { labelOf: labelOf(key) })}>{tx("Preview")}</button>
                <div data-preview-well role="button" tabIndex={0} aria-label={tx("Open {{labelOf}}{{v1}}", { labelOf: labelOf(key), v1: titleOf(key) ? ` ${titleOf(key)}` : "" })}
                  onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); e.stopPropagation(); onOpen([key], false); } }}
                  style={{ height: 185, display: "flex", alignItems: "center", justifyContent: "center", background: "var(--sheet-well, #fff)", borderBottom: "1px solid var(--ink-faint)", overflow: "hidden" }}>
                  {presence?.get(key) && <span className="sg-presence"><AvatarStack people={presence.get(key)} max={3} size={22} label={`${presence.get(key).map((p) => p.name).join(", ")} on ${labelOf(key)}`} /></span>}
                  {thumb
                    ? <img className="ot-sheet-image" src={thumb} alt={labelOf(key)} style={{ maxWidth: "100%", maxHeight: "100%", objectFit: "contain" }} />
                    // the well is white paper in both themes, so the placeholder is a light sheet:
                    // the theme's --paper-shadow is near-black in dark mode, which read as a black box
                    : failedRef.current.has(key)
                      ? <span data-thumb-failed style={{ color: "var(--ink-muted)", fontFamily: "var(--f-body)", fontSize: "var(--fs-s)" }}>{tx("No preview ·")}{" "}<button type="button" data-thumb-retry onClick={(e) => { e.stopPropagation(); retryThumb(key); }} style={{ background: "none", border: "none", padding: 0, color: "var(--cobalt)", textDecoration: "underline", cursor: "pointer", font: "inherit" }}>{tx("Try again")}</button>{" "}{tx("· click opens the sheet")}</span>
                      : <div className="skeleton" data-thumb-pending style={{ width: "86%", height: "78%", background: "var(--paper-shadow)" }} />}
                </div>
                {/* the number and title keep at least ~12 characters; the chips (scale, open, suggestions) wrap below them
                    instead of squeezing the title to one letter (triage 2026-12-02: "G001 PR…", "A100 O…") */}
                <div data-preview-caption style={{ padding: "8px 10px", display: "flex", alignItems: "baseline", flexWrap: "wrap", columnGap: 8, rowGap: 4 }}>
                  <span data-caption-title style={{ flex: "1 1 auto", minWidth: "min(100%, 14em)", display: "flex", alignItems: "baseline", gap: 8, overflow: "hidden" }} title={(titleOf(key) ? `${labelOf(key)} · ${titleOf(key)}` : key) + (indexed[key]?.identity?.note ? ` (${indexed[key].identity.note})` : "")}>
                    <strong style={{ fontFamily: "var(--f-mono)", fontSize: 12.5, color: "var(--ink)", whiteSpace: "nowrap", flexShrink: 0 }}>{labelOf(key)}</strong>
                    {titleOf(key) && <span data-sheet-title style={{ fontFamily: "var(--f-body)", fontSize: 11.5, color: "var(--ink-muted)", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>{titleOf(key)}</span>}
                  </span>
                  {levels[key] && <span title={tx("Level")} style={{ fontSize: 9.5, fontFamily: "var(--f-mono)", color: "var(--ink-muted)", border: "1px solid var(--ink-faint)", padding: "1px 5px" }}>{levels[key]}</span>}
                  {(() => {
                    const cls = classifications.get(key);
                    if (!cls) return null;
                    const typeLabels = (cls.sheet_types || []).map((t) => formatSheetTypeLabel(t.type));
                    const discLabel = cls.discipline && cls.discipline !== "unknown" ? formatDisciplineLabel(cls.discipline) : "";
                    const summary = typeLabels.join(" + ") + (discLabel ? ` · ${discLabel}` : "");
                    const tip = [
                      ...(cls.sheet_types || []).map((t) => `${formatSheetTypeLabel(t.type)} (${Math.round(t.confidence * 100)}%)`),
                      `${tx("Discipline")}: ${formatDisciplineLabel(cls.discipline)} (${Math.round((cls.discipline_confidence || 0) * 100)}%)`,
                    ].join(" | ");
                    return (
                      <span data-chip="sheet-class" title={tip} style={{ fontSize: 10.5, fontFamily: "var(--f-body)", color: "var(--ink-muted)", border: "1px solid var(--ink-faint)", padding: "1px 5px" }}>
                        {summary}
                      </span>
                    );
                  })()}
                  {pageRev(key)?.revises && <span data-chip="page-rev" title={tx("{{v1}}: re-issue of {{v2}} ({{revises}}) — {{how}}{{v3}}", { v1: pageRev(key).addendum_label || tx("Addendum"), v2: pageRevs[pageRev(key).revises]?.sheet_no || "", revises: pageRev(key).revises, how: matchByText(pageRev(key).match_by), v3: pageRev(key).confirmed ? tx(", confirmed") : tx(", not yet confirmed (Addenda)") })} style={{ fontSize: 11.5, fontFamily: "var(--f-body)", color: "var(--cobalt)", border: `1px ${pageRev(key).confirmed ? "solid" : "dashed"} var(--cobalt)`, padding: "1px 5px" }}>{issueChip(pageRev(key))}</span>}
                  {pageRev(key)?.superseded_by && <span data-chip="page-superseded" title={tx("Superseded by {{v1}} page {{superseded_by}} — markups here still count; nothing moved", { v1: pageRevs[pageRev(key).superseded_by]?.addendum_label || tx("an addendum"), superseded_by: pageRev(key).superseded_by })} style={{ fontSize: 11.5, fontFamily: "var(--f-body)", color: "var(--c-danger)", border: "1px solid var(--c-danger)", padding: "1px 5px" }}>{tx("superseded")}</span>}
                  {pageRev(key)?.status === "new" && <span data-chip="page-new" title={tx("New sheet in {{v1}} — no prior page carries this number", { v1: pageRev(key).addendum_label || tx("an addendum") })} style={{ fontSize: 11.5, fontFamily: "var(--f-body)", color: "var(--c-positive)", border: "1px solid var(--c-positive)", padding: "1px 5px" }}>{tx("new")}</span>}
                  {!pageRev(key) && revOf(key).rev && <span title={tx("Revision of {{revises}}", { revises: revOf(key).revises })} style={{ fontSize: 11.5, fontFamily: "var(--f-body)", color: "var(--cobalt)", border: "1px solid var(--cobalt)", padding: "1px 5px" }}>{tx("rev")}{" "}{revOf(key).rev}</span>}
                  {!pageRev(key) && revOf(key).superseded_by && (revOf(key).superseded_reason === "page_edit"
                    ? <span data-chip="superseded-by-edit" title={tx("A page edit replaced this file with {{superseded_by}}; its takeoff moved there and no new takeoff goes on this one", { superseded_by: revOf(key).superseded_by })} style={{ fontSize: 11.5, fontFamily: "var(--f-body)", color: "var(--c-danger)", border: "1px solid var(--c-danger)", padding: "1px 5px", whiteSpace: "nowrap" }}>{tx("Superseded by")}{" "}{revOf(key).superseded_by}</span>
                    : <span title={tx("Superseded by {{superseded_by}} — markups here ride the old paper", { superseded_by: revOf(key).superseded_by })} style={{ fontSize: 11.5, fontFamily: "var(--f-body)", color: "var(--c-danger)", border: "1px solid var(--c-danger)", padding: "1px 5px" }}>{tx("superseded")}</span>)}
                  {badgeFor?.(key)}
                  {isOpenTab && <span title={tx("Already open as a tab")} style={{ fontSize: 11.5, fontFamily: "var(--f-body)", color: "var(--cobalt)" }}>{tx("Open")}</span>}
                  {pendingCount(key) > 0 && <span className="rv-badge" data-pending-badge title={tx("{{pendingCount}} suggestion{{v1}} to review on this sheet — not in the estimate until kept", { pendingCount: pendingCount(key), v1: pendingCount(key) === 1 ? "" : "s" })}>?{pendingCount(key)}</span>}
                  {cnt > 0 && <span style={{ fontFamily: "var(--f-mono)", fontSize: 10.5, color: "var(--ink-muted)" }}>{cnt}▦</span>}
                  {scales[key] && scaleOrigins[key]?.confirmed === false
                    ? <span className="sg-scale" data-state="unconfirmed" title={tx("An agent set this scale; check a dimension and confirm it on the sheet before the numbers go out")}>{tx("Scale · confirm")}</span>
                    : scales[key] ? <span className="sg-scale" data-state="set" title={tx("Scale set")}>{tx("Scale ✓")}</span>
                    : <span className="sg-scale" data-state="unset" title={detectedScales[key] ? tx("Not scaled yet — the plan notes {{label}}. To set many at once, tick the sheets (or Select all) and use Use detected scales…", { label: detectedScales[key].label }) : tx("Not scaled yet — no printed scale found")}>
                        {tx("Unscaled")}{detectedScales[key] ? " " + tx("· plan {{label}}", { label: detectedScales[key].label }) : ""}</span>}
                </div>
              </div>
            );
          })}
        </div>
        </div>
        ))}
        {allKeys.length > 0 && query.trim() && !visibleKeys.length && (
          <div role="status" className="sg-empty">
            <Tx k={"<0>No sheets match “<1/>”.</0> Search reads sheet numbers and titles — try “A101” or “floor plan”."} c={[<b />, query.trim()]} />
            <div><button type="button" className="ssb-quiet" onClick={() => setQuery("")}>{tx("Clear the search")}</button></div>
          </div>
        )}
        {!allKeys.length && (
          <div style={{ padding: 48, textAlign: "center", color: "var(--ink-muted)", fontSize: 13.5, lineHeight: 1.7 }}>
            {!sheets.length ? (
              <>
                <div style={{ fontFamily: "var(--f-display)", fontSize: 16, color: "var(--ink)", marginBottom: 6 }}>{tx("No plan PDFs on this project")}</div>
                {tx("The Takeoff Canvas works from the plan set. Upload the plan PDFs here and they open on this canvas.")}
                {projectId && <div style={{ marginTop: 14, display: "flex", gap: 8, justifyContent: "center", flexWrap: "wrap" }}>
                  <button type="button" className="ot-btn ot-btn-primary" data-guide="canvas-upload-plans" disabled={!!planUpload} onClick={() => planPick.current?.click()}>
                    {planUpload || tx("Upload plan files")}</button>
                  <input ref={planPick} type="file" multiple hidden accept=".pdf,.zip,.dxf,.png,.jpg,.jpeg,application/pdf"
                    onChange={(e) => { const f = Array.from(e.target.files || []); e.target.value = ""; uploadPlansHere(f); }} />
                  <Link className="ot-btn" to={`/projects/${projectId}#docs`}>{tx("Open Documents")}</Link>
                </div>}
              </>
            ) : enumerated ? (
              <>
                <div style={{ fontFamily: "var(--f-display)", fontSize: 16, color: "var(--ink)", marginBottom: 6 }}>{tx("Couldn't read the plan files")}</div>
                {tx("None of this project's PDFs would open — re-upload them on the project page.")}
                {projectId && <div style={{ marginTop: 14 }}><Link className="ot-btn" to={`/projects/${projectId}#docs`}>{tx("Replace plan files")}</Link></div>}
              </>
            ) : tx("Reading the plan set…")}
          </div>
        )}
      </div>

      {previewSheet && <SheetPreview sheet={previewSheet} label={labelOf(previewSheet)} getDoc={getDoc} onClose={closePreview} onOpen={(key) => { setPreviewSheet(null); onOpen([key], false); }} />}
      {stitches.length > 0 && (
        <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap", padding: "10px 18px", borderTop: "1px solid var(--ink-faint)", background: "var(--paper-bright)" }}>
          <span style={{ fontFamily: "var(--f-body)", fontSize: 11.5, color: "var(--ink-muted)" }}>{tx("Stitched surfaces")}</span>
          {stitches.map((st) => (
            <span key={st.id} style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
              <button onClick={() => onOpenStitch && onOpenStitch(st.id)} title={tx("Open {{name}} — {{length}} sheets as one working surface", { name: st.name, length: st.members.length })}
                style={{ padding: "5px 10px", border: "1px solid var(--ink-faint)", background: "transparent", color: "var(--ink)", cursor: "pointer", fontSize: 12 }}>{st.name}</button>
              <button onClick={() => setStitchError(onDeleteStitch?.(st.id) || "")} title={tx("Delete this stitch (refused while takeoffs live on it)")}
                style={{ padding: "5px 7px", border: "1px solid var(--ink-faint)", background: "transparent", color: "var(--ink-muted)", cursor: "pointer", fontSize: 12 }}>✕</button>
            </span>
          ))}
        </div>
      )}
      {stitchError && <p role="alert" style={{ margin: "8px 18px", color: "var(--c-danger)" }}>{stitchError}</p>}
      </fieldset>
    </div>
  );
}
