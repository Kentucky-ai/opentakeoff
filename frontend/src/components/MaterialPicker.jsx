// Material picker — add a supporting material to a project.
//
// Three tabs:
//  • Catalog — GENERIC, facet-driven. Pick a vendor family by name, then narrow by
//    whatever facets that family declares (Schlüter: Size/Material/Finish; MSI LVT:
//    Wear Layer/Thickness; …). One code path serves every vendor.
//  • My favorites — materials you saved (⭑) to reuse across projects. (Named apart from the company cost
//    library, which is the Library page; audit #69: "Library" meant two things.)
//  • Custom  — free-text quick add for anything off-catalog.
//
// Presentational: it builds a material object and hands it to onAdd(material); the
// parent persists + refreshes. Stays open so you can add several in one sitting.
import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api.js";
import { Icon } from "../brand/icons.jsx";
import { formatMoney } from "../lib/displayFormat.js";
import { tx } from "../i18n/index.js";

const MAX_ROWS = 150; // render cap; the facet dropdowns narrow past this

function priceLabel(it) {
  if (it.price == null) return "—";
  return `${formatMoney(Number(it.price), "USD")}/${it.unit || "ea"}`;
}

// Build the material we attach to the project from a catalog item + its family.
function itemToMaterial(family, it) {
  const facets = it.facets || {};
  const spec = (family.facets || []).map((f) => facets[f]).filter(Boolean).join(" · ");
  const vendorLc = (family.vendor || "").toLowerCase();
  return {
    name: it.name || family.name,
    vendor: family.vendor || "",
    code: it.code || "",
    category: family.name || "",
    size: facets.Size || facets["Plank Size"] || "",
    spec,
    unit: it.unit || "ea",
    price: it.price ?? null,
    source: vendorLc.includes("msi") ? "msi" : (vendorLc.includes("schl") ? "schluter" : "catalog"),
    description: it.description || "",
    facets,
  };
}

const TABS = [
  { key: "catalog", label: tx("Catalog") },
  { key: "library", label: tx("My favorites") },
  { key: "custom", label: tx("Custom") },
];

