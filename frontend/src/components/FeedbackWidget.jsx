// Team-wide feedback — report a bug, suggest an improvement, or ask a question. Submissions
// land in the feedback inbox on Team overview. Project context is captured automatically
// when present.
//
// No floating button: a fixed bubble sat on top of primary actions (Create project, card
// buttons) wherever the page happened to put them. The dialog opens from the sidebar's Help
// group, or from anywhere that dispatches `spline:feedback-open` ({ detail: { kind } }
// preselects the kind).
import { useEffect, useRef, useState } from "react";
import { useLocation } from "react-router";
import { api } from "../api.js";
import { Icon } from "../brand/icons.jsx";
import { tx } from "../i18n/index.js";
import { track } from "../lib/track.js";
import { SupportLink } from "./SupportPanel.jsx";

const KINDS = [
  { key: "bug", label: tx("Bug"), hint: tx("What went wrong, and what you expected instead") },
  { key: "recommend", label: tx("Idea"), hint: tx("What would make OpenTakeoff work better for you") },
  { key: "question", label: tx("Question"), hint: tx("What you're trying to do") },
];

export const openFeedback = (kind) => window.dispatchEvent(new CustomEvent("spline:feedback-open", { detail: kind ? { kind } : {} }));

function currentProjectId(pathname) {
  const m = pathname.match(/^\/projects\/([^/]+)/);
  return m && m[1] !== "new" && m[1] !== "start" ? m[1] : null;
}

