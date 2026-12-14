// Markdown → a small, inert AST for the Assistant panel. PURE and DOM-free
// (node-tested in scripts/test_assistant_markdown.mjs).
//
// Why not innerHTML: the text is model output, and model output can carry
// whatever a screenshot or a document put in front of it. This parser never
// produces HTML — it produces plain objects that components/assistant/Markdown.jsx
// turns into React elements, so every character lands as a text node. Raw HTML
// in the source stays literal text. Link targets are allow-listed (http/https,
// mailto, and in-app paths starting with a single "/"); anything else
// (javascript:, data:, protocol-relative //host) renders as plain text.
//
// Supported, because chat answers use it: paragraphs with line breaks, # headings,
// - / * / 1. lists (nested by indentation), > quotes, ``` fenced code (an
// unclosed fence while streaming runs to the end), GFM tables, --- rules, and
// inline `code`, **bold**, *italic*, ~~strike~~, [links](…) and bare URLs.
import { tx } from "../i18n/index.js";

// an opening fence may carry any info string ("csv title=x.csv", "c#"); its first word is the language (OpenTakeoff
// #602). Only a bare fence closes the block.
const FENCE = /^\s{0,3}(```|~~~)\s*([^`\s]*)[^`]*$/;
const HEADING = /^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$/;
const HR = /^\s{0,3}([-*_])(\s*\1){2,}\s*$/;
const QUOTE = /^\s{0,3}>\s?(.*)$/;
const LIST = /^(\s*)([-*+]|\d{1,9}[.)])\s+(.*)$/;
const TABLE_SEP = /^\s*\|?\s*:?-{1,}:?\s*(\|\s*:?-{1,}:?\s*)*\|?\s*$/;

export function safeHref(href) {
  const h = String(href || "").trim();
  if (/^https?:\/\/[^\s]+$/i.test(h)) return h;
  if (/^mailto:[^\s]+$/i.test(h)) return h;
  // Browsers treat backslashes as slashes in HTTP URLs, including on a modified click.
  if (/^\/(?!\/)[^\s\\]*$/.test(h)) return h;
  return null;
}

// A checked spec citation opens the authenticated PDF, not the SPA router.
export function isSpecSourceHref(href) {
  return /^\/api\/projects\/[A-Za-z0-9_-]+\/specifications\/source\?source_sha256=[a-f0-9]{64}#page=[1-9][0-9]*$/.test(String(href || ""));
}

function splitRow(line) {
  let s = line.trim();
  if (s.startsWith("|")) s = s.slice(1);
  if (s.endsWith("|") && !s.endsWith("\\|")) s = s.slice(0, -1);
  const cells = [];
  let cur = "";
  for (let i = 0; i < s.length; i++) {
    if (s[i] === "\\" && s[i + 1] === "|") { cur += "|"; i++; continue; }
    if (s[i] === "|") { cells.push(cur.trim()); cur = ""; continue; }
    cur += s[i];
  }
  cells.push(cur.trim());
  return cells;
}

function alignOf(cell) {
  const c = cell.trim();
  const l = c.startsWith(":"), r = c.endsWith(":");
  return l && r ? "center" : r ? "right" : l ? "left" : null;
}

// ── inline ───────────────────────────────────────────────────────────────────

const URL_RE = /https?:\/\/[^\s<>()]+[^\s<>().,;:!?'"\])]/y;

export function parseInline(src) {
  const out = [];
  let text = "";
  const flush = () => { if (text) { out.push({ type: "text", text }); text = ""; } };
  let i = 0;
  const s = String(src ?? "");
  while (i < s.length) {
    const ch = s[i];
    // escapes
    if (ch === "\\" && i + 1 < s.length && /[\\`*_~[\]()#+\-.!|>]/.test(s[i + 1])) { text += s[i + 1]; i += 2; continue; }
    // hard line break inside a paragraph
    if (ch === "\n") { flush(); out.push({ type: "br" }); i++; continue; }
    // code span
    if (ch === "`") {
      let n = 1; while (s[i + n] === "`") n++;
      const fence = "`".repeat(n);
      const end = s.indexOf(fence, i + n);
      if (end > i) { flush(); out.push({ type: "code", text: s.slice(i + n, end).replace(/^ (.*) $/, "$1") }); i = end + n; continue; }
      text += fence; i += n; continue;
    }
    // bold / italic / strike
    let paired = false;
    for (const [mark, type] of [["**", "strong"], ["__", "strong"], ["~~", "del"]]) {
      if (!s.startsWith(mark, i)) continue;
      const end = s.indexOf(mark, i + 2);
      if (end > i + 2 && s[i + 2] !== " ") {
        flush(); out.push({ type, children: parseInline(s.slice(i + 2, end)) }); i = end + 2;
        paired = true;
      }
      break;
    }
    if (paired) continue;
    if ((ch === "*" || ch === "_") && s[i + 1] !== ch && s[i + 1] && s[i + 1] !== " ") {
      // _ only as a word boundary (snake_case stays literal)
      const okStart = ch === "*" || i === 0 || /[\s(]/.test(s[i - 1]);
      let end = s.indexOf(ch, i + 1);
      while (end > 0 && ch === "_" && end + 1 < s.length && /\w/.test(s[end + 1])) end = s.indexOf(ch, end + 1);
      if (okStart && end > i + 1 && s[end - 1] !== " ") {
        flush(); out.push({ type: "em", children: parseInline(s.slice(i + 1, end)) }); i = end + 1; continue;
      }
    }
    // [text](href)
    if (ch === "[") {
      const close = s.indexOf("]", i + 1);
      if (close > i && s[close + 1] === "(") {
        const end = s.indexOf(")", close + 2);
        if (end > close) {
          const label = s.slice(i + 1, close);
          const href = safeHref(s.slice(close + 2, end).split(/\s+/)[0]);
          flush();
          if (href) out.push({ type: "link", href, children: parseInline(label) });
          else out.push(...parseInline(label));
          i = end + 1; continue;
        }
      }
    }
    // bare URL
    if (ch === "h" && (i === 0 || /[\s(]/.test(s[i - 1]))) {
      URL_RE.lastIndex = i;
      const m = URL_RE.exec(s);
      if (m) { flush(); out.push({ type: "link", href: m[0], children: [{ type: "text", text: m[0] }] }); i += m[0].length; continue; }
    }
    text += ch; i++;
  }
  flush();
  return out;
}

// ── blocks ───────────────────────────────────────────────────────────────────

function parseList(lines, start) {
  const first = LIST.exec(lines[start]);
  const baseIndent = first[1].length;
  const ordered = /\d/.test(first[2]);
  const node = { type: ordered ? "ol" : "ul", start: ordered ? parseInt(first[2], 10) : 1, items: [] };
  let i = start;
  while (i < lines.length) {
    const m = LIST.exec(lines[i]);
    if (!m || m[1].length < baseIndent || /\d/.test(m[2]) !== ordered) {
      if (!m && lines[i].trim() && /^\s+/.test(lines[i]) && node.items.length) {
        // a continuation line of the previous item
        node.items[node.items.length - 1].raw.push(lines[i].trim());
        i++; continue;
      }
      break;
    }
    if (m[1].length > baseIndent) {
      // deeper → nested list under the previous item
      const sub = parseList(lines, i);
      if (node.items.length) node.items[node.items.length - 1].nested.push(sub.node);
      i = sub.next; continue;
    }
    node.items.push({ raw: [m[3]], nested: [] });
    i++;
    if (i < lines.length && !lines[i].trim()) {
      // a blank line ends the list unless the next line continues it
      if (i + 1 < lines.length && LIST.test(lines[i + 1]) && LIST.exec(lines[i + 1])[1].length >= baseIndent) { i++; continue; }
      break;
    }
  }
  node.items = node.items.map((it) => {
    let raw = it.raw.join("\n");
    let checked = null;
    const task = /^\[([ xX])\]\s+/.exec(raw);
    if (task) { checked = task[1] !== " "; raw = raw.slice(task[0].length); }
    return { children: parseInline(raw), nested: it.nested, checked };
  });
  return { node, next: i };
}

// While an answer streams, the text before the last safe block boundary never changes again. The boundary is a
// blank line outside a code fence whose next line starts a fresh top-level block (not a list item or an indented
// continuation), so finished blocks parse once and only the tail re-parses per token. Returns [stable, tail].
export function splitStreaming(src) {
  const text = String(src ?? "").replace(/\r\n?/g, "\n");
  if (text.startsWith("The indexed specification contains these exact passages:")) return ["", text];
  const lines = text.split("\n");
  let inFence = null, cut = -1, offset = 0;
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    const m = FENCE.exec(line);
    if (inFence) { if (new RegExp(`^\\s{0,3}${inFence}\\s*$`).test(line)) inFence = null; }
    else if (m) inFence = m[1];
    else if (!line.trim() && i + 1 < lines.length && lines[i + 1].trim() && !/^\s/.test(lines[i + 1]) && !LIST.test(lines[i + 1])
      && i > 0 && !LIST.test(lines[i - 1]) && !/^\s/.test(lines[i - 1])) cut = offset + line.length + 1;
    offset += line.length + 1;
  }
  return cut > 0 ? [text.slice(0, cut), text.slice(cut)] : ["", text];
}

