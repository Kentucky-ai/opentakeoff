import {buildRasterMask as premiumMask} from '../rastermask.js';
import {buildRasterMask as readingMask} from './candidates/rastermask.ts';

export function buildSelectedRasterMask(rgba,width,height,scale=1,options={}) {
  if(options.mode!=='on') {
    if(options.mode==='shadow')readingMask(rgba,width,height,scale,options);
    return premiumMask(rgba,width,height,scale,options);
  }
  const mask=readingMask(rgba,width,height,scale,options);
  return {...mask,reading:{engine:'interior-polarity-mask',version:'e019c60-premium-raster-1'}};
}
