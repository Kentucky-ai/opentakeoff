#!/usr/bin/env node
// The app's read-only helpers over results it already holds: schedules found by title in the stored tables, a
// sheet's own symbol legend (legendlearn), match-line checks and takeoff comparisons. No plan is read here.
const saved={log:console.log,warn:console.warn,info:console.info};
console.log=console.warn=console.info=(...args)=>process.stderr.write(args.join(' ')+'\n');
let input='';for await(const chunk of process.stdin){input+=chunk;if(input.length>128*1024*1024)throw new Error('reading input limit');}
const job=JSON.parse(input),mode=process.argv[2];let out;
try {
 if(mode==='find-schedule') {
  const title=job.options.title?.toLowerCase(),kind=job.options.kind;
  const found=(job.graph.tables||[]).filter(table=>(!title||String(table.title?.text||table.title||'').toLowerCase().includes(title))&&(!kind||table.kind===kind));
  out={count:found.length,truncated:found.length>job.options.limit,schedules:found.slice(0,job.options.limit).map(table=>({kind:table.kind,
   title:typeof table.title==='string'?table.title:table.title?.text||null,sheet:table.sheet,
   sheet_no:table.sheet_no??job.graph.sheets?.find(sheet=>sheet.key===table.sheet)?.sheet_no??null,
   bbox:table.region,title_citation:table.title,
   rows:table.rows.length,parts:table.parts||[],confidence:null,confidence_basis:'reader_not_calibrated',
   source:table.read_from_picture?'ocr_picture':table.provenance||'indexed_text'}))};
  if(!found.length&&/^[a-z]{1,4}[ -]?\d{2,4}$/i.test(job.options.title||''))
   out.next_move='That filter resembles a sheet number, not a schedule title. Resolve it with name_sheets(q), then use sheet_id to find_schedule or query_table. For all rows request include_cells=true and small limit/offset pages.';
 } else if(mode==='legend-rows') {
  // electrical_takeoff (2026-10-18): a sheet's own symbol legend as (glyph rect, caption) rows —
  // legendlearn.ts, the reader symbol_sweep's legend mode already runs. Matching is Python-side.
  const {findLegendGlyphs,legendLearnStatus}=await import('../../frontend/src/lib/reading/candidates/legendlearn.ts');
  const spans=(job.spans||[]).map(span=>({...span,text:span.text??''}));
  const glyphs=findLegendGlyphs(job.segs||[],spans);
  out={...legendLearnStatus(job.segs||[],spans,glyphs),glyphs:glyphs.map(g=>({caption:g.caption,kind:g.kind,
   seedable:g.seedable,seed_warning:g.seed_warning||null,rect:g.rect,caption_bbox:g.caption_bbox,
   segments:g.segments,aligned_rows:g.aligned_rows,heading:g.heading}))};
 } else if(mode==='seam-check') {
  // stitch_sheets / align_stitch (backend/stitch_tools.py): the canvas's own match-line check, one code path
  const {checkSeamLinework}=await import('../../frontend/src/lib/stitches.js');
  out=checkSeamLinework(job.members,job.dims,job.segs,job.upp||0,job.options||undefined);
 } else if(mode==='compare-takeoffs') {
  const {compareTakeoffs}=await import('../../frontend/src/lib/reading/compareTakeoffs.mjs');out=compareTakeoffs(job.before,job.after,job.options);
 } else throw new Error('unknown reading operation');
} finally {Object.assign(console,saved);}
if(job.coverage&&!out.coverage)out.coverage=job.coverage;
if(out.truncated&&out.coverage){out.coverage={...out.coverage,complete:false,not_searched:[...out.coverage.not_searched,{reason:'result_limit'}]};}
const serialized=JSON.stringify(out);
if(Buffer.byteLength(serialized)>16*1024*1024)throw new Error('reading output limit');
process.stdout.write(serialized);
