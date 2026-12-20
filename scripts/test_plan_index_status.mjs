import assert from 'node:assert/strict';
import {planIndexStatus, etaSeconds, etaText, unreadGroups, quietInBar, readStatusTitle, elapsedText, stalledMinutes, STALL_S} from '../frontend/src/lib/planIndexStatus.js';

const reading = {state:'indexing',pages_total:40,pages_total_known:true,pages_read:12,pages_indexed:0,
  progress:{stage:'pages',file:'new.pdf',done:12,total:40},files:[]};
assert.equal(planIndexStatus(reading).pct,30);
assert.match(planIndexStatus(reading).message,/12 of 40 pages read.*new.pdf/);
assert.equal(planIndexStatus(reading).ready,false);
const schedules = planIndexStatus({...reading,pages_read:40,progress:{stage:'schedules'}});
assert.equal(schedules.determinate,false);
assert.equal(schedules.ready,false,'all text read does not mean schedules ready');
assert.equal(schedules.stage,'schedules');
assert.equal(schedules.stageLabel,'Finding schedules');
const tables = planIndexStatus({...reading,progress:{stage:'tables',file:'new.pdf',done:3,total:6}});
assert.equal(tables.pct,50);
// files still queued behind the running pass are named, never left out of what the count means (live 2026-11-05)
assert.match(planIndexStatus({...reading,files_queued:2}).message,/12 of 40 pages read.*2 files still queued\./);
assert.doesNotMatch(planIndexStatus(reading).message,/queued/);
const unknown = planIndexStatus({...reading,pages_total_known:false});
assert.equal(unknown.pct,null,'unknown PDF counts cannot produce a percentage');
const ready = {...reading,state:'ready',pages_read:40,pages_indexed:40,progress:null,graph:{tables:2}};
assert.equal(planIndexStatus(ready).ready,true);
// RED only when drawing text is actually missing: an unreadable file or a page with no searchable text.
for (const partial of [{files:[{name:'bad.pdf',error:'unreadable'}]}, {scanned_pages:['new.pdf#2']}]) {
  const status=planIndexStatus({...ready,...partial});
  assert.equal(status.ready,false);
  assert.equal(status.warning,true);
}
// A helper engine failing on a page whose text was read is a quiet note naming the sheet, never red
// (walkthrough #12: Office was shown red though every page had text; only the table/ink helpers failed).
for (const partial of [{unread_pages:[{sheet_id:'new.pdf#2',failures:[{engine:'vectorgrid',status:'failed'}]}]},
  {graph_degraded:true}, {files:[{name:'new.pdf',reading_degraded:true}]}]) {
  const status=planIndexStatus({...ready,...partial});
  assert.equal(status.ready,true,JSON.stringify(partial));
  assert.equal(status.warning,false);
  assert.ok(status.note);
  assert.equal(status.title,'Your drawings are ready');
}
const helperNote=planIndexStatus({...ready,unread_pages:[{sheet_id:'new.pdf#3',failures:[{engine:'ink',status:'failed'},{engine:'vectorgrid',status:'failed'}]}]},
  (k)=>k==='new.pdf#3'?'G-101':null).note;
assert.equal(helperNote,'Hand-drawn marks and tables could not be read on G-101. Their text is complete.');
assert.doesNotMatch(helperNote,/helper|SHX/i,'no reader jargon reaches the estimator');
const scannedHelper=planIndexStatus({...ready,scanned_pages:['new.pdf#2'],unread_pages:[{sheet_id:'new.pdf#2',failures:[{engine:'ocr',status:'failed'}]}]});
assert.equal(scannedHelper.warning,true);
assert.equal(scannedHelper.note,null,'a scanned page is the red case, not repeated as a helper note');
assert.equal(planIndexStatus({...ready,graph:{tables:0}}).noSchedules,true);
assert.equal(planIndexStatus({...ready,state:'reconnecting'}).ready,false);
assert.equal(planIndexStatus({...ready,state:'error'}).ready,false);
// a set over the company's monthly spending limit says so in Kentucky AI's words (app e2e 2026-11-25: "Re-read the pages
// below", and a re-read was refused the same way)
{ const said = 'This would go over your monthly limit of $10.00. Raise the limit on the Billing page to go ahead. Then use Index again.';
  const over = planIndexStatus({...ready,state:'error',error:said,indexer:{state:'error',code:'spend_limit',message:'This would go over'}});
  assert.ok(over.message.startsWith(said) && !/Re-read/.test(over.message), over.message);
  assert.match(planIndexStatus({...ready,state:'error',error:'x',indexer:{state:'error',message:'HTTP 400'}}).message,/Re-read the pages below/); }
