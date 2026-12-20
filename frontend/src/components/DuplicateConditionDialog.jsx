// Twin a condition — same finish, different floor.
//
// Sheet vinyl on the 1st floor and sheet vinyl on the 2nd floor are the same goods over
// different decks, so they want different sealers and glues. The twin arrives carrying the
// original's whole build-up and keeps FOLLOWING it: change a waste factor on the family and
// every floor gets it, override the sealer here and only here.
//
// The one thing this dialog exists to enforce: a variant needs its own TAG. The commit resolves
// a condition to its scope item on tag identity, so two conditions sharing a tag land in one
// group and the second one's build-up is silently dropped — the differing glue would just
// vanish from the bid. Typing the label is what makes the tag distinct, which is why the label
// is required rather than optional.
//
// (Also retires a prompt() call — those freeze CDP-driven sessions dead.)
import { useEffect, useMemo, useRef, useState } from "react";
import { normTag } from "../lib/tags.js";
import { variantTag, baseTagOf } from "../lib/variants.js";
import { tx } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

// what the twin brings along: its build-up rows and its type (a trade condition) or its finish type and subfloor
function CarriesLine({ rows, trade }) {
  const n = <b style={{ color: "var(--ink)" }}>{rows}</b>;
  if (rows === 0) return trade ? tx("It carries its type, with no supporting materials yet.") : tx("It carries the finish type and the subfloor, with no supporting materials yet.");
  if (rows === 1) return trade ? tx("It carries its one build-up row and its type.") : tx("It carries its one build-up row, the finish type and the subfloor.");
  return trade ? <Tx k={"It carries its <0/> build-up rows and its type."} c={[n]} /> : <Tx k={"It carries its <0/> build-up rows, the finish type and the subfloor."} c={[n]} />;
}

export default function DuplicateConditionDialog({ cond, taken = new Set(), levels = [], onCreate, onClose }) {
  const [label, setLabel] = useState("");
  const [labelOriginal, setLabelOriginal] = useState("");
  const inputRef = useRef(null);
  useEffect(() => { inputRef.current?.focus(); }, []);
  useEffect(() => {
    const onKey = (e) => { if (e.key === "Escape") { e.stopPropagation(); onClose(); } };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [onClose]);

  const base = baseTagOf(cond.finish_tag);
  const trimmed = label.trim();
  const tag = trimmed ? variantTag(base, trimmed) : "";
  // identity is normalized, display is the estimator's spelling — never compare tags with ==
  const clash = tag && taken.has(normTag(tag));
  const rows = (cond.buildup || []).length;
  const ok = !!trimmed && !clash;
  const submit = () => { if (ok) onCreate(cond, trimmed, labelOriginal.trim() || null); };

  // The sheets in this project that look like levels, offered as one-click labels so a variant
  // lines up with the drawing set instead of with somebody's shorthand.
  const suggestions = useMemo(() => {
    const seen = new Set([normTag(cond.variant_label || "")]);
    return levels.filter((l) => {
      const k = normTag(l);
      if (!l || seen.has(k) || taken.has(normTag(variantTag(base, l)))) return false;
      seen.add(k);
      return true;
    }).slice(0, 6);
  }, [levels, taken, base, cond.variant_label]);

  // tags read in the body face, weight carries the emphasis (the app frame's voice)
  const mono = { fontWeight: 600 };

  return (
    <div onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}
      className="ot-overlay" style={{ zIndex: 60 }}>
      <div role="dialog" aria-label={tx("Duplicate this condition")} className="ot-dialog"
        style={{ width: 440, maxHeight: "80vh", display: "flex", flexDirection: "column" }}>
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", padding: "14px 14px 12px 18px", borderBottom: "1px solid var(--ink-faint)" }}>
          <strong style={{ fontFamily: "var(--f-body)", fontSize: 15, fontWeight: 600 }}>{tx("Duplicate")}{" "}{cond.finish_tag}</strong>
          <button type="button" onClick={onClose} aria-label={tx("Close")} className="ot-icon-btn" style={{ width: 28, height: 28, fontSize: 18, lineHeight: 1 }}>×</button>
        </div>

        <div style={{ padding: "14px 18px 4px", display: "flex", flexDirection: "column", gap: 6 }}>
          <span className="cv-dlg-label">{tx("Variant label")}</span>
          <input ref={inputRef} value={label} onChange={(e) => setLabel(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); submit(); } }}
            placeholder={tx("e.g. 2nd Floor")} className="ot-input" aria-invalid={clash || undefined}
            style={{ minHeight: 36, padding: "6px 10px", fontSize: 13 }} />
          {suggestions.length > 0 && (
            <div style={{ display: "flex", flexWrap: "wrap", gap: 4 }}>
              {suggestions.map((s) => (
                <button key={s} onClick={() => setLabel(s)} title={tx("Label this variant \"{{s}}\" — the level as the drawings name it", { s })}
                  className="ot-chip" style={{ minHeight: 26, fontSize: 12 }}>{s}</button>
              ))}
            </div>
          )}
          <div style={{ fontSize: 11.5, color: clash ? "var(--c-danger)" : "var(--ink-muted)", minHeight: 17 }}>
            {clash ? <>{tx("A condition is already tagged")}{" "}<b style={mono}>{tag}</b>.</>
              : tag ? <>{tx("New condition:")}{" "}<b style={{ ...mono, color: "var(--ink)" }}>{tag}</b></>
              : <>{tx("A label is what makes the twin its own takeoff line.")}</>}
          </div>
        </div>

        <div style={{ margin: "2px 18px 0", padding: "10px 12px", background: "var(--surface-pop)", border: "1px solid var(--ink-faint)", borderRadius: 8, fontSize: 12, color: "var(--ink-muted)", lineHeight: 1.5 }}>
          {/* whole sentences, so each language words them whole (tester W14: the pieces read garbled) */}
          <CarriesLine rows={rows} trade={!!cond.trade} />{" "}
          <Tx k={"It starts with no takeoffs: you measure into it.<0/>Its rows keep <1>following <2/></1> until you edit them here."} c={[<br />, <b style={{ color: "var(--ink)" }} />, cond.finish_tag]} />
        </div>

        {!cond.variant_label && (
          <div style={{ padding: "10px 18px 0", display: "flex", flexDirection: "column", gap: 6 }}>
            <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 12.5, cursor: "pointer" }}>
              <input type="checkbox" checked={labelOriginal !== ""} onChange={(e) => setLabelOriginal(e.target.checked ? tx("1st Floor") : "")} />
              <span>{tx("Also label the original")}</span>
            </label>
            {labelOriginal !== "" && (
              <div style={{ display: "flex", alignItems: "center", gap: 6, paddingLeft: 20 }}>
                <input value={labelOriginal} onChange={(e) => setLabelOriginal(e.target.value)} placeholder={tx("e.g. 1st Floor")}
                  className="ot-input" style={{ width: 140, minHeight: 30, padding: "4px 8px", fontSize: 12.5 }} />
                <span style={{ fontSize: 11, color: "var(--ink-muted)" }}>
                  → <b style={mono}>{variantTag(base, labelOriginal.trim()) || base}</b>
                </span>
              </div>
            )}
          </div>
        )}

        <div className="ot-dialog-foot" style={{ marginTop: 14 }}>
          <button type="button" className="ot-btn" onClick={onClose}>{tx("Cancel")}</button>
          <button type="button" className="ot-btn ot-btn-primary" onClick={submit} disabled={!ok}>{tx("Duplicate")}</button>
        </div>
      </div>
    </div>
  );
}
