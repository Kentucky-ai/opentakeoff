// Sync with Google Drive / OneDrive — the open-source app's cloud project sync (OpenTakeoff "browse your Google Drive
// projects" and "sync through your Microsoft 365 library"), opened from the canvas's More menu. Free for every
// account: the browser signs in to the person's own Drive or document library and talks to it directly; nothing goes
// through this app's server or Kentucky AI. The engine is lib/cloud/projectSync.js (the open-source layout and merge).
import { useEffect, useState } from "react";
import { api } from "../api.js";
import { configureGoogle, isGoogleConfigured, signIn as googleSignIn, getAccessToken, getUser as googleUser } from "../lib/cloud/googleAuth.js";
import { createDrive } from "../lib/cloud/drive.js";
import { createGraphDrive } from "../lib/cloud/graphDrive.js";
import { createFolderDrive, isFolderSyncSupported } from "../lib/cloud/folderDrive.js";
import { syncProject, syncSummary, ensureProjectFolder, folderIdFromLink, loadLink, saveLink, loadBase, saveBase } from "../lib/cloud/projectSync.js";
import { tx } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

export const AUTO_SYNC_MS = 120_000;
// the signed-in drive per provider, for this tab only (tokens never touch storage: the open-source rule)
const drives = new Map();
let msAuth = null;

export async function loadCloudConfig() {
  try {
    const cfg = await api.cloudSyncConfig();
    if (cfg?.google) configureGoogle(cfg.google);
    return cfg || { google: null, microsoft: null };
  } catch { return { google: null, microsoft: null }; }
}

async function connect(provider, cfg) {
  if (provider === "folder") {
    // a folder the team already syncs: picked each session (the browser keeps no handle across reloads here)
    const handle = await window.showDirectoryPicker({ id: "otp-sync", mode: "readwrite" });
    const drive = createFolderDrive(handle);
    drives.set("folder", drive);
    return { drive, who: `folder “${handle.name}”` };
  }
  if (provider === "google") {
    await googleSignIn();
    const drive = createDrive({ getToken: getAccessToken });
    drives.set("google", drive);
    return { drive, who: googleUser()?.email || "Google account" };
  }
  const { createMsalAuth } = await import("../lib/cloud/msalAuth.js");
  msAuth = msAuth || createMsalAuth({ clientId: cfg.microsoft.client_id, tenant: cfg.microsoft.tenant });
  const acc = await msAuth.signIn();
  const drive = createGraphDrive({ getToken: (o) => msAuth.getToken(o), driveId: cfg.microsoft.drive_id });
  drives.set("microsoft", drive);
  return { drive, who: acc?.username || "Microsoft 365 account" };
}

/** The drive this tab is signed in to, and the folder report templates live in (the drive's root, or the shared folder);
 * null when this tab has not signed in. For the Report tab's template copy (the open-source "Push / Load from Drive"). */
export function signedInDrive() {
  for (const p of ["google", "microsoft", "folder"]) if (drives.has(p)) return { provider: p, drive: drives.get(p), root: p === "folder" ? "" : "root" };
  return null;
}

/** One sync of the project with its linked folder, when this tab is signed in to the link's provider. */
export async function runLinkedSync(projectId, hooks) {
  const link = loadLink(projectId);
  const drive = link && drives.get(link.provider);
  if (!link || !drive) return null;
  return syncProject({ drive, folderId: link.folderId, ...hooks, base: loadBase(projectId, link), saveBase: (d) => saveBase(projectId, link, d) });
}

