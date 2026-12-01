// The index chip's room count is room TAGS read on every sheet (C104 on 9 sheets counts 9), so it says "room tags":
// "1029 rooms" on a 32-sheet set read as 1029 rooms (trade check 2026-11-21).
import { readFileSync } from 'node:fs';
const src = readFileSync(new URL('../frontend/src/components/PlanIndexChip.jsx', import.meta.url), 'utf8');
if (!/\{\{rooms\}\} room tags/.test(src) || /\{\{rooms\}\} rooms,/.test(src)) { console.error('FAIL: the chip still counts "rooms"'); process.exit(1); }
console.log('plan index chip label: ok');
