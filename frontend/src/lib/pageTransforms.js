// SPDX-License-Identifier: AGPL-3.0-only — includes code ported from OpenTakeoff (Kentucky AI and contributors); see THIRD-PARTY-NOTICES.md
// Pure page/coordinate transforms for the PDF page tools — ported from
// OpenTakeoff web/src/lib/pageTransforms.ts (#578, phase 5). The backend
// mirror (backend/page_tools.py remap_payload) is what actually rewrites a
// saved takeoff when the server edits a PDF; this module is the same math for
// the canvas (optimistic display, tests) and the two must agree.
/** Normalize rotation angle to one of 0, 90, 180, 270 */
export function normalizeAngle(angle) {
  const a = Math.round(angle) % 360;
  const pos = a < 0 ? a + 360 : a;
  if (pos === 90 || pos === 180 || pos === 270) return pos;
  return 0;
}
/**
* Rotate a single normalized [0..1] point by 90°, 180°, or 270° clockwise.
*/
export function rotateNormalizedPoint(pt, angle) {
  if (!Array.isArray(pt) || pt.length < 2) return pt;
  const a = normalizeAngle(angle);
  const u = pt[0];
  const v = pt[1];
  switch (a) {
    case 90: return [1 - v, u];
    case 180: return [1 - u, 1 - v];
    case 270: return [v, 1 - u];
    default: return [u, v];
  }
}
/**
* Rotate a ring (array of normalized [x,y] points) by clockwise angle.
*/
export function rotateNormalizedRing(ring, angle) {
  if (!Array.isArray(ring)) return [];
  return ring.map((pt) => rotateNormalizedPoint(pt, angle));
}
/**
* Rotate a normalized bounding rectangle [[x0, y0], [x1, y1]].
* Normalizes the output so rect[0] is top-left and rect[1] is bottom-right.
*/
export function rotateNormalizedRect(rect, angle) {
  if (!Array.isArray(rect) || rect.length < 2) return rect;
  const p0 = rotateNormalizedPoint(rect[0], angle);
  const p1 = rotateNormalizedPoint(rect[1], angle);
  return [[Math.min(p0[0], p1[0]), Math.min(p0[1], p1[1])], [Math.max(p0[0], p1[0]), Math.max(p0[1], p1[1])]];
}
/**
* Dimensions of a sheet after clockwise rotation.
*/
export function rotatedSheetDims(dims, angle) {
  const a = normalizeAngle(angle);
  if (a === 90 || a === 270) {
    return {
      w: dims.h,
      h: dims.w
    };
  }
  return {
    w: dims.w,
    h: dims.h
  };
}
/**
* Rotate a shape's geometry on a sheet by clockwise angle.
* Preserves human review states, IDs, condition links, labels, and heights.
*/
export function rotateShape(shape, angle) {
  const a = normalizeAngle(angle);
  if (a === 0 || !shape) return shape;
  const next = { ...shape };
  if (Array.isArray(shape.verts_norm)) {
    next.verts_norm = rotateNormalizedRing(shape.verts_norm, a);
  }
  if (Array.isArray(shape.verts_norm_holes)) {
    next.verts_norm_holes = shape.verts_norm_holes.map((h) => rotateNormalizedRing(h, a));
  }
  if (shape.origin && typeof shape.origin === "object") {
    const nextOrigin = { ...shape.origin };
    if (Array.isArray(shape.origin.seed_norm)) {
      nextOrigin.seed_norm = rotateNormalizedPoint(shape.origin.seed_norm, a);
    }
    if (Array.isArray(shape.origin.proposed_verts_norm)) {
      nextOrigin.proposed_verts_norm = rotateNormalizedRing(shape.origin.proposed_verts_norm, a);
    }
    next.origin = nextOrigin;
  }
  return next;
}
/**
* Rotate a markup's coordinates on a sheet.
* Handles points, vectors, paths, rects, quads, and aspect-ratio scaling for images.
*/
export function rotateMarkup(markup, angle, sheetDims) {
  const a = normalizeAngle(angle);
  if (a === 0 || !markup) return markup;
  const next = { ...markup };
  if (Array.isArray(markup.at) && markup.at.length >= 2) {
    next.at = rotateNormalizedPoint(markup.at, a);
  }
  if (Array.isArray(markup.target) && markup.target.length >= 2) {
    next.target = rotateNormalizedPoint(markup.target, a);
  }
  if (Array.isArray(markup.from) && markup.from.length >= 2) {
    next.from = rotateNormalizedPoint(markup.from, a);
  }
  if (Array.isArray(markup.to) && markup.to.length >= 2) {
    next.to = rotateNormalizedPoint(markup.to, a);
  }
  if (Array.isArray(markup.pts)) {
    next.pts = markup.pts.map((p) => rotateNormalizedPoint(p, a));
  }
  if (Array.isArray(markup.quads)) {
    next.quads = markup.quads.map((quad) => Array.isArray(quad) ? quad.map((p) => rotateNormalizedPoint(p, a)) : quad);
  }
  if (Array.isArray(markup.rect) && markup.rect.length >= 2) {
    next.rect = rotateNormalizedRect(markup.rect, a);
  }
  // Image markup width and aspect ratio transform:
  // Placed pixel box on original sheet: bw = w * sheetW, bh = bw * aspect
  // When rotated 90 or 270:
  // New placed pixel box: bw' = bh, bh' = bw
  // New width fraction: w' = bw' / newSheetW = (w * sheetW * aspect) / sheetH
  // New aspect: aspect' = bh' / bw' = 1 / aspect
  if (markup.type === "image" && (a === 90 || a === 270)) {
    const w = Number(markup.w);
    const aspect = Number(markup.aspect);
    if (w > 0 && aspect > 0) {
      next.aspect = 1 / aspect;
      if (sheetDims && sheetDims.w > 0 && sheetDims.h > 0) {
        next.w = w * sheetDims.w * aspect / sheetDims.h;
      }
    }
  }
  return next;
}
/**
* Rotate an approval seal coordinate on a sheet.
*/
export function rotateApproval(approval, angle) {
  const a = normalizeAngle(angle);
  if (a === 0 || !approval) return approval;
  const next = { ...approval };
  if (Array.isArray(approval.at) && approval.at.length >= 2) {
    next.at = rotateNormalizedPoint(approval.at, a);
  }
  return next;
}
/**
* Rotate all takeoff elements (shapes, markups, approvals) on a specific sheet.
*/
export function rotateTakeoffOnSheet(takeoff, sheetId, angle, sheetDims) {
  const a = normalizeAngle(angle);
  if (a === 0) return takeoff;
  const shapes = (takeoff.shapes || []).map((s) => s?.sheet_id === sheetId ? rotateShape(s, a) : s);
  const markups = (takeoff.markups || []).map((m) => m?.sheet_id === sheetId ? rotateMarkup(m, a, sheetDims) : m);
  const approvals = (takeoff.approvals || []).map((ap) => ap?.sheet_id === sheetId ? rotateApproval(ap, a) : ap);
  return {
    ...takeoff,
    shapes,
    markups,
    approvals
  };
}
/**
* Construct sheet key from file name and 1-based page number.
* Page 1: "filename.pdf", Page 2+: "filename.pdf#2"
*/
export function formatSheetKey(file, page) {
  return page > 1 ? `${file}#${page}` : file;
}
/**
* Build a sheet key remapping dictionary when pages of a file are reordered,
* inserted, or deleted.
* @param file The PDF file name
* @param oldPageToNewPage Map or function: old 1-based page -> new 1-based page (or null/0 if deleted)
* @param totalOldPages Number of pages in the old document
*/
export function buildKeyRemap(file, oldPageToNewPage, totalOldPages) {
  const remap = new Map();
  const getNewPage = typeof oldPageToNewPage === "function" ? oldPageToNewPage : (p) => oldPageToNewPage[p] ?? null;
  for (let p = 1; p <= totalOldPages; p++) {
    const oldKey = formatSheetKey(file, p);
    const newPage = getNewPage(p);
    const newKey = newPage && newPage > 0 ? formatSheetKey(file, newPage) : null;
    remap.set(oldKey, newKey);
  }
  return remap;
}
/**
* Pure function that remaps EVERY per-sheet data structure in OpenTakeoff
* (shapes, markups, approvals, scales, scaleSources, scaleUnconfirmed, detectedScales,
* sheetLevels, sheetGroup, lastGroup, openTabs, stitches, layerOverrides, rfis, sheets).
* Items mapped to null are dropped (deleted).
*/
export function remapWorkspaceState(state, keyMap) {
  const map = keyMap instanceof Map ? keyMap : new Map(Object.entries(keyMap));
  const remapKey = (k) => map.has(k) ? map.get(k) : k;
  const shapes = (state.shapes || []).map((s) => {
    const nextKey = remapKey(s.sheet_id);
    return nextKey ? {
      ...s,
      sheet_id: nextKey
    } : null;
  }).filter(Boolean);
  const markups = (state.markups || []).map((m) => {
    const nextKey = remapKey(m.sheet_id);
    if (!nextKey) return null;
    let nextM = {
      ...m,
      sheet_id: nextKey
    };
    if (m.src_sheet_id) {
      const nextSrcKey = remapKey(m.src_sheet_id);
      if (nextSrcKey) nextM.src_sheet_id = nextSrcKey;
    }
    return nextM;
  }).filter(Boolean);
  const approvals = (state.approvals || []).map((ap) => {
    const nextKey = remapKey(ap.sheet_id);
    return nextKey ? {
      ...ap,
      sheet_id: nextKey
    } : null;
  }).filter(Boolean);
  const scales = {};
  if (state.scales) {
    for (const [k, v] of Object.entries(state.scales)) {
      const nextKey = remapKey(k);
      if (nextKey) scales[nextKey] = v;
    }
  }
  const scaleSources = {};
  if (state.scaleSources) {
    for (const [k, v] of Object.entries(state.scaleSources)) {
      const nextKey = remapKey(k);
      if (nextKey) scaleSources[nextKey] = v;
    }
  }
  const scaleUnconfirmed = {};
  if (state.scaleUnconfirmed) {
    for (const [k, v] of Object.entries(state.scaleUnconfirmed)) {
      const nextKey = remapKey(k);
      if (nextKey) scaleUnconfirmed[nextKey] = v;
    }
  }
  // The scale read off the plan text belongs to the page, not to its position:
  // without this, a reordered sheet inherits the old occupant's "Plan says" scale.
  const detectedScales = {};
  if (state.detectedScales) {
    for (const [k, v] of Object.entries(state.detectedScales)) {
      const nextKey = remapKey(k);
      if (nextKey) detectedScales[nextKey] = v;
    }
  }
  const sheetLevels = {};
  if (state.sheetLevels) {
    for (const [k, v] of Object.entries(state.sheetLevels)) {
      const nextKey = remapKey(k);
      if (nextKey) sheetLevels[nextKey] = v;
    }
  }
  const layerOverrides = {};
  const rawLayerOverrides = state.layerOverrides || state.layer_overrides;
  if (rawLayerOverrides) {
    for (const [k, v] of Object.entries(rawLayerOverrides)) {
      const nextKey = remapKey(k);
      if (nextKey) layerOverrides[nextKey] = v;
    }
  }
  const rawTabs = state.openTabs || state.sheet_tabs || [];
  const openTabs = rawTabs.map(remapKey).filter((k) => typeof k === "string" && k.length > 0);
  const rawGroup = state.sheetGroup || state.sheet_group || [];
  const sheetGroup = rawGroup.map(remapKey).filter((k) => typeof k === "string" && k.length > 0);
  const rawLastGroup = state.lastGroup || state.last_group || [];
  const lastGroup = rawLastGroup.map(remapKey).filter((k) => typeof k === "string" && k.length > 0);
  const stitches = (state.stitches || []).map((st) => {
    const nextMembers = (st.members || []).map((mem) => {
      const nextKey = remapKey(mem.key);
      return nextKey ? {
        ...mem,
        key: nextKey
      } : null;
    }).filter(Boolean);
    return {
      ...st,
      members: nextMembers
    };
  });
  const rfis = (state.rfis || []).map((r) => {
    if (!r.sheet_id) return r;
    const nextKey = remapKey(r.sheet_id);
    return nextKey ? {
      ...r,
      sheet_id: nextKey
    } : r;
  });
  const sheets = (state.sheets || []).map((sh) => {
    const nextKey = remapKey(sh.sheet_id);
    return nextKey ? {
      ...sh,
      sheet_id: nextKey
    } : null;
  }).filter(Boolean);
  const sheetRotations = {};
  if (state.sheetRotations) {
    for (const [k, v] of Object.entries(state.sheetRotations)) {
      const nextKey = remapKey(k);
      if (nextKey) sheetRotations[nextKey] = v;
    }
  }
  // Doors suite answers (#638/#639): questions are keyed by id, but added-to-estimate status
  // is keyed as `added:<sheetKey>` — remap those keys along with the other per-sheet maps.
  const doorAnswers = {};
  const rawDoorAnswers = state.doorAnswers || state.door_answers;
  if (rawDoorAnswers) {
    for (const [k, v] of Object.entries(rawDoorAnswers)) {
      if (k.startsWith("added:")) {
        const sheetKey = k.slice("added:".length);
        const nextKey = remapKey(sheetKey);
        if (nextKey) {
          doorAnswers[`added:${nextKey}`] = v;
        }
      } else {
        doorAnswers[k] = v;
      }
    }
  }
  return {
    ...state,
    shapes,
    markups,
    approvals,
    scales,
    scaleSources,
    scaleUnconfirmed,
    detectedScales,
    sheetLevels,
    layerOverrides,
    openTabs,
    sheetGroup,
    lastGroup,
    stitches,
    rfis,
    sheets,
    sheetRotations,
    doorAnswers,
    door_answers: doorAnswers,
    sheet_tabs: openTabs,
    sheet_group: sheetGroup,
    last_group: lastGroup,
    layer_overrides: layerOverrides
  };
}
/**
* Remap sheet_id across all takeoff structures.
* Alias calling remapWorkspaceState.
*/
export function remapTakeoffSheetKeys(takeoff, keyMap) {
  return remapWorkspaceState(takeoff, keyMap);
}
