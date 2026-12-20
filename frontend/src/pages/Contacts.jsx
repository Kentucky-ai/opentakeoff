// The company's contacts (backend/contacts.py): the GCs, subs, vendors, owners and architects the Inbox hears from, and
// their people. Built on its own from the mail the assistant reads and the projects' GC fields; edited here. Companies that
// look like the same one are offered to merge, never merged on their own. URLs carry ids only, never a name or address.
import { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "../api.js";
import ListMore, { useListLimit } from "../components/ListMore.jsx";
import { tx } from "../i18n/index.js";

const KIND_LABEL = { gc: tx("General contractor"), sub: tx("Subcontractor"), vendor: tx("Vendor"), owner: tx("Building owner"), architect: tx("Architect"), other: tx("Other") };

function CompanyCard({ co, kinds, onSaved, onError }) {
  const [edit, setEdit] = useState(false);
  const [draft, setDraft] = useState({});
  const [person, setPerson] = useState(null);
  const start = () => { setDraft({ name: co.name, kind: co.kind, phone: co.phone, notes: co.notes, domains: (co.domains || []).join(", ") }); setEdit(true); };
  async function save() {
    try {
      await api.editContactCompany(co.id, { ...draft, domains: draft.domains.split(",").map((d) => d.trim()).filter(Boolean) });
      setEdit(false); onSaved();
    } catch (e) { onError(e.message); }
  }
  async function savePerson() {
    try {
      const body = { name: person.name, email: person.email, phone: person.phone, role: person.role, company_id: co.id };
      if (person.id) await api.editContactPerson(person.id, body); else await api.addContactPerson(body);
      setPerson(null); onSaved();
    } catch (e) { onError(e.message); }
  }
  async function removePerson(p) {
    try { await api.deleteContactPerson(p.id); onSaved(); } catch (e) { onError(e.message); }
  }
  return (
    <div className="ot-card" style={{ padding: "12px 14px", fontSize: 13, display: "flex", flexDirection: "column", gap: 8 }}>
      {!edit ? (
        <div style={{ display: "flex", gap: 8, alignItems: "baseline", flexWrap: "wrap" }}>
          <strong style={{ fontSize: 14 }}>{co.name}</strong>
          <span className="ot-badge">{KIND_LABEL[co.kind] || co.kind}</span>
          {(co.domains || []).length > 0 && <span style={{ color: "var(--ink-muted)" }}>{co.domains.join(", ")}</span>}
          {co.phone && <span>{co.phone}</span>}
          <span style={{ flex: 1 }} />
          <button type="button" className="ot-btn ot-btn-sm" onClick={start}>{tx("Edit")}</button>
        </div>
      ) : (
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))", gap: 8 }}>
          <label>{tx("Name")}<input className="ot-input" value={draft.name} onChange={(e) => setDraft({ ...draft, name: e.target.value })} /></label>
          <label>{tx("Kind")}<select className="ot-input" value={draft.kind} onChange={(e) => setDraft({ ...draft, kind: e.target.value })}>
            {kinds.map((k) => <option key={k} value={k}>{KIND_LABEL[k] || k}</option>)}</select></label>
          <label>{tx("Mail domains")}<input className="ot-input" value={draft.domains} placeholder="builder.example" onChange={(e) => setDraft({ ...draft, domains: e.target.value })} /></label>
          <label>{tx("Phone")}<input className="ot-input" value={draft.phone} onChange={(e) => setDraft({ ...draft, phone: e.target.value })} /></label>
          <label style={{ gridColumn: "1 / -1" }}>{tx("Notes")}<textarea className="ot-input" rows={2} value={draft.notes} onChange={(e) => setDraft({ ...draft, notes: e.target.value })} /></label>
          <div style={{ display: "flex", gap: 8 }}>
            <button type="button" className="ot-btn ot-btn-sm ot-btn-primary" onClick={save}>{tx("Save")}</button>
            <button type="button" className="ot-btn ot-btn-sm" onClick={() => setEdit(false)}>{tx("Cancel")}</button>
          </div>
        </div>
      )}
      {co.notes && !edit && <div style={{ color: "var(--ink-muted)", whiteSpace: "pre-wrap" }}>{co.notes}</div>}
      <table className="ot-table" style={{ width: "100%" }}>
        <tbody>
          {(co.people || []).map((p) => (
            <tr key={p.id}>
              <td>{p.name || tx("No name")}</td><td>{p.email}</td><td>{p.phone}</td><td>{p.role}</td>
              <td style={{ textAlign: "right", whiteSpace: "nowrap" }}>
                <button type="button" className="ot-btn ot-btn-sm" onClick={() => setPerson({ ...p })}>{tx("Edit")}</button>{" "}
                <button type="button" className="ot-btn ot-btn-sm" onClick={() => removePerson(p)}>{tx("Remove")}</button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {person ? (
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))", gap: 8 }}>
          {["name", "email", "phone", "role"].map((k) => (
            <label key={k}>{k[0].toUpperCase() + k.slice(1)}<input className="ot-input" value={person[k] || ""} onChange={(e) => setPerson({ ...person, [k]: e.target.value })} /></label>
          ))}
          <div style={{ display: "flex", gap: 8 }}>
            <button type="button" className="ot-btn ot-btn-sm ot-btn-primary" onClick={savePerson}>{tx("Save")}</button>
            <button type="button" className="ot-btn ot-btn-sm" onClick={() => setPerson(null)}>{tx("Cancel")}</button>
          </div>
        </div>
      ) : (
        <div><button type="button" className="ot-btn ot-btn-sm" onClick={() => setPerson({ name: "", email: "", phone: "", role: "" })}>{tx("Add a person")}</button></div>
      )}
    </div>
  );
}

