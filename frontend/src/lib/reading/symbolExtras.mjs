// Clean legend/inline readers add evidence to premium's existing symbol matcher.
import {findGlyphNear,findLegendGlyphs,legendLearnStatus} from './candidates/legendlearn.ts';
import {fingerprintInlineMotif,sweepInlineMotif} from './candidates/inlinemotif.ts';

export function isolatedSeed(segs,point,mode) {
  return mode==='on'?findGlyphNear(segs,point,{maxGlyphDimPx:80,maxSnapPx:8}):null;
}

export function learnLegend(segs,spans) {
  const normalized=(spans||[]).map(span=>({...span,text:span.text??span.str??''}));
  const glyphs=findLegendGlyphs(segs,normalized);
  return {...legendLearnStatus(segs,normalized,glyphs),glyphs,
    source:'job_legend',counted:false};
}

export function inlineQuestions(source,target,rect,{sourceScale=null,targetScale=null,excludeCenter}={}) {
  const seed=fingerprintInlineMotif(source.segs,source.meta||new Uint8Array(source.segs.length/4),rect,sourceScale);
  if (!seed) return [];
  if (source!==target&&!(sourceScale>0&&targetScale>0)) return []; // scale correspondence is required across sheets
  const result=sweepInlineMotif(seed,target.segs,target.meta||new Uint8Array(target.segs.length/4),targetScale,
    {excludeCenter,excludeR:Math.hypot(seed.widthPx,seed.heightPx)/2});
  return [...result.matches,...result.withheld].map(match=>({at:match.at,rect:match.rect,
    score:match.size_score,reason:match.reason||'inline_motif_requires_correspondence_review',
    source:'inline_motif',state:'open',counted:false}));
}
