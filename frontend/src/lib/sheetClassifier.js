// Open-source sheet type & discipline classifier (Issue #630).
// Pure JS, zero DOM/React dependencies — runs in the browser on a 400-sheet set
// in a few milliseconds without delaying first paint, and in Node unit tests.
import weights from "./sheetClassifierWeights.json" with { type: "json" };

export const SHEET_TYPES = [
  "floor_plan",
  "finish_plan",
  "reflected_ceiling_plan",
  "roof_plan",
  "exterior_elevation",
  "interior_elevation",
  "section",
  "detail_sheet",
  "schedule_sheet",
  "site_civil_plan",
];

export const DISCIPLINES = [
  "architectural",
  "structural",
  "mechanical",
  "electrical",
  "plumbing",
  "fire_protection",
  "civil",
];

export const TYPE_LABELS = {
  floor_plan: "Floor plan",
  finish_plan: "Finish plan",
  reflected_ceiling_plan: "Reflected ceiling plan",
  roof_plan: "Roof plan",
  exterior_elevation: "Exterior elevation",
  interior_elevation: "Interior elevation",
  section: "Section",
  detail_sheet: "Detail sheet",
  schedule_sheet: "Schedule sheet",
  site_civil_plan: "Site / civil plan",
  unknown: "Unknown",
};

export const DISCIPLINE_LABELS = {
  architectural: "Architectural",
  structural: "Structural",
  mechanical: "Mechanical",
  electrical: "Electrical",
  plumbing: "Plumbing",
  fire_protection: "Fire protection",
  civil: "Civil",
  unknown: "Unknown",
};

export const TYPE_TRADES = {
  roof_plan: ["roofing", "soffit_fascia"],
  finish_plan: ["flooring", "paint", "finishes"],
  reflected_ceiling_plan: ["acoustical_ceilings", "electrical", "lighting"],
  floor_plan: ["doors_windows", "walls", "flooring", "framing"],
  exterior_elevation: ["siding", "glazing", "doors_windows", "envelope"],
  interior_elevation: ["finishes", "casework", "tile"],
  section: ["framing", "insulation", "envelope"],
  detail_sheet: ["waterproofing", "insulation"],
  schedule_sheet: ["doors_windows", "finishes"],
  site_civil_plan: ["sitework", "earthwork"],
};

export const DISCIPLINE_TRADES = {
  architectural: [],
  structural: ["structural", "concrete", "structural_steel", "framing"],
  mechanical: ["hvac", "mechanical"],
  electrical: ["electrical", "lighting"],
  plumbing: ["plumbing"],
  fire_protection: ["fire_protection"],
  civil: ["sitework", "earthwork"],
};

// Standard CRC32 table (IEEE 802.3), matching Python zlib.crc32
const CRC_TABLE = (() => {
  const t = new Uint32Array(256);
  for (let i = 0; i < 256; i++) {
    let c = i;
    for (let k = 0; k < 8; k++) c = (c & 1) ? (0xedb88320 ^ (c >>> 1)) : (c >>> 1);
    t[i] = c >>> 0;
  }
  return t;
})();

const TEXT_ENC = new TextEncoder();

export function crc32(str) {
  const bytes = TEXT_ENC.encode(str);
  let crc = 0xffffffff;
  for (let i = 0; i < bytes.length; i++) {
    crc = CRC_TABLE[(crc ^ bytes[i]) & 0xff] ^ (crc >>> 8);
  }
  return (crc ^ 0xffffffff) >>> 0;
}

const WORD_RE = /[a-z0-9]{2,24}/g;
const NO_RE = /^\s*(?:\d{1,4}[-. ])?([A-Z]{1,3})[-. ]?(\d)?/;
const VIEW_TITLE_RE = /\b(?:FLOOR\s+PLANS?|FINISH\s+PLANS?|REFLECTED\s+CEILING\s+PLANS?|RCP|ROOF\s+PLANS?|(?:EXTERIOR|INTERIOR|BUILDING)?\s*ELEVATIONS?|(?:BUILDING|WALL)?\s*SECTIONS?|(?:TYPICAL|ROOF|WALL)?\s*DETAILS?|(?:DOOR|WINDOW|FINISH|EQUIPMENT|PANEL|FIXTURE)?\s*SCHEDULES?|(?:ARCHITECTURAL\s+)?SITE\s+PLANS?|GRADING\s+PLANS?|UTILITY\s+PLANS?)\b/gi;

