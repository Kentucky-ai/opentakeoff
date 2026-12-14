// A component (or custom hook) must call every hook before any early return. A hook after `if (...) return` runs on some
// renders and not others, and React stops with "Rendered fewer hooks than expected" (minified error #300): the page goes
// blank. Owner 2026-12-02 hit it closing the doors panel (CvSuite.jsx CvSuiteDock); the same pattern sat in
// RunResultCard.jsx and PurchasingPanel.jsx. This walks every component's top-level statements with the parser the
// frontend already ships (@babel/parser) and fails on a hook call that follows a return. Pass file paths to check those
// files instead (the test itself proves it catches the pattern on a sample).
import fs from "node:fs";
import path from "node:path";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
const require = createRequire(new URL("../frontend/package.json", import.meta.url));
const { parse } = require("@babel/parser");

const HOOK = /^use[A-Z0-9]/;
const isComponentName = (n) => !!n && (/^[A-Z]/.test(n) || HOOK.test(n));

const isFn = (n) => /Function|ClassMethod|ObjectMethod/.test(n.type);
// `into`: descend into functions (finding components) or stop at them (a callback's body runs on its own schedule)
function walk(node, visit, into = false) {
  if (!node || typeof node.type !== "string") return;
  visit(node);
  if (isFn(node) && !into) return;
  for (const k of Object.keys(node)) {
    if (k === "loc" || k === "start" || k === "end") continue;
    const v = node[k];
    if (Array.isArray(v)) v.forEach((c) => walk(c, visit, into));
    else if (v && typeof v.type === "string") walk(v, visit, into);
  }
}
const hookCalls = (stmt) => {
  const out = [];
  walk(stmt, (n) => {
    if (n.type !== "CallExpression") return;
    const c = n.callee;
    const name = c.type === "Identifier" ? c.name : c.type === "MemberExpression" && c.property?.type === "Identifier" ? c.property.name : "";
    if (HOOK.test(name)) out.push({ name, line: n.loc.start.line });
  });
  return out;
};
const returns = (stmt) => { let r = false; walk(stmt, (n) => { if (n.type === "ReturnStatement") r = true; }); return r; };

export function violations(src, file = "<src>") {
  const ast = parse(src, { sourceType: "module", plugins: ["jsx"], errorRecovery: true });
  const found = [];
  const check = (name, body) => {
    if (!isComponentName(name) || body?.type !== "BlockStatement") return;
    let returned = 0;
    for (const st of body.body) {
      if (returned) for (const h of hookCalls(st)) found.push(`${file}:${h.line} ${name} calls ${h.name} after the return on line ${returned}`);
      if (!returned && returns(st)) returned = st.loc.start.line;
    }
  };
  walk(ast.program, (n) => {
    if (n.type === "FunctionDeclaration") check(n.id?.name, n.body);
    if (n.type === "VariableDeclarator" && n.id?.type === "Identifier" && /Function/.test(n.init?.type || "")) check(n.id.name, n.init.body);
  }, true);
  return [...new Set(found)];
}

// the check catches the pattern that blanked the page, and passes its fix
const bad = `export function Panel({ s }) { const [a] = useState(0); if (!s.open) return null; const r = useRef(false); useEffect(() => {}, []); return <div/>; }`;
assert.equal(violations(bad).length, 2, "a hook after an early return is caught");
const good = `export function Panel({ s }) { const [a] = useState(0); const r = useRef(false); useEffect(() => { if (!s) return; }, []); if (!s.open) return null; const f = () => useless(); return <div/>; }`;
assert.equal(violations(good).length, 0, "hooks before the return, and returns inside callbacks, pass");

const root = new URL("../frontend/src/", import.meta.url).pathname;
const files = process.argv.length > 2 ? process.argv.slice(2) : (function list(dir) {
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap((e) => e.isDirectory() ? list(path.join(dir, e.name))
    : /\.(jsx?|mjs)$/.test(e.name) ? [path.join(dir, e.name)] : []);
})(root);
const all = files.flatMap((f) => violations(fs.readFileSync(f, "utf8"), path.relative(process.cwd(), f)));
assert.equal(all.length, 0, `hooks after an early return (React error #300, a blank page):\n${all.join("\n")}`);
console.log(`hooks before return: ok (${files.length} files)`);
