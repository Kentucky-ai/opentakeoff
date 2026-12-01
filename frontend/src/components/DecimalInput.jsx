// A money, percent or rate box that reads the number the way the person typed it: "6,5" and "6.5" are both 6.5, never 65
// (QA 2026-11-30: a type="number" box dropped the decimal comma and Settings saved 65 %). It is a text box with the
// decimal keypad; lib/numericInput.js parseDecimalInput does the reading.
//
// onChange gets a plain decimal string ("6.5", "" for blank) while the text reads as one number, and the text as typed
// while it does not, so the caller's own check (Number(...) is NaN) still stops a save. Anything that is not one clear
// number says so under the box; nothing is ever saved as a different number than the one typed.
import { useEffect, useRef, useState } from "react";
import { parseDecimalInput } from "../lib/numericInput.js";
import { tx } from "../i18n/index.js";

const same = (a, b) => String(a ?? "") === String(b ?? "");

export default function DecimalInput({ id, value, onChange, percent = false, min = 0, max, allowNegative = false,
  errorId, showError = true, className = "ot-input", ...rest }) {
  const [text, setText] = useState(value == null ? "" : String(value));
  const [problem, setProblem] = useState("");
  const last = useRef(value);
  // a new value from outside (a reset, a file read, a basis switch) replaces the text; our own echo does not
  useEffect(() => {
    if (same(value, last.current)) return;
    last.current = value;
    setText(value == null ? "" : String(value));
    setProblem("");
  }, [value]);
  const change = (raw) => {
    setText(raw);
    const r = parseDecimalInput(raw, { grouping: !percent, min: allowNegative ? -Infinity : min, max: max ?? Infinity, allowNegative });
    const out = r.error ? raw : r.value == null ? "" : String(r.value);
    setProblem(r.error ? tx(r.error) : "");
    last.current = out;
    onChange?.(out);
  };
  const msgId = errorId || (id ? `${id}-num-err` : undefined);
  return (
    <>
      <input id={id} className={className} type="text" inputMode="decimal" autoComplete="off" spellCheck={false} value={text}
        onChange={(e) => change(e.target.value)} {...rest}
        aria-invalid={problem ? true : rest["aria-invalid"]}
        aria-describedby={problem && msgId ? msgId : rest["aria-describedby"]} />
      {problem && showError && <span className="setup-error decimal-input-error" id={msgId} role="alert">{problem}</span>}
    </>
  );
}
