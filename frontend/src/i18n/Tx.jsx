// <Tx k="Open a project and use <0>Share with team</0> on its plans." c={[<b />]} />
// Copy with markup or values inside one sentence: the translation moves the numbered tags where its grammar wants them.
//   <N>text</N>  → c[N] (an element) with the translated text as its children
//   <N/>         → c[N] as given: a value ({count}, {name}) or an element with its own children (<Icon/>, <b>{name}</b>)
// react-i18next's useTranslation re-renders it when the language changes.
import { cloneElement, Fragment, isValidElement } from "react";
import { useTranslation } from "react-i18next";
import i18n, { isEnglish, isGrammarFragment, localValues } from "./index.js";

const TAG = /<(\/?)(\d+)(\/?)>/g;

/** Parse "a <0>b <1/></0> c" into a tree: strings and {i, kids|null}. Unknown or unbalanced tags stay text. */
export function parseTx(message) {
  const root = { kids: [] };
  const stack = [root];
  let last = 0;
  let m;
  TAG.lastIndex = 0;
  const text = (s) => { if (s) stack[stack.length - 1].kids.push(s); };
  while ((m = TAG.exec(message))) {
    const [whole, close, num, self] = m;
    text(message.slice(last, m.index));
    last = m.index + whole.length;
    const i = Number(num);
    if (self) stack[stack.length - 1].kids.push({ i, kids: null });
    else if (!close) { const node = { i, kids: [] }; stack[stack.length - 1].kids.push(node); stack.push(node); }
    else if (stack.length > 1 && stack[stack.length - 1].i === i) stack.pop();
    else text(whole);
  }
  text(message.slice(last));
  while (stack.length > 1) stack.pop();
  return root.kids;
}

function render(nodes, c, keyBase = "") {
  return nodes.map((n, idx) => {
    const key = `${keyBase}${idx}`;
    if (typeof n === "string") return n;
    const comp = c[n.i];
    if (n.kids === null) return isValidElement(comp) ? cloneElement(comp, { key }) : <Fragment key={key}>{comp}</Fragment>;
    const inner = render(n.kids, c, `${key}.`);
    return isValidElement(comp) ? cloneElement(comp, { key }, ...inner) : <Fragment key={key}>{inner}</Fragment>;
  });
}

export function Tx({ k, c = [], values }) {
  useTranslation("translation", { i18n });   // subscribe: a language change re-renders the copy
  const cc = isEnglish() ? c : c.map((x) => (isGrammarFragment(x) ? "" : x));   // English plural glue, as tx() does
  return <>{render(parseTx(i18n.t(k, localValues(values))), cc)}</>;
}

export default Tx;
