import assert from 'node:assert/strict';
import { api } from '../frontend/src/api.js';
// Exercise the real client with only its network boundary replaced.
const originalTimeout = globalThis.setTimeout;
globalThis.setTimeout = (fn, ms, ...args) => originalTimeout(fn, ms === 1000 || ms === 2000 ? 0 : ms, ...args);
const calls = []; let mode = 'fail-middle';
globalThis.XMLHttpRequest = class {
  upload = {};
  open(method, url) { this.url = url; }
  setRequestHeader() {}
  send(form) {
    const index = Number(form.get('index')), total = Number(form.get('total'));
    calls.push({ index, uid: form.get('upload_id'), url: this.url, documentType: form.get('document_type') });
    queueMicrotask(() => {
      if (mode === 'fail-middle' && index === 1) return this.onerror();
      this.status = mode === 'quota' ? 402 : 200;
      this.responseText = JSON.stringify(mode === 'quota' ? { detail: { message: "Fictional workspace storage limit reached." } } : mode === 'unconfirmed' ? { received: total } : index + 1 === total ? { done: true, added: 1 } : { received: index + 1 });
      this.onload();
    });
  }
};
const file = new File([new Uint8Array(9 * 1024 * 1024)], 'fictional.pdf');
await assert.rejects(api.uploadDocuments('one', [file]), /Network error/);
assert.deepEqual(calls.map(c => c.index), [0, 1, 1, 1]);
mode = 'ok'; const progress = [];
assert.equal((await api.uploadDocuments('one', [file], p => progress.push(p))).done, true);
assert.deepEqual(calls.map(c => c.index), [0, 1, 1, 1, 1, 2]);
assert.equal(new Set(calls.map(c => c.uid)).size, 1);
assert.equal(progress.at(-1).pct, 100);
await api.uploadDocuments('two', [file]);
assert.notEqual(calls.at(-1).uid, calls[0].uid);
mode = 'unconfirmed'; const small = new File(['fictional'], 'small.pdf');
await assert.rejects(api.uploadDocuments('one', [small]), /not confirmed/);
const uid = calls.at(-1).uid; mode = 'ok';
await api.uploadDocuments('one', [small]); assert.equal(calls.at(-1).uid, uid);
mode = 'quota';
await assert.rejects(api.uploadDocuments('one', [small]), /Fictional workspace storage limit reached/);
mode='ok';const typedStart=calls.length;
await api.uploadDocuments('typed',[file],undefined,'specification');
assert(calls.slice(typedStart).every(c=>c.documentType==='specification'));
mode='fail-middle';await assert.rejects(api.uploadDocuments('typed-retry',[file],undefined,'specification'));
const specUid=calls.at(-1).uid;mode='ok';
await api.uploadDocuments('typed-retry',[file],undefined,'drawing');
assert.notEqual(calls.at(-1).uid,specUid);
assert.equal(calls.at(-1).documentType,'drawing');
globalThis.setTimeout = originalTimeout;
console.log('Chunk resume, project isolation and confirmed completion: passed');
