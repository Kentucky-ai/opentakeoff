// About OpenTakeoff — the product, credits and open-source licences, in one place. The
// everyday chrome names no people and no product families; authorship lives here, in the
// ported files' headers and NOTICE, and in the commits. Reached from the account menu and
// the 3D view's "Credits" link (#credits).
import { useEffect, useState } from "react";
import { Link } from "react-router";
import { api } from "../api.js";
import { useProduct } from "../product.jsx";
import { OpenTakeoffMark, OpenTakeoffWordmark } from "../brand/marks.jsx";
import { Icon } from "../brand/icons.jsx";
import TILE_NOTICE from "../suites/flooring/tile/NOTICE?raw";
import { tx } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

const CREDITS = [
  {
    what: tx("Tile layout engine"),
    who: "Kevin N. Murphy",
    how: "The pattern generators, cell classification, origin optimizer, tile counts, cut sheet, grout, offcut reuse, interior bands, wall unwrap and developed elevations are ported from his tile-patterning work on the open-source OpenTakeoff project, and plugged into OpenTakeoff's conditions, wall model and waste ladder.",
    license: "Apache License 2.0 — NOTICE below",
  },
  {
    what: "3D view",
    who: "Kevin N. Murphy",
    how: "Based on the open-source OpenTakeoff 3D takeoff view — the floor, base and transition builder and the view itself — modified to render from the wall model, cut plans and tile layout.",
    license: "Apache License 2.0",
  },
  {
    what: tx("Shower and tub surround builder"),
    who: "Kentucky AI",
    how: "The shower, tub and backsplash spec, the guided steps and the membrane-system bill of materials.",
    license: "Kentucky AI",
  },
];

export default function About() {
  const prod = useProduct();
  const [ver, setVer] = useState(null);
  useEffect(() => { api.health().then(setVer).catch(() => setVer(null)); }, []);
  return (
    <div className="ot-page is-narrow">
      <h1 className="ot-sr">{tx("About OpenTakeoff")}</h1>
      <section className="ot-card" style={{ padding: 28, display: "flex", gap: 20, alignItems: "center", flexWrap: "wrap", overflow: "hidden", position: "relative" }}>
        <OpenTakeoffMark size={40} />
        <div style={{ minWidth: 0, flex: 1 }}>
          <OpenTakeoffWordmark size={34} />
          <p className="ot-sub" style={{ marginTop: 8 }}>{tx("Construction takeoff, estimating and proposals across trades. Shared measurements and documents, with specialist trade suites. Made by Kentucky AI.")}</p>
        </div>
        <div style={{ display: "flex", flexDirection: "column", gap: 6, alignItems: "flex-end" }}>
          {ver?.version && <span className="ot-badge no-dot">{tx("Version")}{" "}{ver.version}</span>}
          {prod.tenant && <span className="ot-help">{tx("Workspace:")}{" "}{prod.tenant}</span>}
        </div>
      </section>

      <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
        <Link to="/guide" className="ot-btn"><Icon name="help" size={16} />{tx("User guide & shortcuts")}</Link>
        <a href={prod.terms_url || "/terms"} target="_blank" rel="noreferrer" className="ot-btn"><Icon name="document" size={16} />{tx("Terms of Service")}<Icon name="external" size={14} /></a>
      </div>

      <section className="ot-card" aria-labelledby="credits">
        <div className="ot-card-head"><div><h2 id="credits">{tx("Credits")}</h2><p>{tx("Parts of OpenTakeoff are built on open-source work.")}</p></div></div>
        <div className="ot-card-body" style={{ gap: 0, paddingTop: 10 }} data-credits>
          {CREDITS.map((c, i) => (
            <div key={c.what} style={{ padding: "14px 0", borderTop: i ? "1px solid var(--divider-soft)" : "none" }}>
              <div style={{ font: "600 14px var(--f-body)", color: "var(--ink)" }}>{c.what} <span style={{ fontWeight: 400, color: "var(--ink-muted)" }}>— {c.who}</span></div>
              <div style={{ font: "13.5px/1.55 var(--f-body)", color: "var(--ink-soft)", marginTop: 4 }}>{c.how}</div>
              <div style={{ marginTop: 8 }}><span className="ot-badge no-dot">{c.license}</span></div>
            </div>
          ))}
        </div>
      </section>

      <section className="ot-card" aria-labelledby="licenses">
        <div className="ot-card-head"><div><h2 id="licenses">{tx("Licenses")}</h2>
          <p><Tx k={"The ported tile engine and 3D view are used under the Apache License, Version 2.0 (<0>apache.org/licenses/LICENSE-2.0</0>). The tile engine's NOTICE:"} c={[<a className="ot-link" href="https://www.apache.org/licenses/LICENSE-2.0" target="_blank" rel="noopener noreferrer" />]} /></p></div></div>
        <div className="ot-card-body">
          <pre data-notice style={{ whiteSpace: "pre-wrap", font: "12px/1.6 var(--f-mono)", color: "var(--ink-soft)", background: "var(--paper-bright)", border: "1px solid var(--ink-faint)", borderRadius: 10, padding: "14px 16px", margin: 0 }}>{TILE_NOTICE}</pre>
        </div>
      </section>
    </div>
  );
}
