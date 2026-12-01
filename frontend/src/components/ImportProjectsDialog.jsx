// Import projects — every format an OpenTakeoff (open-source) user has today, onto this app's projects
// (backend oss_import.py): a browser backup (.otkx), a project archive (.otk), a takeoff export (.takeoff.json),
// a company profile (.otprofile) or a Drive project folder (picked as a folder, or a .zip of one).
//
// Two steps, so nothing lands unseen: the file is read and summarized first (per project: plans, conditions,
// shapes, quantities, revisions, who drew what, what goes to the estimate and what is kept for review; the
// library's counts), then imported on the estimator's word. The result says, per project, what landed — with a
// link — and anything that could not.
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { api } from "../api.js";
import { plural } from "../lib/vocabulary.js";
import { tx, appLocale } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

const ACCEPT = ".otkx,.otk,.json,.otprofile,.zip";
const fmtWord = { otkx: "browser backup", otk: "project archive", canvas: "takeoff export", profile: "company profile", folder: "project folder" };
const money = (n) => (Number(n) || 0).toLocaleString(appLocale(), { style: "currency", currency: "USD" });
const num = (n) => (Number(n) || 0).toLocaleString(appLocale(), { maximumFractionDigits: 2 });

function Quantities({ q }) {
  const parts = [];
  if (q?.area_sf) parts.push(`${num(q.area_sf)} SF`);
  if (q?.linear_lf) parts.push(`${num(q.linear_lf)} LF`);
  if (q?.count) parts.push(`${num(q.count)} EA`);
  return <span>{parts.length ? parts.join(" · ") : tx("no quantities")}</span>;
}

function LibraryLines({ lib, skip = [] }) {
  const rows = Object.entries(lib || {}).filter(([k]) => !skip.includes(k));
  if (!rows.length) return null;
  const words = { condition_templates: "condition templates", material_library: "materials", stamp_library: "stamps",
    report_templates: "report templates", report_theme: "report theme", report_cols: "report columns", report_groupby: "report grouping",
    company_profiles: "company profiles", estimating_defaults: "estimating defaults", assembly_library: "assemblies" };
  return (
    <ul style={{ margin: "4px 0 0", paddingLeft: 18 }}>
      {rows.map(([k, v]) => <li key={k}>{words[k] || k}: {typeof v === "number" ? v : Array.isArray(v) ? v.length : JSON.stringify(v)}</li>)}
    </ul>
  );
}


const names = (list, n = 6) => `${list.slice(0, n).join(", ")}${list.length > n ? tx(", +{{v1}} more", { v1: list.length - n }) : ""}`;
const pad = { display: "block", border: "1px solid var(--ink-faint)", padding: "8px 10px", marginBottom: 8, fontSize: 12.5 };