export default function FeedbackWidget() {
  const loc = useLocation();
  const [open, setOpen] = useState(false);
  const [kind, setKind] = useState("recommend");
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const [err, setErr] = useState("");
  const [atts, setAtts] = useState([]);   // {name, kind, media_type, data(base64)}
  const taRef = useRef(null);
  const fileRef = useRef(null);
  const returnFocus = useRef(null);

  async function addFiles(fileList) {
    const files = Array.from(fileList || []).slice(0, 4);
    const read = (f) => new Promise((res) => {
      const r = new FileReader();
      r.onload = () => {
        const b64 = String(r.result).split(",")[1] || "";
        res({ name: f.name || "screenshot.png", kind: f.type === "application/pdf" ? "pdf" : "image", media_type: f.type, data: b64 });
      };
      r.readAsDataURL(f);
    });
    const out = [];
    for (const f of files) {
      if (!/^image\//.test(f.type) && f.type !== "application/pdf") continue;
      out.push(await read(f));
    }
    setAtts((a) => [...a, ...out].slice(0, 4));
  }

  function onPaste(e) {
    const imgs = Array.from(e.clipboardData?.items || [])
      .filter((it) => it.kind === "file" && /^image\//.test(it.type))
      .map((it) => it.getAsFile())
      .filter(Boolean);
    if (imgs.length) { e.preventDefault(); addFiles(imgs); }
  }

  useEffect(() => {
    const onOpen = (e) => {
      if (e?.detail?.kind) setKind(e.detail.kind);
      returnFocus.current = document.activeElement;
      setErr(""); setOpen(true);
    };
    window.addEventListener("spline:feedback-open", onOpen);
    return () => window.removeEventListener("spline:feedback-open", onOpen);
  }, []);
  useEffect(() => { if (open) setTimeout(() => taRef.current?.focus(), 30); }, [open, kind]);

  const close = () => {
    setOpen(false); setDone(false); setErr("");
    returnFocus.current?.focus?.();
  };
  useEffect(() => {
    if (!open) return undefined;
    const onKey = (e) => { if (e.key === "Escape") { e.preventDefault(); close(); } };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open]);

  async function submit() {
    const message = text.trim();
    if ((!message && atts.length === 0) || busy) return;
    setBusy(true); setErr("");
    try {
      await api.sendFeedback({
        kind, message, page: loc.pathname,
        project_id: currentProjectId(loc.pathname) || "",
        attachments: atts,
      });
      track("feedback_sent", { kind: KINDS.some((k) => k.key === kind) ? kind : "other" });
      setDone(true); setText(""); setAtts([]);
      setTimeout(close, 1600);
    } catch (e) {
      setErr(tx("Couldn't send that — {{message}}", { message: e.message }));
    }
    setBusy(false);
  }

  if (!open) return null;
  const canSend = !!(text.trim() || atts.length);
  return (
    <div className="ot-overlay" onMouseDown={(e) => { if (e.target === e.currentTarget) close(); }}>
      <div className="ot-dialog ot-feedback" role="dialog" aria-modal="true" aria-labelledby="ot-feedback-title">
        <div className="ot-dialog-head">
          <span className="ot-card-ico" aria-hidden="true"><Icon name="feedback" size={18} /></span>
          <div style={{ flex: 1, minWidth: 0 }}>
            <h2 id="ot-feedback-title">{tx("Send feedback")}</h2>
            <p>{tx("Your team's admins read every note in Team overview.")}</p>
          </div>
          <button type="button" className="ot-icon-btn" onClick={close} aria-label={tx("Close")}><Icon name="close" size={17} /></button>
        </div>
        {done ? (
          <div className="ot-dialog-body">
            <div className="ot-notice is-positive" role="status">
              <span className="ot-notice-ico"><Icon name="check" size={16} /></span>
              <span className="ot-notice-body">{tx("Sent — thanks. Your team will see it.")}</span>
            </div>
          </div>
        ) : (<>
          <div className="ot-dialog-body">
            <div className="ot-seg" role="radiogroup" aria-label={tx("Kind of feedback")} style={{ alignSelf: "flex-start" }}>
              {KINDS.map((k) => (
                <button key={k.key} type="button" role="radio" aria-checked={kind === k.key} aria-pressed={kind === k.key} onClick={() => setKind(k.key)}>
                  {k.label}
                </button>
              ))}
            </div>
            <div className="ot-field">
              <label className="ot-label" htmlFor="ot-feedback-text">{tx("Message")}</label>
              <textarea id="ot-feedback-text" ref={taRef} className="ot-input" value={text} rows={5}
                onChange={(e) => setText(e.target.value)}
                onKeyDown={(e) => { if ((e.metaKey || e.ctrlKey) && e.key === "Enter") submit(); }}
                onPaste={onPaste}
                placeholder={KINDS.find((k) => k.key === kind)?.hint}
                style={{ resize: "vertical", minHeight: 110 }} />
              <p className="ot-help">{tx("Paste a screenshot straight into the box, or attach one. The page you're on is included.")}</p>
            </div>
            {atts.length > 0 && (
              <div className="ot-files">
                {atts.map((a, i) => (
                  <div key={i} className="ot-file">
                    <span className="ot-file-ico">{a.kind === "pdf" ? "PDF" : "IMG"}</span>
                    <span className="ot-file-name">{a.name}</span>
                    <button type="button" className="ot-icon-btn" style={{ width: 28, height: 28 }} onClick={() => setAtts((x) => x.filter((_, j) => j !== i))} aria-label={tx("Remove {{name}}", { name: a.name })}>
                      <Icon name="close" size={15} />
                    </button>
                  </div>
                ))}
              </div>
            )}
            <SupportLink lead={tx("Problem with billing or the app itself?")} />
            {err && <div className="ot-notice is-danger" role="alert"><span className="ot-notice-body">{err}</span></div>}
          </div>
          <div className="ot-dialog-foot">
            <input ref={fileRef} type="file" accept="image/*,application/pdf" multiple style={{ display: "none" }}
              onChange={(e) => { addFiles(e.target.files); e.target.value = ""; }} />
            <button type="button" className="ot-btn ot-btn-ghost" onClick={() => fileRef.current?.click()} disabled={busy || atts.length >= 4} style={{ marginRight: "auto" }}>
              <Icon name="paperclip" size={16} />{tx("Attach")}
            </button>
            <button type="button" className="ot-btn" onClick={close}>{tx("Cancel")}</button>
            <button type="button" className="ot-btn ot-btn-primary" onClick={submit} disabled={busy || !canSend}>{busy ? tx("Sending…") : tx("Send")}</button>
          </div>
        </>)}
      </div>
    </div>
  );
}
