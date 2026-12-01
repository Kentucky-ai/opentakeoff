import assert from 'node:assert/strict';
import { downloadFilename } from '../frontend/src/lib/downloadFilename.js';
assert.equal(downloadFilename("attachment; filename*=utf-8''Fictional%20Bid%20Sheet.xlsx"), 'Fictional Bid Sheet.xlsx');
assert.equal(downloadFilename("attachment; filename=plain.xlsx; filename*=UTF-8'en'%C3%89tage.xlsx"), 'Étage.xlsx');
assert.equal(downloadFilename('attachment; filename="review; final.pdf"'), 'review; final.pdf');
assert.equal(downloadFilename("attachment; filename*=utf-8''%ZZ; filename=plain.xlsx"), 'plain.xlsx');
assert.equal(downloadFilename('attachment; filename="../report.xlsx"'), 'report.xlsx');
assert.equal(downloadFilename('', 'Takeoff.xlsx'), 'Takeoff.xlsx');
console.log('RFC 5987 names, legacy names, malformed fallback and path stripping pass.');

// Every saved file's name is plain ASCII a browser and a file system keep (flooring trade check 2026-11-21: the sheet's
// "A-101 · Floor plan.dxf" saved as "download" in headless Chromium, which drops a non-ASCII download name).
const { safeFilename } = await import('../frontend/src/lib/downloadFilename.js');
assert.equal(safeFilename('A-101 · Floor plan.dxf'), 'A-101 - Floor plan.dxf');
assert.equal(safeFilename('Riverside / Phase 2: "final".pdf'), 'Riverside - Phase 2 - final.pdf');
assert.equal(safeFilename('Étage — plan d’ensemble.xlsx'), 'Etage - plan densemble.xlsx');
assert.equal(safeFilename('C:\\bids\\report?.csv'), 'C - bids - report.csv');
assert.equal(safeFilename('Takeoff 日本.xlsx'), 'Takeoff _.xlsx');
assert.equal(safeFilename('   '), 'download');
assert.equal(safeFilename('.xlsx', 'Takeoff.xlsx'), 'Takeoff.xlsx');
assert.ok(/^[\x20-\x7e]+$/.test(safeFilename('Plan · AE-102 · “Floor” ‘finish’ – rev 2/3.pdf')));
const long = safeFilename('x'.repeat(400) + '.xlsx');
assert.ok(long.length <= 180 && long.endsWith('.xlsx'));
console.log('Download names: safe ASCII, separators, quotes, accents, extension kept.');
