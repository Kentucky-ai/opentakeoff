// Screen share for the Assistant: one getDisplayMedia stream, a live preview the
// panel shows, and a frame grab on demand. Every way out stops every track —
// the Stop button, the browser's own "Stop sharing" bar (track ended), the panel
// unmounting, and the page going away — so the capture indicator never lingers.
import { useCallback, useEffect, useRef, useState } from "react";
import { captureVideoFrame } from "./media.js";

export function useScreenShare({ onError } = {}) {
  const [stream, setStream] = useState(null);
  const streamRef = useRef(null);
  const requestRef = useRef(0);
  const pendingRef = useRef(false);
  const mountedRef = useRef(true);
  const videoRef = useRef(null);   // the preview <video>; also the frame source
  const errRef = useRef(onError);
  errRef.current = onError;

  const stop = useCallback(() => {
    requestRef.current++;
    pendingRef.current = false;
    const s = streamRef.current;
    streamRef.current = null;
    if (s) s.getTracks().forEach((t) => { try { t.stop(); } catch { /* already stopped */ } });
    if (videoRef.current) videoRef.current.srcObject = null;
    if (mountedRef.current) setStream(null);
  }, []);

  // `source` lets a caller hand in any MediaStream (a canvas captureStream in a
  // test harness); normally the browser's screen picker supplies it.
  const start = useCallback(async (source) => {
    if (!mountedRef.current || pendingRef.current) return false;
    if (streamRef.current) return true;
    const request = ++requestRef.current;
    pendingRef.current = true;
    let s = source || null;
    if (!s) {
      if (!navigator.mediaDevices?.getDisplayMedia) {
        pendingRef.current = false;
        errRef.current?.("This browser can't share its screen. Paste a screenshot instead (Ctrl/Cmd+V).");
        return false;
      }
      try {
        s = await navigator.mediaDevices.getDisplayMedia({ video: { frameRate: { ideal: 5, max: 15 } }, audio: false });
      } catch (e) {
        if (requestRef.current !== request || !mountedRef.current) return false;
        pendingRef.current = false;
        if (e?.name !== "NotAllowedError" && e?.name !== "AbortError") errRef.current?.("Screen sharing couldn't start.");
        else if (e?.name === "NotAllowedError" && /system|permission denied by system/i.test(e?.message || "")) {
          errRef.current?.("Your operating system blocked screen recording for this browser. Allow it in system settings, then try again.");
        }
        return false;
      }
    }
    // A permission picker can resolve after Stop or after the panel closes.
    // Dispose that late stream instead of leaving a hidden capture running.
    if (requestRef.current !== request || !mountedRef.current) {
      s.getTracks().forEach((t) => t.stop());
      return false;
    }
    pendingRef.current = false;
    if (!s.getVideoTracks().some((t) => t.readyState === "live")) {
      s.getTracks().forEach((t) => t.stop());
      errRef.current?.("The shared screen ended. Choose a screen again.");
      return false;
    }
    streamRef.current = s;
    for (const t of s.getVideoTracks()) t.addEventListener("ended", () => { if (streamRef.current === s) stop(); });
    setStream(s);
    return true;
  }, [stop]);

  // attach the stream to whichever <video> the panel renders
  useEffect(() => {
    const v = videoRef.current;
    if (v && stream && v.srcObject !== stream) {
      v.srcObject = stream;
      v.play?.().catch(() => { /* muted autoplay is allowed; ignore a race */ });
    }
  });

  useEffect(() => {
    mountedRef.current = true;
    const off = () => stop();
    window.addEventListener("pagehide", off);
    return () => { mountedRef.current = false; window.removeEventListener("pagehide", off); stop(); };
  }, [stop]);

  const capture = useCallback(() => captureVideoFrame(videoRef.current, `screen-${new Date().toISOString().slice(11, 19).replace(/:/g, "")}.jpg`), []);

  return { sharing: !!stream, start, stop, capture, videoRef };
}
