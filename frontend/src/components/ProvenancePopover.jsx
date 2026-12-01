// "Show me where / is it real?" — a popover that resolves where a finish or risk
// came from: cited-vs-assumption badge, source sheet, spec line(s), the product as
// specified, and every room it applies to. Opens from a small ⌖ button.
import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router";
import { api } from "../api.js";
import usePlanSheets from "../hooks/usePlanSheets.js";
import { sourceFileLine, sourceSheetLabel } from "../lib/projectNav.js";
import { tx } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

function Badge({ cited }) {
  return (
    <span style={{
      fontFamily: "var(--f-body)", fontSize: 12,
      padding: "2px 7px", fontWeight: 700,
      color: cited ? "#0a7d3c" : "#9a5b00",
      background: cited ? "rgba(16,163,74,.12)" : "rgba(214,158,46,.16)",
      border: `1px solid ${cited ? "rgba(16,163,74,.5)" : "rgba(214,158,46,.6)"}`,
    }}>
      {cited ? "✓ cited" : tx("⚠ assumption — verify")}
    </span>
  );
}

export default function ProvenancePopover({ projectId, scopeItemId, riskId, label = "⌖" }) {
  const nav = useNavigate();
  const [open, setOpen] = useState(false);
  const [data, setData] = useState(null);
  const [err, setErr] = useState("");
  const sheets = usePlanSheets(open ? projectId : null);
  // When the trigger sits in the right portion of the viewport, a left-anchored 320px
  // panel overflows and gets clipped — flip it to open leftward (right-anchored).
  const [flip, setFlip] = useState(false);
  const wrapRef = useRef(null);

  useEffect(() => {
    if (!open) return;
    let active = true;
    setData(null); setErr("");
    api.provenance(projectId, { scope_item: scopeItemId, risk: riskId })
      .then((value) => { if (active) setData(value); }).catch((e) => { if (active) setErr(e.message); });
    return () => { active = false; };
  }, [open, projectId, scopeItemId, riskId]);

  useEffect(() => {
    if (!open) return;
    const r = wrapRef.current?.getBoundingClientRect();
    if (r) setFlip(r.left + 320 > window.innerWidth - 16);
  }, [open]);

  return (
    <span ref={wrapRef} style={{ position: "relative", display: "inline-flex" }}>
      <button onClick={() => setOpen((o) => !o)} title={tx("Show me where / is it real?")}
        style={{ border: "none", background: "transparent", cursor: "pointer", color: "var(--ink-muted)", fontSize: 12, padding: "0 3px", lineHeight: 1 }}>
        {label}
      </button>
      {open && (
        <div style={{ position: "absolute", top: 18, ...(flip ? { right: 0 } : { left: 0 }), zIndex: 60, width: 320, maxWidth: "80vw", background: "var(--paper-bright)", border: "1px solid var(--ink)", boxShadow: "0 8px 28px rgba(14,26,46,.3)", padding: 12, fontFamily: "var(--f-body)", fontSize: 12.5, color: "var(--ink)" }}>
          {err && <div style={{ color: "var(--c-danger,#b4451f)" }}>{err}</div>}
          {!data && !err && <div style={{ color: "var(--ink-muted)" }}>{tx("Resolving…")}</div>}
          {data && (
            <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
                <strong style={{ fontFamily: "var(--f-mono)", fontSize: 12 }}>{data.finish_tag || data.title || data.id}</strong>
                <Badge cited={data.cited} />
              </div>

              {data.why?.length > 0 && (
                <ul style={{ margin: 0, paddingLeft: 16, color: "var(--ink-soft)", lineHeight: 1.4 }}>
                  {data.why.map((w, i) => <li key={i}>{w}</li>)}
                </ul>
              )}

              {/* the sheet as the set names it ("A121 · Roof plan"), then the file and page it is in */}
              {(data.source_file || data.source_sheet || data.product?.source_sheet) && (
                <div style={{ fontSize: 13 }}>
                  {tx("Sheet:")}{" "}<strong>{sourceSheetLabel({ ...data, source_sheet: data.source_sheet || data.product?.source_sheet }, sheets)}</strong>
                </div>
              )}
              {data.source_file && (
                <div style={{ fontSize: 13, color: "var(--ink-muted)" }}>
                  {tx("In")}{" "}{sourceFileLine(data)}
                </div>
              )}

              {data.product && (
                <div style={{ fontSize: 12, color: "var(--ink-soft)" }}>
                  {tx("Product:")}{" "}{data.product.name || "—"}{data.product.manufacturer ? ` (${data.product.manufacturer})` : ""}
                  {data.product.owner_furnished && <span style={{ color: "var(--c-warning)", fontWeight: 600 }}>{" "}{tx("· owner-furnished (verify)")}</span>}
                </div>
              )}

              {data.spec_lines?.length > 0 && (
                <div style={{ borderTop: "1px solid var(--ink-faint)", paddingTop: 6 }}>
                  <div style={{ fontFamily: "var(--f-mono)", fontSize: 13, color: "var(--ink-muted)", marginBottom: 3 }}>{tx("SPEC")}</div>
                  {data.spec_lines.slice(0, 3).map((s) => (
                    <div key={s.id} style={{ fontSize: 13, color: "var(--ink-soft)", marginBottom: 3 }}>
                      <strong>{s.section || s.id}</strong>{s.page ? " " + tx("· p.{{page}}", { page: s.page }) : ""} — {(s.text || "").slice(0, 120)}
                    </div>
                  ))}
                </div>
              )}

              {data.rooms?.length > 0 && (
                <div style={{ borderTop: "1px solid var(--ink-faint)", paddingTop: 6 }}>
                  <div style={{ fontFamily: "var(--f-mono)", fontSize: 13, color: "var(--ink-muted)", marginBottom: 3 }}>
                    <Tx k={"APPLIES TO <0/> ROOM"} c={[data.applies_to_count]} />{data.applies_to_count === 1 ? "" : "S"}
                  </div>
                  <div style={{ fontSize: 13, color: "var(--ink-soft)" }}>
                    {data.rooms.slice(0, 12).map((rm) => rm.number || rm.name || rm.id).join(", ")}
                    {data.rooms.length > 12 ? " …" : ""}
                  </div>
                </div>
              )}

              {data.affects?.length > 0 && (
                <div style={{ fontSize: 13, color: "var(--ink-soft)" }}>
                  {tx("Affects:")}{" "}{data.affects.map((a) => a.finish_tag).filter(Boolean).join(", ") || "—"}
                </div>
              )}

              <button onClick={() => nav(`/projects/${projectId}/canvas${data.source_sheet ? `?sheet=${encodeURIComponent(data.source_sheet)}` : ""}`)}
                style={{ marginTop: 2, alignSelf: "flex-start", padding: "5px 11px", border: "none", background: "var(--ink)", color: "var(--paper-cream)", fontFamily: "var(--f-mono)", fontSize: 12, cursor: "pointer" }}>
                {tx("View on sheet →")}
              </button>
            </div>
          )}
        </div>
      )}
    </span>
  );
}