// What applying the file's libraries would do, item by item, before anything is written: materials to the cost library,
// assemblies to the assembly library (each linked to your cost item), estimating defaults only if ticked, and what stays
// for review listed by name.
function LibraryPlan({ plan, apply, setApply }) {
  const m = plan.materials || { new: [], exists: [] };
  const a = plan.assemblies || { new: [], exists: [], needs_materials: [] };
  const d = Object.entries(plan.defaults || {});
  const kept = plan.kept_names || {};
  const tick = (key) => (e) => setApply((x) => ({ ...x, [key]: e.target.checked }));
  const show = (v) => (Array.isArray(v) ? (v.length ? v.join("; ") : "none") : v === "" || v == null ? "none" : String(v));
  return (
    <div data-library-plan="">
      {(m.new.length > 0 || m.exists.length > 0) && (
        <label style={pad}>
          <input type="checkbox" disabled={!m.new.length} checked={!!apply.materials && m.new.length > 0} onChange={tick("materials")} />{" "}
          <b>{tx("Materials")}</b> — {m.new.length ? tx("add {{plural}} to your cost library", { plural: plural(m.new.length, "material") }) : tx("nothing new to add")}
          {m.new.length > 0 && <div style={{ color: "var(--ink-muted)" }}>{names(m.new.map((x) => `${x.name}${x.price != null ? ` ${money(x.price)}/${x.unit}` : ""}`))}</div>}
          {m.exists.length > 0 && <div style={{ color: "var(--ink-muted)" }}>{tx("Already in your cost library (kept as yours, never overwritten):")}{" "}{names(m.exists.map((x) => `${x.name}${x.yours != null && x.theirs != null && x.yours !== x.theirs ? " " + tx("— yours {{money}}, theirs {{money2}}", { money: money(x.yours), money2: money(x.theirs) }) : ""}`))}</div>}
        </label>
      )}
      {(a.new.length > 0 || a.exists.length > 0 || a.needs_materials.length > 0) && (
        <label style={pad}>
          <input type="checkbox" disabled={!a.new.length} checked={!!apply.assemblies && a.new.length > 0} onChange={tick("assemblies")} />{" "}
          <b>{tx("Assemblies")}</b> — {a.new.length ? tx("add {{plural}} to your assembly library", { plural: plural(a.new.length, "assembly") }) : tx("nothing new to add")}
          {a.new.length > 0 && <div style={{ color: "var(--ink-muted)" }}>{names(a.new)}{tx(". Each line is linked to your cost item of the same name.")}</div>}
          {a.exists.length > 0 && <div style={{ color: "var(--ink-muted)" }}>{tx("Already yours (kept):")}{" "}{names(a.exists)}</div>}
          {a.needs_materials.map((x) => <div key={x.name} style={{ color: "var(--c-warning)" }}>{x.name} {" "}<Tx k={"can't be added: it needs <0/> in the cost library."} c={[x.missing.length ? names(x.missing) : "materials"]} /></div>)}
        </label>
      )}
      {d.length > 0 && (
        <label style={pad}>
          <input type="checkbox" checked={!!apply.defaults} onChange={tick("defaults")} /> <Tx k={"<0>Estimating defaults</0> — use these as your company's defaults <1>(off unless you tick it: they would replace yours)</1>"} c={[<b />, <span style={{ color: "var(--ink-muted)" }} />]} />
          <table style={{ marginTop: 4, fontSize: 12 }}><tbody>
            {d.map(([k, v]) => <tr key={k}><td style={{ paddingRight: 12 }}>{k.replace(/^default_/, "").replace(/_/g, " ")}</td><td style={{ color: "var(--ink-muted)", paddingRight: 8 }}>{tx("yours:")}{" "}{show(v.yours)}</td><td>→ {show(v.new)}</td></tr>)}
          </tbody></table>
        </label>
      )}
      {(kept.stamp_library?.length > 0 || kept.company_profiles?.length > 0) && (
        <div style={{ ...pad, color: "var(--ink-muted)" }}>
          {tx("Kept for review (no place here yet; saved with the import):")}
          {kept.stamp_library?.length > 0 && <div>{tx("Stamps:")}{" "}{names(kept.stamp_library, 10)}</div>}
          {kept.company_profiles?.length > 0 && <div>{tx("Company profile:")}{" "}{names(kept.company_profiles)}</div>}
        </div>
      )}
    </div>
  );
}

