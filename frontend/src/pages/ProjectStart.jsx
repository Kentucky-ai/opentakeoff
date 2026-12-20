// New project, the quick way (owner, 2026-12-09: "opening the app … to the new project canvas where you just drag and
// drop your plans"): the blank canvas that takes the plans (components/CanvasState.jsx BlankCanvas), shown here before
// any project exists. Nothing is saved until plans are dropped or chosen (live test 2026-12-14: each visit saved an
// empty "New project"); then the project is made, the files go in, it takes the plan set's name (lib/projectStart.js)
// and its canvas opens. Client, bid date and trades are typed later in the project panel. The full form (/projects/new)
// stays for Foreman's practice set, re-bids and plans handed over from elsewhere (lib/projectStart.js newProjectRedirect).
import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { api } from "../api.js";
import { projectPath } from "../lib/projectNav.js";
import { STARTER_NAME, announceRename } from "../lib/projectName.js";
import { sortBlankDrop, startWithPlans } from "../lib/projectStart.js";
import { findSameSet } from "../lib/sameSet.js";
import SameSetOffer from "../components/SameSetOffer.jsx";
import { trackOnce } from "../lib/track.js";
import { BlankCanvas } from "../components/CanvasState.jsx";
import PriceDropHost from "../components/PriceDropDialog.jsx";
import { tx } from "../i18n/index.js";

export default function ProjectStart() {
  const nav = useNavigate();
  const [uploading, setUploading] = useState("");
  const [err, setErr] = useState("");
  // the same plan set dropped again (retest G3): offered the project that has it, or a copy
  const [same, setSame] = useState(null);
  const onUpload = async (files, { copy = false } = {}) => {
    if (uploading) return;
    setErr(""); setSame(null);
    if (!copy) {
      const project = await findSameSet(sortBlankDrop(files).plans, await api.listProjects().catch(() => [])).catch(() => null);
      if (project) { setSame({ project, files }); return; }
    }
    setUploading(tx("Uploading…"));
    try {
      const p = await startWithPlans(api, files, {
        starterName: tx(STARTER_NAME),
        onProgress: (x) => setUploading(tx("Uploading {{file}}: {{pct}}%", { file: x.file, pct: x.pct ?? 0 })),
      });
      announceRename(p.id, p.name);
      trackOnce(`np:${p.id}`, "project_source_chosen", { source: "blank_canvas", has_files: true });
      nav(projectPath(p.id), { replace: true });
    } catch (e) {
      setUploading("");
      setErr(e?.message || tx("That didn't save. Try again."));
    }
  };
  return (
    <div className="np-page set-grid" style={{ display: "grid", minHeight: "100%" }}>
      <BlankCanvas onUpload={onUpload} uploading={uploading} uploadError={err} />
      {err && <p className="ot-help" style={{ textAlign: "center" }}><Link to="/projects/new?form=full">{tx("Use the full form instead")}</Link></p>}
      {/* a price list dropped here goes to the Library's price drop (no project is made for it) */}
      <PriceDropHost projectId="" />
      {same && <SameSetOffer project={same.project} onClose={() => setSame(null)}
        onOpen={() => nav(projectPath(same.project.id))} onCopy={() => onUpload(same.files, { copy: true })} />}
    </div>
  );
}
