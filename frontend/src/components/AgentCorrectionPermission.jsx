import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { api } from "../api.js";
import { useAuth } from "../auth.jsx";
import { REVIEW } from "../lib/vocabulary.js";
import { tx, appLocale } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

// Uncontrolled by default (its own button). With `open` / `onOpenChange` the caller opens it (e.g. from a menu) and
// no button is rendered.
export default function AgentCorrectionPermission({ projectId, className = "spline-panel-button", children, open: openProp, onOpenChange }) {
  const { isManager, signedIn } = useAuth();
  const [openState, setOpenState] = useState(false);
  const controlled = openProp !== undefined;
  const open = controlled ? openProp : openState;
  const setOpen = (v) => (controlled ? onOpenChange?.(v) : setOpenState(v));
  const [permission, setPermission] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    let live = true;
    setPermission(null);
    if (open) api.agentCorrectionPermission(projectId)
      .then((p) => { if (live) { setPermission(p); setError(""); } })
      .catch((e) => { if (live) setError(e.message); });
    return () => { live = false; };
  }, [projectId, open]);
  async function change(enabled) {
    setBusy(true); setError("");
    try { setPermission(await api.setAgentCorrectionPermission(projectId, enabled)); }
    catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }
  // Off unless a manager turned it on (audit #27; the server resolves the default and any expired grant). Even on, a
  // fix never changes a kept shape by itself: it arrives as a suggestion with the before/after quantity.
  const enabled = !!permission?.enabled;
  const until = permission?.expires_ts ? new Date(permission.expires_ts) : null;
  const untilText = until && !Number.isNaN(until.getTime()) ? until.toLocaleString(appLocale(), { weekday: "short", hour: "numeric", minute: "2-digit" }) : "";
  return <>
    {!controlled && <button type="button" className={className} title={tx("Agent fixes — whether the assistant may suggest fixes to your kept outlines")} aria-label={tx("Agent fixes")} aria-expanded={open} aria-pressed={open}
      onClick={() => setOpen(!open)}>
      {children || tx("Agent fixes")}
    </button>}
    {open && createPortal(<section aria-label={tx("Agent fixes to kept takeoff")} className="cv-popover" style={{ position: "fixed", right: 24, top: 160, zIndex: 1000, width: "min(340px, calc(100vw - 48px))", maxHeight: "calc(100vh - 184px)", overflowY: "auto", whiteSpace: "normal", padding: 18, fontSize: "var(--fs-s)", lineHeight: 1.5 }}>
      <h3 style={{ margin: "0 0 6px", fontSize: "var(--fs-l)", fontWeight: 600 }}>{tx("Agent fixes to kept takeoff")}</h3>
      <p>{tx("Off unless a manager turns it on. When it is on, the assistant may suggest a corrected outline for a kept floor or deduction polygon in this project when it finds an error.")}</p>
      <p><Tx k={"A fix never changes your kept shape by itself: it arrives as a <0>suggestion</0>, dashed on the plan, with the quantity before and after. <1/> replaces your shape with it; <2/> leaves your shape as it was. Shapes with an Approval stamp are never touched."} c={[<b />, REVIEW.keep, REVIEW.dismiss]} /></p>
      {permission && <p><b>{!enabled ? (permission.default ? tx("Off (the project default).") : tx("Off: turned off by {{authorized_by}}.", { authorized_by: permission.authorized_by })) : tx("On: turned on by {{authorized_by}}{{v1}}.", { authorized_by: permission.authorized_by, v1: untilText ? ` until ${untilText}` : "" })}</b></p>}
      {error && <p role="alert">{error}</p>}
      <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
      {isManager && signedIn ? <button type="button" className="ot-btn ot-btn-sm ot-btn-primary" disabled={busy || !permission} onClick={() => change(!enabled)}>
        {busy ? tx("Saving…") : enabled ? tx("Turn agent fixes off") : tx("Turn agent fixes on for 24 hours")}
      </button> : <p>{tx("A signed-in preconstruction manager can turn this on or off.")}</p>}
      <button type="button" className="ot-btn ot-btn-sm" onClick={() => setOpen(false)}>{tx("Close")}</button>
      </div>
    </section>, document.body)}
  </>;
}