// A section of Settings (#contacts) since 2026-10-21: the directory fills itself in the background as mail and projects
// name people, and anyone on the team corrects or adds to it here.
export default function Contacts() {
  const [data, setData] = useState({ companies: [], unassigned: [], duplicates: [], kinds: [] });
  const [filter, setFilter] = useState("");
  const [kind, setKind] = useState("all");
  const [err, setErr] = useState("");
  const [note, setNote] = useState("");
  const [adding, setAdding] = useState(null);
  const load = useCallback(() => api.contacts().then(setData).catch((e) => setErr(e.message)), []);
  useEffect(() => { load(); }, [load]);
  const shown = useMemo(() => {
    const q = filter.trim().toLowerCase();
    return data.companies.filter((c) => (kind === "all" || c.kind === kind) && (!q || c.name.toLowerCase().includes(q)
      || (c.domains || []).some((d) => d.includes(q)) || (c.people || []).some((p) => `${p.name} ${p.email}`.toLowerCase().includes(q))));
  }, [data, filter, kind]);

  // bounded (owner: pages must not grow without end): the first 15 companies; the filter finds any one
  const [limit, setLimit] = useListLimit(15, `${filter}|${kind}`);
  const [peopleLimit, setPeopleLimit] = useState(10);
  async function merge(d) {
    setErr(""); setNote("");
    try { await api.mergeContactCompanies(d.keep, d.drop); setNote(tx("Merged {{v1}} into {{v2}}.", { v1: d.names[1], v2: d.names[0] })); load(); }
    catch (e) { setErr(e.message); }
  }
  async function addCompany() {
    setErr("");
    try { await api.addContactCompany(adding); setAdding(null); load(); } catch (e) { setErr(e.message); }
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16, marginTop: 16 }}>
      <div className="ot-section-row" style={{ alignItems: "center", gap: 12, flexWrap: "wrap" }}>
        <span style={{ color: "var(--ink-muted)", fontSize: 13 }}>{tx("Learned from the Inbox and your projects as you go. The Inbox uses it to put mail on the right project.")}</span>
        <span style={{ flex: 1 }} />
        <button type="button" className="ot-btn ot-btn-sm" onClick={() => setAdding({ name: "", kind: "gc" })}>{tx("Add a company")}</button>
      </div>
      {err && <div className="ot-alert is-danger" role="alert">{err}</div>}
      {note && <div className="ot-alert" role="status">{note}</div>}
      {adding && (
        <div className="ot-card" style={{ padding: "12px 14px", display: "flex", gap: 8, flexWrap: "wrap", alignItems: "end", fontSize: 13 }}>
          <label>{tx("Name")}<input className="ot-input" value={adding.name} onChange={(e) => setAdding({ ...adding, name: e.target.value })} /></label>
          <label>{tx("Kind")}<select className="ot-input" value={adding.kind} onChange={(e) => setAdding({ ...adding, kind: e.target.value })}>
            {(data.kinds || []).map((k) => <option key={k} value={k}>{KIND_LABEL[k] || k}</option>)}</select></label>
          <button type="button" className="ot-btn ot-btn-sm ot-btn-primary" disabled={!adding.name.trim()} onClick={addCompany}>{tx("Add")}</button>
          <button type="button" className="ot-btn ot-btn-sm" onClick={() => setAdding(null)}>{tx("Cancel")}</button>
        </div>
      )}
      {(data.duplicates || []).length > 0 && (
        <div className="ot-card" style={{ padding: "12px 14px", fontSize: 13, display: "flex", flexDirection: "column", gap: 6 }}>
          <strong>{tx("These look like the same company")}</strong>
          {data.duplicates.map((d) => (
            <div key={`${d.keep}-${d.drop}`} style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
              <span>{d.names[0]} / {d.names[1]}</span>
              <button type="button" className="ot-btn ot-btn-sm" onClick={() => merge(d)}>{tx("Merge into")}{" "}{d.names[0]}</button>
            </div>
          ))}
        </div>
      )}
      <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
        <input className="ot-input" style={{ maxWidth: 320 }} placeholder={tx("Filter by company, person or domain")} value={filter} onChange={(e) => setFilter(e.target.value)} aria-label={tx("Filter contacts")} />
        <select className="ot-input" style={{ maxWidth: 220 }} value={kind} onChange={(e) => setKind(e.target.value)} aria-label={tx("Kind")}>
          <option value="all">{tx("All kinds")}</option>
          {(data.kinds || []).map((k) => <option key={k} value={k}>{KIND_LABEL[k] || k}</option>)}
        </select>
      </div>
      {shown.length === 0 && <div style={{ color: "var(--ink-muted)" }}>{tx("No contacts yet. They appear as mail comes into the Inbox and as projects name their GC.")}</div>}
      {shown.slice(0, limit).map((co) => <CompanyCard key={co.id} co={co} kinds={data.kinds || []} onSaved={load} onError={setErr} />)}
      <ListMore shown={Math.min(limit, shown.length)} total={shown.length} page={15} onLimit={setLimit} noun="companies" />
      {(data.unassigned || []).length > 0 && (
        <div className="ot-card" style={{ padding: "12px 14px", fontSize: 13 }}>
          <strong>{tx("People with no company")}</strong>
          <ul style={{ margin: "6px 0 0", paddingLeft: 18 }}>{data.unassigned.slice(0, peopleLimit).map((p) => <li key={p.id}>{p.name || p.email} {p.name ? `· ${p.email}` : ""}</li>)}</ul>
          <ListMore shown={Math.min(peopleLimit, data.unassigned.length)} total={data.unassigned.length} page={10} onLimit={setPeopleLimit} noun="people" />
        </div>
      )}
    </div>
  );
}
