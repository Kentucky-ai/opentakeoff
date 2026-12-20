// ⌘K search over everything a person names (fix round F3, P1-17): pages and stages, the open project's sheets, its
// estimate lines and conditions, the company library's items and conditions, and projects — not only project names.
// Pure: components/CommandPalette.jsx feeds it what it loaded; scripts/test_palette_search.mjs drives it.
//
// Matching: every word of the query must appear in the result's text, compared case-blind and also with spaces, dashes,
// dots and underscores squeezed out, so "r100", "R-100" and "r 100" all find R-100, and "A121" finds sheet A121.
// Ranking within a group: an exact code / sheet number first, then a label that starts with the query, then the rest.
import { tx } from "../i18n/index.js";

const squeeze = (s) => String(s || "").toLowerCase().replace(/[\s\-._/]+/g, "");
const lower = (s) => String(s || "").toLowerCase();

/**
 * "R-100 · Membrane" — a code and its words, never the code twice: a name that is the code ("R-100 · R-100") or that
 * starts with it ("R-100 · R-100 Membrane") is printed once (G3: conditions showed their tag twice).
 */
export function tagged(code, text) {
  const c = String(code || "").trim(), t = String(text || "").trim();
  if (!c) return t;
  if (!t || squeeze(t) === squeeze(c)) return c;
  const rest = lower(t).startsWith(lower(c)) ? t.slice(c.length).replace(/^[\s·:—–-]+/, "") : t;
  return rest ? `${c} · ${rest}` : c;
}

/** 0 = exact code, 1 = label starts with the query, 2 = contains every word, -1 = no match. */
export function matchRank(q, { code = "", label = "", hint = "", extra = "" } = {}) {
  const words = lower(q).trim().split(/\s+/).filter(Boolean);
  if (!words.length) return -1;
  const text = lower(`${code} ${label} ${hint} ${extra}`);
  const flat = squeeze(text);
  if (!words.every((w) => text.includes(w) || flat.includes(squeeze(w)))) return -1;
  const sq = squeeze(q);
  if (code && squeeze(code) === sq) return 0;
  if (squeeze(label).startsWith(sq) || (code && squeeze(code).startsWith(sq))) return 1;
  return 2;
}

// The app's pages, and (in a project) its stages. href is a router path.
export const APP_PAGES = [
  { id: "pg:projects", label: tx("Projects"), hint: tx("Every job, its files and activity"), href: "/", icon: "folder" },
  { id: "pg:bids", label: tx("Bids"), hint: tx("The bid pipeline: due dates, sent, won and lost"), href: "/bids", icon: "calendar" },
  { id: "pg:inbox", label: tx("Inbox"), hint: tx("Bid invites, addenda and RFI replies"), href: "/inbox", icon: "inbox" },
  { id: "pg:new", label: tx("New project"), hint: tx("A blank canvas: drop the plans"), href: "/projects/start", icon: "plus" },
  { id: "pg:lib-items", label: tx("Library · Items"), hint: tx("Material and labor prices"), href: "/library?tab=cost_items", icon: "library" },
  { id: "pg:lib-labor", label: tx("Library · Labor"), hint: tx("Crews, rates and productivity"), href: "/library?tab=labor_crews", icon: "library" },
  { id: "pg:lib-equipment", label: tx("Library · Equipment"), href: "/library?tab=equipment", icon: "library" },
  { id: "pg:lib-assemblies", label: tx("Library · Assemblies"), href: "/library?tab=assembly", icon: "library" },
  { id: "pg:lib-conditions", label: tx("Library · Conditions"), hint: tx("The company's conditions by trade"), href: "/library?tab=conditions", icon: "library" },
  { id: "pg:lib-codes", label: tx("Library · Cost codes"), href: "/library?tab=cost_codes", icon: "library" },
  { id: "pg:lib-imports", label: tx("Library · Price lists & imports"), hint: tx("Import a price list"), href: "/library?tab=imports", icon: "library" },
  { id: "pg:lib-pricing", label: tx("Library · Pricing rules"), hint: tx("Markups, tax and the minimum margin"), href: "/library?tab=pricing", icon: "library" },
  { id: "pg:lib-templates", label: tx("Library · Templates"), hint: tx("Proposal, estimate, RFI and bid-sheet templates"), href: "/library?tab=templates", icon: "library" },
  { id: "pg:settings-account", label: tx("Library · My account"), hint: tx("Password, look, notifications"), href: "/library#account", icon: "user" },
  { id: "pg:settings-company", label: tx("Library · Company"), hint: tx("Name, region, logo, proposal terms"), href: "/library#company", icon: "building", admin: true },
  { id: "pg:team", label: tx("Team"), hint: tx("Who is estimating what"), href: "/dashboard", icon: "team", admin: true, hosted: true },   // Team: a hosted workspace's only (lib/hostedWorkspace.js)
  { id: "pg:guide", label: tx("User guide"), hint: tx("How-tos and keyboard shortcuts"), href: "/guide", icon: "help" },
];
// the project's tabs (pages/project/ProjectHeader.jsx); takeoff happens on the canvas, found as "Takeoff canvas"
export const PROJECT_STAGES = [
  ["overview", "00 Overview", "Where the bid stands and what is next"], ["documents", "01 Documents", "The plan set by sheet, addenda and specs"],
  ["estimate", "03 Estimate", "Price and review every line"],
  ["proposal", "04 Proposal", "What the client reads; send and track"], ["questions", "Questions", "Open calls and RFIs"],
  ["purchasing", "Purchasing", "Quotes, buyout and change orders"], ["settings", "Project settings", "Trades and markups"],
];

