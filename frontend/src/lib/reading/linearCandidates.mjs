// Premium keeps its accepted trace; the clean walker supplies a separate proposal.
import {traceLine} from '../linetrace/lineTrace.js';
import {buildSegmentIndex,nearestSegment,hitTolerancePx} from './candidates/linear/index.ts';
import {walkBothDirections,walkTracePicks} from './candidates/linear/walk.ts';
import {gapLabelTest} from './candidates/linear/gapLabels.ts';
import {likeSeedAt,likeSeedIndex,lighterRetry,pickExemplarSeed} from './candidates/linear/exemplar.ts';
import {bandMaxPxAt} from './candidates/linear/band.ts';
import {SEG_CLIP} from '../oneclick.js';

export function traceLineProposal(index,point,options={}) {
  const original=traceLine(index,point,options);
  if(original.blockedInk)return original;
  if (!['on','shadow'].includes(options.mode)) return original;
  try {
    // Reuse premium's excluded-stroke decision: background ink cannot re-enter here.
    const candidate=new Uint8Array(index.segs.length/4);
    for (const segment of index.candidateToSeg || []) candidate[segment]=1;
    const hasPicks=!!(options.through?.length || options.until?.length);
    if (hasPicks && [options.through||[],options.until||[]].some(list=>
      !Array.isArray(list) || list.length>32 || list.some(p=>
        !Array.isArray(p)||p.length!==2||!p.every(Number.isFinite)))) {
      return {...original,reading:{engine:'clean_linear',status:'declined',reason:'invalid_picks'}};
    }
    let advanced=buildSegmentIndex(index.segs,index.meta,{candidate});
    const reach=hitTolerancePx(options.zoom||1,0);
    let seed=options.exemplar===true ? pickExemplarSeed(advanced,point[0],point[1],reach)
      : nearestSegment(advanced,point[0],point[1],reach);
    if (!seed) return {...original,reading:{engine:'clean_linear',status:'no_seed'}};
    let exemplarInk=null,exemplarAt=null;
    const exemplarCache=new Map();
    if (options.exemplar===true) {
      // Exemplar preparation merges collinear print fragments and isolates the
      // clicked stroke family before walking. Preserve premium's exclusions:
      // the source helper must not recover hatch/background/hidden strokes.
      const meta=Uint8Array.from(index.meta,(value,i)=>candidate[i]?value:value|SEG_CLIP);
      const ink={segs:index.segs,meta,dash:options.dash,layerOf:options.layerOf,
        lum:options.lum,strokeRgb:options.strokeRgb,
        bandMaxPx:bandMaxPxAt(options.ppf>0?1/options.ppf:null)};
      exemplarAt=likeSeedAt(ink,advanced,null,point[0],point[1],reach);
      if (!exemplarAt) return {...original,reading:{engine:'clean_linear',status:'no_seed'}};
      exemplarInk=ink;
      advanced=likeSeedIndex(ink,exemplarCache,'',exemplarAt);
      seed=nearestSegment(advanced,seed.px,seed.py,reach);
      if (!seed) return {...original,reading:{engine:'clean_linear',status:'no_seed'}};
    }
    const context=options.exemplar===true?{dash:null,layerOf:null}
      :{dash:options.dash||null,layerOf:options.layerOf||null};
    const walkOptions={maxHops:2000,maxLengthPx:1e6,pageBounds:options.pageBounds,
      exemplar:options.exemplar===true,gapText:gapLabelTest(options.labelBoxes||[])};
    const read=(current,hit)=>hasPicks
      ?walkTracePicks(current,{seg:hit.seg,x:hit.px,y:hit.py},options.ppf||0,
        context,walkOptions,{through:options.through,until:options.until,hitTolPx:reach})
      :{walk:walkBothDirections(current,hit.seg,options.ppf||0,context,walkOptions)};
    let result=read(advanced,seed);
    if (result.error) return {...original,reading:{engine:'clean_linear',status:'declined',
      reason:result.error.kind,pick_index:result.error.k}};
    let walk=result.walk;
    const retry=exemplarInk&&lighterRetry(exemplarInk,exemplarAt,walk.length);
    if (retry) {
      const retryIndex=likeSeedIndex(exemplarInk,exemplarCache,'',retry);
      const retrySeed=nearestSegment(retryIndex,point[0],point[1],reach);
      if (retrySeed) {
        result=read(retryIndex,retrySeed);
        // A retry must satisfy every explicit pick before it can replace the run.
        if (!result.error) walk=result.walk;
      }
    }
    if (!(walk.length>0) || !Number.isFinite(walk.length) || walk.points.length<2) {
      return {...original,reading:{engine:'clean_linear',status:'declined',reason:'empty_trace'}};
    }
    // Band preparation can move an otherwise complete straight run to a
    // parallel face. When both endpoints still match within the ordinary
    // click reach, retain the exact clicked primary stroke. Collinear longer
    // recoveries, turns, and explicitly guided paths remain native proposals.
    const a=original.points,b=walk.points;
    let preserveClicked=false;
    if (!hasPicks && a?.length===2 && b.length===2 && original.length_px>0) {
      const ux=(a[1][0]-a[0][0])/original.length_px,uy=(a[1][1]-a[0][1])/original.length_px;
      const vx=(b[1][0]-b[0][0])/walk.length,vy=(b[1][1]-b[0][1])/walk.length;
      const lateral=Math.abs((b[0][0]-a[0][0])*uy-(b[0][1]-a[0][1])*ux);
      const distance=(p,q)=>Math.hypot(p[0]-q[0],p[1]-q[1]);
      const endpoints=Math.min(Math.max(distance(a[0],b[0]),distance(a[1],b[1])),
        Math.max(distance(a[0],b[1]),distance(a[1],b[0])));
      preserveClicked=Math.abs(ux*vy-uy*vx)<1e-6 && lateral>1e-6 && endpoints<=reach;
      if (preserveClicked) walk={...walk,points:original.points,length:original.length_px,
        vertices:original.vertices,stops:original.stops,segs:original.segs,dashBridges:original.dash_bridges};
    }
    const proposal={points:walk.points,length_px:walk.length,vertices:walk.vertices,stops:walk.stops,
      segments:walk.segs.length,dash_gaps_crossed:walk.dashBridges,proposal:true,
      ...(hasPicks?{guided:true,closed:walk.closed===true}:{}),
      engine:preserveClicked?'premium_linear':'clean_linear',
      ...(preserveClicked?{selection_reason:'preserved_clicked_stroke'}:{}),
      version:'e019c60-premium-linear-2'};
    return {...original,reading:{engine:'clean_linear',status:'read',mode:options.mode},
      ...(options.mode==='on'?{reading_proposal:proposal}:{})};
  } catch {
    return {...original,reading:{engine:'clean_linear',status:'failed',reason:'candidate_unavailable'}};
  }
}