export function featurizeSheet({ sheetNo = "", title = "", text = "", thumbnail = null } = {}, dim = weights.meta.dim) {
  const xNo = new Float32Array(dim);
  const xTitle = new Float32Array(dim);
  const xBody = new Float32Array(dim);
  const mask = dim - 1;
  const add = (buf, tok, w = 1.0) => {
    buf[crc32(tok) & mask] += w;
  };

  const no = String(sheetNo || "").slice(0, 128).toUpperCase().replace(/\s+/g, "");
  if (no) {
    const m = no.match(NO_RE);
    if (m) {
      const letters = m[1], digit = m[2];
      add(xNo, `no_p:${letters}`, 1.8);
      add(xNo, `no_1:${letters[0]}`, 1.4);
      if (digit !== undefined) {
        add(xNo, `no_d:${digit}`, 1.1);
        add(xNo, `no_pd:${letters[0]}${digit}`, 1.2);
      }
      add(xNo, "no:has_prefix", 0.5);
    } else {
      add(xNo, "no:bare", 0.8);
    }
    for (let i = 0; i < no.length - 1; i++) {
      add(xNo, `no_bg:${no.slice(i, i + 2)}`, 0.6);
    }
  }

  let rawTitle = String(title || "").slice(0, 512);
  if (!rawTitle.trim() && text) {
    const hits = String(text).slice(0, 12000).match(VIEW_TITLE_RE);
    if (hits && hits.length) {
      rawTitle = [...new Set(hits.slice(0, 6).map((h) => h.trim()))].join(" ");
    }
  }
  const tWords = rawTitle.toLowerCase().match(WORD_RE) || [];
  for (let i = 0; i < tWords.length; i++) {
    add(xTitle, `t:${tWords[i]}`, 1.0);
    if (i + 1 < tWords.length) add(xTitle, `t2:${tWords[i]}_${tWords[i + 1]}`, 1.3);
    if (i + 2 < tWords.length) add(xTitle, `t3:${tWords[i]}_${tWords[i + 1]}_${tWords[i + 2]}`, 1.4);
  }

  let rawText = String(text || "");
  if (rawText.length > 6000) rawText = rawText.slice(0, 3000) + " " + rawText.slice(-3000);
  const bodyWords = (rawText.toLowerCase().match(WORD_RE) || []).filter((w) => !/^\d+$/.test(w));
  const tf = new Map();
  for (let i = 0; i < bodyWords.length; i++) {
    const w = bodyWords[i];
    tf.set(w, (tf.get(w) || 0) + 1);
  }
  for (const [w, cnt] of tf) {
    add(xBody, `b:${w}`, 1.0 + Math.log(Math.min(cnt, 8)));
  }
  const seenBg = new Set();
  for (let i = 0; i + 1 < bodyWords.length; i++) {
    const bg = `${bodyWords[i]}_${bodyWords[i + 1]}`;
    if (!seenBg.has(bg)) {
      seenBg.add(bg);
      add(xBody, `b2:${bg}`, 1.4);
    }
  }

  if (thumbnail && typeof thumbnail === "object") {
    const w = Number(thumbnail.width || 0);
    const h = Number(thumbnail.height || 0);
    if (w > 0 && h > 0) add(xBody, w >= h ? "th:landscape" : "th:portrait", 0.4);
    if (thumbnail.ink_ratio != null) add(xBody, Number(thumbnail.ink_ratio) > 0.18 ? "th:dense" : "th:sparse", 0.5);
    if (thumbnail.horiz_edge_ratio != null && thumbnail.vert_edge_ratio != null) {
      const hb = Number(thumbnail.horiz_edge_ratio);
      const vb = Number(thumbnail.vert_edge_ratio);
      if (hb > vb * 1.25) add(xBody, "th:horiz_heavy", 0.5);
      else if (vb > hb * 1.25) add(xBody, "th:vert_heavy", 0.5);
    }
  }

  const l2norm = (buf) => {
    let s = 0;
    for (let i = 0; i < dim; i++) s += buf[i] * buf[i];
    const n = Math.sqrt(s);
    if (n > 0) for (let i = 0; i < dim; i++) buf[i] /= n;
  };
  l2norm(xNo);
  l2norm(xTitle);
  l2norm(xBody);

  const x = new Float32Array(dim);
  let sq = 0;
  for (let i = 0; i < dim; i++) {
    const v = 0.25 * xNo[i] + 0.60 * xTitle[i] + 0.45 * xBody[i];
    x[i] = v;
    sq += v * v;
  }
  const norm = Math.sqrt(sq);
  if (norm > 0) {
    for (let i = 0; i < dim; i++) x[i] /= norm;
  }
  return { x, norm };
}

function tradesFor(sheetTypes, discipline) {
  const out = [];
  const seen = new Set();
  for (const st of sheetTypes) {
    const t = st.type;
    for (const tr of TYPE_TRADES[t] || []) {
      if (t === "floor_plan" && ["mechanical", "electrical", "plumbing", "fire_protection", "structural"].includes(discipline)) {
        continue;
      }
      if (!seen.has(tr)) {
        seen.add(tr);
        out.push(tr);
      }
    }
  }
  for (const tr of DISCIPLINE_TRADES[discipline] || []) {
    if (!seen.has(tr)) {
      seen.add(tr);
      out.push(tr);
    }
  }
  return out;
}

