// Node tests for lib/assistantMarkdown.js — the Assistant's Markdown → inert AST.
// The safety claims are the point: no HTML ever comes out, raw HTML stays text,
// and only allow-listed link targets become links.
// Run: node scripts/test_assistant_markdown.mjs   — exits non-zero on any failure.
import { parseMarkdown, parseInline, safeHref, speakableText, isSpecSourceHref, splitStreaming } from "../frontend/src/lib/assistantMarkdown.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};
const J = (x) => JSON.stringify(x);
const text = (nodes) => nodes.map((n) => n.text ?? (n.children ? text(n.children) : n.type === "br" ? "\n" : "")).join("");
const all = (blocks, type, acc = []) => {
  const visit = (n) => {
    if (!n || typeof n !== "object") return;
    if (n.type === type) acc.push(n);
    for (const v of Object.values(n)) if (Array.isArray(v)) v.forEach((x) => (Array.isArray(x) ? x.forEach(visit) : visit(x)));
  };
  blocks.forEach(visit);
  return acc;
};

console.log("blocks");
{
  const citation = `/api/projects/fictional/specifications/source?source_sha256=${"a".repeat(64)}#page=108`;
  ok(isSpecSourceHref(citation), "checked spec citation opens an authenticated original PDF");
  for (const invalid of ["//host" + citation, "https://host" + citation, citation.replace("#page=108", "#page=0"), "/api/projects/fictional/archive"])
    ok(!isSpecSourceHref(invalid), "only the exact current-spec PDF route bypasses SPA navigation");
  const quoted = parseMarkdown("> Do not exceed 0\\.5 mm\\. \\[unsafe\\]\\(javascript:alert\\(1\\)\\)");
  ok(!all(quoted, "link").length && !all(quoted, "em").length, "escaped source text cannot introduce a link or formatting instruction");
  ok(text(all(quoted, "p")[0].children).includes("Do not exceed 0.5 mm."), "source negation and decimal survive inert quote rendering");
  const checked = parseMarkdown("The indexed specification contains these exact passages:\n\n> Do not exceed 0\\.5 mm\\.\n> https://example\\.invalid <b>raw</b> \\*\\*required\\*\\*");
  ok(all(checked, "quote_literal")[0].text === "Do not exceed 0.5 mm.\nhttps://example.invalid <b>raw</b> **required**",
    "checked source quote preserves exact visible characters, URLs and literal HTML");
  ok(!all(checked, "link").length && !all(checked, "strong").length, "source URLs and marks stay inert inside checked quotes");
}
{
  const b = parseMarkdown("# Title\n\nFirst line\nsecond line\n\n---\n\n> quoted **bit**");
  ok(b[0].type === "h" && b[0].level === 1 && text(b[0].children) === "Title", "heading");
  ok(b[1].type === "p" && b[1].children.some((n) => n.type === "br"), "single newline = line break in a paragraph");
  ok(b[2].type === "hr", "rule");
  ok(b[3].type === "quote" && all(b[3].children, "strong").length === 1, "quote holds inline marks");
}
{
  const b = parseMarkdown("- one\n- two\n  - two.a\n- three\n\n1. first\n2. second");
  ok(b[0].type === "ul" && b[0].items.length === 3, "bullet list", J(b[0]));
  ok(b[0].items[1].nested[0]?.type === "ul" && text(b[0].items[1].nested[0].items[0].children) === "two.a", "nested list");
  ok(b[1].type === "ol" && b[1].start === 1 && b[1].items.length === 2, "ordered list");
  const t = parseMarkdown("- [x] done\n- [ ] todo");
  ok(t[0].items[0].checked === true && t[0].items[1].checked === false, "task list items");
}
{
  const b = parseMarkdown("| Tag | SF |\n|:---|---:|\n| LVT-1 | 1,200 |\n| CPT-1 | 840 |");
  ok(b[0].type === "table", "table");
  ok(J(b[0].align) === J(["left", "right"]), "column alignment");
  ok(b[0].rows.length === 2 && text(b[0].rows[1][0]) === "CPT-1", "table rows");
  const ragged = parseMarkdown("| a | b |\n|---|---|\n| only |");
  ok(ragged[0].rows[0].length === 2, "a short row is padded to the header width");
}
{
  const b = parseMarkdown("```js\nconst a = '<b>';\n```\nafter");
  ok(b[0].type === "code" && b[0].lang === "js" && b[0].text === "const a = '<b>';" && !b[0].open, "fenced code");
  ok(b[1].type === "p", "text after a fence");
  const open = parseMarkdown("```\nstreaming…");
  ok(open[0].type === "code" && open[0].open === true && open[0].text === "streaming…", "an unclosed fence (mid-stream) runs to the end");
}

