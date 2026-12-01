// Renders lib/assistantMarkdown.js's AST as React elements. Every string becomes
// a text node (React escapes it); there is no dangerouslySetInnerHTML anywhere
// on this path. In-app links navigate inside the app; others open in a new tab
// with no opener.
import { createContext, memo, useContext, useMemo } from "react";
import { useNavigate } from "react-router";
import { parseMarkdown, isSpecSourceHref, splitSheetRefs } from "../../lib/assistantMarkdown.js";
import { citedText } from "../../lib/planEvidence.js";
import { splitStreaming } from "../../lib/assistantMarkdown.js";
import { tx } from "../../i18n/index.js";

const Evidence = createContext({ citations: [], onOpenCitation: null, onPeek: null, sheetRefs: null, onOpenSheet: null });
function LinkText({ nodes }) {
  return <Evidence.Provider value={{ citations: [], onOpenCitation: null }}><Inline nodes={nodes} /></Evidence.Provider>;
}
// A sheet number the answer names opens that sheet (audit #81: "A631 legend" was plain text).
function SheetRefs({ text }) {
  const { sheetRefs, onOpenSheet } = useContext(Evidence);
  if (!sheetRefs || !onOpenSheet) return text;
  return splitSheetRefs(text, sheetRefs).map((part, i) => part.sheet_id
    ? <button key={i} type="button" className="as-sheetref" title={tx("Open {{text}}", { text: part.text })} onClick={() => onOpenSheet(part.sheet_id)}>{part.text}</button>
    : part.text);
}
function CitedText({ text }) {
  const { citations, onOpenCitation, onPeek } = useContext(Evidence);
  return citedText(text, citations).map((part, i) => part.cite && onOpenCitation
    ? <button key={i} type="button" className="as-cite-inline" title={tx("Show the source on the plan")} onClick={() => onOpenCitation(part.cite)}
        onMouseEnter={onPeek ? (e) => onPeek.show(e.currentTarget, part.cite) : undefined} onMouseLeave={onPeek ? () => onPeek.hide() : undefined}
        onFocus={onPeek ? (e) => onPeek.show(e.currentTarget, part.cite, true) : undefined} onBlur={onPeek ? () => onPeek.hide() : undefined}>{part.text}</button>
    : <SheetRefs key={i} text={part.text} />);
}

function Inline({ nodes }) {
  const nav = useNavigate();
  return nodes.map((n, i) => {
    switch (n.type) {
      case "text": return <CitedText key={i} text={n.text} />;
      case "br": return <br key={i} />;
      case "code": return <code key={i} className="as-md-code"><CitedText text={n.text} /></code>;
      case "strong": return <strong key={i}><Inline nodes={n.children} /></strong>;
      case "em": return <em key={i}><Inline nodes={n.children} /></em>;
      case "del": return <del key={i}><Inline nodes={n.children} /></del>;
      case "link":
        if (isSpecSourceHref(n.href)) {
          return <a key={i} href={n.href} target="_blank" rel="noopener noreferrer"><LinkText nodes={n.children} /></a>;
        }
        if (n.href.startsWith("/")) {
          return <a key={i} href={n.href} onClick={(e) => { if (e.metaKey || e.ctrlKey) return; e.preventDefault(); nav(n.href); }}><LinkText nodes={n.children} /></a>;
        }
        return <a key={i} href={n.href} target="_blank" rel="noopener noreferrer nofollow"><LinkText nodes={n.children} /></a>;
      default: return null;
    }
  });
}

function Blocks({ blocks }) {
  return blocks.map((b, i) => {
    switch (b.type) {
      case "p": return <p key={i}><Inline nodes={b.children} /></p>;
      case "h": {
        const Tag = b.level <= 2 ? "h3" : b.level === 3 ? "h4" : "h5";
        return <Tag key={i}><Inline nodes={b.children} /></Tag>;
      }
      case "hr": return <hr key={i} />;
      case "quote": return <blockquote key={i}><Blocks blocks={b.children} /></blockquote>;
      case "quote_literal": return <blockquote key={i}><div style={{ whiteSpace: "pre-wrap" }}>{b.text}</div></blockquote>;
      case "code":
        return (
          <pre key={i} className="as-md-pre" data-lang={b.lang || undefined}>
            <code>{b.text}{b.open ? "▍" : ""}</code>
          </pre>
        );
      case "ul":
      case "ol": {
        const Tag = b.type;
        return (
          <Tag key={i} start={b.type === "ol" && b.start !== 1 ? b.start : undefined}>
            {b.items.map((it, j) => (
              <li key={j} className={it.checked != null ? "as-md-task" : undefined}>
                {it.checked != null && <input type="checkbox" checked={it.checked} readOnly tabIndex={-1} aria-hidden="true" />}
                <Inline nodes={it.children} />
                {it.nested.length > 0 && <Blocks blocks={it.nested} />}
              </li>
            ))}
          </Tag>
        );
      }
      case "table":
        return (
          <div key={i} className="as-md-table">
            <table>
              <thead><tr>{b.head.map((c, k) => <th key={k} style={b.align[k] ? { textAlign: b.align[k] } : undefined}><Inline nodes={c} /></th>)}</tr></thead>
              <tbody>
                {b.rows.map((r, j) => (
                  <tr key={j}>{r.map((c, k) => <td key={k} style={b.align[k] ? { textAlign: b.align[k] } : undefined}><Inline nodes={c} /></td>)}</tr>
                ))}
              </tbody>
            </table>
          </div>
        );
      default: return null;
    }
  });
}

// Finished blocks parse once; only the streaming tail re-parses with each token (the split falls on a blank line outside
// a code fence, so a block never changes after it is done). A finished answer parses whole, exactly as before.
const StableBlocks = memo(function StableBlocks({ text }) {
  const blocks = useMemo(() => parseMarkdown(text), [text]);
  return <Blocks blocks={blocks} />;
});

function Markdown({ text, streaming = false, citations = [], onOpenCitation = null, onPeek = null, sheetRefs = null, onOpenSheet = null }) {
  const [stable, tail] = streaming ? splitStreaming(text || "") : ["", text || ""];
  const blocks = useMemo(() => parseMarkdown(tail), [tail]);
  const evidence = useMemo(() => ({ citations, onOpenCitation, onPeek, sheetRefs: streaming ? null : sheetRefs, onOpenSheet }),
    [citations, onOpenCitation, onPeek, sheetRefs, onOpenSheet, streaming]);
  return (
    <div className={`as-md${streaming ? " as-md-streaming" : ""}`}>
      <Evidence.Provider value={evidence}>{stable && <StableBlocks text={stable} />}<Blocks blocks={blocks} /></Evidence.Provider>
    </div>
  );
}

export default memo(Markdown);
