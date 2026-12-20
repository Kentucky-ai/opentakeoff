import { DraftInput } from "./DraftField.jsx";
import { Empty, EmptyState } from "./shared.jsx";
import { Icon } from "../../brand/icons.jsx";
import Notice from "../../components/Notice.jsx";
import { tx } from "../../i18n/index.js";
import { Tx } from "../../i18n/Tx.jsx";
import { formatMoney } from "../../lib/displayFormat.js";

export default function MaterialsTab({ actionBusy, applyTemplate, deleteTemplate, loadTemplates, project, removeProjectMaterial, saveAsTemplate, saveMaterialToLibrary, setShowPicker, setTplMsg, setTplName, setTplOpen, templates, tplMsg, tplName, tplOpen, updateProjectMaterial }) {
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      <div className="ot-section-row" style={{ marginBottom: 0 }}>
        <span className="ot-spacer" />
        <button type="button" className="ot-btn ot-btn-sm" aria-expanded={tplOpen} onClick={() => { setTplOpen((o) => !o); loadTemplates(); }}>{tx("Playbooks")}</button>
        {project.materials?.length > 0 && <button type="button" className="ot-btn ot-btn-sm ot-btn-primary" onClick={() => setShowPicker(true)}><Icon name="plus" size={15} />{tx("Add material")}</button>}
      </div>
      {tplMsg && <Notice tone="positive" onClose={() => setTplMsg("")}>{tplMsg}</Notice>}
      {tplOpen && (
        <div className="ot-card" style={{ padding: 16, display: "flex", flexDirection: "column", gap: 12 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
            <DraftInput className="ot-input" aria-label={tx("Playbook name")} value={tplName} onChange={(e) => setTplName(e.target.value)} placeholder={tx("Playbook name (default: {{name}})", { name: project.name })}
              style={{ flex: "1 1 240px", width: "auto" }} />
            <button type="button" className="ot-btn ot-btn-primary" onClick={saveAsTemplate}>{tx("Save this project as a playbook")}</button>
          </div>
          <p className="ot-help">{tx("A playbook keeps this job’s conditions and materials so the next similar bid starts from them.")}</p>
          <div className="ot-section-title">{tx("Start from a playbook")}</div>
          {templates.length === 0
            ? <Empty>{tx("No playbooks yet — save one once a job’s conditions and materials are dialed in.")}</Empty>
            : <div className="ot-files">
                {templates.map((t) => (
                  <div key={t.id} className="ot-file">
                    <span className="ot-file-name">{t.name}<span className="ot-help" style={{ display: "block" }}>{t.conditions} {" "}<Tx k={"conditions · <0/> materials"} c={[t.materials]} /></span></span>
                    <button type="button" className="ot-btn ot-btn-sm" disabled={actionBusy} onClick={() => applyTemplate(t.id)}>{tx("Use")}</button>
                    <button type="button" className="ot-icon-btn" title={tx("Delete playbook")} aria-label={tx("Delete playbook {{name}}", { name: t.name })} style={{ width: 30, height: 30 }} onClick={() => deleteTemplate(t.id)}><Icon name="trash" size={15} /></button>
                  </div>
                ))}
              </div>}
        </div>
      )}
      {(!project.materials || project.materials.length === 0)
        ? (
          <EmptyState icon="product" title={tx("No materials on this bid yet")}
            actions={<button type="button" className="ot-btn ot-btn-primary" onClick={() => setShowPicker(true)}><Icon name="plus" size={15} />{tx("Add material")}</button>}>
            {tx("Products, trims, fixtures or anything custom you spec for this bid. Pick by name, narrow by size and finish, and save the ones you reuse to your library.")}
          </EmptyState>
        )
        : <div className="ot-card" style={{ overflowX: "auto" }}>
            <div className="ot-legacy-thead" style={{ display: "grid", gridTemplateColumns: "1.6fr 1fr 80px 100px 92px 36px", gap: 10, padding: "10px 16px", borderBottom: "1px solid var(--ink-faint)", fontSize: 12, color: "var(--ink-muted)", fontWeight: 500, minWidth: 620 }}>
              <span>{tx("Material")}</span><span>{tx("Condition")}</span><span>{tx("Qty")}</span><span>{tx("Price")}</span><span></span><span></span>
            </div>
            {project.materials.map((m, i) => (
              <div key={m.id} className="row" style={{ display: "grid", gridTemplateColumns: "1.6fr 1fr 80px 100px 92px 36px", gap: 10, alignItems: "center", padding: "10px 16px", minWidth: 620, borderBottom: i === project.materials.length - 1 ? "none" : "1px solid var(--divider-soft)" }}>
                <div style={{ minWidth: 0 }}>
                  <div style={{ fontSize: 13.5, color: "var(--ink)", fontWeight: 500 }}>{m.name}</div>
                  <div style={{ fontSize: 12.5, color: "var(--ink-muted)", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>{[m.vendor, m.spec || m.description].filter(Boolean).join(" · ")}</div>
                </div>
                <DraftInput className="ot-input ot-input-sm" aria-label={tx("Condition tag")} defaultValue={m.condition_tag || ""} placeholder={tx("e.g. CPT-1")} onBlur={(e) => { if (e.target.value !== (m.condition_tag || "")) updateProjectMaterial(m.id, { condition_tag: e.target.value }); }} style={{ width: "100%" }} />
                <DraftInput className="ot-input ot-input-sm" aria-label={tx("Quantity")} type="number" min="0" step="any" defaultValue={m.qty ?? ""} placeholder="—" onBlur={(e) => { const v = e.target.value === "" ? null : Number(e.target.value); if (v !== (m.qty ?? null)) updateProjectMaterial(m.id, { qty: v }); }} style={{ width: "100%" }} />
                <span style={{ fontSize: 13, color: "var(--ink-soft)" }}>{m.price != null ? formatMoney(Number(m.price)) : "—"}<span style={{ color: "var(--ink-muted)" }}> / {m.unit || "ea"}</span></span>
                <button type="button" className="ot-btn ot-btn-sm" title={tx("Save to your materials library")} onClick={() => saveMaterialToLibrary(m)}>{tx("Save to library")}</button>
                <button type="button" className="ot-icon-btn" title={tx("Remove from project")} aria-label={tx("Remove {{name}}", { name: m.name })} style={{ width: 30, height: 30, justifySelf: "end" }} onClick={() => removeProjectMaterial(m.id)}><Icon name="close" size={15} /></button>
              </div>
            ))}
          </div>}
    </div>
  );
}
