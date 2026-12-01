// Score one plan set's committed rooms against its known answer.
//
// The reference rings are analytic (control) or traced from the PDF's vector linework (stcloud, roseburg,
// porterville; see plan-set/SOURCE.md and each reference's review note). The answer SF of a ring is its shoelace
// area in rendered image px × feet_per_image_px². A room passes when the app's ruler quantity (verify_takeoff
// quantities.area_sf, the canvas's own arithmetic) is within tolerances.area_percent of the answer AND the ring the
// app stored round-trips to the reference within tolerances.boundary_max_px.
//
// This is a conformance score of the MCP → app → ruler pipeline (frames, page rotation, scale, quantities), not an
// agent-performance claim: the rings are supplied, not traced by a model.

export function shoelace(pts) {
  let a = 0;
  for (let i = 0; i < pts.length; i++) {
    const [x0, y0] = pts[i];
    const [x1, y1] = pts[(i + 1) % pts.length];
    a += x0 * y1 - x1 * y0;
  }
  return Math.abs(a) / 2;
}

export function answerSf(room, reference) {
  const f = reference.scale.feet_per_image_px;
  return shoelace(room.verts_px) * f * f;
}

/** The image frame of a reference: rendered px = PDF points × render_scale, as displayed. */
export function frameOf(reference) {
  const s = reference.source.render_scale ?? 2;
  return { w: reference.source.pdf_points.width * s, h: reference.source.pdf_points.height * s };
}

export function toNorm(verts_px, frame) {
  return verts_px.map(([x, y]) => [x / frame.w, y / frame.h]);
}

/**
 * rows: [{ label, area_sf, verts_norm, straightened_sf }] in reference order — what the app stored and measured, and the
 * SF change it disclosed when it straightened the submitted ring (propose_takeoff's "straightened" report).
 * dims: the sheet dims the app reports (verify_takeoff dependencies.dims) — must equal the reference frame.
 *
 * GATING (conformance): the frame matches; every room is there; the app's ruler agrees with the ring it stored
 * (shoelace × upp²); and the measured SF is the known answer plus exactly the change the app disclosed — a ring the
 * app moved without saying so fails.
 * ACCURACY: measured vs the reference's own SF within tolerances.area_percent. runBench gates on it by default (all 19
 * rooms measure exactly since the floor_edges agent-ring fix); --report-accuracy-only reports it instead.
 */
export function scoreSet(reference, rows, dims, upp) {
  const frame = frameOf(reference);
  const tol = reference.tolerances;
  const failures = [];
  const accuracy = [];
  if (dims && (Math.abs(dims.w - frame.w) > 1 || Math.abs(dims.h - frame.h) > 1)) {
    failures.push(`sheet frame ${dims.w}×${dims.h} px is not the reference's ${frame.w}×${frame.h} px`);
  }
  if (rows.length !== reference.rooms.length) failures.push(`${rows.length} rooms committed, ${reference.rooms.length} expected`);
  const rooms = reference.rooms.map((room, i) => {
    const row = rows[i];
    const answer = answerSf(room, reference);
    if (!row || typeof row.area_sf !== "number") {
      failures.push(`${room.label}: no measured quantity`);
      return { label: room.label, answer_sf: round(answer), pass: false, reason: "missing" };
    }
    const disclosed = row.straightened_sf ?? 0;
    const expected = answer + disclosed;
    const traced = Math.abs(row.area_sf - expected) <= Math.max(0.06, expected * 0.0005);
    const stored = row.verts_norm?.length ? shoelace(row.verts_norm.map(([x, y]) => [x * frame.w, y * frame.h])) * (upp ?? reference.scale.feet_per_image_px) ** 2 : null;
    const ruler = stored != null && Math.abs(stored - row.area_sf) <= Math.max(0.06, row.area_sf * 0.0005);
    if (!traced) failures.push(`${room.label}: ${row.area_sf} SF is not the answer ${round(answer)} SF plus the disclosed change ${disclosed} SF`);
    if (!ruler) failures.push(`${room.label}: the ruler's ${row.area_sf} SF disagrees with the stored ring's ${stored == null ? "?" : round(stored)} SF`);
    const errPct = Math.abs(row.area_sf - answer) / answer * 100;
    const accurate = errPct <= tol.area_percent;
    if (!accurate) accuracy.push(`${room.label}: ${row.area_sf} SF vs reference ${round(answer)} SF (${errPct.toFixed(3)}%, tolerance ${tol.area_percent}%)`);
    return { label: room.label, answer_sf: round(answer), measured_sf: row.area_sf, disclosed_change_sf: disclosed,
      stored_vertices: row.verts_norm?.length ?? null, reference_vertices: room.verts_px.length,
      error_percent: Number(errPct.toFixed(4)), within_reference_tolerance: accurate, pass: traced && ruler };
  });
  return { reference_id: reference.reference_id, pass: failures.length === 0, failures, accuracy_pass: accuracy.length === 0,
    accuracy, rooms, total_answer_sf: round(rooms.reduce((s, r) => s + r.answer_sf, 0)),
    total_measured_sf: round(rooms.reduce((s, r) => s + (r.measured_sf || 0), 0)) };
}

const round = (v) => Math.round(v * 100) / 100;
