// Renders lib/dialogs.js: one modal at a time, aria-modal, focus moved in and trapped, Escape cancels, Enter
// confirms, focus returns to where it was. Mounted once at the app root (main.jsx).
import { useEffect, useRef, useState } from "react";
import { subscribeDialog } from "../lib/dialogs.js";

export default function DialogHost() {
  const [d, setD] = useState(null);
  const [value, setValue] = useState("");
  const [problem, setProblem] = useState("");
  const box = useRef(null);
  const back = useRef(null);
  useEffect(() => subscribeDialog((next) => {
    if (next && !back.current) back.current = document.activeElement;
    setD(next);
    setValue(next?.defaultValue ?? "");
    setProblem("");
  }), []);
  useEffect(() => {
    if (d) {
      const first = box.current?.querySelector("input, button.ot-btn-primary, button");
      first?.focus();
      first?.select?.();
    } else if (back.current) {
      back.current.focus?.();
      back.current = null;
    }
  }, [d]);
  if (!d) return null;
  const cancel = () => d.resolve(d.kind === "prompt" ? null : false);
  const ok = () => {
    if (d.kind === "prompt" && typeof d.validate === "function") {
      const why = d.validate(value) || "";
      if (why) { setProblem(why); box.current?.querySelector("input")?.focus(); return; }   // stays open, says why
    }
    d.resolve(d.kind === "prompt" ? value : true);
  };
  const onKey = (e) => {
    if (e.key === "Escape") { e.preventDefault(); cancel(); return; }
    if (e.key === "Enter" && e.target.tagName !== "TEXTAREA") { e.preventDefault(); ok(); return; }
    if (e.key === "Tab") {
      const f = [...box.current.querySelectorAll("button, input, select, textarea, a[href]")].filter((n) => !n.disabled);
      if (!f.length) return;
      const i = f.indexOf(document.activeElement);
      if (e.shiftKey && i <= 0) { e.preventDefault(); f[f.length - 1].focus(); }
      else if (!e.shiftKey && i === f.length - 1) { e.preventDefault(); f[0].focus(); }
    }
  };
  return (
    <div className="ot-dialog-scrim" onMouseDown={(e) => { if (e.target === e.currentTarget) cancel(); }}>
      <div ref={box} className="ot-dialog" role="dialog" aria-modal="true" aria-labelledby="ot-dialog-title" onKeyDown={onKey}>
        <h2 id="ot-dialog-title" className="ot-dialog-title">{d.title}</h2>
        {d.body && <div className="ot-dialog-body">{d.body}</div>}
        {d.kind === "prompt" && (
          <label className="ot-dialog-field">
            {d.label && <span>{d.label}</span>}
            <input className="ot-input" value={value} placeholder={d.placeholder} inputMode={d.inputMode} onChange={(e) => { setValue(e.target.value); setProblem(""); }}
              aria-invalid={problem ? true : undefined} aria-describedby={problem ? "ot-dialog-problem" : undefined} />
          </label>
        )}
        {problem && <p className="ot-dialog-problem" id="ot-dialog-problem" role="alert" style={{ color: "var(--danger, #a33a2b)", margin: "4px 0 0" }}>{problem}</p>}
        <div className="ot-dialog-actions">
          <button type="button" className="ot-btn" onClick={cancel}>{d.cancelLabel}</button>
          <button type="button" className={`ot-btn ot-btn-primary${d.tone === "danger" ? " is-danger" : ""}`} onClick={ok}>{d.confirmLabel}</button>
        </div>
      </div>
    </div>
  );
}