const GROUP_ORDER = ["Pages", "Sheets", "Estimate lines", "Conditions", "Library items", "Projects"];

/**
 * @param {string} q
 * @param {object} src
 * @param {{id:string,name:string}|null} [src.project]  the project open now (its stages, sheets, lines, conditions); outside
 *   a project, the most recently changed one (src.recent) stands in, so "estimate" or "A121" still lands somewhere real
 * @param {{id:string,name:string}|null} [src.recent]
 * @param {object[]} [src.projects]     GET /projects rows
 * @param {object[]} [src.sheets]       plan-index sheets of the open project ({sheet_id, sheet_no, title})
 * @param {object[]} [src.lines]        priced-estimate lines of the open project
 * @param {object[]} [src.scope]        the open project's scope items (its conditions: finish_tag, trade)
 * @param {object[]} [src.items]        costbook items
 * @param {object[]} [src.conditions]   company library conditions
 * @param {boolean}  [src.admin]
 * @param {boolean}  [src.hosted]  a hosted workspace (lib/hostedWorkspace.js): only then is Team offered
 * @returns {{id,group,icon,label,hint,href}[]}
 */
export function paletteResults(q, src = {}, { perGroup = 6 } = {}) {
  if (!String(q || "").trim()) return [];
  const out = [];
  const push = (group, cand, meta) => { const rank = matchRank(q, meta); if (rank >= 0) out.push({ ...cand, group, rank }); };
  const at = src.project || src.recent || null;
  const pid = at?.id;
  const pname = at?.name || "this project";
  for (const p of APP_PAGES) if ((!p.admin || src.admin) && (!p.hosted || src.hosted)) push("Pages", { id: p.id, icon: p.icon, label: p.label, hint: p.hint || "", href: p.href }, { label: p.label, hint: p.hint });
  if (pid) {
    for (const [stage, label, hint] of PROJECT_STAGES) {
      push("Pages", { id: `st:${stage}`, icon: "document", label: `${label.replace(/^\d\d /, "")} · ${pname}`, hint, href: `/projects/${encodeURIComponent(pid)}#${stage}` }, { label: label.replace(/^\d\d /, ""), hint });
    }
    push("Pages", { id: "st:canvas", icon: "takeoff", label: tx("Takeoff canvas · {{pname}}", { pname }), hint: tx("Measure on the drawings"), href: `/projects/${encodeURIComponent(pid)}/canvas` }, { label: tx("Takeoff canvas"), hint: tx("measure drawings") });
    for (const s of src.sheets || []) {
      const key = String(s.sheet_id || "").replace(/#1$/, "");
      const title = String(s.title || "");
      const label = [s.sheet_no, title && title === title.toUpperCase() ? title[0] + title.slice(1).toLowerCase() : title].filter(Boolean).join(" · ") || tx("Page {{v1}} of {{v2}}", { v1: s.page || 1, v2: s.file || tx("the set") });
      push("Sheets", { id: `sh:${key}`, icon: "document", label, hint: tx("{{pname}} · open on the canvas", { pname }), href: `/projects/${encodeURIComponent(pid)}/canvas?sheet=${encodeURIComponent(key)}` },
        { code: s.sheet_no, label, extra: s.file });
    }
    const seenLine = new Set();
    for (const l of src.lines || []) {
      const label = tagged(l.finish_tag, l.description || l.item);
      const dup = `${label}|${l.role}`;
      if (seenLine.has(dup)) continue;
      seenLine.add(dup);
      const qty = l.qty != null ? `${Number(l.qty).toLocaleString("en-US", { maximumFractionDigits: 2 })} ${l.unit || ""}`.trim() : "";
      push("Estimate lines", { id: `ln:${l.id}`, icon: "list", label, hint: [l.role === "labor" ? "Labor" : l.role === "material" ? "Material" : l.cost_category, qty].filter(Boolean).join(" · "),
        href: `/projects/${encodeURIComponent(pid)}#estimate/line/${encodeURIComponent(l.id)}` }, { code: l.finish_tag, label: `${l.description || ""} ${l.item || ""}`, extra: l.cost_code });
    }
    const seenTag = new Set();
    for (const si of src.scope || []) {
      if (si.excluded || !si.finish_tag || seenTag.has(si.finish_tag)) continue;
      seenTag.add(si.finish_tag);
      const trade = si.trade ? si.trade[0].toUpperCase() + si.trade.slice(1) : "";
      push("Conditions", { id: `sc:${si.id}`, icon: "takeoffs", label: tagged(si.finish_tag, si.description), hint: [trade, `${pname} · scope`].filter(Boolean).join(" · "),
        href: `/projects/${encodeURIComponent(pid)}#takeoff/scope` }, { code: si.finish_tag, label: si.description || si.product || "", extra: si.trade });
    }
  }
  for (const c of src.conditions || []) {
    const name = c.name || c.label || c.tag || "";
    push("Conditions", { id: `lc:${c.id}`, icon: "takeoffs", label: tagged(c.code || c.tag, name), hint: [c.trade_label || (c.trade ? String(c.trade).charAt(0).toUpperCase() + String(c.trade).slice(1).replace(/_/g, " ") : ""), "Company library"].filter(Boolean).join(" · "),
      href: `/library?tab=conditions${c.trade ? `&trade=${encodeURIComponent(c.trade)}` : ""}` }, { code: c.code || c.tag, label: name, extra: c.trade });
  }
  const seenItem = new Set();
  for (const it of src.items || []) {
    const dup = `${it.code}|${it.name}`;
    if (seenItem.has(dup)) continue;   // a material and its labor share one code and name: one result
    seenItem.add(dup);
    push("Library items", { id: `it:${it.id}`, icon: "library", label: tagged(it.code, it.name), hint: [it.unit && `per ${it.unit}`, it.vendor, "Library"].filter(Boolean).join(" · "),
      href: `/library?tab=cost_items&item=${encodeURIComponent(it.id)}` }, { code: it.code, label: it.name, extra: `${(it.aliases || []).join(" ")} ${it.vendor || ""}` });
  }
  for (const p of src.projects || []) {
    push("Projects", { id: `p:${p.id}`, icon: "folder", label: p.name, hint: [p.gc, p.owner].filter(Boolean).join(" · "), href: `/projects/${encodeURIComponent(p.id)}` },
      { label: p.name, hint: `${p.gc || ""} ${p.market || ""}` });
  }
  const groups = new Map(GROUP_ORDER.map((g) => [g, []]));
  for (const r of out) groups.get(r.group).push(r);
  return [...groups.values()].flatMap((list) => list.sort((a, b) => a.rank - b.rank || a.label.localeCompare(b.label, undefined, { numeric: true })).slice(0, perGroup))
    .map(({ rank: _rank, ...r }) => r);
}

/** The palette's rows for query `q`: the search hits first, then the palette's own rows whose words match, leaving out a
 *  row a hit already covers, by its name or by where it goes (`href`): "User guide" and "User guide & shortcuts" both
 *  opened /guide (W23: two rows for one page). */
export function mergePaletteRows(hits, cmds, q) {
  const Q = String(q || "").toLowerCase();
  const named = new Set(hits.map((h) => String(h.label || "").toLowerCase()));
  const goes = new Set(hits.map((h) => h.href).filter(Boolean));
  return [...hits, ...cmds.filter((c) => !named.has(String(c.label || "").toLowerCase()) && !(c.href && goes.has(c.href))
    && (String(c.label || "").toLowerCase().includes(Q) || String(c.hint || "").toLowerCase().includes(Q)))];
}
