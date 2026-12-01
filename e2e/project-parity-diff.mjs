// Compare two project-parity.mjs outputs: every tab, seat and suite state must have identical controls, text, API calls
// and console errors. Freeze seals and activity-feed clock times are volatile and are masked.   node e2e/project-parity-diff.mjs <dirA> <dirB>
import fs from 'node:fs';
const [A,B]=process.argv.slice(2);
const load=(d)=>JSON.parse(fs.readFileSync(`${d}/fp.json`,'utf8').replace(/hash [0-9a-f]{12}/g,'hash <seal>').replace(/\d{1,2}\/\d{1,2}\/\d{4}, \d{1,2}:\d\d:\d\d [AP]M/g,'<time>'));
const a=load(A), b=load(B); let bad=0, checked=0;
for (const k of Object.keys(a).sort()) {
  checked++;
  if (!(k in b)) { console.log('MISSING in B:',k); bad++; continue; }
  if (JSON.stringify(a[k])===JSON.stringify(b[k])) continue;
  bad++; console.log('DIFF',k);
  const ca=a[k].controls||[], cb=b[k].controls||[];
  if (Array.isArray(a[k])) console.log('  A-only',a[k].filter(x=>!b[k].includes(x)),'B-only',b[k].filter(x=>!a[k].includes(x)));
  else { console.log('  controls A-only',ca.filter(x=>!cb.includes(x)).slice(0,5),'B-only',cb.filter(x=>!ca.includes(x)).slice(0,5)); if (a[k].text!==b[k].text) console.log('  text differs'); }
}
for (const k of Object.keys(b)) if (!(k in a)) { console.log('MISSING in A:',k); bad++; }
console.log(`${checked} fingerprints compared, ${bad} differences`);
process.exit(bad?1:0);
