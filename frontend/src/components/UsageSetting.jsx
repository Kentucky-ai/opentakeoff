// The "Help improve OpenTakeoff" switch (desktop app only). Used in Settings › Account & AI and in the first-run dialog.
import { useState } from "react";
import { USAGE_DETAIL, USAGE_LABEL } from "../lib/desktopUsage.js";
import { tx } from "../i18n/index.js";

export default function UsageSetting({ usage, change, compact = false }) {
  const [err, setErr] = useState("");
  if (!usage.loaded || !usage.available) return null;
  const toggle = async (e) => {
    setErr("");
    try { await change({ send_install_id: e.target.checked }); } catch (x) { setErr(x.message || tx("Could not save that")); }
  };
  return (
    <div className="aa-usage" data-testid="usage-setting">
      <label className="aa-usage-row">
        <input type="checkbox" checked={usage.send_install_id} onChange={toggle} data-testid="usage-toggle" />
        <span><b>{USAGE_LABEL}</b>{!compact && <><br /><span className="ot-help">{USAGE_DETAIL}</span></>}</span>
      </label>
      {compact && <p className="ot-help" style={{ margin: "4px 0 0 26px" }}>{USAGE_DETAIL}{" "}{tx("You can change this later in Settings.")}</p>}
      {err && <p role="alert" style={{ color: "var(--danger, #a33a2b)", margin: "4px 0 0" }}>{err}</p>}
    </div>
  );
}