export function parseMarkdown(src) {
  // Checked-excerpt answers render their source quotations literally. This is
  // presentation only: source verification remains a backend responsibility.
  const literalQuotes = String(src ?? "").startsWith("The indexed specification contains these exact passages:");
  const lines = String(src ?? "").replace(/\r\n?/g, "\n").split("\n");
  const blocks = [];
  let para = [];
  const endPara = () => { if (para.length) { blocks.push({ type: "p", children: parseInline(para.join("\n")) }); para = []; } };
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) { endPara(); i++; continue; }
    let m;
    if ((m = FENCE.exec(line))) {
      endPara();
      const fence = m[1];
      const body = [];
      i++;
      while (i < lines.length && !new RegExp(`^\\s{0,3}${fence}\\s*$`).test(lines[i])) { body.push(lines[i]); i++; }
      blocks.push({ type: "code", lang: m[2] || "", text: body.join("\n"), open: i >= lines.length });
      i++; continue;
    }
    if ((m = HEADING.exec(line))) { endPara(); blocks.push({ type: "h", level: m[1].length, children: parseInline(m[2]) }); i++; continue; }
    if (HR.test(line) && !para.length) { blocks.push({ type: "hr" }); i++; continue; }
    if (line.includes("|") && i + 1 < lines.length && TABLE_SEP.test(lines[i + 1]) && lines[i + 1].includes("-")) {
      endPara();
      const head = splitRow(line);
      const align = splitRow(lines[i + 1]).map(alignOf);
      const rows = [];
      i += 2;
      while (i < lines.length && lines[i].trim() && lines[i].includes("|")) {
        const cells = splitRow(lines[i]);
        rows.push(head.map((_, k) => parseInline(cells[k] ?? "")));
        i++;
      }
      blocks.push({ type: "table", align: head.map((_, k) => align[k] || null), head: head.map(parseInline), rows });
      continue;
    }
    if (QUOTE.test(line)) {
      endPara();
      const body = [];
      while (i < lines.length && (m = QUOTE.exec(lines[i]))) { body.push(m[1]); i++; }
      blocks.push(literalQuotes
        ? { type: "quote_literal", text: body.join("\n").replace(/\\([\\`*_\[\]()#+.!|>~-])/g, "$1") }
        : { type: "quote", children: parseMarkdown(body.join("\n")) });
      continue;
    }
    if (LIST.test(line) && (!para.length || !/^\s/.test(line))) {
      endPara();
      const { node, next } = parseList(lines, i);
      blocks.push(node);
      i = next; continue;
    }
    para.push(line.trim());
    i++;
  }
  endPara();
  return blocks;
}

// Sheet numbers an answer names ("see A631", "on A101 and A102") as parts that open the sheet (audit #81). `refs` maps
// a sheet number as printed to its sheet id; only whole tokens match ("A101" in "A1011" or "XA101" does not).
// → [{text}, {text, sheet_id}, …], or the text alone when nothing matches.
export function splitSheetRefs(text, refs) {
  const t = String(text || "");
  const keys = refs ? [...refs.keys()].filter((k) => k && k.length >= 2).sort((a, b) => b.length - a.length) : [];
  if (!t || !keys.length) return [{ text: t }];
  const esc = keys.map((k) => k.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|");
  const re = new RegExp(`(^|[^A-Za-z0-9.\\-])(${esc})(?![A-Za-z0-9]|\\.\\d)`, "g");
  const out = [];
  let at = 0, m;
  while ((m = re.exec(t))) {
    const start = m.index + m[1].length;
    if (start > at) out.push({ text: t.slice(at, start) });
    out.push({ text: m[2], sheet_id: refs.get(m[2]) });
    at = start + m[2].length;
  }
  if (at < t.length) out.push({ text: t.slice(at) });
  return out.length ? out : [{ text: t }];
}

// Plain text for reading an answer aloud: formatting gone, code and tables
// summarized rather than spelled out character by character.
export function speakableText(src) {
  const inl = (nodes) => nodes.map((n) => (n.type === "text" ? n.text : n.type === "br" ? ". " : n.type === "code" ? n.text : n.children ? inl(n.children) : "")).join("");
  const walk = (blocks) => blocks.map((b) => {
    if (b.type === "p" || b.type === "h") return inl(b.children);
    if (b.type === "ul" || b.type === "ol") return b.items.map((it) => inl(it.children) + (it.nested.length ? ". " + walk(it.nested) : "")).join(". ");
    if (b.type === "quote") return walk(b.children);
    if (b.type === "quote_literal") return b.text;
    if (b.type === "table") return tx("There's a table with {{length}} row{{v1}} in the panel.", { length: b.rows.length, v1: b.rows.length === 1 ? "" : "s" });
    if (b.type === "code") return tx("There's a code block in the panel.");
    return "";
  }).filter(Boolean).join(". ");
  return walk(parseMarkdown(src)).replace(/\s+/g, " ").replace(/\.\s*\./g, ".").trim();
}
