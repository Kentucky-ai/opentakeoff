// Voice input for the Assistant. The browser's own speech recognition first
// (Chrome, Edge, Safari: live interim words in the box); else recording + the
// server's speech-to-text when the server has it (no API key involved — see
// backend/transcribe.py); else nothing, and the panel says which browsers work.
//
// The hook reports words, never sends: onFinal(phrase) for each settled phrase,
// onInterim(words) for the words still being recognised, onEnd() when the mic
// closes. The composer decides what a phrase means (append to the box, or —
// hands-free — send after a pause).
import { useCallback, useEffect, useRef, useState } from "react";
import { voiceMode, voiceErrorMessage } from "../../lib/assistantFrame.js";
import { assistantApi } from "./assistantApi.js";

const Recognition = typeof window !== "undefined" ? (window.SpeechRecognition || window.webkitSpeechRecognition) : null;
const MAX_RECORDING_MS = 120_000;

export function useVoice({ onInterim, onFinal, onEnd, onError }) {
  const [serverStt, setServerStt] = useState(false);
  const [listening, setListening] = useState(false);
  const [transcribing, setTranscribing] = useState(false);
  const [starting, setStarting] = useState(false);
  const mountedRef = useRef(true);
  const requestRef = useRef(0);
  const pendingRef = useRef(false);
  const recRef = useRef(null);       // SpeechRecognition | { mr, stream }
  const wantRef = useRef(false);     // continuous mode wants to keep listening
  const cbRef = useRef({ onInterim, onFinal, onEnd, onError });
  cbRef.current = { onInterim, onFinal, onEnd, onError };

  useEffect(() => {
    if (Recognition) return;
    let live = true;
    assistantApi.transcribeStatus().then((s) => { if (live) setServerStt(!!s.available); });
    return () => { live = false; };
  }, []);

  const { mode, note } = voiceMode({
    hasRecognition: !!Recognition,
    hasMediaRecorder: typeof window !== "undefined" && "MediaRecorder" in window && !!navigator.mediaDevices?.getUserMedia,
    serverStt,
  });

  const stop = useCallback(() => {
    wantRef.current = false;
    if (pendingRef.current) {
      requestRef.current++;
      pendingRef.current = false;
      setStarting(false);
    }
    const r = recRef.current;
    if (!r) return;
    if (r.mr) { clearTimeout(r.timer); if (r.mr.state !== "inactive") r.mr.stop(); }
    else { try { r.stop(); } catch { /* already ended */ } }
  }, []);

  // Cancellation discards results; Stop preserves the last words/recording.
  const cancel = useCallback(() => {
    requestRef.current++;
    pendingRef.current = false;
    wantRef.current = false;
    const r = recRef.current;
    recRef.current = null;
    if (r?.mr) {
      clearTimeout(r.timer);
      r.abort?.abort();
      try { if (r.mr.state !== "inactive") r.mr.stop(); } catch { /* already stopped */ }
      r.stream.getTracks().forEach((t) => t.stop());
    } else { try { r?.abort(); } catch { /* already stopped */ } }
    if (mountedRef.current) { setStarting(false); setListening(false); setTranscribing(false); }
  }, []);

  const startBrowser = useCallback((continuous) => {
    const rec = new Recognition();
    rec.continuous = continuous;
    rec.interimResults = true;
    rec.lang = navigator.language || "en-US";
    rec.onresult = (e) => {
      if (!mountedRef.current || recRef.current !== rec) return;
      let interim = "";
      for (let i = e.resultIndex; i < e.results.length; i++) {
        const r = e.results[i];
        if (r.isFinal) {
          const said = r[0].transcript.trim();
          if (said) cbRef.current.onFinal?.(said);
        } else interim += r[0].transcript;
      }
      cbRef.current.onInterim?.(interim.trim());
    };
    rec.onerror = (e) => {
      if (!mountedRef.current || recRef.current !== rec) return;
      const msg = voiceErrorMessage(e.error);
      if (msg) { wantRef.current = false; cbRef.current.onError?.(msg); }
    };
    rec.onend = () => {
      if (!mountedRef.current || recRef.current !== rec) return;
      // Chrome ends a continuous session on its own after a stretch of silence:
      // hands-free restarts it until the person turns it off.
      if (wantRef.current && recRef.current === rec) {
        try { rec.start(); return; } catch { /* fall through to stopped */ }
      }
      if (recRef.current === rec) recRef.current = null;
      setListening(false);
      cbRef.current.onEnd?.();
    };
    recRef.current = rec;
    wantRef.current = continuous;
    try { rec.start(); setListening(true); } catch {
      recRef.current = null;
      wantRef.current = false;
      cbRef.current.onError?.("Voice input couldn't start. Try again or type your message.");
    }
  }, []);

  const startServer = useCallback(async () => {
    const request = ++requestRef.current;
    pendingRef.current = true;
    setStarting(true);
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch (e) {
      if (!mountedRef.current || requestRef.current !== request) return;
      pendingRef.current = false;
      setStarting(false);
      cbRef.current.onError?.(voiceErrorMessage(e?.name === "NotAllowedError" ? "not-allowed" : "audio-capture"));
      return;
    }
    if (!mountedRef.current || requestRef.current !== request) {
      stream.getTracks().forEach((t) => t.stop());
      return;
    }
    pendingRef.current = false;
    setStarting(false);
    let mr;
    try { mr = new MediaRecorder(stream); } catch {
      stream.getTracks().forEach((t) => t.stop());
      cbRef.current.onError?.("This browser couldn't record audio. Type your message instead.");
      return;
    }
    const session = { mr, stream, abort: new AbortController(), timer: null };
    const current = () => mountedRef.current && recRef.current === session;
    const chunks = [];
    mr.ondataavailable = (e) => { if (e.data.size) chunks.push(e.data); };
    mr.onstop = async () => {
      clearTimeout(session.timer);
      stream.getTracks().forEach((t) => t.stop());
      if (!current()) return;
      setListening(false);
      const blob = new Blob(chunks, { type: mr.mimeType || "audio/webm" });
      if (!blob.size) { recRef.current = null; cbRef.current.onEnd?.(); return; }
      setTranscribing(true);
      try {
        const extension = blob.type.includes("mp4") ? "m4a" : blob.type.includes("ogg") ? "ogg" : "webm";
        const { text } = await assistantApi.transcribe(blob, `clip.${extension}`, session.abort.signal);
        if (current() && text) cbRef.current.onFinal?.(text);
      } catch (e) {
        if (current()) cbRef.current.onError?.(`Couldn't transcribe that: ${e.message}`);
      }
      if (!current()) return;
      recRef.current = null;
      setTranscribing(false);
      cbRef.current.onEnd?.();
    };
    mr.onerror = () => {
      if (!current()) return;
      cancel();
      cbRef.current.onError?.("Audio recording stopped unexpectedly. Try again or type your message.");
    };
    recRef.current = session;
    try { mr.start(); } catch {
      cancel();
      cbRef.current.onError?.("Audio recording couldn't start. Try again or type your message.");
      return;
    }
    session.timer = setTimeout(() => {
      if (current() && mr.state !== "inactive") {
        mr.stop();
        cbRef.current.onError?.("Recording stopped after two minutes. Your words will appear when transcription finishes.");
      }
    }, MAX_RECORDING_MS);
    setListening(true);
  }, [cancel]);

  // continuous = hands-free (browser recognition only)
  const start = useCallback((continuous = false) => {
    if (!mountedRef.current || recRef.current || pendingRef.current) return;
    if (mode === "browser") startBrowser(continuous);
    else if (mode === "server") startServer();
    else cbRef.current.onError?.(note);
  }, [mode, note, startBrowser, startServer]);

  // never leave a mic open behind an unmounted panel
  useEffect(() => {
    mountedRef.current = true;
    const off = () => cancel();
    window.addEventListener("pagehide", off);
    return () => { mountedRef.current = false; window.removeEventListener("pagehide", off); cancel(); };
  }, [cancel]);

  return { mode, note, listening, transcribing, starting, start, stop, cancel, canHandsFree: mode === "browser" };
}
