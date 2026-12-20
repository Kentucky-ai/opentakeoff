// After Yes (or No) on a schedule's "Add N to conditions?" pill, the next schedule with something to add is the one in
// hand, and the Schedules list stays where it is: it used to scroll the next pill up under the resting pointer (retest
// 2026-12-16), and the settle guard (lib/settleGuard.js) only ignored the stray click that followed.
import assert from 'node:assert/strict';
import fs from 'node:fs';

const src = fs.readFileSync(new URL('../frontend/src/components/PlanSchedules.jsx', import.meta.url), 'utf8');
const offer = src.slice(src.indexOf('const offerFor = (table) =>'), src.indexOf('const groups = useMemo'));
assert.ok(offer.length > 0, 'offerFor is there');
const next = offer.slice(offer.indexOf('const next = () =>'), offer.indexOf('return { ...o'));
assert.ok(/setCurrent\(t\.index\)/.test(next), 'the next schedule is put in hand');
assert.ok(!/scrollIntoView/.test(next), 'and nothing scrolls it into view');
assert.ok(/anchored\.current = t\.index !== current/.test(next), 'the scroll-to-current effect is told to keep still');
const effect = src.slice(src.indexOf('if (anchored.current) {'), src.indexOf('}, [current, closed]);'));
assert.ok(/anchored\.current = false; return;/.test(effect) && /scrollIntoView\(\{ block: 'nearest' \}\)/.test(effect),
  'the effect skips that one change and scrolls a picked schedule into view as before');
assert.ok(/onYes=\{offer\.yes\}/.test(src), 'the pill still answers through offerFor');
console.log('schedules next pill anchored: ok');
