// A labor $/unit sheet named by task links to materials by unit; several candidates are a one-click choice
// (trade check 2026-11-21: "Paint walls 2 coats" never priced with "Interior latex eggshell").
import { readFileSync } from 'node:fs';
import { laborChoices, laborTwin, listAssembly, listChoices } from '../frontend/src/lib/assemblies.js';
import { importPicks } from '../frontend/src/lib/conditionLibrary.js';
let failed = 0;
const assert = (ok, msg) => { if (!ok) { failed++; console.error('FAIL', msg); } };
const items = [
  { id: 'egg', name: 'Fictional interior latex eggshell', unit: 'SF', unit_cost: 0.28, category: 'material' },
  { id: 'epx', name: 'Fictional waterborne epoxy', unit: 'SF', unit_cost: 0.85, category: 'material' },
  { id: 'dfp', name: 'Fictional door and frame enamel', unit: 'EA', unit_cost: 6, category: 'material' },
  { id: 'rf', code: 'RF-1', name: 'Fictional shingles', unit: 'SQ', unit_cost: 90, category: 'material' },
  { id: 'lw', name: 'Paint walls 2 coats', unit: 'sf', unit_cost: 0.55, category: 'labor' },
  { id: 'le', name: 'Epoxy walls 2 coats', unit: 'SF', unit_cost: 0.95, category: 'labor' },
  { id: 'ld', name: 'Paint door and frame', unit: 'EA', unit_cost: 48, category: 'labor' },
  { id: 'rfl', code: 'RF-1-L', name: 'Shingle install', unit: 'SQ', unit_cost: 60, category: 'labor' },
];
const by = (id) => items.find((x) => x.id === id);
// the one EA labor item is offered, never attached by itself: a twin is linked explicitly (time-to-value 2026-12-15)
assert(laborTwin(by('dfp'), items) === null, 'the only EA labor item is not the twin of an EA material');
assert(laborChoices(by('dfp'), items).map((x) => x.id).join() === 'ld', 'it is offered');
assert(laborTwin(by('egg'), items) === null, 'two SF labor items: no guess');
assert(laborChoices(by('egg'), items).map((x) => x.id).join() === 'lw,le', 'both SF labor items are offered');
assert(laborChoices(by('epx'), items).map((x) => x.id).join() === 'le,lw', 'the one sharing a word comes first');
assert(laborTwin(by('rf'), items)?.id === 'rfl', 'a "<code>-L" labor item is the twin (as the backend says)');
const pick = listAssembly(by('egg'), items, { measure_kind: 'area' }, { laborId: 'lw' });
assert(pick.components.map((c) => `${c.role}:${c.cost_item_ref}`).join() === 'finish:egg,labor:lw', 'the picked labor prices with it');
assert(listAssembly(by('dfp'), items, { measure_kind: 'count' }, { laborId: '' }).components.length === 1, '"No labor" is no labor');
assert(listAssembly(by('dfp'), items, { measure_kind: 'count' }).components.length === 1, 'no pick: labor linked only by unit stays an offer');
assert(listAssembly(by('rf'), items, { measure_kind: 'area' }).components.length === 2, 'no pick: its own twin rides along');
assert(listChoices(items).some((x) => x.id === 'ld'), 'a labor item linked only by unit can still be priced on its own');
assert(!listChoices(items).some((x) => x.id === 'rfl'), 'an exact twin is carried by its material');
assert(importPicks([{ item_id: 'egg', trade: 'painting', measure_kind: 'area' }], { checked: new Set(['egg']), rowLabor: { egg: 'lw' } })[0].labor_item_id === 'lw', 'the dialog sends the pick');
const picker = readFileSync(new URL('../frontend/src/components/ConditionAssemblyPicker.jsx', import.meta.url), 'utf8');
assert(/data-labor-choice/.test(picker) && /setLaborPick\(x\.id\)/.test(picker), 'the canvas picker offers the labor in one click');
const lib = readFileSync(new URL('../frontend/src/components/ConditionLibraryPanel.jsx', import.meta.url), 'utf8');
assert(/aria-label=\{tx\("Price with material"\)\}/.test(lib) && /aria-label=\{tx\("Price with labor"\)\}/.test(lib), 'the Library condition editor prices with a material and its labor');
const dlg = readFileSync(new URL('../frontend/src/components/MakeConditionsDialog.jsx', import.meta.url), 'utf8');
assert(/s\.labor_choices\.map/.test(dlg), 'Make conditions offers the labor choices');
if (failed) process.exit(1);
console.log('labor link: ok');
