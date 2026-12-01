import assert from 'node:assert/strict';
import { createProjectUpload } from '../frontend/src/lib/projectUpload.mjs';
let creates = 0, failed = true; const uploaded = [];
const first = { name: 'one.pdf' }, second = { name: 'two.pdf' };
const session = createProjectUpload({
  async createProject() { creates++; return { id: 'fictional' }; },
  async uploadDocuments(id, [file]) { assert.equal(id, 'fictional'); uploaded.push(file.name); if (file === second && failed) throw Error('Temporary failure'); },
});
let recover;
await assert.rejects(session.run({}, [first, second], null, p => { recover = p.id; }), /Temporary failure/);
assert.equal(recover, 'fictional'); failed = false;
const a = session.run({}, [first, second]), b = session.run({}, [first, second]);
assert.equal(a, b); await a;
assert.equal(creates, 1); assert.deepEqual(uploaded, ['one.pdf', 'two.pdf', 'two.pdf']);
let attempt = 0;
const creation = createProjectUpload({ async createProject() { if (++attempt === 1) throw Error('Creation failed'); return { id: 'retry' }; } });
await assert.rejects(creation.run({}, [])); assert.equal((await creation.run({}, [])).id, 'retry');
// UX audit #8: Cancel stops the upload (not a failure); the next run resumes; the words never say Retry while it runs.
{
  const { isCancelled, uploadLabel, uploadOutcome } = await import('../frontend/src/lib/projectUpload.mjs');
  const sent = [];
  let release;
  const c = createProjectUpload({
    async createProject() { return { id: 'cancel' }; },
    async uploadDocuments(id, [file], _p, _t, { signal }) {
      if (file.name === 'b.pdf' && !sent.includes('b.pdf')) {
        sent.push(file.name);
        await new Promise((resolve, reject) => { release = resolve; signal.addEventListener('abort', () => reject(Object.assign(new Error('Upload cancelled.'), { reason: 'cancelled' }))); });
      } else sent.push(file.name);
    },
  });
  const a = { name: 'a.pdf' }, b = { name: 'b.pdf' };
  const run = c.run({}, [a, b]);
  await new Promise((r) => setTimeout(r, 0));
  c.cancel();
  await assert.rejects(run, (e) => isCancelled(e));
  assert.equal(c.completedCount([a, b]), 1, 'the finished file stays done');
  await c.run({}, [a, b]);
  assert.deepEqual(sent, ['a.pdf', 'b.pdf', 'b.pdf'], 'continue resumes with the file that was stopped');
  assert.equal(uploadLabel({ fileIndex: 0, fileCount: 1, file: 'set.pdf', chunk: 5, chunks: 7 }, 1), 'Uploading plan set — part 5 of 7');
  assert.equal(uploadLabel({ fileIndex: 1, fileCount: 2, file: 'specs.pdf', chunk: 1, chunks: 1 }, 2), 'Uploading file 2 of 2 (specs.pdf)');
  const stopped = uploadOutcome({ kind: 'cancelled', name: 'Set E', done: 1, total: 2 });
  assert.equal(stopped.action, 'Continue upload'); assert.doesNotMatch(stopped.text, /retry/i);
  assert.equal(uploadOutcome({ kind: 'failed', name: 'Set E', error: 'Network error.' }).action, 'Retry upload');
  // the server's reason ends as its own sentence before "“Set E” was created"
  assert.match(uploadOutcome({ kind: 'failed', name: 'Set E', error: 'Fictional file unavailable' }).text, /^Fictional file unavailable\. “Set E” was created/);
  assert.match(uploadOutcome({ kind: 'failed', name: 'Set E', error: 'Network error.' }).text, /^Network error\. “Set E”/);
  void release;
}
// New project's two boxes: each file goes to its reader (plans → the sheet index, the spec book → the spec index)
{
  const sent = [];
  const plan = { name: 'A101.pdf', size: 10 }, book = { name: 'Project Manual.pdf', size: 20 };
  const s2 = createProjectUpload({
    async createProject() { return { id: 'two-boxes' }; },
    async uploadDocuments(id, [file], _p, type) { sent.push([file.name, type]); },
  });
  await s2.run({}, [plan, book], null, null, { roleOf: (f) => (f === book ? 'specification' : 'drawing') });
  assert.deepEqual(sent, [['A101.pdf', 'drawing'], ['Project Manual.pdf', 'specification']]);
  // without a role the server sorts the file by its pages, as before
  const sent2 = [];
  await createProjectUpload({ async createProject() { return { id: 'x' }; }, async uploadDocuments(id, [f], _p, type) { sent2.push(type); } }).run({}, [plan]);
  assert.deepEqual(sent2, [null]);
}
console.log('Project upload recovery: passed');
// sweep-04: a file the server refused (a damaged PDF) is remembered and said, not dropped as the project opens
{
  const { refusedWords } = await import('../frontend/src/lib/projectUpload.mjs');
  const bad = { name: 'bad.pdf' }, good = { name: 'good.pdf' };
  const s = createProjectUpload({
    async createProject() { return { id: 'refused' }; },
    async uploadDocuments(id, [file]) { return file === bad ? { added: 0, skipped: [{ name: 'bad.pdf', reason: 'the file is damaged or is not a PDF — re-export it.' }] } : { added: 1, skipped: [] }; },
  });
  await s.run({}, [bad, good]);
  assert.deepEqual(s.refusedFiles(), [{ name: 'bad.pdf', reason: 'the file is damaged or is not a PDF — re-export it.' }]);
  assert.equal(refusedWords(s.refusedFiles()), 'Not stored: bad.pdf — the file is damaged or is not a PDF — re-export it.');
  assert.equal(refusedWords([]), '');
  const clean = createProjectUpload({ async createProject() { return { id: 'ok' }; }, async uploadDocuments() { return { added: 1 }; } });
  await clean.run({}, [good]); assert.deepEqual(clean.refusedFiles(), []);
}
console.log('Project upload refused files: passed');
