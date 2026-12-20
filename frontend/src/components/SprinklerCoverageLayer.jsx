import React from "react";

// SVG overlay mounted inside TakeoffCanvas per-panel <g transform="translate(p.xOffset,0)">.
// Renders NFPA 13 sprinkler head coverage polygons (bounded Voronoi cells), equivalent reach circles,
// cold-soldering (<6 ft) conflict connectors, and optional per-head SF labels.
const STATUS_STYLE = {
  ok: { fill: "#0f9d58", stroke: "#0b7a43" },
  over_area: { fill: "#d97706", stroke: "#b45309" },
  over_spaced: { fill: "#d97706", stroke: "#b45309" },
  cold_solder: { fill: "#dc2626", stroke: "#b91c1c" },
};

export default function SprinklerCoverageLayer({
  coverage,
  imgW,
  imgH,
  scale = 1,
  mode = "both",
  showLabels = true,
}) {
  if (!coverage || !(imgW > 0) || !(imgH > 0)) return null;
  const polys = coverage.polygons || [];
  const coldPairs = coverage.cold_soldering_pairs || [];
  if (!polys.length && !coldPairs.length) return null;

  const inv = 1 / Math.max(scale || 1, 0.05);
  const strokeW = Math.max(0.6, Math.min(3.5, 1.35 * inv));
  const dash = `${(4.5 * inv).toFixed(2)} ${(3.5 * inv).toFixed(2)}`;
  const fontSize = Math.max(5, Math.min(28, 10.5 * inv));
  const showVoronoi = mode === "both" || mode === "voronoi";
  const showCircles = mode === "both" || mode === "circle";

  return (
    <g className="sprinkler-coverage-layer" data-testid="sprinkler-coverage-layer" pointerEvents="none">
      {showVoronoi && polys.map((p) => {
        if (!Array.isArray(p.verts_norm) || p.verts_norm.length < 3) return null;
        const st = STATUS_STYLE[p.status] || STATUS_STYLE.ok;
        const pts = p.verts_norm.map(([nx, ny]) => `${(nx * imgW).toFixed(1)},${(ny * imgH).toFixed(1)}`).join(" ");
        return (
          <polygon
            key={`cov-poly-${p.head_idx}`}
            points={pts}
            fill={st.fill}
            fillOpacity={p.status === "ok" ? 0.14 : 0.22}
            stroke={st.stroke}
            strokeOpacity={0.72}
            strokeWidth={strokeW}
            strokeLinejoin="round"
          />
        );
      })}

      {showCircles && polys.map((p) => {
        if (!Array.isArray(p.center_norm) || p.center_norm.length < 2) return null;
        const rx = Number(p.radius_norm_x || 0) * imgW;
        const ry = Number(p.radius_norm_y || 0) * imgH;
        if (!(rx > 0) || !(ry > 0)) return null;
        const st = STATUS_STYLE[p.status] || STATUS_STYLE.ok;
        const cx = p.center_norm[0] * imgW;
        const cy = p.center_norm[1] * imgH;
        return (
          <ellipse
            key={`cov-rad-${p.head_idx}`}
            cx={cx}
            cy={cy}
            rx={rx}
            ry={ry}
            fill={mode === "circle" ? st.fill : "none"}
            fillOpacity={mode === "circle" ? 0.12 : 0}
            stroke={st.stroke}
            strokeOpacity={mode === "circle" ? 0.78 : 0.45}
            strokeWidth={strokeW * 0.9}
            strokeDasharray={mode === "circle" ? undefined : dash}
          />
        );
      })}

      {coldPairs.map((pair, idx) => {
        if (!Array.isArray(pair.p1_norm) || !Array.isArray(pair.p2_norm)) return null;
        const x1 = pair.p1_norm[0] * imgW;
        const y1 = pair.p1_norm[1] * imgH;
        const x2 = pair.p2_norm[0] * imgW;
        const y2 = pair.p2_norm[1] * imgH;
        const mx = 0.5 * (x1 + x2);
        const my = 0.5 * (y1 + y2);
        return (
          <g key={`cov-cold-${idx}`}>
            <line
              x1={x1}
              y1={y1}
              x2={x2}
              y2={y2}
              stroke="#dc2626"
              strokeWidth={strokeW * 1.6}
              strokeDasharray={dash}
            />
            {showLabels && (
              <text
                x={mx}
                y={my - fontSize * 0.35}
                textAnchor="middle"
                fontSize={fontSize * 0.92}
                fontWeight={700}
                fill="#dc2626"
                paintOrder="stroke"
                stroke="#ffffff"
                strokeWidth={fontSize * 0.28}
              >
                {`${pair.dist_ft}' <6'`}
              </text>
            )}
          </g>
        );
      })}

      {showLabels && polys.map((p) => {
        if (!Array.isArray(p.center_norm) || p.center_norm.length < 2) return null;
        const st = STATUS_STYLE[p.status] || STATUS_STYLE.ok;
        const cx = p.center_norm[0] * imgW;
        const cy = p.center_norm[1] * imgH;
        return (
          <text
            key={`cov-lbl-${p.head_idx}`}
            x={cx}
            y={cy + fontSize * 1.15}
            textAnchor="middle"
            fontSize={fontSize}
            fontWeight={600}
            fill={st.stroke}
            paintOrder="stroke"
            stroke="#ffffff"
            strokeWidth={fontSize * 0.3}
          >
            {`${Math.round(Number(p.area_sf) || 0)} SF`}
          </text>
        );
      })}
    </g>
  );
}
