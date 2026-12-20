// Read page text / Read picture text on the canvas (the open-source app's PageReadControl, #471/#489), free: the
// open-source on-device reader (lib/os/ocr via lib/osOcr.js) reads a scanned sheet, or the pictures pasted on a vector
// sheet, in this browser; the words then join Find in drawings and the assistant's sheet text. Shown only on a sheet
// that has something to read, beside the canvas's bottom-left corner. Its first use asks before downloading the reader
// (about 36 MB, from this server, kept in the browser): the download notice below is the open-source one's wording.
import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import { ocr, readWhat } from "../lib/osOcr.js";
import { pageReadView } from "../lib/os/ocr/pageRead";
import "./ocrReadControl.css";
import { tx } from "../i18n/index.js";

/** OcrDownloadNotice formatMB: bytes → MB with one decimal, rounded up so "up to" stays true. */
export const formatMB = (bytes) => `${(Math.ceil(bytes / 1e5) / 10).toFixed(1)} MB`;

// The open-source reader's own words (lib/os/ocr/pageRead, kept verbatim and in English) in the app's language: the
// fixed lines and the progress lines are matched here; anything else (an engine's error text) shows as it came.
export function ocrWords(text) {
  const t = String(text ?? "");
  let m;
  if (t === "Starting…") return tx("Starting…");
  if (t === "Stopping…") return tx("Stopping…");
  if ((m = /^Reading tiles (\d+)\/(\d+)$/.exec(t))) return tx("Reading tiles {{done}}/{{total}}", { done: m[1], total: m[2] });
  if ((m = /^Joining seams (\d+)\/(\d+)$/.exec(t))) return tx("Joining seams {{done}}/{{total}}", { done: m[1], total: m[2] });
  if ((m = /^Read in ([\d.]+) s · OCR$/.exec(t))) return tx("Read in {{seconds}} s · OCR", { seconds: m[1] });
  if (t === "The on-device text reader (OCR) couldn't be reached") return tx("The on-device text reader (OCR) couldn't be reached");
  if (t === "The page was closed during the read.") return tx("The page was closed during the read.");
  if (t === "No picture on this sheet to read.") return tx("No picture on this sheet to read.");
  return t;
}

function DownloadNotice({ view }) {
  const downloading = !!view.progress;
  const pct = Math.max(0, Math.min(100, Math.round(view.progress?.pct ?? 0)));
  return (
    <div className="ocr-notice-backdrop">
      <div role="dialog" aria-modal="true" aria-labelledby="ocr-download-title" className="ocr-notice"
        onKeyDown={(e) => { if (e.key === "Escape") { e.preventDefault(); ocr.cancelNotice(); } }}>
        <p className="ocr-notice-kicker">{tx("On-device text recognition")}</p>
        <h2 id="ocr-download-title">{tx("Download the text reader?")}</h2>
        <p>{tx("Reading text from an image needs two recognition models, a character list and their runtime:")} <strong>{tx("up to {{size}}", { size: formatMB(view.downloadBytes) })}</strong>{tx(", downloaded once from this app and kept in your browser.")}</p>
        <p className="ps-muted">{tx("The read runs on this device. The page image isn’t sent anywhere.")}</p>
        {downloading && <div className="ocr-notice-progress"><progress value={pct} max={100} aria-label={tx("Download progress")} /> <span>{pct}%</span></div>}
        <div className="ocr-notice-actions">
          <button key={downloading ? "cancel-download" : "cancel"} type="button" className="ot-btn ot-btn-sm" autoFocus={downloading} onClick={() => ocr.cancelNotice()}>{tx("Cancel")}</button>
          {!downloading && <button type="button" className="ot-btn ot-btn-sm ot-btn-primary" autoFocus onClick={() => ocr.download()}>{tx("Download")}</button>}
        </div>
      </div>
    </div>
  );
}

