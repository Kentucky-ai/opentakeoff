// The one-time notice that this workspace syncs to the Kentucky AI account (backend cloud_backup.py). Sync is on by default
// for every signed-in account that has accepted the Terms; no automatic upload starts until this notice has been shown, and showing it is what
// records it as shown. Settings → AI & data turns sync off.
import { useEffect, useState } from "react";
import { Link } from "react-router";
import { api } from "../api.js";
import { useAccount } from "../lib/account.js";
import Notice from "./Notice.jsx";
import { tx } from "../i18n/index.js";

export default function SyncNotice() {
  const a = useAccount();
  const [show, setShow] = useState(false);
  const signed = a.state === "signed_in" || a.state === "offline";
  const ready = a.loaded && signed && !a.terms?.needs_acceptance;
  useEffect(() => {
    if (!ready) return undefined;
    let live = true;
    api.cloudSync().then((v) => {
      if (!live || !v?.notice) return;
      setShow(true);
      api.cloudSyncNoticeShown().catch(() => {});
    }).catch(() => {});
    return () => { live = false; };
  }, [ready]);
  if (!show) return null;
  return (
    <div className="ot-sync-notice" data-testid="sync-notice"
      style={{ position: "fixed", right: 16, bottom: 16, maxWidth: 420, zIndex: 800 }}>
      <Notice tone="info" onClose={() => setShow(false)}>
        {tx("Your workspace syncs to your account. You can turn this off in Settings.")}{" "}
        <Link to="/settings#ai" onClick={() => setShow(false)}>{tx("Settings")}</Link>
      </Notice>
    </div>
  );
}
