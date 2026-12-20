// The Assistant's input: text, attachments (paste, drop, or the clip button),
// voice (push-to-talk or hands-free) and screen share. Sending while sharing
// attaches the frame on screen at that moment; "Send what I see" sends just the
// frame. The composer hands {text, attachments} to onSend; the one thing it sends
// itself is a company file (spreadsheet or price list), uploaded to the library
// intake as soon as it is attached so the message only carries a pointer.
import { forwardRef, useCallback, useEffect, useImperativeHandle, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { AddFeatureAction } from "../PaidFeatureLocked.jsx";
import { AddCardButton, AskOwnerButton } from "../AddCardCard.jsx";
import { useBilling } from "../../lib/billing.js";
import { attachRefusal, b64Bytes, MAX_IMAGES, MAX_PDF_BYTES } from "../../lib/assistantFrame.js";
import { routeComposerFile } from "../../lib/assistantIntake.js";
import { api } from "../../api.js";
import { Ico } from "./icons.jsx";
import { fileToBase64, imageFileToAttachment } from "./media.js";
import { useScreenShare } from "./useScreenShare.js";
import { useVoice } from "./useVoice.js";
import { applyPick, commandOptions, mentionOptions, mentionsFor, tokenAt } from "../../lib/composerTokens.js";
import { useMenu } from "../useFloatPanel.jsx";
import { tx } from "../../i18n/index.js";

const HOLD_MS = 350;          // a press longer than this is push-to-talk; shorter toggles
const HANDS_FREE_PAUSE_MS = 1400;

// Company files (price lists, labor rates, crews, assemblies): uploaded to the library intake at once, never sent to
// the model; the message carries a pointer and the assistant reads the server's summary (backend/library_intake.py).
// HEIC/HEIF (iPhone photos) go to the company-file intake: the model takes PNG, JPEG, GIF and WebP only, and the
// intake converts a HEIC quote photo for text recognition
const COMPANY_FILE = /\.(xlsx|xlsm|xls|xlsb|ods|csv|tsv|json|txt|heic|heif)$/i;
// A price list pasted from an email or a supplier's page: three or more lines that each state an amount. It goes to the
// company-file intake as text (every line read on the server, nothing re-typed by the model).
const MONEY_LINE = /(\$\s?\d|\b\d{1,3}(,\d{3})*\.\d{2}\b)/;
export function looksLikePriceList(text) {
  const lines = String(text || "").split(/\r?\n/).filter((l) => l.trim());
  return lines.length >= 3 && lines.filter((l) => MONEY_LINE.test(l)).length >= 3;
}
const fileKey = () => Math.random().toString(36).slice(2, 10);

const join = (...parts) => parts.map((p) => (p || "").trim()).filter(Boolean).join(" ");

const Composer = forwardRef(function Composer({ busy, disabled: offline, noKey = null, placeholder, onSend, onStop, onNotice, onAttachmentsChange, holdVoice, speaking, dropping,
  getMentionSources, onEditLast, editing, onCancelEdit, onPlanFiles = null, free = null }, ref) {
  // free = { left, max } while the question is one of the company's free ones (no card, the starter allowance): the box holds
  // `max` characters and says how many free questions are left (owner 2026-12-10: 20 questions, 500 characters each)
  // Without Kentucky AI models nothing can be answered: the composer is off and Send becomes the way to add them (audit
  // #58), instead of a send that fails with a red card and a 503. noKey = { signedOut } when the account has no hosted models.
  const disabled = !!offline || !!noKey;
  const [text, setText] = useState("");
  // @ mentions and / commands (lib/composerTokens.js): the token under the caret, its options, the highlighted one
  const [token, setToken] = useState(null);
  const [options, setOptions] = useState([]);
  const [activeOpt, setActiveOpt] = useState(0);
  const [picked, setPicked] = useState([]);
  const plus = useMenu();   // attach, share screen and hands-free live behind one + button
  const sourcesRef = useRef(null);
  const [atts, setAtts] = useState([]);       // {kind, media_type, data, name, thumb}
  const [interim, setInterim] = useState("");
  const [handsFree, setHandsFree] = useState(false);
  const taRef = useRef(null);
  const fileRef = useRef(null);
  const baseRef = useRef("");                // the box's text when the mic opened
  const finalsRef = useRef("");              // phrases settled since then
  const pressRef = useRef({ t: 0, toggled: false });
  const silenceRef = useRef(0);
  const sendRef = useRef(null);
  const sendingRef = useRef(false);
  const handsFreeRef = useRef(false);
  const pausedRef = useRef(false);
  handsFreeRef.current = handsFree;
  pausedRef.current = busy || disabled || speaking || holdVoice;

  const notice = useCallback((msg) => onNotice?.(msg), [onNotice]);
  const share = useScreenShare({ onError: notice });

  // ── voice ────────────────────────────────────────────────────────────────
  const voice = useVoice({
    onInterim: (w) => {
      if (w) clearTimeout(silenceRef.current);
      setInterim(w); setText(join(baseRef.current, finalsRef.current));
    },
    onFinal: (said) => {
      finalsRef.current = join(finalsRef.current, said);
      setText(join(baseRef.current, finalsRef.current));
      setInterim("");
      if (handsFreeRef.current && !pausedRef.current) {
        clearTimeout(silenceRef.current);
        silenceRef.current = setTimeout(() => {
          if (!handsFreeRef.current || pausedRef.current) return;
          const t = join(baseRef.current, finalsRef.current);
          if (t && !sendRef.current?.(t)) {
            handsFreeRef.current = false;
            setHandsFree(false);
            voice.stop();
          }
        }, HANDS_FREE_PAUSE_MS);
      }
    },
    onEnd: () => {
      setInterim("");
      if (!handsFreeRef.current) { baseRef.current = ""; finalsRef.current = ""; }
    },
    onError: (msg) => { clearTimeout(silenceRef.current); handsFreeRef.current = false; setHandsFree(false); notice(msg); },
  });

  const openMic = (continuous) => {
    if (voice.listening || voice.starting || voice.transcribing || pausedRef.current) return;
    baseRef.current = text;
    finalsRef.current = "";
    voice.start(continuous);
  };

  // Hands-free pauses while the assistant works or reads its answer aloud (so it
  // never hears itself), and resumes after.
  const pausedForTurn = busy || disabled || speaking || holdVoice;
  useEffect(() => {
    if (pausedForTurn) { clearTimeout(silenceRef.current); voice.stop(); }
    if (!handsFree) return;
    if (!pausedForTurn && !voice.listening && !voice.starting && !voice.transcribing) voice.start(true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [handsFree, pausedForTurn, voice.listening, voice.starting, voice.transcribing]);
  useEffect(() => () => clearTimeout(silenceRef.current), []);

  const micDown = (e) => {
    if (e.button !== 0 || disabled) return;
    if (handsFree) { clearTimeout(silenceRef.current); handsFreeRef.current = false; setHandsFree(false); voice.stop(); return; }
    if (voice.starting) { voice.stop(); return; }
    if (voice.listening) { voice.stop(); pressRef.current.toggled = false; return; }
    pressRef.current = { t: performance.now(), toggled: true };
    openMic(false);
  };
  const micUp = () => {
    // held → push-to-talk ends on release; a quick click leaves the mic open (toggle)
    if (pressRef.current.toggled && performance.now() - pressRef.current.t >= HOLD_MS) {
      pressRef.current.toggled = false;
      voice.stop();
    }
  };
  const toggleHandsFree = () => {
    if (!voice.canHandsFree) { notice(voice.note || tx("Hands-free needs Chrome, Edge or Safari.")); return; }
    clearTimeout(silenceRef.current);
    handsFreeRef.current = !handsFree;
    if (handsFree) { setHandsFree(false); voice.stop(); }
    else { if (voice.listening) voice.cancel(); baseRef.current = text; finalsRef.current = ""; setHandsFree(true); }
  };

  // ── attachments ──────────────────────────────────────────────────────────
  const uploadCompanyFile = useCallback((f) => {
    const key = fileKey();
    const patch = (fields) => setAtts((list) => list.map((a) => (a.key === key ? { ...a, ...fields } : a)));
    setAtts((list) => [...list, { kind: "library_file", key, name: f.name || "company file", progress: 0 }]);
    api.libraryIntakeUpload(f, (sent, total) => patch({ progress: total ? sent / total : 1 }))
      .then((meta) => patch({ intake_id: meta.id, progress: 1 }))
      .catch((e) => {
        setAtts((list) => list.filter((a) => a.key !== key));
        notice(`${f.name || tx("That file")}: ${e.message || tx("upload failed")}`);
      });
  }, [notice]);

  const addFiles = useCallback(async (files) => {
    let list = atts;
    const plans = [];
    for (const f of Array.from(files || [])) {
      const isPdf = f.type === "application/pdf" || /\.pdf$/i.test(f.name || "");
      // a plan set (over the chat's PDF limit, a second PDF, a .zip) goes to the project's Documents, chunked, never
      // refused (live 2026-11-05: a customer's full set was refused at 10 MB)
      if (onPlanFiles && routeComposerFile(f, { pdfsAttached: list.filter((a) => a.kind === "pdf").length + plans.length, maxChatPdf: MAX_PDF_BYTES }) === "plans") {
        plans.push(f);
        continue;
      }
      if (COMPANY_FILE.test(f.name || "") || (isPdf && f.size > MAX_PDF_BYTES)) {
        uploadCompanyFile(f);
        if (isPdf) notice(tx("{{name}} is large, so it was saved as a company file (a price list or catalog). Plan sets go on a project: drop them on this panel.", { name: f.name }));
        continue;
      }
      if (!isPdf && !/^image\//.test(f.type)) { notice(tx("{{v1}} isn't an image, PDF or spreadsheet.", { v1: f.name || tx("That file") })); continue; }
      try {
        const a = isPdf
          ? { kind: "pdf", media_type: "application/pdf", data: await fileToBase64(f), name: f.name || "document.pdf", document_type: "unknown", thumb: "" }
          : await imageFileToAttachment(f);
        if (!a) { notice(tx("Couldn't read that image.")); continue; }
        const why = attachRefusal(list, a.kind, b64Bytes(a.data));
        if (why) { notice(why); continue; }
        list = [...list, a];
      } catch {
        notice(tx("Couldn't read {{v1}}.", { v1: f.name || tx("that file") }));
      }
    }
    // company-file chips live in state (their uploads update them as they go); the rest come from this pass
    setAtts((now) => [...list.filter((a) => a.kind !== "library_file"), ...now.filter((a) => a.kind === "library_file")]);
    if (plans.length) onPlanFiles(plans);
  }, [atts, notice, uploadCompanyFile, onPlanFiles]);

  const onPaste = (e) => {
    const files = Array.from(e.clipboardData?.files || []).filter((f) => /^image\//.test(f.type));
    if (files.length) { e.preventDefault(); addFiles(files); return; }
    const pasted = e.clipboardData?.getData("text/plain") || "";
    if (looksLikePriceList(pasted)) {
      e.preventDefault();
      uploadCompanyFile(new File([pasted], "Pasted price list.txt", { type: "text/plain" }));
      notice(tx("The pasted price list is attached as a company file: every line is read, and nothing reaches your library until you press Import."));
    }
  };

  // ── send ─────────────────────────────────────────────────────────────────
  const send = useCallback((override, frameOnly = false) => {
    // while an answer is still coming, the panel queues the message and says so (Assistant.jsx send): never dropped
    if (disabled || sendingRef.current) return false;
    const msg = frameOnly ? "" : (override ?? join(text, interim));
    if (!frameOnly && atts.some((a) => a.kind === "library_file" && !a.intake_id)) {
      notice(tx("Still uploading the company file — send when it shows ready."));
      return false;
    }
    let list = frameOnly ? [] : atts.map((a) => (a.kind === "library_file" ? { kind: "library_file", intake_id: a.intake_id, name: a.name } : a));
    if (share.sharing) {
      if (list.filter((a) => a.kind === "image").length >= MAX_IMAGES) {
        notice(tx("Remove one image or stop sharing before sending, so the shared screen can be included."));
        return false;
      }
      let frame;
      try { frame = share.capture(); } catch { /* report the same recoverable capture failure */ }
      if (!frame) { notice(tx("Couldn't capture the shared screen. Wait for the preview, try again, or stop sharing to send without it.")); return false; }
      list = [...list, frame];
    }
    if (!msg && !list.length) return false;
    sendingRef.current = true;
    try {
      if (onSend({ text: msg, attachments: list, mentions: mentionsFor(msg, picked) }) === false) return false;
    } finally { queueMicrotask(() => { sendingRef.current = false; }); }
    clearTimeout(silenceRef.current);
    if (!frameOnly) {
      setText(""); setInterim(""); setAtts([]); setPicked([]); setToken(null);
      baseRef.current = ""; finalsRef.current = "";
      voice.cancel();
    }
    return true;
  }, [busy, disabled, text, interim, atts, share, onSend, notice, voice, picked]);
  sendRef.current = (t) => send(t);

  // ── @ mentions and / commands ──────────────────────────────────────────────
  const refreshToken = async (value, caret) => {
    const tok = tokenAt(value, caret);
    setToken(tok); setActiveOpt(0);
    if (!tok) { setOptions([]); return; }
    if (tok.kind === "/") { setOptions(commandOptions(tok.query)); return; }
    if (!sourcesRef.current && getMentionSources) {
      try { sourcesRef.current = await getMentionSources(); } catch { sourcesRef.current = { sheets: [], schedules: [], conditions: [] }; }
    }
    const now = tokenAt(taRef.current?.value ?? value, taRef.current?.selectionStart ?? caret);
    setOptions(now && now.kind === "@" ? mentionOptions(sourcesRef.current, now.query) : []);
  };
  useEffect(() => { sourcesRef.current = null; }, [getMentionSources]);
  const pick = (opt) => {
    if (!token || !opt) return;
    const { text: next, caret } = applyPick(text, token, opt);
    // commit now and put the caret after the pick before the next keystroke can land
    flushSync(() => { setText(next); setToken(null); setOptions([]); });
    baseRef.current = next; finalsRef.current = "";
    if (token.kind === "@") setPicked((p) => [...p, opt]);
    const el = taRef.current;
    if (el) { el.focus(); el.setSelectionRange(caret, caret); }
  };
  const listOpen = !!token && options.length > 0;
  const onKeys = (e) => {
    if (listOpen) {
      if (e.key === "ArrowDown") { e.preventDefault(); setActiveOpt((i) => (i + 1) % options.length); return; }
      if (e.key === "ArrowUp") { e.preventDefault(); setActiveOpt((i) => (i - 1 + options.length) % options.length); return; }
      if ((e.key === "Enter" || e.key === "Tab") && !e.shiftKey) { e.preventDefault(); pick(options[activeOpt]); return; }
      if (e.key === "Escape") { e.preventDefault(); setToken(null); setOptions([]); return; }
    }
    if (e.key === "ArrowUp" && !text && !atts.length && onEditLast) { e.preventDefault(); onEditLast(); return; }
    if (e.key === "Escape" && editing) { e.preventDefault(); onCancelEdit?.(); return; }
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); send(); }
  };

  // the panel offers to start / extend a project when PDFs are attached
  useEffect(() => { onAttachmentsChange?.(atts); }, [atts, onAttachmentsChange]);

  useImperativeHandle(ref, () => ({
    getText: () => text,
    hasAttachments: () => atts.length > 0 || share.sharing,
    focus: () => taRef.current?.focus(),
    // files dropped on the panel come in here; "send these with this sentence" is the panel's offer button
    addFiles: (files) => addFiles(files),
    sendWith: (t) => send(t),
    setText: (t) => { setText(t); setTimeout(() => { const el = taRef.current; if (el) { el.focus(); el.setSelectionRange(t.length, t.length); } }, 0); },
    startShare: (stream) => share.start(stream),
    stopShare: () => share.stop(),
  }), [share, addFiles, send]);

  // auto-grow the box up to ~8 lines
  useEffect(() => {
    const el = taRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 180)}px`;
  }, [text, interim]);

  const shown = interim ? join(text, interim) : text;
  const canSend = !busy && !disabled && (shown.trim() || atts.length || share.sharing);
  const micState = handsFree ? (voice.listening ? "hands-free" : "hands-free-paused") : voice.starting ? "starting" : voice.listening ? "listening" : voice.transcribing ? "transcribing" : "idle";

  return (
    <div className={`as-composer${dropping ? " as-drop" : ""}`}>
      {share.sharing && (
        <div className="as-share">
          <video ref={share.videoRef} muted playsInline className="as-share-video" aria-label={tx("Your shared screen")} />
          <div className="as-share-side">
            <div className="as-share-live"><span className="as-rec-dot" />{" "}{tx("Sharing your screen")}</div>
            <div className="as-share-hint">{tx("Each message you send includes what's on screen.")}</div>
            <div className="as-share-actions">
              <button type="button" className="as-btn as-btn-quiet" onClick={() => send(undefined, true)} disabled={busy || disabled}>
                {Ico.eye(14)}{" "}{tx("Send what I see")}
              </button>
              <button type="button" className="as-btn as-btn-danger" onClick={share.stop}>{tx("Stop sharing")}</button>
            </div>
          </div>
        </div>
      )}

      {atts.length > 0 && (
        <div className="as-chips">
          {atts.map((a, i) => (
            <span key={a.key || i} className={`as-chip${a.kind === 'pdf' ? ' as-chip-pdf' : ''}`} title={a.name}>
              {a.thumb ? <img src={a.thumb} alt="" /> : <span className="as-chip-doc">{a.kind === "library_file" ? "FILE" : "PDF"}</span>}
              <span className="as-chip-name">{a.name}</span>
              {a.kind === "library_file" && <small className="as-chip-state">{a.intake_id ? "ready" : tx("uploading {{v12}}%", { v12: Math.round((a.progress || 0) * 100) })}</small>}
              {a.kind === 'pdf' && <select aria-label={tx("Document type for {{name}}", { name: a.name })} value={a.document_type || 'unknown'}
                onChange={e=>{
                  if (e.target.value === "company_file") {
                    // a vendor price list or catalog: read into the company library, not saved to a project
                    const bytes = Uint8Array.from(atob(a.data), (c) => c.charCodeAt(0));
                    setAtts((v) => v.filter((_, index) => index !== i));
                    uploadCompanyFile(new File([bytes], a.name || "price-list.pdf", { type: "application/pdf" }));
                    return;
                  }
                  setAtts(v=>v.map((item,index)=>index===i ? {...item,document_type:e.target.value} : item));
                }}>
                <option value="unknown">{tx("Choose document type")}</option><option value="specification">{tx("Specifications")}</option>
                <option value="drawing">{tx("Drawings")}</option><option value="reference">{tx("Reference")}</option>
                <option value="company_file">{tx("Company price list")}</option>
              </select>}
              <button type="button" aria-label={tx("Remove {{name}}", { name: a.name })} onClick={() => setAtts((x) => x.filter((_, j) => j !== i))}>{Ico.close(12)}</button>
            </span>
          ))}
        </div>
      )}
      {atts.some((a) => a.kind === 'pdf') && <p className="as-note">
        {tx("Save PDFs to the project for indexed lookup. The assistant reads cited excerpts from the saved source.")}
      </p>}

      {editing && <div className="as-editing" role="status">{tx("Editing your last message — sending replaces it.")}{" "}<button type="button" onClick={onCancelEdit}>{tx("Cancel")}</button></div>}
      <div className="as-input-wrap">
        {listOpen && (
          <ul className="as-picker" role="listbox" id="as-picker" aria-label={token.kind === "/" ? tx("Requests") : tx("Mention a sheet, schedule or condition")}>
            {options.map((o, i) => (
              <li key={`${o.kind || "cmd"}:${o.id || o.name}`} id={`as-opt-${i}`} role="option" aria-selected={i === activeOpt}
                onMouseDown={(e) => { e.preventDefault(); pick(o); }} onMouseEnter={() => setActiveOpt(i)}>
                <strong>{token.kind === "/" ? `/${o.name}` : o.label}</strong><span>{token.kind === "/" ? o.title : o.hint}</span>
              </li>
            ))}
          </ul>
        )}
        <textarea ref={taRef} value={shown} rows={1} className="as-input" aria-label={tx("Message the assistant")}
          aria-autocomplete="list" aria-controls={listOpen ? "as-picker" : undefined}
          aria-activedescendant={listOpen ? `as-opt-${activeOpt}` : undefined}
          onChange={(e) => { clearTimeout(silenceRef.current); setText(e.target.value); setInterim(""); baseRef.current = e.target.value; finalsRef.current = ""; refreshToken(e.target.value, e.target.selectionStart); }}
          onClick={(e) => refreshToken(e.target.value, e.target.selectionStart)}
          onBlur={() => setTimeout(() => { setToken(null); setOptions([]); }, 120)}
          onKeyDown={onKeys}
          onPaste={onPaste}
          placeholder={noKey ? (noKey.needsCard ? tx("The assistant runs once a card is on file. Measuring by hand works without it.") : noKey.signedOut ? tx("Sign in to Kentucky AI to use AI features. Measuring by hand works without it.") : tx("The assistant needs Kentucky AI models. Measuring by hand works without them.")) : micState === "listening" || micState === "hands-free" ? tx("Listening…") : micState === "transcribing" ? tx("Transcribing…") : placeholder}
          disabled={disabled} maxLength={free?.max || undefined} />
        {interim && <span className="as-interim-tag">{tx("hearing…")}</span>}
      </div>

      <div className="as-toolbar">
        <input ref={fileRef} type="file" accept="image/*,.heic,.heif,application/pdf,.xlsx,.xlsm,.xls,.xlsb,.ods,.csv,.tsv,.json,.txt" multiple hidden
          onChange={(e) => { addFiles(e.target.files); e.target.value = ""; }} />
        <span className="ot-menu-wrap as-plus-wrap" ref={plus.ref}>
          <button type="button" className={`as-icon-btn${plus.open ? " is-on" : ""}`} aria-label={tx("Add")} aria-haspopup="menu" aria-expanded={plus.open}
            title={tx("Attach a file, share your screen or talk hands-free")} onClick={() => plus.setOpen((v) => !v)} disabled={disabled}>{Ico.plus(16)}</button>
          {plus.open && (
            <div className="ot-menu ot-menu-modern as-plus-menu" role="menu" aria-label={tx("Add to your message")}>
              <button type="button" role="menuitem" className="ot-menu-item" aria-label={tx("Attach")} onClick={() => { plus.setOpen(false); fileRef.current?.click(); }}>
                {Ico.attach(15)}<span>{tx("Attach a file")}</span><span className="ot-menu-hint">{tx("image, PDF, rates")}</span></button>
              <button type="button" role="menuitem" className="ot-menu-item" aria-label={tx("Share screen")} aria-pressed={share.sharing}
                onClick={() => { plus.setOpen(false); share.sharing ? share.stop() : share.start(); }}>{Ico.screen(15)}<span>{share.sharing ? tx("Stop sharing your screen") : tx("Share your screen")}</span></button>
              <button type="button" role="menuitem" className="ot-menu-item" aria-label={tx("Hands-free")} aria-pressed={handsFree} disabled={voice.starting || voice.transcribing}
                onClick={() => { plus.setOpen(false); toggleHandsFree(); }}>{Ico.waves(15)}<span>{handsFree ? tx("Stop hands-free voice") : tx("Hands-free voice")}</span><span className="ot-menu-hint">{tx("talk, pause, it sends")}</span></button>
            </div>
          )}
        </span>
        <button type="button" className={`as-icon-btn as-mic as-mic-${micState}`} aria-pressed={voice.listening}
          title={voice.starting ? tx("Waiting for microphone permission — click to cancel") : voice.mode === "none" ? voice.note : voice.listening ? tx("Listening — release (or click) to stop") : tx("Hold to talk, or click to start/stop")}
          aria-label={tx("Voice input")} disabled={disabled || busy || speaking || voice.transcribing}
          onPointerDown={micDown} onPointerUp={micUp} onPointerLeave={micUp} onPointerCancel={() => voice.stop()}
          onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); if (voice.listening || voice.starting) voice.stop(); else openMic(false); } }}>
          {voice.listening ? Ico.waves(16) : Ico.mic(16)}
        </button>
        {handsFree && <button type="button" className="as-status-pill" onClick={toggleHandsFree} title={tx("Hands-free: talk, pause, and it sends. Click to stop.")}>
          <span className="as-rec-dot" />{" "}{tx("Hands-free on · Stop")}</button>}
        <span className="as-toolbar-gap" />
        {free && !noKey && <span className="as-muted" data-testid="assistant-free-left">{free.left === 1 ? tx("1 free question left") : tx("{{n}} free questions left", { n: free.left })}{free.max && shown.length > free.max * 0.8 ? ` · ${shown.length}/${free.max}` : ""}</span>}
        {noKey?.needsCard ? (
          <CardAction />
        ) : noKey ? (
          <AddFeatureAction feature="hosted_models" className="as-send-key" label={tx("Add Kentucky AI models")} />
        ) : busy ? (
          <button type="button" className="as-send as-send-stop" onClick={onStop} aria-label={tx("Stop")} title={tx("Stop")}>{Ico.stop(14)}{" "}{tx("Stop")}</button>
        ) : (
          <button type="button" className="as-send" onClick={() => send()} disabled={!canSend} aria-label={tx("Send")} title={tx("Send (Enter)")}>{Ico.send(15)}</button>
        )}
      </div>
    </div>
  );
});

// Send's place while no card is on file. A teammate who may not add the card asks the owner instead (e2e 2026-12-02: a
// member was offered "Add a card"); billing is asked only here, where a card is missing.
function CardAction() {
  const billing = useBilling();
  return billing?.can_add === false
    ? <AskOwnerButton kind="assistant" ownerName={billing.owner_name} className="as-send-key" />
    : <AddCardButton className="as-send-key" />;
}

export default Composer;
