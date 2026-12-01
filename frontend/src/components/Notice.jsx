// Inline notice — toned, dismissible, fades in. Errors announce assertively (role=alert);
// everything else is a polite status.
import { Icon } from "../brand/icons.jsx";
import { tx } from "../i18n/index.js";

const TONE = {
  info:     { cls: "", icon: "info" },
  warn:     { cls: "is-warn", icon: "warning" },
  danger:   { cls: "is-danger", icon: "warning" },
  positive: { cls: "is-positive", icon: "check" },
};

export default function Notice({ tone = "danger", onClose, children, style }) {
  if (!children) return null;
  const t = TONE[tone] || TONE.danger;
  return (
    <div role={tone === "danger" ? "alert" : "status"} className={`ot-notice fade-in ${t.cls}`} style={style}>
      <span className="ot-notice-ico"><Icon name={t.icon} size={17} /></span>
      <div className="ot-notice-body">{children}</div>
      {onClose && (
        <button type="button" className="ot-icon-btn" onClick={onClose} aria-label={tx("Dismiss")} style={{ width: 24, height: 24, margin: "-2px -4px -2px 0" }}>
          <Icon name="close" size={14} />
        </button>
      )}
    </div>
  );
}
