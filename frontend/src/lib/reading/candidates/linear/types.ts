// Generic geometry types pared from clean master-plan linear/types.ts @ e019c60 (Apache-2.0).
// No assembly, pricing, takeoff receipt or system taxonomy is imported.
export type RunSize = {kind:"rect";w_in:number;h_in:number}|{kind:"round";d_in:number}|{kind:"oval";major_in:number;minor_in:number};
export type RunEndKind = "open"|"cap"|"outlet"|"joined"|"tee"|"equipment"|"wall";
export type RunVertexKind = "elbow"|"tee"|"size_change"|"crossing"|"riser"|"equipment"|"symbol_gap"|"end"|"manual";
