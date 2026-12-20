// Renders lib/toast.js. Two live regions: errors are assertive (role=alert), the rest polite (role=status),
// so a screen reader hears every action result once. Mounted once at the app root (main.jsx).
import { useEffect, useState } from "react";
import { subscribeToasts, dismissToast } from "../lib/toast.js";
import { Icon } from "../brand/icons.jsx";
import { tx } from "../i18n/index.js";

const ICON = { info: "info", warn: "warning", danger: "warning", positive: "check" };

function Item({ t }) {
  return (
    <div className={`ot-toast is-${t.tone}`}>
      <span className="ot-toast-ico" aria-hidden="true"><Icon name={ICON[t.tone] || "info"} size={16} /></span>
      {/* the words take the pointer (select, copy), the line's empty rest passes it to the plans under it (feedback.css) */}
      <div className="ot-toast-msg"><span>{t.message}</span></div>
      {t.action && (
        <button type="button" className="ot-toast-act" onClick={() => { dismissToast(t.id); t.action.onClick?.(); }}>
          {t.action.label}
        </button>
      )}
      <button type="button" className="ot-toast-x" aria-label={tx("Dismiss message")} onClick={() => dismissToast(t.id)}>
        <Icon name="close" size={13} />
      </button>
    </div>
  );
}

export default function Toaster() {
  const [list, setList] = useState([]);
  useEffect(() => subscribeToasts(setList), []);
  const urgent = list.filter((t) => t.tone === "danger");
  const calm = list.filter((t) => t.tone !== "danger");
  return (
    <div className="ot-toaster">
      <div role="alert" aria-live="assertive" className="ot-toaster-stack">{urgent.map((t) => <Item key={t.id} t={t} />)}</div>
      <div role="status" aria-live="polite" className="ot-toaster-stack">{calm.map((t) => <Item key={t.id} t={t} />)}</div>
    </div>
  );
}