console.log("inline");
{
  const n = parseInline("**bold** and *it* and `code` and ~~gone~~");
  ok(J(n.map((x) => x.type)) === J(["strong", "text", "em", "text", "code", "text", "del"]), "marks", J(n));
  ok(parseInline("snake_case_name stays")[0].text === "snake_case_name stays", "underscores inside words stay literal");
  ok(parseInline("2 * 3 * 4").every((x) => x.type === "text"), "spaced asterisks are not emphasis");
  ok(parseInline("**unclosed").every((x) => x.type === "text"), "an unclosed mark is literal (streaming)");
  ok(parseInline("\\*not em\\*")[0].text === "*not em*", "escapes");
}

console.log("safety");
{
  const n = parseInline("[click](javascript:alert(1)) [x](data:text/html,hi) [y](//evil.test) [z](/projects/p1/canvas) [w](https://example.com/a)");
  const links = n.filter((x) => x.type === "link");
  ok(J(links.map((l) => l.href)) === J(["/projects/p1/canvas", "https://example.com/a"]), "only http(s) / in-app links survive", J(links));
  ok(text(n).includes("click"), "a refused link keeps its words as text");
  ok(safeHref("JAVASCRIPT:alert(1)") === null && safeHref(" javascript:x") === null, "scheme check is case/space proof");
  const ambiguous = String.raw`/\example.invalid/report`;
  ok(safeHref(ambiguous) === null, "a backslash cannot turn an internal path into an external link");
  const refused = parseInline(`[Open report](${ambiguous})`);
  ok(refused.length === 1 && refused[0].type === "text" && refused[0].text === "Open report",
    "an ambiguous destination has no anchor for browser shortcuts");
  const html = parseMarkdown("<img src=x onerror=alert(1)> <script>alert(1)</script>");
  ok(html[0].type === "p" && html[0].children.every((x) => x.type === "text"), "raw HTML is plain text, never markup");
  const bare = parseInline("see https://example.com/x, then");
  ok(bare[1]?.type === "link" && bare[1].href === "https://example.com/x", "bare URLs link without trailing punctuation", J(bare));
}

console.log("speech");
{
  const s = speakableText("**Bid total:** $12,400\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n- LVT-1\n- CPT-1");
  ok(s.includes("Bid total: $12,400") && !s.includes("**"), "formatting removed", s);
  ok(s.includes("table with 1 row"), "tables summarized, not read cell by cell");
}

console.log("streaming split");
{
  // Every prefix of a streamed answer: finished blocks + tail render exactly what parsing the whole prefix renders.
  const answers = [
    "Hello **world**\n\n- a\n\n- b\n\n```js\nx\n\ny\n```\n\nNext para with RF-1\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\nTail",
    "## Doors\n\n1. D101\n2. D102\n\n> quoted\n> more\n\nDone.",
    "The indexed specification contains these exact passages:\n\n> \\*exact\\*\n\nEnd",
  ];
  let same = true, splitSomewhere = false;
  for (const a of answers) for (let n = 0; n <= a.length; n++) {
    const prefix = a.slice(0, n), [stable, tail] = splitStreaming(prefix);
    if (stable + tail !== prefix) same = false;
    if (stable) splitSomewhere = true;
    if (J([...parseMarkdown(stable), ...parseMarkdown(tail)]) !== J(parseMarkdown(prefix))) same = false;
  }
  ok(same, "stable blocks + tail equal the whole parse at every streamed prefix");
  ok(splitSomewhere, "long answers do split, so finished blocks stop re-parsing");
  ok(splitStreaming("```\nopen\n\nstill")[0] === "", "never splits inside an open code fence");
}

console.log("a fence with a longer info string (OpenTakeoff #602)");
{
  const blocks = parseMarkdown("Here is the export:\n```csv title=takeoff.csv\nCode,Qty\nCPT-1,1200\n```\nThe **CPT-1** total is 1,200 SF.\n\n- next step");
  ok(J(blocks.map((b) => b.type)) === J(["p", "code", "p", "ul"]), "it opens a code block that ends at the bare fence", J(blocks.map((b) => b.type)));
  ok(blocks[1].lang === "csv" && blocks[1].text === "Code,Qty\nCPT-1,1200", "its first word is the language", J(blocks[1]));
  const cs = parseMarkdown("```c#\nvar x = 1;\n```\nDone.");
  ok(cs[0].type === "code" && cs[0].lang === "c#" && cs[0].text === "var x = 1;" && cs[1].type === "p", "c# is a language", J(cs));
}

if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log("\nall assistant markdown tests passed");