export default function ImportProjectsDialog({ onClose, onImported, files: initialFiles }) {
  const fileRef = useRef(null);
  const folderRef = useRef(null);
  const [stage, setStage] = useState("pick");      // pick | reading | review | writing | done
  const [error, setError] = useState("");
  const [preview, setPreview] = useState(null);
  const [picked, setPicked] = useState({});
  const [withLibrary, setWithLibrary] = useState(true);
  const [applyLib, setApplyLib] = useState({ materials: true, assemblies: true, defaults: false });   // defaults are the company's: unticked
  const [result, setResult] = useState(null);
  const token = preview?.token;

  // a file dropped on the Projects page (a job archive) arrives here already chosen: read and shown before anything lands
  useEffect(() => { if (initialFiles?.length) read(initialFiles); }, []);   // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const onKey = (e) => { if (e.key === "Escape" && stage !== "writing") { e.stopPropagation(); close(); } };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  });

  function close() {
    if (token && stage === "review") api.cancelImport(token).catch(() => {});
    onClose();
  }

  async function read(files) {
    const list = [...(files || [])];
    if (!list.length) return;
    setError(""); setStage("reading");
    try {
      const p = await api.previewImport(list);
      setPreview(p);
      // a job already imported from this same file starts unticked (Skip); ticking it is "Import anyway"
      setPicked(Object.fromEntries((p.projects || []).filter((x) => !x.error).map((x) => [x.key, !x.already_imported?.length])));
      setStage("review");
    } catch (e) {
      setError(e.message); setStage("pick");
    }
  }

  async function write() {
    setStage("writing"); setError("");
    try {
      const keys = (preview.projects || []).filter((p) => picked[p.key]).map((p) => p.key);
      const r = await api.commitImport(token, { projects: keys, library: withLibrary, applyLibrary: applyLib });
      setResult(r); setStage("done");
      if ((r.projects || []).some((p) => p.ok)) onImported?.(r);
    } catch (e) {
      setError(e.message); setStage("pick"); setPreview(null);
    }
  }

  const projects = preview?.projects || [];
  const chosen = projects.filter((p) => picked[p.key]).length;
  const hasLibrary = preview && Object.keys(preview.library || {}).length > 0;

  return (
    <div onMouseDown={(e) => { if (e.target === e.currentTarget && stage !== "writing") close(); }}
      style={{ position: "fixed", inset: 0, zIndex: 60, background: "rgba(14,26,46,.28)", display: "flex", alignItems: "center", justifyContent: "center", padding: 20 }}>
      <div role="dialog" aria-label={tx("Import projects")} aria-modal="true" data-import-projects=""
        style={{ width: 720, maxWidth: "100%", maxHeight: "90vh", display: "flex", flexDirection: "column", background: "var(--paper-bright)", border: "1px solid var(--ink-faint)", boxShadow: "var(--shadow-pop)" }}>
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", padding: "10px 14px", borderBottom: "1px solid var(--ink-faint)" }}>
          <strong style={{ fontFamily: "var(--f-display)", fontSize: 14 }}>{tx("Import projects")}</strong>
          <button onClick={close} aria-label={tx("Close")} disabled={stage === "writing"}
            style={{ border: "none", background: "none", cursor: "pointer", fontSize: 17, lineHeight: 1, color: "var(--ink-muted)" }}>×</button>
        </div>

        <div style={{ padding: 14, overflow: "auto", fontSize: 13, lineHeight: 1.5, color: "var(--ink)" }}>
          {error && <div role="alert" style={{ color: "var(--c-danger)", marginBottom: 10 }}>{error}</div>}

          {(stage === "pick" || stage === "reading") && (
            <>
              <p style={{ marginTop: 0 }}>
                <Tx k={"Bring your OpenTakeoff work here: a <0>browser backup</0> (.otkx), a <1>project archive</1> (.otk), a <2>takeoff export</2> (.takeoff.json), a <3>company profile</3> (.otprofile), or a <4>Drive project folder</4>. You see what will be imported before anything is written; existing projects and library items are never changed."} c={[<b />, <b />, <b />, <b />, <b />]} />
              </p>
              <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                <button type="button" className="ot-btn ot-btn-primary" disabled={stage === "reading"} onClick={() => fileRef.current?.click()}>
                  {stage === "reading" ? tx("Reading…") : tx("Choose a file")}
                </button>
                <button type="button" className="ot-btn" disabled={stage === "reading"} onClick={() => folderRef.current?.click()}>{tx("Choose a project folder")}</button>
              </div>
              <input ref={fileRef} type="file" accept={ACCEPT} hidden data-import-file=""
                onChange={(e) => { const f = e.target.files; read(f ? [...f] : []); e.target.value = ""; }} />
              <input ref={folderRef} type="file" hidden webkitdirectory="" directory="" multiple data-import-folder=""
                onChange={(e) => { const f = e.target.files; read(f ? [...f] : []); e.target.value = ""; }} />
            </>
          )}

          {stage === "review" && preview && (
            <>
              <p style={{ marginTop: 0 }}>
                <b>{preview.source}</b>{" "}{tx("is")}{" "}{/^[aeiou]/.test(fmtWord[preview.format] || "") ? "an" : "a"} {fmtWord[preview.format] || preview.format}.
                {projects.length ? " " + tx("It holds {{plural}}; each becomes a new project here.", { plural: plural(projects.length, "project") }) : " " + tx("It holds no projects.")}
              </p>
              {projects.map((p) => (
                <label key={p.key} data-import-project={p.key}
                  style={{ display: "block", border: "1px solid var(--ink-faint)", padding: "8px 10px", marginBottom: 8, opacity: p.error ? 0.7 : 1 }}>
                  <div style={{ display: "flex", gap: 8, alignItems: "baseline" }}>
                    <input type="checkbox" disabled={!!p.error} checked={!!picked[p.key]} onChange={(e) => setPicked((x) => ({ ...x, [p.key]: e.target.checked }))} />
                    <b>{p.name}</b>
                    <span style={{ color: "var(--ink-muted)", marginLeft: "auto" }}><Quantities q={p.quantities} /></span>
                  </div>
                  {p.already_imported?.length > 0 && (
                    <div data-already-imported="" style={{ color: "var(--c-warning)", fontSize: 12, margin: "2px 0 4px 24px" }}>
                      {tx("Already imported as")}{" "}{p.already_imported.map((a) => `${a.name}${a.at ? ` on ${new Date(a.at).toLocaleDateString(appLocale())}` : ""}${a.archived ? " " + tx("(archived)") : ""}`).join(", ")}.
                      {" "}{picked[p.key] ? tx("It will be imported again as a new project.") : tx("Skipped: tick it to import anyway.")}
                    </div>
                  )}
                  {p.error ? <div style={{ color: "var(--c-danger)" }}>{p.error}</div> : (
                    <div style={{ color: "var(--ink-muted)", fontSize: 12 }}>
                      {plural(p.plans.length, "plan")} · {plural(p.conditions, "condition")} · {plural(p.shapes, "shape")}
                      {p.markups ? ` · ${plural(p.markups, "markup")}` : ""}{p.approvals ? ` · ${plural(p.approvals, "approval")}` : ""}
                      {p.snapshots ? ` · ${plural(p.snapshots, "saved revision")}` : ""}
                      {p.held ? <> · <b>{plural(p.held, "item")}{" "}{tx("waiting for plans")}</b></> : null}
                      <br />
                      <Tx k={"Drawn by: <0/>, <1/><2/> — kept as they were."} c={[plural(p.provenance.person, "person shape"), plural(p.provenance.agent, "AI shape"), p.provenance.pending_review ? " " + tx("({{pending_review}} still to review)", { pending_review: p.provenance.pending_review }) : ""]} />
                      {Object.keys(p.estimate || {}).length ? <><br />{tx("To the estimate:")}{" "}{Object.entries(p.estimate).map(([k, v]) => `${k.replace(/_/g, " ")} (${v.length})`).join(", ")}</> : null}
                      {p.estimate_total != null ? <><br /><Tx k={"Estimate total, as OpenTakeoff priced it: <0/> — carried to the cent"} c={[<b>{money(p.estimate_total)}</b>]} /></> : null}
                      {p.kept_for_review?.length ? <><br />{tx("Kept for review (no place here yet):")}{" "}{p.kept_for_review.join(", ")}</> : null}
                      {p.notes?.map((n, i) => <div key={i}>• {n}</div>)}
                    </div>
                  )}
                </label>
              ))}
              {hasLibrary && (
                <label style={{ display: "block", border: "1px solid var(--ink-faint)", padding: "8px 10px", marginBottom: 8 }}>
                  <input type="checkbox" checked={withLibrary} onChange={(e) => setWithLibrary(e.target.checked)} /> <Tx k={"<0>Libraries</0> — added to your company library; items you already have are kept as yours"} c={[<b />]} />
                  <LibraryLines lib={preview.library} skip={["material_library", "assembly_library", "estimating_defaults", "stamp_library", "company_profiles"]} />
                </label>
              )}
              {hasLibrary && withLibrary && preview.library_plan && <LibraryPlan plan={preview.library_plan} apply={applyLib} setApply={setApplyLib} />}
              {preview.notes?.length > 0 && <div style={{ color: "var(--ink-muted)", fontSize: 12 }}>{preview.notes.map((n, i) => <div key={i}>• {n}</div>)}</div>}
            </>
          )}

          {stage === "writing" && <p>{tx("Importing…")}</p>}

          {stage === "done" && result && (
            <>
              {(result.projects || []).map((p) => (
                <div key={p.key} data-import-result={p.ok ? "ok" : "failed"} style={{ borderLeft: `3px solid ${p.ok ? "var(--c-ok, #2f7d54)" : "var(--c-danger)"}`, padding: "4px 10px", marginBottom: 8 }}>
                  {p.ok ? (
                    <>
                      <Link to={`/projects/${p.project_id}`} onClick={onClose}><b>{p.name}</b></Link> — {plural(p.plans, "plan")}, {plural(p.conditions, "condition")}, {plural(p.shapes, "shape")}
                      {p.revisions ? `, ${plural(p.revisions, "revision")}` : ""}{p.held ? tx(", {{held}} waiting for plans", { held: p.held }) : ""}
                      <div style={{ color: "var(--ink-muted)", fontSize: 12 }}><Quantities q={p.quantities} />{p.estimate_total != null ? <>{" "}{tx("· estimate")}{" "}{money(p.estimate_total)}</> : null}</div>
                      {p.notes?.map((n, i) => <div key={i} style={{ color: "var(--ink-muted)", fontSize: 12 }}>• {n}</div>)}
                    </>
                  ) : <><b>{p.name}</b>{" "}{tx("was not imported:")}{" "}{p.error}</>}
                </div>
              ))}
              {result.library && Object.keys(result.library).length > 0 && (
                <div style={{ fontSize: 12 }}>
                  <b>{tx("Library")}</b>
                  {Object.entries(result.library).filter(([what]) => what !== "kept_names").map(([what, cats]) => (
                    <div key={what}>{{ added: "Added", kept_existing: "Already yours (kept)", kept_for_review: "Kept for review", failed: "Could not add" }[what] || what}: {
                      Object.entries(cats).map(([k, v]) => `${k.replace(/_/g, " ")} ${Array.isArray(v) ? `${v.length} (${names(v, 4)})` : v}`).join(" · ")}</div>
                  ))}
                  {Object.entries(result.library.kept_names || {}).map(([k, v]) => <div key={k}>{tx("Kept for review, by name —")}{" "}{k === "stamp_library" ? "stamps" : tx("company profile")}: {names(v, 10)}</div>)}
                </div>
              )}
            </>
          )}
        </div>

        <div style={{ padding: 14, display: "flex", justifyContent: "flex-end", gap: 8, borderTop: "1px solid var(--ink-faint)" }}>
          {stage === "review" && <>
            <button onClick={close} className="btn-ghost" style={{ padding: "6px 14px" }}>{tx("Cancel")}</button>
            <button onClick={write} className="ot-btn ot-btn-primary" disabled={!chosen && !(hasLibrary && withLibrary)} data-import-commit="">
              {chosen ? tx("Import {{plural}}", { plural: plural(chosen, "project") }) : tx("Import library")}
            </button>
          </>}
          {stage !== "review" && <button onClick={close} className="ot-btn" disabled={stage === "writing"}>{stage === "done" ? tx("Done") : tx("Cancel")}</button>}
        </div>
      </div>
    </div>
  );
}