export default function CloudSyncDialog({ projectId, projectName = "", hooks, onClose }) {
  const [cfg, setCfg] = useState(null);
  const [link, setLink] = useState(() => loadLink(projectId));
  const [who, setWho] = useState({});
  const [folderText, setFolderText] = useState("");
  const [busy, setBusy] = useState("");
  const [msg, setMsg] = useState({ text: "", bad: false });
  useEffect(() => { let live = true; loadCloudConfig().then((c) => { if (live) setCfg(c); }); return () => { live = false; }; }, []);
  // Esc is the dialog's own (capture phase, so the canvas's Escape chain behind it never sees the press)
  useEffect(() => { const k = (e) => { if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); onClose(); } }; window.addEventListener("keydown", k, true); return () => window.removeEventListener("keydown", k, true); }, [onClose]);
  const providers = cfg ? [["google", "Google Drive", !!cfg.google || isGoogleConfigured()], ["microsoft", "OneDrive / SharePoint (Microsoft 365)", !!cfg.microsoft],
    ["folder", "A shared folder on this computer", isFolderSyncSupported()]] : [];
  const providerName = (p) => (p === "google" ? "Google Drive" : p === "microsoft" ? "Microsoft 365" : "the shared folder");

  const run = async (label, fn) => {
    setBusy(label); setMsg({ text: "", bad: false });
    try { await fn(); } catch (e) { setMsg({ text: String(e?.message || e), bad: true }); } finally { setBusy(""); }
  };
  const signIn = (provider) => run("signin", async () => {
    const r = await connect(provider, cfg);
    setWho((w) => ({ ...w, [provider]: r.who }));
    setMsg({ text: provider === "folder" ? `Using ${r.who}.` : `Signed in to ${providerName(provider)} as ${r.who}.`, bad: false });
  });
  const linkFolder = (provider) => run("link", async () => {
    const drive = drives.get(provider);
    if (!drive) throw new Error("Sign in first.");
    let folderId = provider === "folder" ? "" : folderIdFromLink(folderText), folderName = "";
    if (provider === "folder") { const f = await ensureProjectFolder(drive, "", folderText.trim() || projectName || projectId); folderId = f.id; folderName = f.name; }
    if (!folderId && provider !== "folder") {
      // the default place: an "OpenTakeoff" folder in the drive root (Drive), or the configured library folder (365)
      const root = provider === "google" ? (await ensureProjectFolder(drive, "root", "OpenTakeoff")).id : provider === "folder" ? "" : cfg.microsoft.folder_id || "root";
      const f = await ensureProjectFolder(drive, root, projectName || projectId);
      folderId = f.id; folderName = `${provider === "google" ? "OpenTakeoff/" : ""}${f.name}`;
    }
    const next = { provider, folderId, folderName: folderName || folderText.trim(), auto: link?.auto ?? true };
    saveLink(projectId, next); setLink(next);
    const r = await runLinkedSync(projectId, hooks);
    setMsg({ text: syncSummary(r), bad: false });
  });
  const syncNow = () => run("sync", async () => {
    const r = await runLinkedSync(projectId, hooks);
    if (!r) throw new Error(link.provider === "folder" ? "Pick the folder again first (the browser asks once per session)." : `Sign in to ${providerName(link.provider)} first (this tab keeps no sign-in once closed).`);
    setMsg({ text: syncSummary(r), bad: false });
  });
  const setAuto = (auto) => { const next = { ...link, auto }; saveLink(projectId, next); setLink(next); };
  const unlink = () => { saveLink(projectId, null); setLink(null); setMsg({ text: "Unlinked — the folder keeps its copy.", bad: false }); };

  return (
    <div className="ot-overlay" role="presentation" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <section role="dialog" aria-modal="true" aria-label={tx("Sync with Google Drive or OneDrive")} className="ot-dialog cloud-sync" data-cloud-sync>
        <header><strong>{tx("Sync with Google Drive / OneDrive")}</strong><button type="button" onClick={onClose} aria-label={tx("Close")}>✕</button></header>
        <p className="cs-hint"><Tx k={"Keep this project in a folder on your own Google Drive or Microsoft 365 library: its plan PDFs and its takeoff (<0/>, the open-source app's layout). Another computer — this app or the open-source app — syncs the same folder; edits on both sides merge. Your browser signs in and talks to the drive directly; nothing passes through Kentucky AI."} c={[<code>.opentakeoff/annotations.json</code> /* i18n-ignore: a file name */]} /></p>
        {!cfg && <p className="cs-hint">{tx("Checking this computer's settings…")}</p>}
        {cfg && !providers.slice(0, 2).some((p) => p[2]) && <p className="cs-off" data-cloud-off><Tx k={"Google Drive and Microsoft 365 sync are off on this computer: no Google or Microsoft app is configured. Whoever installs the app sets <0/> (a Google OAuth web client) or <1/> and <2/> (a Microsoft Entra app and a document library) — the same settings as the open-source app's build."} c={[<code>OTP_GOOGLE_CLIENT_ID</code>, <code>OTP_MSAL_CLIENT_ID</code>, <code>OTP_GRAPH_DRIVE_ID</code>] /* i18n-ignore: setting names */} /></p>}
        {providers.filter((p) => p[2]).map(([id, label]) => (
          <div key={id} className="cs-provider" data-provider={id}>
            <b>{label}</b>
            {who[id] ? <span className="cs-who">{who[id]}</span>
              : <button type="button" disabled={!!busy} onClick={() => signIn(id)}>{id === "folder" ? tx("Pick folder") : tx("Sign in")}</button>}
            {who[id] && (!link || link.provider !== id) && <>
              <input aria-label={tx("Folder link (optional)")} placeholder={id === "google" ? tx("Drive folder link — blank for OpenTakeoff/<project>") : id === "folder" ? tx("blank for a <project> folder inside it") : tx("blank for the library's project folder")}
                value={folderText} onChange={(e) => setFolderText(e.target.value)} />
              <button type="button" disabled={!!busy} onClick={() => linkFolder(id)}>{tx("Link and sync")}</button>
            </>}
          </div>
        ))}
        {link && <div className="cs-link" data-linked={link.provider}>
          <span><Tx k={"Linked to {{provider}}: <0/>"} values={{ provider: providerName(link.provider) }} c={[<b>{link.folderName || link.folderId || tx("(the folder itself)")}</b>]} /></span>
          <button type="button" disabled={!!busy} onClick={syncNow}>{busy === "sync" ? tx("Syncing…") : tx("Sync now")}</button>
          <label><input type="checkbox" checked={!!link.auto} onChange={(e) => setAuto(e.target.checked)} /> {tx("Keep in sync while this project is open (every 2 minutes)")}</label>
          <button type="button" className="cs-quiet" onClick={unlink}>{tx("Unlink")}</button>
        </div>}
        {msg.text && <p role="status" className={msg.bad ? "cs-msg is-bad" : "cs-msg"}>{msg.text}</p>}
      </section>
    </div>
  );
}