export function classifySheet(input = {}) {
  const meta = weights.meta || {};
  const dim = meta.dim || 2048;
  const typeThr = meta.type_threshold ?? 0.45;
  const discThr = meta.disc_threshold ?? 0.42;
  const typesList = meta.sheet_types || SHEET_TYPES;
  const discList = meta.disciplines || DISCIPLINES;

  const { x, norm } = featurizeSheet(input, dim);
  if (norm === 0) {
    return {
      sheet_type: "unknown",
      sheet_type_confidence: 0,
      sheet_types: [{ type: "unknown", confidence: 0 }],
      discipline: "unknown",
      discipline_confidence: 0,
      trades: [],
    };
  }

  const Wt = weights.W_type, bt = weights.b_type;
  const nT = typesList.length;
  const activeTypes = [];
  let maxTp = 0;
  for (let c = 0; c < nT; c++) {
    let z = bt[c];
    for (let i = 0; i < dim; i++) {
      const xi = x[i];
      if (xi !== 0) z += xi * Wt[i][c];
    }
    const clamped = Math.max(-30, Math.min(30, z));
    const p = 1 / (1 + Math.exp(-clamped));
    if (p > maxTp) maxTp = p;
    if (p >= typeThr) {
      activeTypes.push({ type: typesList[c], confidence: Math.round(p * 1000) / 1000 });
    }
  }
  activeTypes.sort((a, b) => b.confidence - a.confidence);
  let primaryType, primaryConf;
  if (activeTypes.length === 0) {
    primaryType = "unknown";
    primaryConf = Math.round(maxTp * 1000) / 1000;
    activeTypes.push({ type: "unknown", confidence: primaryConf });
  } else {
    primaryType = activeTypes[0].type;
    primaryConf = activeTypes[0].confidence;
  }

  const Wd = weights.W_disc, bd = weights.b_disc;
  const nD = discList.length;
  const zd = new Float64Array(nD);
  let maxZd = -Infinity;
  for (let c = 0; c < nD; c++) {
    let z = bd[c];
    for (let i = 0; i < dim; i++) {
      const xi = x[i];
      if (xi !== 0) z += xi * Wd[i][c];
    }
    zd[c] = z;
    if (z > maxZd) maxZd = z;
  }
  let sumExp = 0;
  for (let c = 0; c < nD; c++) {
    zd[c] = Math.exp(zd[c] - maxZd);
    sumExp += zd[c];
  }
  let bestDi = 0, bestDp = 0;
  for (let c = 0; c < nD; c++) {
    const p = zd[c] / sumExp;
    if (p > bestDp) {
      bestDp = p;
      bestDi = c;
    }
  }
  const discConf = Math.round(bestDp * 1000) / 1000;
  const discipline = bestDp >= discThr ? discList[bestDi] : "unknown";

  return {
    sheet_type: primaryType,
    sheet_type_confidence: primaryConf,
    sheet_types: activeTypes,
    discipline,
    discipline_confidence: discConf,
    trades: tradesFor(activeTypes, discipline),
  };
}

export function routeSheetsForTrade(sheets = [], trade = "", topK = 5) {
  const t = String(trade || "").trim().toLowerCase();
  if (!t) return sheets.slice(0, topK);
  const scored = [];
  for (const s of sheets) {
    const cls = s.sheet_types ? s : classifySheet({
      sheetNo: s.sheet_no ?? s.number ?? "",
      title: s.title ?? "",
      text: s.text ?? "",
      thumbnail: s.thumbnail ?? null,
    });
    let score = 0;
    if ((cls.trades || []).includes(t)) score += 1.0;
    for (const st of cls.sheet_types || []) {
      if ((TYPE_TRADES[st.type] || []).includes(t)) {
        score = Math.max(score, 1.0 + Number(st.confidence || 0));
      }
    }
    if ((DISCIPLINE_TRADES[cls.discipline] || []).includes(t)) {
      score = Math.max(score, 0.8 + Number(cls.discipline_confidence || 0));
    }
    if (score > 0) scored.push({ score, s });
  }
  scored.sort((a, b) => b.score - a.score);
  return scored.slice(0, topK).map((r) => r.s);
}

export function formatSheetTypeLabel(type) {
  return TYPE_LABELS[type] || TYPE_LABELS.unknown;
}

export function formatDisciplineLabel(discipline) {
  return DISCIPLINE_LABELS[discipline] || DISCIPLINE_LABELS.unknown;
}