assert.equal(planIndexStatus({...ready,state:'unavailable'}).ready,false);
// UX audit #47: one stable overall percentage across stages (65 pages, then 48 schedule sheets) that never goes back.
const pagesDone = planIndexStatus({...reading,pages_read:40,progress:{stage:'pages',done:40,total:40}});
const tablesStart = planIndexStatus({...reading,pages_read:40,progress:{stage:'tables',done:0,total:48}});
const tablesEnd = planIndexStatus({...reading,pages_read:40,progress:{stage:'tables',done:48,total:48}});
const record = planIndexStatus({...reading,pages_read:40,progress:{stage:'record'}});
assert.ok(planIndexStatus(reading).overall < pagesDone.overall && pagesDone.overall <= tablesStart.overall
  && tablesStart.overall < tablesEnd.overall && tablesEnd.overall <= record.overall && record.overall < 100);
assert.deepEqual(tablesStart.stages.map(s=>s.state),['done','now','todo','todo']);
assert.equal(planIndexStatus(ready).overall,100);
assert.doesNotMatch(record.message+record.title,/Linking everything together/);
// ETA only from a real observed rate
assert.equal(etaSeconds([{at:0,overall:10},{at:5000,overall:12}]),null,'too early to say');
assert.equal(etaSeconds([{at:0,overall:10},{at:30000,overall:40}]),60);
assert.equal(etaText(60),'about a minute left');
assert.equal(etaText(30),'less than a minute left');
assert.equal(etaText(null),'');
// fix round F3: progress honesty. A stage whose count is complete is finishing (no frozen "48 of 48 · less than a
// minute left"); every count says what it counts; the time left only ever counts down, and goes away when it runs out.
const {steadyEta, progressWords} = await import('../frontend/src/lib/planIndexStatus.js');
assert.equal(tablesEnd.finishing,true);
assert.equal(tablesEnd.determinate,false,'a complete count is not shown as a moving count');
assert.equal(progressWords(tablesEnd),'Finding schedules · finishing');
assert.match(tablesEnd.message,/building the schedules found/);
assert.equal(pagesDone.finishing,true);
assert.equal(tablesStart.finishing,false);
assert.equal(progressWords(planIndexStatus(reading)),'Reading sheets · 12 of 40 pages read');
assert.equal(progressWords(planIndexStatus({...reading,progress:{stage:'tables',done:12,total:48}})),'Finding schedules · 12 of 48 sheets checked');
assert.equal(progressWords(record),'Cross-referencing sheets and schedules');
assert.equal(progressWords(planIndexStatus(ready)),'');
assert.equal(planIndexStatus(reading).stageNo,1); assert.equal(record.stageNo,4); assert.equal(record.stageCount,4);
// the ETA: a later estimate never replaces a sooner one; it keeps counting down; once it runs out, nothing is shown
let shownEta = steadyEta(null, 120, 0);
assert.equal(shownEta.sec,120);
assert.equal(steadyEta(shownEta, 100, 10000).sec,100,'sooner: shown');
const later = steadyEta(shownEta, 300, 30000);
assert.equal(later.sec,90,'later: the shown one keeps counting down (120 s − 30 s)');
assert.equal(steadyEta(shownEta, null, 60000).sec,60,'no new estimate: still counting down');
assert.equal(steadyEta(shownEta, null, 130000),null,'ran out while still working: no time shown');
assert.equal(steadyEta(shownEta, 400, 130000),null,'and no later guess replaces it');
assert.equal(steadyEta(null, null, 0),null);
// UX audit #9: what could not be read, per file, with the sheet to open
const groups = unreadGroups({...ready,files:[{name:'bad.pdf',sha256:'aa',error:'cannot open'},{name:'new.pdf',sha256:'bb'}],
  scanned_pages:['new.pdf#2'],unread_pages:[{sheet_id:'new.pdf#3',failures:[{engine:'vectorgrid'}]}]},(k)=>k==='new.pdf#2'?'A-102':null);
