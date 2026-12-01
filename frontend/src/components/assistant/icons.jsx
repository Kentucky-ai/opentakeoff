// The Assistant panel's icons — same monoline drafting style as brand/icons.jsx
// (24-unit grid, square caps), kept beside the panel so the set stays small.
import { ScanStar } from "../../brand/marks.jsx";
function I({ children, size = 16, stroke = 1.6 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={stroke}
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
      {children}
    </svg>
  );
}

export const Ico = {
  spark: (s = 16) => <ScanStar size={Math.round(s * 0.84)} style={{ margin: Math.round(s * 0.08) }} />,
  mic: (s) => <I size={s}><rect x="9" y="3" width="6" height="11" rx="3" /><path d="M5.5 11 a 6.5 6.5 0 0 0 13 0" /><path d="M12 17.5 V 21" /></I>,
  waves: (s) => <I size={s}><path d="M3 12 H 5 M7 8 V 16 M11 5 V 19 M15 8 V 16 M19 10 V 14" /></I>,
  screen: (s) => <I size={s}><rect x="3" y="4" width="18" height="12" rx="1" /><path d="M8 20 H 16 M12 16 V 20" /></I>,
  attach: (s) => <I size={s}><path d="M20 11.5 L 12.2 19.3 a 4.6 4.6 0 0 1 -6.5 -6.5 L 13.6 4.9 a 3.1 3.1 0 0 1 4.4 4.4 L 10.2 17.1 a 1.5 1.5 0 0 1 -2.2 -2.2 L 15.2 7.7" /></I>,
  send: (s) => <I size={s}><path d="M5 12 H 19 M13 6 L 19 12 L 13 18" /></I>,
  stop: (s) => <I size={s}><rect x="6.5" y="6.5" width="11" height="11" rx="1.5" fill="currentColor" stroke="none" /></I>,
  speaker: (s) => <I size={s}><path d="M4 9.5 H 7.5 L 12 5.5 V 18.5 L 7.5 14.5 H 4 Z" /><path d="M15.5 9 a 4 4 0 0 1 0 6 M18 6.5 a 7.5 7.5 0 0 1 0 11" /></I>,
  speakerOff: (s) => <I size={s}><path d="M4 9.5 H 7.5 L 12 5.5 V 18.5 L 7.5 14.5 H 4 Z" /><path d="M16 9.5 L 21 14.5 M21 9.5 L 16 14.5" /></I>,
  history: (s) => <I size={s}><path d="M4 12 a 8 8 0 1 0 2.4 -5.7" /><path d="M4 4 V 7 H 7" /><path d="M12 8 V 12 L 15 14" /></I>,
  plus: (s) => <I size={s}><path d="M12 5 V 19 M5 12 H 19" /></I>,
  collapse: (s) => <I size={s}><path d="M9 6 L 15 12 L 9 18" /></I>,
  copy: (s) => <I size={s}><rect x="8.5" y="8.5" width="11" height="11" rx="1.5" /><path d="M15.5 8.5 V 5.5 a 1 1 0 0 0 -1 -1 H 5.5 a 1 1 0 0 0 -1 1 V 14.5 a 1 1 0 0 0 1 1 H 8.5" /></I>,
  retry: (s) => <I size={s}><path d="M20 12 a 8 8 0 1 1 -2.4 -5.7" /><path d="M20 4 V 7.5 H 16.5" /></I>,
  check: (s) => <I size={s}><path d="M5 12.5 L 10 17.5 L 19 7" /></I>,
  canvas: (s) => <I size={s}><path d="M12 4 L 20 10 L 17 19 L 7 19 L 4 10 Z" /><circle cx="12" cy="4" r="1" fill="currentColor" /><circle cx="20" cy="10" r="1" fill="currentColor" /><circle cx="4" cy="10" r="1" fill="currentColor" /></I>,
  download: (s) => <I size={s}><path d="M12 4 V 15 M7 10.5 L 12 15.5 L 17 10.5" /><path d="M5 19.5 H 19" /></I>,
  key: (s) => <I size={s}><circle cx="8" cy="15" r="4" /><path d="M11 12 L 20 3 M17 6 L 19.5 8.5 M14.5 8.5 L 16.5 10.5" /></I>,
  warn: (s) => <I size={s}><path d="M12 3.5 L 21.5 20 H 2.5 Z" /><path d="M12 10 V 14" /><circle cx="12" cy="17" r="0.6" fill="currentColor" /></I>,
  offline: (s) => <I size={s}><path d="M2 8.5 a 15 15 0 0 1 20 0 M5 12 a 10 10 0 0 1 14 0 M8.5 15.5 a 5 5 0 0 1 7 0" /><circle cx="12" cy="19" r="0.8" fill="currentColor" /><path d="M3 3 L 21 21" /></I>,
  trash: (s) => <I size={s}><path d="M5 7 H 19 M10 7 V 4.5 H 14 V 7 M7 7 L 8 20 H 16 L 17 7" /></I>,
  close: (s) => <I size={s}><path d="M6 6 L 18 18 M18 6 L 6 18" /></I>,
  eye: (s) => <I size={s}><path d="M2.5 12 C 5 7, 8.5 5, 12 5 S 19 7, 21.5 12 C 19 17, 15.5 19, 12 19 S 5 17, 2.5 12 Z" /><circle cx="12" cy="12" r="3" /></I>,
};
