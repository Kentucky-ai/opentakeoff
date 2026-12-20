// 3D takeoff view — a lazy overlay that stands the sheet's takeoff up in three.js.
//
// Based on Kevin Murphy's OpenTakeoff 3D takeoff view (knmurphy/opentakeoff feat/3d-takeoff-view,
// web/src/components/View3D.jsx). Copyright 2026 Kevin N. Murphy and the OpenTakeoff contributors,
// licensed under the Apache License, Version 2.0 (http://www.apache.org/licenses/LICENSE-2.0).
// Modified for OpenTakeoff: renders from the app's own models (lib/scene3dSpline.js — the wall
// model, the roll and membrane cut plans, the tile contract) instead of shapes alone; the handedness
// fix; an accuracy panel (click a surface → its condition, SF/LF and source; isolate a room or a
// unit; plan / orbit / per-wall elevation cameras; PNG exhibit export); the studio toggles, textures,
// grid and section cut are dropped. The upstream doctrine is kept: a
// read-only projection — nothing here feeds back into a quantity. Axis contract: world
// (x, up, +y_ft), lib/scene3d.js.
import { useEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { buildSplineScene } from "../lib/scene3dSpline.js";
import { isolate3D, isolateRooms, unitRoomsOf, hostRoomOf } from "../lib/scene3dScope.js";
import { resolveShapeAt, RIBBON_HALF_FT, FLUSH_HALF_FT, POST_RADIUS_FT, EXCLUDED_COLOR, planPlane as planPlaneOf, underlayCrop } from "../lib/scene3d.js";
import { slabsGeometry, ribbonsGeometry, quadsGeometry, flatsGeometry, polysGeometry, barsGeometry, linesGeometry, planSkinMesh, cameraPreset, clearSection, slabOutlines, groutTexture } from "../lib/scene3dThree.js";
import { tileGridOf } from "../lib/scene3dTile.js";
import { ceilingGridOf } from "../lib/scene3dCeilings.js";
import { ductTriangles, boxTriangles, legendColor } from "../lib/scene3dDucts.js";
import { PROFILE_COLORS } from "../lib/wallElevationSvg.js";
import { familyLabel } from "../lib/wallProfiles.js";
import { Z, S } from "../lib/ui.js";
import { tx, appLocale } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

const LIMITATIONS_TEXT = tx("Schematic 3D from the takeoff — not as-built. Walls are the traced wall lines (no thickness); trims are drawn 1\" square so they read at room scale; context (tub, counter, wall above a wainscot) is not a quantity. Verify in the field.");
const EXPORT_CAVEAT = "schematic 3D from the takeoff — not as-built; trims drawn oversize; context shown is not a quantity; verify in field";
const LAYERS = [
  ["floor", "Floors"], ["ceiling", "Ceilings"], ["base", "Base · transitions · posts"], ["tile", "Wall faces · niches · benches · curbs"], ["trim", "Trims + sealant joints"],
  ["membrane", "Membranes (drops, splices, seam band)"], ["roll", "Roll lanes · seams · pattern repeat"], ["context", "Context (tub, counter, wall above wainscot)"],
  ["stair", "Stairs (treads · risers · nosings · landings)"], ["hvac", "HVAC (ducts by size and system · air devices · equipment)"], ["level", "Level above (stacked sheet)"], ["plan", "Plan underlay"],
];
const POST_GEOMETRY = new THREE.CylinderGeometry(1, 1, 1, 10).translate(0, 0.5, 0);
const CLICK_MAX_TRAVEL_PX = 5, CLICK_MAX_MS = 450;

const ribbonHalf = (r) => (r.mode === "flush" ? FLUSH_HALF_FT : RIBBON_HALF_FT);
function groupBy(list, keyOf) { const m = new Map(); for (const it of list) { const k = keyOf(it); (m.get(k) || m.set(k, []).get(k)).push(it); } return m; }
function disposeTree(root) {
  root.traverse((o) => {
    o.geometry?.dispose();
    const mats = Array.isArray(o.material) ? o.material : o.material ? [o.material] : [];
    for (const m of mats) { m.map?.dispose(); m.dispose(); }
  });
}
function visibleChain(o) { for (let x = o; x; x = x.parent) if (!x.visible) return false; return true; }

export default function View3D({
  shapes, conditions, sheetId, sheet, sheetLabel, projectName, scaleLabel, wallModel, rollPlan, membranePlan, tileLayout,
  planSkin, hiddenConds, initialSelectedId, onSelectShape, onClose,
  levelSheets = [], upperSheetId = null, upperSkin = null, onPickUpperSheet = null,
}) {
  const mountRef = useRef(null);
  const engineRef = useRef(null);
  const layerGroupsRef = useRef(new Map());
  const highlightRef = useRef(null);
  const planRef = useRef(null);
  const upperRef = useRef(null);
  const [upperOpacity, setUpperOpacity] = useState(0.35);
  const [levelFt, setLevelFt] = useState(null);             // floor-to-floor typed in the panel; null = the stair's top
  const fittedRef = useRef(false);
  const [hidden, setHidden] = useState(() => new Set(hiddenConds || []));
  const [layers, setLayers] = useState(() => Object.fromEntries(LAYERS.map(([k]) => [k, true])));
  const [picked, setPicked] = useState(null);                  // pickId
  const [focus, setFocus] = useState({ mode: "all", ids: null, label: "" });
  const [preset, setPreset] = useState("plan");
  const [presetTick, setPresetTick] = useState(0);            // re-applies a preset clicked twice
  const applyPreset = (p) => { setPreset(p); setPresetTick((t) => t + 1); };
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;
  const [lost, setLost] = useState(false);
  const [perf, setPerf] = useState({ sceneMs: 0, meshMs: 0, frameMs: 0, fps: 0, triangles: 0, calls: 0 });

  // dev-only hook so the tile-layout contract can be exercised in a running app before
  // feat/tile-layout lands (window.__SPLINE_TILE_LAYOUT__ = { schema: "spline.tile_layout.v1", … })
  const layout = tileLayout || (import.meta.env?.DEV && typeof window !== "undefined" ? window.__SPLINE_TILE_LAYOUT__ || null : null);

  const built = useMemo(() => {
    const t0 = performance.now();
    try {
      const data = buildSplineScene({ shapes, conditions, sheetId, sheet, wallModel, rollPlan, membranePlan, tileLayout: layout });
      return { data, ms: performance.now() - t0 };
    } catch (err) { return { error: err.message, ms: performance.now() - t0 }; }
  }, [shapes, conditions, sheetId, sheet.widthPx, sheet.heightPx, sheet.upp, wallModel, rollPlan, membranePlan, layout]); // eslint-disable-line react-hooks/exhaustive-deps
  const scene = built.data;
  const sheetShapes = useMemo(() => shapes.filter((s) => s.sheet_id === sheetId), [shapes, sheetId]);
  const cById = useMemo(() => new Map(conditions.map((c) => [c.id, c])), [conditions]);
  const pickInfo = picked && scene ? scene.info.get(picked) : null;
  const pickedShapeId = pickInfo?.shapeId || null;

  // conditions actually drawn on this sheet (legend)
  const legend = useMemo(() => {
    if (!scene) return [];
    const ids = new Set();
    for (const l of [scene.slabs, scene.ribbons, scene.posts, scene.walls.quads, scene.ceilings?.quads || [], scene.rolls.flats, scene.stairs?.quads || [], scene.hvac?.ducts || [], scene.hvac?.panels || [], scene.hvac?.boxes || []]) for (const it of l) if (it.condId) ids.add(it.condId);
    return conditions.filter((c) => ids.has(c.id));
  }, [scene, conditions]);
  const trimLegend = useMemo(() => {
    if (!scene) return [];
    const by = new Map();
    for (const b of scene.walls.bars) {
      const inf = scene.info.get(b.pickId);
      const lf = inf ? Number(String(inf.rows.find((r) => r[0] === "Length")?.[1] || "").match(/= ([\d.]+) LF|^([\d.]+) LF/)?.slice(1).find(Boolean) || 0) : 0;
      const r = by.get(b.family) || { family: b.family, color: b.color, lf: 0, edges: 0 };
      r.lf += lf; r.edges++; by.set(b.family, r);
    }
    return [...by.values()].sort((a, b) => b.lf - a.lf);
  }, [scene]);

  // ── mount: renderer, camera, controls, lights, picking, the render loop ──
  useEffect(() => {
    const mount = mountRef.current;
    if (!mount) return undefined;
    const renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: false });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    renderer.setClearColor(0xf4f5f7, 1);
    mount.appendChild(renderer.domElement);
    const threeScene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(45, 1, 0.1, 1000);
    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controls.screenSpacePanning = true;
    threeScene.add(new THREE.AmbientLight(0xffffff, 1.35));
    const head = new THREE.DirectionalLight(0xffffff, 1.6);
    head.position.set(0.35, 0.55, 1);
    camera.add(head); camera.add(head.target); head.target.position.set(0, 0, -1);
    threeScene.add(camera);
    engineRef.current = { renderer, scene: threeScene, camera, controls };
    const resize = () => { const w = mount.clientWidth || 1, h = mount.clientHeight || 1; camera.aspect = w / h; camera.updateProjectionMatrix(); renderer.setSize(w, h); };
    resize();
    const ro = new ResizeObserver(resize); ro.observe(mount);
    const onLost = (e) => { e.preventDefault(); setLost(true); };
    renderer.domElement.addEventListener("webglcontextlost", onLost);

    const raycaster = new THREE.Raycaster();
    const ndc = new THREE.Vector2();
    const pickAt = (cx, cy) => {
      const rect = renderer.domElement.getBoundingClientRect();
      ndc.set(((cx - rect.left) / rect.width) * 2 - 1, -((cy - rect.top) / rect.height) * 2 + 1);
      raycaster.setFromCamera(ndc, camera);
      const targets = [];
      threeScene.traverse((o) => { if ((o.userData.ranges || o.userData.pickIds) && visibleChain(o)) targets.push(o); });
      for (const hit of raycaster.intersectObjects(targets, false)) {
        if (hit.object.isInstancedMesh) { const id = hit.object.userData.pickIds?.[hit.instanceId]; if (id) return id; continue; }
        const id = resolveShapeAt(hit.object.userData.ranges, hit.faceIndex);
        if (id) return id;
      }
      return null;
    };
    let down = null;
    const onDown = (e) => { down = e.button === 0 ? { x: e.clientX, y: e.clientY, t: performance.now() } : null; };
    const onUp = (e) => {
      const d = down; down = null;
      if (e.button !== 0 || !d || Math.hypot(e.clientX - d.x, e.clientY - d.y) >= CLICK_MAX_TRAVEL_PX || performance.now() - d.t >= CLICK_MAX_MS) return;
      setPicked(pickAt(e.clientX, e.clientY));
    };
    const onDbl = (e) => {
      const id = pickAt(e.clientX, e.clientY);
      if (id && id.startsWith("face:")) { setPreset(`elev:${id.slice(5)}`); setPresetTick((t) => t + 1); }
    };
    renderer.domElement.addEventListener("pointerdown", onDown);
    renderer.domElement.addEventListener("pointerup", onUp);
    renderer.domElement.addEventListener("dblclick", onDbl);
    // the canvas underneath keeps its own key bindings (⌫ deletes the selection): while 3D is open
    // no key reaches it — Esc closes the view instead (Kevin's destructive-key gate, contained here)
    controls.addEventListener("change", () => clearSection(camera, controls));
    const onKey = (e) => {
      const inOverlay = mount.parentNode?.contains(e.target);
      if (e.key === "Escape") { e.stopImmediatePropagation(); e.preventDefault(); onCloseRef.current?.(); return; }
      if (inOverlay && /INPUT|SELECT|TEXTAREA/.test(e.target?.tagName || "")) { e.stopImmediatePropagation(); return; }
      e.stopImmediatePropagation();
    };
    window.addEventListener("keydown", onKey, true);

    let raf, frames = 0, acc = 0, last = performance.now();
    const loop = () => {
      raf = requestAnimationFrame(loop);
      controls.update();
      const t = performance.now();
      renderer.render(threeScene, camera);
      acc += performance.now() - t; frames++;
      if (t - last > 1000 && frames > 0) {
        const info = renderer.info.render, fps = (frames * 1000) / (t - last), cpu = acc / frames;
        setPerf((p) => ({ ...p, fps: Math.round(fps), frameMs: Math.round(cpu * 100) / 100, triangles: info.triangles, calls: info.calls }));
        window.__spline3dPerf = { fps, renderCpuMs: cpu, triangles: info.triangles, calls: info.calls };
        frames = 0; acc = 0; last = t;
      }
    };
    loop();
    return () => {
      cancelAnimationFrame(raf);
      ro.disconnect();
      window.removeEventListener("keydown", onKey, true);
      renderer.domElement.removeEventListener("webglcontextlost", onLost);
      renderer.domElement.removeEventListener("pointerdown", onDown);
      renderer.domElement.removeEventListener("pointerup", onUp);
      renderer.domElement.removeEventListener("dblclick", onDbl);
      controls.dispose();
      disposeTree(threeScene);
      renderer.dispose();
      renderer.forceContextLoss();
      if (renderer.domElement.parentNode === mount) mount.removeChild(renderer.domElement);
      engineRef.current = null;
      layerGroupsRef.current.clear();
    };
  }, []);
  // the plan underlay (the page raster, feet-true, unmirrored)
  useEffect(() => {
    const e = engineRef.current;
    if (!e) return;
    if (planRef.current) { e.scene.remove(planRef.current); disposeTree(planRef.current); planRef.current = null; }
    if (!planSkin?.canvas) return;
    const mesh = planSkinMesh(sheet, planSkin.canvas, underlayCrop(shapes, sheet, sheetId));
    mesh.material.map.anisotropy = Math.min(8, e.renderer.capabilities.getMaxAnisotropy());
    mesh.visible = layers.plan;
    e.scene.add(mesh);
    planRef.current = mesh;
  }, [planSkin, sheet.widthPx, sheet.heightPx, sheet.upp, shapes, sheetId]); // eslint-disable-line react-hooks/exhaustive-deps

  // the level above: another sheet's raster stacked at the floor-to-floor (the stair's top unless
  // typed). Registered by the PAGE FRAME — right when both sheets print the plan in the same place
  // (the usual floor-plan set); the panel says so.
  const levelAt = levelFt > 0 ? levelFt : scene?.stairs?.topFt || 0;
  useEffect(() => {
    const e = engineRef.current;
    if (!e) return;
    if (upperRef.current) { e.scene.remove(upperRef.current); disposeTree(upperRef.current); upperRef.current = null; }
    if (!upperSkin?.canvas || !(levelAt > 0)) return;
    const mesh = planSkinMesh(sheet, upperSkin.canvas, underlayCrop(shapes, sheet, sheetId));
    mesh.position.y = levelAt;
    mesh.material.opacity = upperOpacity;
    mesh.material.side = THREE.DoubleSide;
    mesh.visible = layers.level !== false;
    e.scene.add(mesh);
    upperRef.current = mesh;
  }, [upperSkin, levelAt, sheet.widthPx, sheet.heightPx, sheet.upp]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (upperRef.current) upperRef.current.material.opacity = upperOpacity; }, [upperOpacity]);

  // ── content: one group per layer; batches per material; rebuilt on data / hide / focus ──
  useEffect(() => {
    const e = engineRef.current;
    if (!e || !scene) return;
    const t0 = performance.now();
    for (const g of layerGroupsRef.current.values()) { e.scene.remove(g); disposeTree(g); }
    layerGroupsRef.current.clear();
    const groups = new Map(LAYERS.filter(([k]) => k !== "plan").map(([k]) => [k, new THREE.Group()]));
    const keep = (it) => !hidden.has(it.condId) && (!focus.ids || !it.shapeId || focus.ids.has(it.shapeId));
    const mat = (color, { opacity = 1, map = null, lines = false, overlay = false } = {}) => (lines
      ? new THREE.LineBasicMaterial({ vertexColors: true, transparent: opacity < 1, opacity })
      : new THREE.MeshLambertMaterial({ color: map ? 0xffffff : color, map, side: THREE.DoubleSide, transparent: opacity < 1, opacity, depthWrite: opacity >= 1,
        polygonOffset: overlay, polygonOffsetFactor: overlay ? -2 : 0, polygonOffsetUnits: overlay ? -2 : 0 }));
    const addMesh = (layer, { geometry, ranges }, material, edges = false) => {
      if (!geometry.attributes.position?.count) { geometry.dispose(); material.dispose(); return null; }
      const mesh = new THREE.Mesh(geometry, material);
      mesh.userData.ranges = ranges.filter((r) => r.shapeId);
      if (edges) {
        const em = new THREE.LineBasicMaterial({ color: new THREE.Color(material.color).multiplyScalar(0.55), transparent: true, opacity: 0.8 });
        mesh.add(new THREE.LineSegments(new THREE.EdgesGeometry(geometry, 25), em));
      }
      groups.get(layer).add(mesh);
      return mesh;
    };
    const texCache = new Map();
    const gridFor = (condId) => {
      if (!condId) return null;
      if (texCache.has(condId)) return texCache.get(condId);
      const c = cById.get(condId), g = tileGridOf(c);
      const v = g ? groutTexture(g, c?.color || "#cccccc") : null;
      texCache.set(condId, v?.texture ? v : null);
      return texCache.get(condId);
    };
    // floors (per condition; tile floors carry the grout grid), excluded volumes, laid floor pieces
    for (const [condId, list] of groupBy(scene.slabs.filter((s) => s.kind === "floor" && keep(s)), (s) => s.condId)) {
      const c = cById.get(condId);
      const gt = list.some((s) => s.grid) ? gridFor(condId) : null;
      const grout = list.find((s) => s.grout)?.grout;
      const fm = addMesh("floor", slabsGeometry(list, gt ? gt.period : null), mat(grout || c?.color || "#888888", { map: gt?.texture || null }));
      if (fm) fm.add(slabOutlines(list, new THREE.Color(c?.color || "#888888").multiplyScalar(0.5)));
    }
    // ceilings at their height (lib/scene3dCeilings.js): acoustical tile carries its grid (white tees), soffits drop
    const ceilGridFor = (condId) => {
      const key = `ceil:${condId}`;
      if (texCache.has(key)) return texCache.get(key);
      const c = cById.get(condId), g = ceilingGridOf(c);
      const v = g ? groutTexture({ ...g, grout: g.grout }, c?.color || "#d9dcdf") : null;
      texCache.set(key, v?.texture ? v : null);
      return texCache.get(key);
    };
    for (const [condId, list] of groupBy(scene.slabs.filter(s => s.kind === 'ceiling' && keep(s)), s => s.condId)) {
      const color = cById.get(condId)?.color || '#888888';
      const gt = list.some((s) => s.grid) ? ceilGridFor(condId) : null;
      const ceiling = addMesh('ceiling', slabsGeometry(list, gt ? gt.period : null), mat(gt ? "#ffffff" : color, { map: gt?.texture || null }));
      if (ceiling) ceiling.add(slabOutlines(list, new THREE.Color(color).multiplyScalar(0.5)));
    }
    for (const [, list] of groupBy((scene.ceilings?.quads || []).filter(keep), (q) => q.color)) addMesh("ceiling", quadsGeometry(list), mat(list[0].color), true);
    const excl = scene.slabs.filter((s) => s.kind === "excluded" && keep(s));
    if (excl.length) addMesh("floor", slabsGeometry(excl), mat(EXCLUDED_COLOR, { opacity: 0.4 }), true);
    for (const [color, list] of groupBy(scene.floorPieces.filter(keep), (p) => p.color)) addMesh("floor", polysGeometry(list), mat(color, { overlay: true }));
    // base / transitions / posts
    for (const [key, list] of groupBy(scene.ribbons.filter(keep), (r) => `${r.condId}|${r.translucent ? 1 : 0}`)) {
      const c = cById.get(list[0].condId);
      addMesh("base", ribbonsGeometry(list, ribbonHalf), mat(c?.color || "#555555", { opacity: key.endsWith("|1") ? 0.45 : 1 }), true);
    }
    for (const [condId, list] of groupBy(scene.posts.filter(keep), (p) => p.condId)) {
      const inst = new THREE.InstancedMesh(POST_GEOMETRY, mat(cById.get(condId)?.color || "#555555"), list.length);
      const m = new THREE.Matrix4();
      list.forEach((p, i) => { m.makeScale(POST_RADIUS_FT, Math.max(p.z1 - p.z0, 1e-3), POST_RADIUS_FT).setPosition(p.pt_ft[0], p.z0, p.pt_ft[1]); inst.setMatrixAt(i, m); });
      inst.instanceMatrix.needsUpdate = true;
      inst.userData.pickIds = list.map((p) => `shape:${p.shapeId}`);
      groups.get("base").add(inst);
    }
    // walls: tile faces (grout grid per condition), laid pieces, context, membrane overlays
    const wq = scene.walls.quads.filter(keep);
    for (const [key, list] of groupBy(wq, (q) => `${q.layer}|${q.color}|${q.grid || ""}|${q.opacity ?? ""}|${q.pickId ? 1 : 0}|${q.twoSided ? 1 : 0}`)) {
      const q0 = list[0];
      if (q0.layer === "tile") {
        const gt = q0.grid ? gridFor(q0.grid) : null;
        const m = mat(q0.color, { map: gt?.texture || null });
        if (!q0.twoSided) m.side = THREE.FrontSide;
        const mesh = addMesh("tile", quadsGeometry(list, gt ? gt.period : null), m, true);
        // the back of a tiled wall is plain wall — ghosted, so from outside the room you see the
        // tile inside it and never mistake the back for tile
        if (mesh && !q0.twoSided) mesh.add(new THREE.Mesh(mesh.geometry, new THREE.MeshLambertMaterial({ color: 0xc9ccd1, side: THREE.BackSide, transparent: true, opacity: 0.22, depthWrite: false })));
      } else if (q0.layer === "context") {
        addMesh("context", quadsGeometry(list), mat(q0.color, { opacity: q0.pickId ? 0.92 : 0.22 }), !!q0.pickId);
      } else if (q0.layer === "membrane") {
        addMesh("membrane", quadsGeometry(list), mat(q0.color, { opacity: q0.opacity ?? 0.7, overlay: true }));
      }
      void key;
    }
    for (const [color, list] of groupBy(scene.walls.pieces.filter(keep), (p) => p.color)) addMesh("tile", polysGeometry(list), mat(color, { overlay: true }));
    for (const [color, list] of groupBy(scene.walls.bars.filter(keep), (b) => b.color)) addMesh("trim", barsGeometry(list), mat(color));
    const lineSets = { trim: [], membrane: [], roll: [] };
    for (const l of scene.walls.lines.filter(keep)) (l.layer === "membrane" ? lineSets.membrane : lineSets.trim).push(l);
    for (const l of scene.membranes.lines.filter(keep)) lineSets.membrane.push(l);
    for (const l of scene.rolls.lines.filter(keep)) lineSets.roll.push(l);
    for (const [layer, ls] of Object.entries(lineSets)) if (ls.length) groups.get(layer).add(new THREE.LineSegments(linesGeometry(ls), mat(null, { lines: true })));
    // roll lanes / seams and floor membrane drops
    for (const [src, layer] of [[scene.rolls.flats, "roll"], [scene.membranes.flats, "membrane"]]) {
      for (const [, list] of groupBy(src.filter(keep), (f) => `${f.color}|${f.opacity}`)) addMesh(layer, flatsGeometry(list), mat(list[0].color, { opacity: list[0].opacity ?? 0.6, overlay: true }));
    }
    // stairs: treads / risers / landings in the condition colour, stringers grey, wall sides as context, nosings as bars
    for (const [, list] of groupBy((scene.stairs?.quads || []).filter(keep), (q) => `${q.layer}|${q.color}`)) {
      const q0 = list[0];
      if (q0.layer === "context") addMesh("context", quadsGeometry(list), mat(q0.color, { opacity: 0.22 }));
      else addMesh("stair", quadsGeometry(list), mat(q0.color), true);
    }
    for (const [color, list] of groupBy((scene.stairs?.bars || []).filter(keep), (b) => b.color)) addMesh("stair", barsGeometry(list), mat(color));
    // HVAC: duct runs (swept sections at bottom-of-duct), air devices as ceiling panels, equipment as boxes
    {
      const tri = (items, fn) => {
        const pos = [], ranges = [];
        for (const it of items) { const t = fn(it); ranges.push({ shapeId: `shape:${it.shapeId}`, start: pos.length / 3, count: t.length / 3 }); pos.push(...t); }
        const g = new THREE.BufferGeometry();
        g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
        g.computeVertexNormals();
        return { geometry: g, ranges };
      };
      const hv = scene.hvac || { ducts: [], panels: [], boxes: [] };
      for (const [color, list] of groupBy(hv.ducts.filter(keep), (d) => d.color)) addMesh("hvac", tri(list, ductTriangles), mat(color), true);
      for (const [color, list] of groupBy(hv.panels.filter(keep), (q) => q.color)) addMesh("hvac", tri(list, (q) => boxTriangles(q.center_ft[0] - q.w / 2, q.center_ft[0] + q.w / 2, q.z - 0.08, q.z, q.center_ft[1] - q.d / 2, q.center_ft[1] + q.d / 2)), mat(color), true);
      for (const [color, list] of groupBy(hv.boxes.filter(keep), (b) => b.color)) addMesh("hvac", tri(list, (b) => boxTriangles(b.center_ft[0] - b.w / 2, b.center_ft[0] + b.w / 2, b.z0, b.z0 + b.h, b.center_ft[1] - b.d / 2, b.center_ft[1] + b.d / 2)), mat(color), true);
    }
    // the level above: its slab edge at the floor-to-floor, so the level reads at any opacity
    const lvl = levelFt > 0 ? levelFt : scene.stairs?.topFt || 0;
    if (lvl > 0) {
      const { wFt, hFt, cx, cw } = planPlaneOf(sheet);
      const edge = new THREE.LineSegments(new THREE.EdgesGeometry(new THREE.BoxGeometry(wFt, 0.01, hFt)), new THREE.LineBasicMaterial({ color: 0x2bb5c0 }));
      edge.position.set(cx, lvl, cw);
      edge.userData.excludeFromFit = true;
      groups.get("level").add(edge);
    }
    // every layer group joins the scene (dropped by the stairs commit b178880d: the layers were built but never added,
    // so 3D showed only the plan underlay — 2 triangles, 1 draw call)
    for (const [k, g] of groups) { g.visible = layers[k] !== false; e.scene.add(g); layerGroupsRef.current.set(k, g); }
    if (!fittedRef.current) { cameraPreset("plan", e.camera, e.controls, e.scene); fittedRef.current = true; }
    const meshMs = performance.now() - t0;
    setPerf((p) => ({ ...p, sceneMs: Math.round(built.ms), meshMs: Math.round(meshMs) }));
    if (typeof window !== "undefined") window.__spline3dBuild = { sceneMs: built.ms, meshMs, stats: scene.stats, notes: scene.notes.map((n) => n.text), seamCheck: scene.seamCheck };
  }, [scene, hidden, focus, levelFt]); // eslint-disable-line react-hooks/exhaustive-deps

  // layer toggles: visibility only
  useEffect(() => {
    for (const [k, g] of layerGroupsRef.current) g.visible = layers[k] !== false;
    if (planRef.current) planRef.current.visible = layers.plan;
    if (upperRef.current) upperRef.current.visible = layers.level !== false;
  }, [layers]);

  // camera presets
  useEffect(() => {
    const e = engineRef.current;
    if (!e || !scene) return;
    if (preset === "plan" || preset === "orbit") cameraPreset(preset, e.camera, e.controls, e.scene);
    else if (preset === "sheet") cameraPreset("sheet", e.camera, e.controls, e.scene, { wFt: sheet.widthPx * sheet.upp, hFt: sheet.heightPx * sheet.upp });
    else if (preset.startsWith("elev:")) cameraPreset("elevation", e.camera, e.controls, e.scene, scene.elevations.find((x) => x.id === preset.slice(5)));
  }, [preset, presetTick, scene, sheet.widthPx, sheet.heightPx, sheet.upp]);

  // selection highlight: the picked item's own triangles, lifted and tinted
  useEffect(() => {
    const e = engineRef.current;
    if (!e) return;
    if (highlightRef.current) { highlightRef.current.parent?.remove(highlightRef.current); disposeTree(highlightRef.current); highlightRef.current = null; }
    if (!picked) return;
    const pos = [];
    e.scene.traverse((o) => {
      if (!o.userData.ranges || !visibleChain(o)) return;
      const src = o.geometry.attributes.position;
      for (const r of o.userData.ranges) if (r.shapeId === picked) for (let i = r.start; i < r.start + r.count; i++) pos.push(src.getX(i), src.getY(i), src.getZ(i));
      if (o.userData.pickIds) o.userData.pickIds.forEach((id, i) => {
        if (id !== picked) return;
        const m = new THREE.Matrix4(); o.getMatrixAt(i, m);
        const g = POST_GEOMETRY.clone().applyMatrix4(m).toNonIndexed();
        const p = g.attributes.position; for (let k = 0; k < p.count; k++) pos.push(p.getX(k), p.getY(k), p.getZ(k));
        g.dispose();
      });
    });
    if (!pos.length) return;
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
    const mesh = new THREE.Mesh(g, new THREE.MeshBasicMaterial({ color: 0xffd400, transparent: true, opacity: 0.3, side: THREE.DoubleSide, depthWrite: false, polygonOffset: true, polygonOffsetFactor: -6, polygonOffsetUnits: -6 }));
    mesh.renderOrder = 10;
    mesh.userData.excludeFromFit = true;
    e.scene.add(mesh);
    highlightRef.current = mesh;
  }, [picked, scene, hidden, focus, layers]);

  // a canvas selection when the view opened is the first pick
  useEffect(() => { if (initialSelectedId) setPicked(`shape:${initialSelectedId}`); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (pickedShapeId) onSelectShape?.(pickedShapeId); }, [pickedShapeId]); // eslint-disable-line react-hooks/exhaustive-deps

  const isolate = (mode) => {
    if (mode === "all" || !pickedShapeId) { setFocus({ mode: "all", ids: null, label: "" }); return; }
    const room = hostRoomOf(pickedShapeId, sheetShapes);
    if (mode === "room") {
      const ids = room ? isolate3D(room, sheetShapes) : isolate3D(pickedShapeId, sheetShapes);
      const f = sheetShapes.find((s) => s.id === room);
      setFocus({ mode, ids, label: tx("room {{v1}} — {{v2}} shapes", { v1: f?.label || cById.get(f?.condition_id)?.finish_tag || room || "", v2: ids?.size || 0 }) });
    } else {
      const u = unitRoomsOf(room || pickedShapeId, sheetShapes, conditions);
      if (!u) return;
      const ids = isolateRooms(u.roomIds, sheetShapes, [pickedShapeId]);
      setFocus({ mode, ids, label: tx("unit {{key}} ({{v1}}) — {{size}} rooms, {{size2}} shapes", { key: u.key, v1: u.by === "connected" ? tx("rooms connected, same ×N") : u.by.replace("_", " "), size: u.roomIds.size, size2: ids.size }) });
    }
    fittedRef.current = false;
  };
  useEffect(() => { const e = engineRef.current; if (e && !fittedRef.current && scene) { cameraPreset(preset.startsWith("elev:") ? "plan" : preset, e.camera, e.controls, e.scene); fittedRef.current = true; } }, [focus]); // eslint-disable-line react-hooks/exhaustive-deps

  const exportPng = () => {
    const e = engineRef.current;
    if (!e) return;
    e.renderer.render(e.scene, e.camera);
    const raw = e.renderer.domElement.toDataURL("image/png");
    const img = new Image();
    img.onload = () => {
      const legendRows = [...legend.filter((c) => !hidden.has(c.id)).map((c) => [legendColor(c), c.finish_tag]), ...trimLegend.map((t) => [t.color, familyLabel(t.family)])];
      const reviewNotes = scene.notes.filter((n) => ["pending-review", "flat-count", "unmeasured-scope"].includes(n.kind));
      const perRow = Math.max(1, Math.floor(img.width / 230));
      const reviewHeight = reviewNotes.length * 20;
      const footerH = 58 + reviewHeight + Math.ceil(legendRows.length / perRow) * 20;
      const cv = document.createElement("canvas");
      cv.width = img.width; cv.height = img.height + footerH;
      const ctx = cv.getContext("2d");
      ctx.fillStyle = "#ffffff"; ctx.fillRect(0, 0, cv.width, cv.height);
      ctx.drawImage(img, 0, 0);
      ctx.fillStyle = "#0d1526"; ctx.font = "bold 14px sans-serif";
      ctx.fillText(`${projectName || ""}${projectName ? " · " : ""}${sheetLabel || sheetId} · ${scaleLabel || `${sheet.upp} ft/px`} · ${new Date().toLocaleDateString(appLocale())}${focus.ids ? ` · ${focus.label}` : ""}`, 14, img.height + 20);
      ctx.font = "12px sans-serif"; ctx.fillStyle = "#44506a";
      ctx.fillText(EXPORT_CAVEAT, 14, img.height + 38);
      reviewNotes.forEach((n, i) => ctx.fillText(n.text, 14, img.height + 56 + i * 20, img.width - 28));
      legendRows.forEach(([color, text], i) => {
        const x = 14 + (i % perRow) * 230, y = img.height + 52 + reviewHeight + Math.floor(i / perRow) * 20;
        ctx.fillStyle = color || "#888"; ctx.fillRect(x, y, 12, 12);
        ctx.fillStyle = "#0d1526"; ctx.fillText(String(text).slice(0, 32), x + 18, y + 11);
      });
      const a = document.createElement("a");
      a.href = cv.toDataURL("image/png");
      a.download = `${(sheetLabel || "sheet").replace(/[^\w.-]+/g, "_")}-3d.png`;
      a.click();
    };
    img.src = raw;
  };

  const row = { display: "flex", alignItems: "center", gap: 8, padding: "3px 0", fontSize: 12.5 };
  const btn = (on) => ({ padding: "4px 8px", fontSize: 12, cursor: "pointer", border: `1px solid ${on ? "var(--cobalt)" : "var(--ink-faint)"}`, background: on ? "var(--cobalt)" : "transparent", color: on ? "var(--paper-bright)" : "var(--ink)" });
  const st = scene?.stats;
  return (
    <div data-view3d="1" style={{ position: "fixed", inset: 0, zIndex: Z.modal, background: "var(--ink)", display: "flex" }}>
      <div ref={mountRef} style={{ flex: 1, position: "relative", overflow: "hidden" }}>
        {lost && (
          <div style={{ position: "absolute", inset: 0, display: "flex", alignItems: "center", justifyContent: "center", background: "rgba(13,21,38,.8)", color: "#fff", zIndex: 2 }}>
            {tx("The graphics context was lost (GPU reset). Close the 3D view and open it again.")}
          </div>
        )}
        {/* nothing measured on this sheet: the drawing area says what to do instead of staying blank (live test r30,
            item 17b); the canvas's empty-state look, and it never takes the pointer. The viewport clears to a near-white
            (setClearColor 0xf4f5f7) in every theme, so the words sit on a card in the theme's own paper and ink tokens:
            white-on-white read as nothing (retest I3) */}
        {scene && !built.error && !legend.length && !trimLegend.length && (
          <div className="cv-state" data-view3d-empty="" style={{ pointerEvents: "none" }}>
            <div style={{ display: "flex", flexDirection: "column", alignItems: "center", gap: "var(--sp-2)", maxWidth: 460, padding: "var(--sp-4) var(--sp-5)",
              background: "var(--paper-bright)", color: "var(--ink-muted)", border: "1px solid var(--ink-faint)", boxShadow: "var(--shadow-2)" }}>
              <b style={{ color: "var(--ink)" }}>{tx("Nothing to build in 3D yet")}</b>
              <span>{tx("Measure floors, walls or ceilings on this sheet, and they are built here.")}</span>
            </div>
          </div>
        )}
        {pickInfo && (
          <div data-pick-chip="1" style={{ position: "absolute", left: 12, top: 12, maxWidth: 420, ...S.chip, flexDirection: "column", alignItems: "flex-start", gap: 3, borderRadius: 0, padding: "8px 10px", boxShadow: "var(--shadow-2)", zIndex: 1, whiteSpace: "normal" }}>
            <strong style={{ fontSize: 12.5 }}>{pickInfo.title}</strong>
            {pickInfo.rows.map(([k, v]) => <div key={k} style={{ fontSize: 11.5 }}><span style={{ color: "var(--ink-muted)" }}>{k}:</span> {v}</div>)}
            <div style={{ fontSize: 10.5, color: "var(--ink-muted)" }}>{pickInfo.source}</div>
          </div>
        )}
      </div>
      <div style={{ width: 300, background: "var(--paper-bright)", borderLeft: "1px solid var(--ink-faint)", overflow: "auto", display: "flex", flexDirection: "column" }}>
        <div style={{ ...S.panelSection, display: "flex", alignItems: "center", justifyContent: "space-between" }}>
          <strong style={{ fontFamily: "var(--f-display)", fontSize: 14 }}>{tx("3D ·")}{" "}{sheetLabel || sheetId}</strong>
          <button onClick={onClose} className="btn-ghost" style={{ padding: "3px 8px" }} title={tx("Close (Esc)")}>×</button>
        </div>
        {built.error ? <div style={{ ...S.panelSection, color: "var(--c-danger)", fontSize: 12.5 }}>{built.error}</div> : (
          <>
            <div style={S.panelSection}>
              <div style={S.monoLabel}>{tx("View")}</div>
              <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginTop: 6 }}>
                <button style={btn(preset === "plan")} onClick={() => applyPreset("plan")}>{tx("Plan")}</button>
                <button style={btn(preset === "orbit")} onClick={() => applyPreset("orbit")}>{tx("Orbit")}</button>
                <button style={btn(preset === "sheet")} onClick={() => applyPreset("sheet")} title={tx("The whole sheet from above, title block included")}>{tx("Sheet")}</button>
                <button style={btn(false)} onClick={exportPng} title={tx("Download a PNG exhibit with the sheet, scale, date, legend and caveat")}>{tx("Export PNG")}</button>
              </div>
              {scene.elevations.length > 0 && (
                <select value={preset.startsWith("elev:") ? preset : ""} onChange={(ev) => ev.target.value && applyPreset(ev.target.value)} style={{ marginTop: 8, width: "100%", fontSize: 12 }}>
                  <option value="">{tx("Elevation — look square at a wall face…")}</option>
                  {scene.elevations.map((el) => <option key={el.id} value={`elev:${el.id}`}>{el.label}</option>)}
                </select>
              )}
              <div style={{ fontSize: 11, color: "var(--ink-muted)", marginTop: 6 }}>{tx("Click a surface to see what it is · double-click a wall face for its elevation")}</div>
            </div>
            <div style={S.panelSection}>
              <div style={S.monoLabel}>{tx("Isolate")}</div>
              <div style={{ display: "flex", gap: 6, marginTop: 6 }}>
                <button style={btn(focus.mode === "room")} disabled={!pickedShapeId} onClick={() => isolate("room")} title={tx("The picked surface's room and everything in it")}>{tx("Room")}</button>
                <button style={btn(focus.mode === "unit")} disabled={!pickedShapeId} onClick={() => isolate("unit")} title={tx("Every room of the picked surface's unit")}>{tx("Unit")}</button>
                <button style={btn(focus.mode === "all")} onClick={() => isolate("all")}>{tx("All")}</button>
              </div>
              <div style={{ fontSize: 11, color: "var(--ink-muted)", marginTop: 4 }}>{focus.ids ? focus.label : pickedShapeId ? tx("picked — isolate its room or unit") : tx("pick a surface first")}</div>
            </div>
            <div style={S.panelSection}>
              <div style={S.monoLabel}>{tx("Layers")}</div>
              {LAYERS.map(([k, label]) => (
                <label key={k} style={row}><input type="checkbox" checked={layers[k] !== false} onChange={() => setLayers((l) => ({ ...l, [k]: !(l[k] !== false) }))} />{label}</label>
              ))}
              {planSkin?.canvas ? null : <div style={{ fontSize: 11, color: "var(--ink-muted)" }}>{tx("plan underlay loading…")}</div>}
            </div>
            {(scene?.stairs?.stairIds?.size > 0 || levelSheets.length > 0) && (
              <div style={S.panelSection} data-level-above>
                <div style={S.monoLabel}>{tx("Level above")}</div>
                <label style={{ ...row, flexDirection: "column", alignItems: "stretch", gap: 3 }}>{tx("sheet")}
                  <select value={upperSheetId || ""} onChange={(ev) => onPickUpperSheet?.(ev.target.value || null)} style={{ fontSize: 11 }}>
                    <option value="">{tx("— none —")}</option>
                    {levelSheets.filter((x) => x.id !== sheetId).map((x) => <option key={x.id} value={x.id}>{x.label}</option>)}
                  </select>
                </label>
                <label style={row}>{tx("floor-to-floor (ft)")}
                  <input type="number" step="0.25" min="0" style={{ width: 64, fontSize: 11 }} value={levelFt ?? ""} placeholder={scene?.stairs?.topFt ? String(scene.stairs.topFt) : ""}
                    onChange={(ev) => setLevelFt(ev.target.value === "" ? null : Number(ev.target.value))} />
                </label>
                <label style={row}>{tx("opacity")}{" "}<input type="range" min="0.05" max="1" step="0.05" value={upperOpacity} onChange={(ev) => setUpperOpacity(Number(ev.target.value))} /></label>
                <div style={{ fontSize: 11, color: "var(--ink-muted)" }}>
                  {levelAt > 0 ? tx("at {{levelAt}}' {{v1}}", { levelAt, v1: levelFt > 0 ? tx("(typed)") : tx("(top of the stair)") }) : tx("no stair top yet — type the floor-to-floor")}
                  {upperSheetId ? (upperSkin?.canvas ? " " + tx("· stacked by page position: the stair lines should meet; if they don't, the sheets are drawn in different places") : " " + tx("· loading…")) : ""}
                </div>
              </div>
            )}
            <div style={S.panelSection}>
              <div style={S.monoLabel}>{tx("Conditions")}</div>
              {legend.map((c) => (
                <label key={c.id} style={row}>
                  <input type="checkbox" checked={!hidden.has(c.id)} onChange={() => setHidden((h) => { const n = new Set(h); if (n.has(c.id)) n.delete(c.id); else n.add(c.id); return n; })} />
                  <span style={{ width: 10, height: 10, background: legendColor(c), display: "inline-block", flexShrink: 0 }} />{c.finish_tag}
                </label>
              ))}
              {!legend.length && <div style={{ fontSize: 12, color: "var(--ink-muted)" }}>{tx("Nothing measured on this sheet.")}</div>}
            </div>
            {trimLegend.length > 0 && (
              <div style={S.panelSection}>
                <div style={S.monoLabel}>{tx("Trims on this sheet")}</div>
                {trimLegend.map((t) => (
                  <div key={t.family} style={row}><span style={{ width: 18, height: 5, background: PROFILE_COLORS[t.family] || t.color, display: "inline-block" }} />{familyLabel(t.family)} · {t.edges}{" "}{tx("edge")}{t.edges === 1 ? "" : "s"} · {Math.round(t.lf * 10) / 10} LF</div>
                ))}
              </div>
            )}
            <div style={S.panelSection}>
              <div style={S.monoLabel}>{tx("On this sheet")}</div>
              <div style={{ fontSize: 11.5, lineHeight: 1.6, fontFamily: "var(--f-mono)" }}>
                {st.floors} {" "}<Tx k={"floors<0/> · <1/> wall faces · <2/> trim edges<3/><4/> roll lanes · <5/> seams · <6/> repeat ticks<7/><8/> membrane drops · <9/> splices<10/>seams drawn <11/> LF / priced <12/> LF<13/>build <14/> + <15/> ms · <16/> fps · <17/> draws · <18/>k tris"} c={[st.ceilings ? " " + tx("· {{ceilings}} ceilings", { ceilings: st.ceilings }) : '', st.faces, st.trims, <br />, st.lanes, st.seams, st.ticks, <br />, st.membraneDrops, st.splices, <br />, st.seamLfDrawn, st.seamLfPriced, <br />, perf.sceneMs, perf.meshMs, perf.fps || 0, perf.calls, Math.round((perf.triangles || 0) / 1000)]} />
              </div>
            </div>
            {scene.notes.length > 0 && (
              <div style={S.panelSection}>
                <div style={S.monoLabel}>{tx("Notes")}</div>
                <div style={{ display: "flex", flexDirection: "column", gap: 5, marginTop: 6 }}>
                  {scene.notes.map((n, i) => <span key={`${n.kind}:${n.tag}:${i}`} style={{ ...S.chip, width: "fit-content", whiteSpace: "normal", borderRadius: 0 }}>{n.text}</span>)}
                </div>
              </div>
            )}
          </>
        )}
        <div style={{ ...S.panelSection, marginTop: "auto", fontSize: 11, color: "var(--ink-muted)", lineHeight: 1.5 }}>
          {LIMITATIONS_TEXT} <a href="/about#credits" target="_blank" rel="noopener noreferrer" style={{ color: "inherit" }}>{tx("Credits")}</a>
        </div>
      </div>
    </div>
  );
}
