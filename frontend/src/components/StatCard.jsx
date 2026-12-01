// A headline number tile. `options` turns the value into a select (a project's status).
import { Pip } from "../brand/marks.jsx";
import { tx } from "../i18n/index.js";

export default function StatCard({ label, value, sub, accent, options, onChange, tone }) {
  return (
    <div className="spline-stat-card ot-card ot-stat">
      <div className="ot-stat-label">
        {accent && <Pip size={6} />}
        <span>{label}</span>
      </div>
      {options ? (
        <select value={value} onChange={(e) => onChange?.(e.target.value)} title={tx("Set project status")} aria-label={label}
          className="ot-stat-value"
          style={{ background: "transparent", border: "none", cursor: "pointer", padding: 0, margin: "-1px 0", textTransform: "capitalize", outline: "none", maxWidth: "100%", color: "var(--ink)", minHeight: 0 }}>
          {options.map((o) => <option key={o} value={o}>{String(o).replace(/_/g, " ")}</option>)}
        </select>
      ) : (
        <div className="ot-stat-value" style={tone ? { color: `var(--${tone})` } : undefined}>{value}</div>
      )}
      {sub && <div className="ot-stat-sub">{sub}</div>}
    </div>
  );
}
