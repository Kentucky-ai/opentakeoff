import assert from 'node:assert/strict';
import { CULL_MARGIN, cullWindow, visibleRect, rectInside, shapeBox, cullShapes, CULL_MIN_SHAPES } from '../frontend/src/lib/viewportCull.js';

// the window is the viewport in stage coordinates plus 35% of a viewport each side
const tf = { x: -100, y: -50, scale: 2 };
assert.deepEqual(visibleRect(tf, 800, 600), [50, 25, 450, 325]);
assert.deepEqual(cullWindow(tf, 800, 600, 0.5), [-150, -125, 650, 475]);
assert.deepEqual(cullWindow(tf, 800, 600), cullWindow(tf, 800, 600, CULL_MARGIN));
assert.equal(cullWindow({ x: 0, y: 0, scale: 0 }, 800, 600), null);
assert.equal(cullWindow(tf, 0, 600), null);
assert.ok(rectInside(visibleRect(tf, 800, 600), cullWindow(tf, 800, 600)));
assert.ok(!rectInside([-300, 0, 10, 10], cullWindow(tf, 800, 600)));

// a shape's box: normalised verts x image size + the panel offset; a shape with no usable verts has none
assert.deepEqual(shapeBox({ verts_norm: [[0.1, 0.2], [0.3, 0.4]] }, 1000, 500, 20), [120, 100, 320, 200]);
assert.equal(shapeBox({ verts_norm: [] }, 1000, 500), null);
assert.equal(shapeBox({ verts_norm: [[NaN, 0]] }, 1000, 500), null);
assert.equal(shapeBox({}, 1000, 500), null);

// culling: small projects are never culled; big ones keep what meets the window, the "always" ones, and box-less ones
const make = (i, x, y) => ({ id: typeof i === 'number' ? `s${i}` : i, verts_norm: [[x, y], [x + 0.01, y + 0.01]] });
const few = Array.from({ length: 10 }, (_, i) => make(i, 0.9, 0.9));
assert.equal(cullShapes(few, [0, 0, 10, 10], 1000, 1000, 0), few);
const many = Array.from({ length: CULL_MIN_SHAPES }, (_, i) => make(i, 0.9, 0.9));   // all far right/bottom
many.push(make('near', 0.05, 0.05), { id: 'boxless' }, make('picked', 0.95, 0.95));
const win = [0, 0, 200, 200];                                                          // top-left 200 px
const kept = cullShapes(many, win, 1000, 1000, 0, (s) => s.id === 'picked').map((s) => s.id);
assert.deepEqual(kept.sort(), ['boxless', 'near', 'picked']);
// a stroke straddling the window edge is kept by the pad
const edge = [make('edge', 0.2, 0.05), ...many.slice(0, CULL_MIN_SHAPES)];
assert.ok(cullShapes(edge, [0, 0, 195, 200], 1000, 1000, 0, null, 6).some((s) => s.id === 'edge'));
assert.ok(!cullShapes(edge, [0, 0, 195, 200], 1000, 1000, 0, null, 0).some((s) => s.id === 'edge'));
// stitched panel: the panel's x offset moves the box
assert.ok(cullShapes([...many.slice(0, CULL_MIN_SHAPES), make('p2', 0.05, 0.05)], [1000, 0, 1200, 200], 1000, 1000, 1000).some((s) => s.id === 'p2'));
console.log('test_viewport_cull: passed');
