// The author lens: "whose count is this?" at a glance. Every shape is outlined in its author's identity colour
// (an outline/halo only — the condition's own fill and line keep carrying the quantity meaning), or the plans
// show one person's work (or only the AI drafts) and dim the rest. Attribution is the server's op log
// (hooks/useShapeAuthors.js); shapes from before team attribution say so instead of naming anyone.
import { colorOf } from "../../lib/identityColor.js";
import { Avatar } from "./Avatar.jsx";
export { lensDims, lensPeople } from "../../lib/authorLens.js";
import "./presence.css";
import { tx } from "../../i18n/index.js";

/** The lens menu: inside the roster popover and the active-lens badge. */
export function AuthorLensMenu({ lens, setLens, people }) {
  const pick = (next) => setLens(next);
  return (
    <div className="pr-lens-pop" role="radiogroup" aria-label={tx("Show who drew what")}>
      <div className="pr-row" role="radio" aria-checked={!lens} tabIndex={0} onClick={() => pick(null)} onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(null); } }}>
        <span className="pr-dot" style={{ "--pr-color": "var(--ink-faint)" }} aria-hidden="true" /><span className="pr-row-name" style={{ cursor: "inherit" }}>{tx("Off")}</span><span />
      </div>
      <div className="pr-row" role="radio" aria-checked={lens?.who === null} tabIndex={0} data-lens-all
        onClick={() => pick({ who: null })} onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick({ who: null }); } }}>
        <span className="pr-stack" aria-hidden="true">{people.slice(0, 3).map((p) => <span key={p.id} className="pr-dot" style={{ "--pr-color": colorOf(p) }} />)}</span>
        <span className="pr-row-name" style={{ cursor: "inherit" }}>{tx("Outline everyone's work in their colour")}</span><span />
      </div>
      {people.map((person) => (
        <div key={person.id} className="pr-row" role="radio" aria-checked={lens?.who === person.id} tabIndex={0} data-lens-person={person.id}
          onClick={() => pick({ who: person.id })} onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick({ who: person.id }); } }}>
          {person.kind === "system"
            ? <span className="pr-dot" style={{ "--pr-color": colorOf(person), width: 12, height: 12, margin: "0 5px" }} aria-hidden="true" />
            : <Avatar person={person} size={22} title="" />}
          <span className="pr-row-name" style={{ cursor: "inherit" }}>
            {person.kind === "user" ? tx("Only {{v1}}'s work", { v1: person.name.split(/\s+/)[0] }) : person.kind === "agent" ? tx("Only AI drafts") : tx("Only earlier work (no author recorded)")}
          </span>
          <span className="pr-lens-count">{person.count}</span>
        </div>
      ))}
    </div>
  );
}

/**
 * SVG outlines in the panel's local frame (drop it inside the shapes <svg>, after the shapes). `panels` as the
 * canvas has them (key, xOffset, img.w/h); `scale` is the zoom (strokes stay screen-constant).
 */
export function AuthorLensLayer({ lens, shapes, panels, authors, people, scale }) {
  if (!lens) return null;
  const byId = new Map(people.map((p) => [p.id, p]));
  const z = scale || 1;
  return (
    <g data-author-lens={lens.who || "all"} style={{ pointerEvents: "none" }}>
      {panels.map((panel) => (
        <g key={panel.key} transform={`translate(${panel.xOffset},0)`}>
          {shapes.filter((s) => s.sheet_id === panel.key && Array.isArray(s.verts_norm) && s.verts_norm.length).map((shape) => {
            const who = authors.get(shape.id) || "imported";
            if (lens.who != null && who !== lens.who) return null;
            const color = colorOf(byId.get(who) || { id: who, kind: who === "agent" ? "agent" : "user" });
            const pts = shape.verts_norm.map(([x, y]) => [x * panel.img.w, y * panel.img.h]);
            const line = pts.map((p) => p.join(",")).join(" ");
            // work with no recorded author stays quiet (a thin dashed line) unless it is the one being shown
            if (who === "imported" && lens.who !== "imported") {
              const dash = `${5 / z} ${4 / z}`;
              if (shape.measure_role === "count" || pts.length === 1)
                return <circle key={shape.id} cx={pts[0][0]} cy={pts[0][1]} r={11 / z} fill="none" stroke={color} strokeOpacity={0.75} strokeWidth={1.3 / z} strokeDasharray={dash} />;
              const Quiet = shape.measure_role === "linear" || shape.measure_role === "surface_area" ? "polyline" : "polygon";
              return <Quiet key={shape.id} points={line} fill="none" stroke={color} strokeOpacity={0.75} strokeWidth={1.3 / z} strokeDasharray={dash} />;
            }
            if (shape.measure_role === "count" || pts.length === 1) {
              const [cx, cy] = pts[0];
              return <g key={shape.id}><circle cx={cx} cy={cy} r={13 / z} fill="none" stroke={color} strokeOpacity={0.35} strokeWidth={8 / z} />
                <circle cx={cx} cy={cy} r={13 / z} fill="none" stroke={color} strokeWidth={2.2 / z} /></g>;
            }
            const open = shape.measure_role === "linear" || shape.measure_role === "surface_area";
            const Tag = open ? "polyline" : "polygon";
            return <g key={shape.id}>
              <Tag points={line} fill="none" stroke={color} strokeOpacity={0.32} strokeWidth={10 / z} strokeLinejoin="round" strokeLinecap="round" />
              <Tag points={line} fill="none" stroke={color} strokeWidth={2.4 / z} strokeLinejoin="round" strokeLinecap="round" />
            </g>;
          })}
        </g>
      ))}
    </g>
  );
}