export default function MaterialPicker({ open, onClose, onAdd }) {
  const [tab, setTab] = useState("catalog");
  const [added, setAdded] = useState("");
  const [err, setErr] = useState("");

  // Catalog state
  const [families, setFamilies] = useState([]);
  const [familiesError, setFamiliesError] = useState("");
  const [famQuery, setFamQuery] = useState("");
  const [family, setFamily] = useState(null); // full detail of the chosen family
  const [picks, setPicks] = useState({});
  const [showDiscontinued, setShowDiscontinued] = useState(false);

  // Library + Custom state
  const [library, setLibrary] = useState([]);
  const [libQuery, setLibQuery] = useState("");
  const [libraryLoadError, setLibraryLoadError] = useState("");
  const [libraryReload, setLibraryReload] = useState(0);
  const [removing, setRemoving] = useState(new Set());
  const removalPending = useRef(new Set());
  const libraryRequest = useRef(0);
  const [custom, setCustom] = useState({ name: "", size: "", finish: "", price: "", unit: "sf", notes: "" });

  useEffect(() => {
    if (!open) return;
    setTab("catalog"); setAdded(""); setErr("");
    setFamQuery(""); setFamily(null); setPicks({});
    // a catalog that fails to load says so, with Retry — never an empty list that reads as "no products" (audit #69)
    setFamiliesError("");
    api.catalogFamilies().then((r) => setFamilies(r.families || [])).catch((e) => { setFamilies([]); setFamiliesError(e.message || tx("The catalog could not be loaded.")); });
  }, [open]);

  useEffect(() => {
    if (!open || tab !== "library") return;
    let active = true;
    const request = ++libraryRequest.current;
    setLibraryLoadError("");
    api.materialsLibrary(libQuery).then((r) => {
      if (active && request === libraryRequest.current) setLibrary(r.materials || []);
    }).catch((e) => {
      if (active && request === libraryRequest.current) setLibraryLoadError(e.message);
    });
    return () => { active = false; };
  }, [open, tab, libQuery, libraryReload]);

  const filteredFamilies = useMemo(() => {
    const q = famQuery.trim().toLowerCase();
    const list = q ? families.filter((f) => f.name.toLowerCase().includes(q) || (f.vendor || "").toLowerCase().includes(q)) : families;
    return list;
  }, [families, famQuery]);

  const visibleItems = useMemo(() => {
    if (!family) return [];
    const facetKeys = family.facets || [];
    return (family.items || []).filter((it) => {
      if (it.discontinued && !showDiscontinued) return false;
      const f = it.facets || {};
      return facetKeys.every((k) => !picks[k] || f[k] === picks[k]);
    });
  }, [family, picks, showDiscontinued]);

  if (!open) return null;

  function flash(msg) { setAdded(msg); setErr(""); setTimeout(() => setAdded(""), 1800); }

  async function pickFamily(fam) {
    setErr(""); setPicks({}); setFamily(null);
    try {
      setFamily(await api.catalogFamily(fam.vendor, fam.name));
    } catch (e) { setErr(e.message); }
  }

  async function add(material) {
    try { await onAdd(material); flash(tx("Added {{name}}", { name: material.name })); return true; }
    catch (e) { setErr(e.message); return false; }
  }

  async function removeMaterial(material) {
    if (removalPending.current.has(material.id)) return;
    removalPending.current.add(material.id); setRemoving(new Set(removalPending.current));
    setErr("");
    try {
      await api.deleteFromLibrary(material.id);
      // A search started before this deletion must not put the removed row back.
      libraryRequest.current += 1;
      setLibrary((rows) => rows.filter((row) => row.id !== material.id));
      setLibraryReload((n) => n + 1);
    } catch (e) { setErr(e.message); }
    finally { removalPending.current.delete(material.id); setRemoving(new Set(removalPending.current)); }
  }

  async function addCustom() {
    if (!custom.name.trim()) { setErr(tx("Give the material a name.")); return; }
    const saved = await add({
      name: custom.name.trim(), vendor: "", code: "", category: "Custom",
      size: custom.size.trim(), spec: [custom.size, custom.finish].filter(Boolean).join(" · "),
      unit: custom.unit, price: custom.price === "" ? null : Number(custom.price),
      source: "custom", description: [custom.name, custom.size, custom.finish].filter(Boolean).join(" "),
      facets: {}, notes: custom.notes.trim(),
    });
    if (saved) setCustom({ name: "", size: "", finish: "", price: "", unit: "sf", notes: "" });
  }

  const selStyle = { fontFamily: "var(--f-body)", fontSize: 13, padding: "6px 8px", border: "1px solid var(--ink-faint)", background: "var(--paper-bright)", color: "var(--ink)", minWidth: 130 };
  const lbl = { fontFamily: "var(--f-mono)", fontSize: 11.5, color: "var(--ink-muted)", marginBottom: 4, display: "block" };

  return (
    <div role="dialog" aria-modal="true" aria-label={tx("Add material")}
      onClick={(e) => { if (e.target === e.currentTarget) onClose(); }}
      style={{ position: "fixed", inset: 0, zIndex: 230, background: "var(--scrim)", display: "flex", alignItems: "flex-start", justifyContent: "center", paddingTop: "9vh" }}
    >
      <div className="paper-cream fade-in" style={{ width: 720, maxWidth: "calc(100% - 32px)", maxHeight: "82vh", border: "1px solid var(--ink)", boxShadow: "var(--shadow-2)", display: "flex", flexDirection: "column" }}>
        {/* header + tabs */}
        <div style={{ borderBottom: "1px solid var(--ink-faint)", padding: "12px 16px", display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 14 }}>
            <span style={{ fontFamily: "var(--f-display)", fontSize: 16, color: "var(--ink)" }}>{tx("Add material")}</span>
            <div style={{ display: "flex", gap: 4 }}>
              {TABS.map((t) => (
                <button key={t.key} onClick={() => { setTab(t.key); setErr(""); }}
                  style={{ fontFamily: "var(--f-mono)", fontSize: 11, padding: "4px 10px", cursor: "pointer",
                    border: "1px solid " + (tab === t.key ? "var(--ink)" : "transparent"),
                    background: tab === t.key ? "var(--paper-bright)" : "transparent", color: "var(--ink)" }}>
                  {t.label}
                </button>
              ))}
            </div>
          </div>
          <button aria-label={tx("Close material picker")} onClick={onClose} style={{ border: "none", background: "transparent", cursor: "pointer", color: "var(--ink-muted)", display: "inline-flex" }}><Icon name="close" size={18} /></button>
        </div>

        {(added || err) && (
          <div style={{ padding: "7px 16px", fontFamily: "var(--f-mono)", fontSize: 11.5, color: err ? "var(--c-danger)" : "var(--c-positive)", borderBottom: "1px solid var(--ink-faint)" }}>
            {err || `✓ ${added}`}
          </div>
        )}

        <div style={{ overflowY: "auto", padding: 16 }}>
          {/* ── CATALOG ────────────────────────────────────────────── */}
          {tab === "catalog" && !family && (
            <>
              <input autoFocus value={famQuery} onChange={(e) => setFamQuery(e.target.value)}
                placeholder={tx("Search a product by name, maker or code…")}
                style={{ width: "100%", padding: "9px 12px", border: "1px solid var(--ink-faint)", background: "var(--paper-bright)", fontFamily: "var(--f-body)", fontSize: 14, color: "var(--ink)", marginBottom: 12 }} />
              <div style={{ display: "flex", flexDirection: "column", gap: 2 }}>
                {filteredFamilies.map((f) => (
                  <button key={`${f.vendor}:${f.name}`} onClick={() => pickFamily(f)}
                    style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12, padding: "9px 12px", textAlign: "left", background: "transparent", border: "1px solid var(--ink-faint)", cursor: "pointer", color: "var(--ink)" }}>
                    <span style={{ fontSize: 13.5, fontWeight: 500 }}>{f.name}</span>
                    <span style={{ fontFamily: "var(--f-mono)", fontSize: 12, color: "var(--ink-muted)" }}>{f.vendor} · {f.count}</span>
                  </button>
                ))}
                {familiesError ? <div role="alert" style={{ fontSize: "var(--fs-s)", color: "var(--c-danger)", padding: 8 }}>{tx("The vendor catalog could not be loaded:")}{" "}{familiesError}{" "}
                    <button type="button" className="ot-btn ot-btn-sm" onClick={() => { setFamiliesError(""); api.catalogFamilies().then((r) => setFamilies(r.families || [])).catch((e) => setFamiliesError(e.message || tx("The catalog could not be loaded."))); }}>{tx("Retry")}</button></div>
                  : filteredFamilies.length === 0 && <div style={{ fontFamily: "var(--f-mono)", fontSize: "var(--fs-s)", color: "var(--ink-muted)", padding: 8 }}>{tx("No products match.")}</div>}
              </div>
            </>
          )}

          {tab === "catalog" && family && (
            <>
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 12 }}>
                <div>
                  <button onClick={() => { setFamily(null); setPicks({}); }} style={{ fontFamily: "var(--f-mono)", fontSize: 11, color: "var(--cobalt)", background: "transparent", border: "none", cursor: "pointer", padding: 0 }}>{tx("← all products")}</button>
                  <div style={{ fontFamily: "var(--f-display)", fontSize: 18, color: "var(--ink)", marginTop: 2 }}>{family.name}</div>
                  <div style={{ fontFamily: "var(--f-mono)", fontSize: 12, color: "var(--ink-muted)" }}>{family.vendor}</div>
                </div>
                <label style={{ fontFamily: "var(--f-mono)", fontSize: 12, color: "var(--ink-muted)", display: "flex", alignItems: "center", gap: 5 }}>
                  <input type="checkbox" checked={showDiscontinued} onChange={(e) => setShowDiscontinued(e.target.checked)} />{" "}{tx("show discontinued")}
                </label>
              </div>
              {/* facet dropdowns — one per declared facet */}
              <div style={{ display: "flex", flexWrap: "wrap", gap: 12, marginBottom: 14 }}>
                {(family.facets || []).map((f) => (
                  <div key={f}>
                    <label style={lbl}>{f}</label>
                    <select value={picks[f] || ""} onChange={(e) => setPicks((p) => ({ ...p, [f]: e.target.value }))} style={selStyle}>
                      <option value="">{tx("Any")}</option>
                      {(family.facet_values?.[f] || []).map((v) => <option key={v} value={v}>{v}</option>)}
                    </select>
                  </div>
                ))}
              </div>
              <div style={{ fontFamily: "var(--f-mono)", fontSize: 12, color: "var(--ink-muted)", marginBottom: 6 }}>
                {visibleItems.length}{" "}{tx("match")}{visibleItems.length === 1 ? "" : "es"}{visibleItems.length > MAX_ROWS ? " " + tx("— showing first {{MAX_ROWS}}, narrow with the filters above", { MAX_ROWS }) : ""}
              </div>
              <div style={{ display: "flex", flexDirection: "column", gap: 2 }}>
                {visibleItems.slice(0, MAX_ROWS).map((it, i) => (
                  <div key={(it.code || it.description) + i} className="row" style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12, padding: "8px 10px", border: "1px solid var(--ink-faint)" }}>
                    <div style={{ minWidth: 0 }}>
                      <div style={{ fontSize: 13, color: "var(--ink)", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>{it.description}</div>
                      {it.code && <div style={{ fontFamily: "var(--f-mono)", fontSize: 11.5, color: "var(--ink-faint)" }}>{it.code}{it.tier ? ` · ${it.tier}` : ""}</div>}
                    </div>
                    <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
                      <span style={{ fontFamily: "var(--f-mono)", fontSize: 12, color: "var(--ink)" }}>{priceLabel(it)}</span>
                      <button className="btn-primary" style={{ padding: "5px 12px" }} onClick={() => add(itemToMaterial(family, it))}>{tx("Add")}</button>
                    </div>
                  </div>
                ))}
              </div>
            </>
          )}

          {/* ── LIBRARY ────────────────────────────────────────────── */}
          {tab === "library" && (
            <>
              <input value={libQuery} onChange={(e) => setLibQuery(e.target.value)} placeholder={tx("Search your saved materials…")}
                style={{ width: "100%", padding: "9px 12px", border: "1px solid var(--ink-faint)", background: "var(--paper-bright)", fontFamily: "var(--f-body)", fontSize: 14, color: "var(--ink)", marginBottom: 12 }} />
              {libraryLoadError && <div role="alert" style={{ marginBottom: 10, color: "var(--c-danger)" }}>{libraryLoadError}{" "}<button className="ot-btn ot-btn-sm" onClick={() => setLibraryReload((n) => n + 1)}>{tx("Retry loading materials")}</button></div>}
              <div style={{ display: "flex", flexDirection: "column", gap: 2 }}>
                {library.map((m) => (
                  <div key={m.id} className="row" style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12, padding: "8px 10px", border: "1px solid var(--ink-faint)" }}>
                    <div style={{ minWidth: 0 }}>
                      <div style={{ fontSize: 13, color: "var(--ink)" }}>{m.name} {m.spec && <span style={{ color: "var(--ink-muted)" }}>· {m.spec}</span>}</div>
                      <div style={{ fontFamily: "var(--f-mono)", fontSize: 11.5, color: "var(--ink-faint)" }}>{[m.vendor, m.category].filter(Boolean).join(" · ")}</div>
                    </div>
                    <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
                      {m.price != null && <span style={{ fontFamily: "var(--f-mono)", fontSize: 12, color: "var(--ink)" }}>{formatMoney(Number(m.price))}/{m.unit || "ea"}</span>}
                      <button className="btn-primary" style={{ padding: "5px 12px" }} onClick={() => add({ ...m, id: undefined, source: "library" })}>{tx("Add")}</button>
                      <button title={tx("Remove from my favorites")} aria-label={tx("Remove {{name}} from my favorites", { name: m.name })} disabled={removing.has(m.id)} onClick={() => removeMaterial(m)}
                        style={{ border: "none", background: "transparent", cursor: "pointer", color: "var(--ink-faint)", display: "inline-flex" }}><Icon name="close" size={14} /></button>
                    </div>
                  </div>
                ))}
                {library.length === 0 && <div style={{ fontFamily: "var(--f-mono)", fontSize: 12, color: "var(--ink-muted)", padding: 8 }}>{tx("No saved materials yet. Add one to a project, then ⭑ it to save here.")}</div>}
              </div>
            </>
          )}

          {/* ── CUSTOM ─────────────────────────────────────────────── */}
          {tab === "custom" && (
            <div style={{ display: "flex", flexDirection: "column", gap: 12, maxWidth: 460 }}>
              <div><label style={lbl}>{tx("Name")}</label><input aria-label={tx("Name")} value={custom.name} onChange={(e) => setCustom({ ...custom, name: e.target.value })} placeholder={tx("e.g. Edge trim, satin anodized")} style={{ ...selStyle, width: "100%" }} /></div>
              <div style={{ display: "flex", gap: 12 }}>
                <div style={{ flex: 1 }}><label style={lbl}>{tx("Size")}</label><input aria-label={tx("Size")} value={custom.size} onChange={(e) => setCustom({ ...custom, size: e.target.value })} style={{ ...selStyle, width: "100%" }} /></div>
                <div style={{ flex: 1 }}><label style={lbl}>{tx("Color / Finish")}</label><input aria-label={tx("Color / Finish")} value={custom.finish} onChange={(e) => setCustom({ ...custom, finish: e.target.value })} style={{ ...selStyle, width: "100%" }} /></div>
              </div>
              <div style={{ display: "flex", gap: 12 }}>
                <div><label style={lbl}>{tx("Price")}</label><input aria-label={tx("Price")} type="number" min="0" step="any" value={custom.price} onChange={(e) => setCustom({ ...custom, price: e.target.value })} style={{ ...selStyle, width: 110 }} /></div>
                <div><label style={lbl}>{tx("Unit")}</label><select aria-label={tx("Unit")} value={custom.unit} onChange={(e) => setCustom({ ...custom, unit: e.target.value })} style={selStyle}><option value="sf">sf</option><option value="lf">lf</option><option value="ea">ea</option></select></div>
              </div>
              <div><label style={lbl}>{tx("Notes")}</label><input aria-label={tx("Notes")} value={custom.notes} onChange={(e) => setCustom({ ...custom, notes: e.target.value })} style={{ ...selStyle, width: "100%" }} /></div>
              <div><button className="btn-primary" style={{ padding: "7px 16px" }} onClick={addCustom}>{tx("Add to project")}</button></div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
