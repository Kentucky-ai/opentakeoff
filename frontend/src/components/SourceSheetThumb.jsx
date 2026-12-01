// The picture of a source sheet, for an inspector's Source tab (redesign v2 §1 Inspector: "source — sheet thumbnail and
// link"). The server's cached page thumbnail (GET /canvas/thumb/{file}?page=, sheet_thumbs.py — rendered once and cached
// by the file's content hash), in a hairline frame, captioned with the sheet's name, and a link to that page on the
// canvas. A page with no picture (no PDF, a scanned or unreadable page) keeps a drawn blank sheet; nothing is rasterized
// in the browser.
import { useEffect, useState } from "react";
import { Link } from "react-router";
import { authedFetch } from "../authToken.js";
import { tx } from "../i18n/index.js";

export default function SourceSheetThumb({ projectId, file, page = 1, label, href, width = 360 }) {
  const [src, setSrc] = useState(null);
  const [state, setState] = useState("loading");
  useEffect(() => {
    setSrc(null);
    if (!projectId || !file || !/\.pdf$/i.test(file)) { setState("none"); return undefined; }
    let url = null, live = true;
    setState("loading");
    authedFetch(`/api/projects/${encodeURIComponent(projectId)}/canvas/thumb/${encodeURIComponent(file)}?page=${Math.max(1, Number(page) || 1)}&w=${width}`)
      .then(async (r) => {
        if (!live) return;
        if (!r.ok || !(r.headers.get("content-type") || "").startsWith("image/")) { setState("none"); return; }
        url = URL.createObjectURL(await r.blob());
        if (live) { setSrc(url); setState("ready"); }
      })
      .catch(() => { if (live) setState("none"); });
    return () => { live = false; if (url) URL.revokeObjectURL(url); };
  }, [projectId, file, page, width]);

  const picture = src
    ? <img className="ot-sheet-image" src={src} alt="" />
    : (
      <svg viewBox="0 0 48 36" aria-hidden="true" focusable="false" data-state={state}>
        <rect x="3" y="3" width="42" height="30" /><rect x="31" y="25" width="14" height="8" /><line x1="7" y1="9" x2="21" y2="9" />
      </svg>
    );
  const body = (
    <>
      <span className="src-thumb-pic" aria-busy={state === "loading" || undefined}>{picture}</span>
      {label && <span className="src-thumb-cap">{label}</span>}
    </>
  );
  return href
    ? <Link className="src-thumb" to={href} aria-label={tx("Open {{v1}} on the canvas", { v1: label || tx("the source sheet") })} title={tx("Open {{v1}} on the canvas", { v1: label || tx("the source sheet") })}>{body}</Link>
    : <span className="src-thumb">{body}</span>;
}