assert.equal(groups.length,2);
assert.equal(groups[0].file,'bad.pdf'); assert.equal(groups[0].whole,true); assert.equal(groups[0].sha256,'aa');
assert.deepEqual(groups[1].pages.map(p=>[p.sheet_id,p.label]),[['new.pdf#2','A-102'],['new.pdf#3','p.3']]);
assert.match(groups[1].pages[1].why,/tables could not be read/);
assert.deepEqual(unreadGroups(ready),[]);
// UX audit #47: the end of a pass this tab watched is announced once, in plain words; a project opened after it is not.
const {completionNotice} = await import('../frontend/src/lib/planIndexNotify.js');
assert.equal(completionNotice(planIndexStatus(ready),{projectName:'Set E',wasBusy:false}),null);
assert.deepEqual(completionNotice(planIndexStatus(ready),{projectName:'Set E',wasBusy:true}),
  {tone:'positive',text:'Set E: drawings ready · 40 pages read · 2 schedules.'});
assert.equal(completionNotice(planIndexStatus({...ready,scanned_pages:['new.pdf#2']}),{wasBusy:true}).tone,'warn');
assert.equal(completionNotice(planIndexStatus(reading),{wasBusy:true}),null,'nothing while it still runs');
const {pushLocalNotice,localNotices,readLocalNotice} = await import('../frontend/src/lib/localNotices.js');
const nid = pushLocalNotice({key:'p1',title:'Drawings ready',href:'/projects/p1'});
pushLocalNotice({key:'p1',title:'Drawings ready again',href:'/projects/p1'});
assert.equal(localNotices().length,1,'the same key replaces, never stacks');
readLocalNotice(nid);
assert.ok(localNotices()[0].read_at);
{ // the canvas status bar is quiet only for a read, healthy set; "no schedules found" stays (dismissing the card must
  // not leave nothing saying it)
  const done = {state:'ready',pages_total:4,pages_total_known:true,pages_read:4,pages_indexed:4,files:[],graph:{tables:2}};
  assert.equal(quietInBar(planIndexStatus(done),done),true,'ready with schedules: quiet');
  const none = {...done,graph:{tables:0}};
  assert.equal(planIndexStatus(none).title,'Drawings read · no schedules found');
  assert.equal(quietInBar(planIndexStatus(none),none),false,'no schedules found stays in the bar');
  assert.equal(quietInBar(planIndexStatus(reading),reading),false,'busy stays');
  assert.equal(quietInBar(planIndexStatus({...done,state:'unavailable'}),{state:'unavailable'}),false,'unavailable stays');
}
{
  // a spec-book-only project has no drawings to read: no "Queued: the sheet index starts…" that never ends
  const empty={state:'empty',files:[]};
  assert.match(readStatusTitle({docs:1,index:empty,idx:planIndexStatus(empty)}),/No drawings to read/);
  assert.match(readStatusTitle({docs:1,index:null,idx:null}),/^Queued: the sheet index starts/,'before the first answer it still says queued');
  assert.equal(readStatusTitle({docs:1,index:null,idx:null,read:2,pages:5}),'Queued · 2 of 5 pages received');
  assert.equal(readStatusTitle({docs:0,index:empty,idx:null}),'No documents yet');
}
{
  // the hosted Plan Indexer's own stages while it reads the set (platform e2e 2026-11-24: "0 of 39 pages read" for the
  // whole half hour; status bar 2026-12-03: "3 of 18 Plan Indexer steps · about 27 minutes left" on a two-minute set):
  // the stage in words and a bar weighted across the stages; no inner count, no page count, no guessed time left
  const job={state:'indexing',pages_total:39,pages_total_known:true,pages_read:0,files:[],progress:{stage:'indexer',done:3,total:18,step:'drawings'}};
  const st=planIndexStatus(job);
  assert.equal(st.stageLabel,'Reading sheets'); assert.equal(st.indexer,true);
  assert.match(st.message,/Plan Indexer: reading sheets/);
  assert.doesNotMatch(st.message,/pages read|step|of 18/);
  assert.equal(st.determinate,false,'no count shown'); assert.equal(st.pct,null);
  assert.equal(progressWords(st),'Reading sheets');
  assert.ok(st.overall>8 && st.overall<60,'the bar moves with the reading stage');
  assert.equal(st.stoppable,true,'still stoppable');
  const scales=planIndexStatus({...job,progress:{stage:'indexer',step:'scale_reads'}});
  assert.equal(scales.stageLabel,'Reading scales'); assert.ok(scales.overall>=60,'a later stage is further along');
  const waiting=planIndexStatus({...job,progress:{stage:'indexer',done:0,total:0}});
  assert.match(waiting.message,/with the Plan Indexer/); assert.equal(waiting.determinate,false);
  assert.doesNotMatch(waiting.message,/0 of 39/);
  const inner=planIndexStatus({...job,progress:{stage:'indexer',done:18,total:18,step:'drawings'}});
  assert.equal(inner.finishing,false,'an inner count reaching its total is not the end');
  const fin=planIndexStatus({...job,progress:{stage:'indexer',step:'export'}});
  assert.equal(fin.finishing,true); assert.match(fin.message,/storing its answer/);
  assert.equal(elapsedText(65),'1:05'); assert.equal(elapsedText(0),'0:00'); assert.equal(elapsedText(null),'');
}
{ // the Plan Indexer added but no card on file (launch fixes 2026-12-02): the locked card with its code, calm words, never a warning
  const card = planIndexStatus({state:'locked',pages_total:17,sheets:[{sheet_id:'a.pdf'}],files:[],
    locked:{code:'card_required',feature:'plan_indexer',quote:{pages:17,usd:'2.00'}}});
  assert.equal(card.locked.code,'card_required'); assert.equal(card.warning,false); assert.equal(card.busy,false);
  assert.match(card.title,/add a card/i); assert.match(card.message,/read free/);
  assert.doesNotMatch(`${card.title} ${card.message}`,/could not|failed|error/i);
}
{ // the Plan Indexer handed back the sheets (its early result) and is still building its search index: ready, and said
  const base = {state:'ready',pages_total:11,pages_total_known:true,pages_read:11,pages_indexed:11,files:[],graph:{tables:4}};
  const early = planIndexStatus({...base,search:'indexing'});
  assert.equal(early.ready,true); assert.equal(early.busy,false); assert.equal(early.searching,true);
  assert.equal(early.title,'Your drawings are ready'); assert.match(early.message,/11 pages read · 4 schedules\. Search is still finishing\./);
  const done = planIndexStatus(base);
  assert.equal(done.searching,false); assert.doesNotMatch(done.message,/Search/);
}
// a Plan Indexer job that stops reporting progress is said as stalled (live test 2026-12-14: "55% · Waiting" all session)
{
  const now = Date.now() / 1000;
  const run = { state: 'indexing', pages_total: 10, files: [], progress: { stage: 'indexer', step: 'drawings', done: 9, total: 10 } };
  assert.equal(stalledMinutes({ ...run, progress_at: now - 60 }, now), 0, 'moving: not stalled');
  assert.equal(stalledMinutes({ ...run, progress_at: now - STALL_S - 120 }, now), 12);
  assert.equal(stalledMinutes({ ...run, state: 'ready', progress_at: now - 9999 }, now), 0);
  const st = planIndexStatus({ ...run, progress_at: now - 3600 });
  assert.equal(st.stalled, true); assert.match(st.message, /hasn't reported progress for 60 minutes/); assert.equal(st.stoppable, true);
  assert.equal(planIndexStatus({ ...run, progress_at: now - 30 }).stalled, false);
}
console.log('Plan index presentation: page, table, readiness, unknown-total and failure checks passed');
