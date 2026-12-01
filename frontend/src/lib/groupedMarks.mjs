// Shared grammar with backend/grouped_marks.py; parity is checked on the same cases.
import grammar from './groupedMarkGrammar.json' with {type:'json'};
const key=text=>String(text||'').trim().toUpperCase().replace(/[\s-]+/g,'');
export function expandGroupedMarks(text) {
  const raw=String(text||'').trim().toUpperCase().replace(/[\u2010-\u2015\u2212]/g,'-');
  const fallback=[key(raw)].filter(Boolean);
  if(raw.length>grammar.maximum_text_length)return fallback;
  const match=new RegExp(grammar.first).exec(raw);
  if(!match)return fallback;
  const prefix=key(match[1]),first=match[2],width=first.startsWith('0')?first.length:0;
  let previous=Number(first);
  if(!Number.isSafeInteger(previous))return fallback;
  const out=[prefix+first],parts=match[3].split(new RegExp(grammar.separator));
  if(parts[0]!=='' || parts.length%2!==1)return fallback;
  for(let i=1;i<parts.length;i+=2) {
    const separator=parts[i],token=key(parts[i+1]);
    const suffix=token.startsWith(prefix)?token.slice(prefix.length):token;
    if(!/^\d+$/.test(suffix))return fallback;
    const number=Number(suffix);
    if(!Number.isSafeInteger(number))return fallback;
    const range=['THROUGH','THRU','TO'].includes(separator);
    if(range && (number<previous || number-previous>=grammar.maximum_members))return fallback;
    const start=range?previous+1:number;
    for(let n=start;n<=number;n++) {
      out.push(prefix+String(n).padStart(width,'0'));
      if(out.length>grammar.maximum_members)return fallback;
    }
    previous=number;
  }
  return [...new Set(out)];
}