export default function OcrReadControl({ projectId, sheetKey, getPage, active, onRead }) {
  const [st, setSt] = useState(null);            // GET canvas/ocr-text for this sheet
  const [avail, setAvail] = useState(null);      // the probe: available / uninstalled / disabled / error
  const [, setTick] = useState(0);
  const [notice, setNotice] = useState(ocr.notice());
  const [sendErr, setSendErr] = useState("");
  useEffect(() => ocr.onNotice(setNotice), []);
  useEffect(() => ocr.subscribe(() => setTick((n) => n + 1)), []);
  useEffect(() => ocr.onSent((key, out, err) => {
    if (key !== sheetKey) return;
    if (out) { setSt(out); setSendErr(""); onRead?.(key, out); } else setSendErr(err?.message || "The words were read but not saved for search.");
  }), [sheetKey, onRead]);
  useEffect(() => {
    setSt(null); setSendErr("");
    if (!active || !projectId || !sheetKey || !ocr.enabled()) return undefined;
    let dead = false;
    api.ocrText(projectId, sheetKey).then((v) => {
      if (dead) return;
      setSt(v);
      if (readWhat(v?.index)) ocr.availability().then((a) => { if (!dead) setAvail(a.state); });   // asked only where a read is offered
    }).catch(() => { /* the free reader could not read this sheet: offer nothing */ });
    return () => { dead = true; };
  }, [active, projectId, sheetKey]);
  const what = readWhat(st?.index);
  const status = sheetKey ? ocr.status(sheetKey) : undefined;
  const view = pageReadView({ textless: !!what && !(st?.read && !status), avail, status });
  const run = useCallback((force) => {
    ocr.read({ projectId, key: sheetKey, st, getPage, rs: 2, force }).then((r) => {
      if (!r.ok && (r.status === "disabled" || r.status === "uninstalled")) setAvail(r.status);
    });
  }, [projectId, sheetKey, st, getPage]);
  if (!active) return notice ? <DownloadNotice view={notice} /> : null;
  const label = what === "picture" ? tx("Read picture text") : tx("Read page text");
  const done = st?.read && !status;
  return (
    <>
      {(view.kind !== "hidden" || done) && (
        <div role="group" aria-label={tx("Read text from scans and pictures")} data-page-read="" className="ocr-read">
          {done && <span aria-live="polite">{st.read.words === 1 ? tx("Text read on this device · 1 word · OCR") : tx("Text read on this device · {{n}} words · OCR", { n: st.read.words })}</span>}
          {done && avail === "available" && <button type="button" className="ot-btn ot-btn-sm" onClick={() => run(true)}>{tx("Read again")}</button>}
          {view.kind === "read" && <button type="button" className="ot-btn ot-btn-sm" onClick={() => run(false)}>{label}</button>}
          {view.kind === "read" && view.note && <span className="ocr-read-note" aria-live="polite">{ocrWords(view.note)}</span>}
          {view.kind === "reading" && <><span aria-live="polite">{ocrWords(view.text)}</span><button type="button" className="ot-btn ot-btn-sm" onClick={() => ocr.cancel(sheetKey)}>{tx("Cancel")}</button></>}
          {(view.kind === "stopping" || view.kind === "unreadable") && <span aria-live="polite">{ocrWords(view.text)}</span>}
          {view.kind === "unreachable" && <><span className="ocr-read-note" aria-live="polite">{ocrWords(view.text)}</span>
            <button type="button" className="ot-btn ot-btn-sm" onClick={() => ocr.availability().then((a) => setAvail(a.state))}>{tx("Retry")}</button></>}
          {view.kind === "done" && <span aria-live="polite">{ocrWords(view.text)}</span>}
          {view.kind === "done" && view.readAgain && <button type="button" className="ot-btn ot-btn-sm" onClick={() => run(true)}>{tx("Read again")}</button>}
          {sendErr && <span className="ocr-read-note" role="alert">{sendErr}</span>}
        </div>
      )}
      {notice && <DownloadNotice view={notice} />}
    </>
  );
}
