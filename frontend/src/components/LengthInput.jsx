// A length box that takes what estimators type — 9'-6", 9' 6", 9-6, 114", 9.5 (and metres in a metric job) — shows what it
// understood ("= 9.5 ft") and hands the stored value (feet, or inches for a thickness) to onCommit as soon as the text
// reads. A box it cannot read says so and, when left, goes back to what was there and says why ("Not saved: …"), or, with
// keepInvalid (a dialog that holds the text until Create), keeps the text and its hint. lib/lengthInput.js is the one
// parser; `parse` names the rule for the kind of length (parseHeight for a height). onError hears the box's reason, ""
// when it reads.
import { useRef, useState } from "react";
import { formatLength, lengthBoxLeave, lengthUnitWord, parseLength, understood } from "../lib/lengthInput.js";

export default function LengthInput({ value, onCommit, field = "ft", units = "imperial", className = "ot-input", style, wrapperStyle, placeholder,
  parse = parseLength, keepInvalid = false, onError, ...rest }) {
  const shown = formatLength(value, { units, field });
  const [draft, setDraft] = useState(null);          // null = not editing: the box shows the stored value
  const [refused, setRefused] = useState("");        // why the box went back to the stored value when it was left
  const cancelled = useRef(false);
  const text = draft ?? shown;
  const opts = { units, field };
  const parsed = draft == null ? null : parse(draft, opts);
  const note = draft == null ? refused : parsed?.error ? parsed.error : understood(draft, opts);
  const same = (v) => (v ?? null) === (value == null || value === "" ? null : Number(value));
  // typed text that reads is handed over as it is typed (the box always matches the estimate); text that does not read
  // is left alone and flagged, and the box goes back to the stored value when it is left
  const type = (t) => { setDraft(t); setRefused(""); const r = parse(t, opts); onError?.(r.error || ""); if (!r.error && !same(r.value)) onCommit(r.value); };
  const leave = () => {
    if (cancelled.current) { cancelled.current = false; setDraft(null); setRefused(""); onError?.(""); return; }
    const out = lengthBoxLeave(draft, { parse, keepInvalid, ...opts });
    setDraft(out.draft); setRefused(out.refused);
    if (out.draft == null) onError?.("");
  };
  const id = useRef(`len-${Math.random().toString(36).slice(2, 8)}`).current;
  const bad = !!(parsed?.error || refused);
  return (
    <span style={{ display: "inline-flex", flexDirection: "column", alignItems: "flex-start", ...wrapperStyle }}>
      <input {...rest} type="text" inputMode="text" className={className} style={style} value={text} placeholder={placeholder ?? lengthUnitWord(units, field)}
        aria-invalid={parsed?.error ? true : undefined} aria-describedby={note ? id : undefined} autoComplete="off" spellCheck={false}
        onChange={(e) => type(e.target.value)} onFocus={(e) => { setRefused(""); e.target.select(); }} onBlur={leave}
        onKeyDown={(e) => {
          if (e.key === "Enter") { e.preventDefault(); e.target.blur(); }
          else if (e.key === "Escape" && draft != null) { e.stopPropagation(); cancelled.current = true; e.target.blur(); }
        }} />
      {note && <span id={id} role="status" style={{ fontSize: 10.5, lineHeight: 1.2, color: bad ? "var(--c-danger, #b42318)" : "var(--ink-muted)", whiteSpace: "nowrap" }}>{note}</span>}
    </span>
  );
}
