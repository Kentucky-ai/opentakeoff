// Monoline icon set. 24x24 grid, 1.5px stroke. The canvas tools keep the square-cap drafting
// look; the app-chrome icons below opt into round caps (`round`) so the shell reads softer.
import { ScanStar } from "./marks.jsx";

function I({ children, size = 24, stroke = 1.5, color = "currentColor", round = false }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke={color} strokeWidth={stroke}
      strokeLinecap={round ? "round" : "square"} strokeLinejoin={round ? "round" : "miter"} aria-hidden="true" focusable="false">
      {children}
    </svg>
  );
}

export const icons = {
  rfq: (s) => <I size={s}><rect x="3" y="5" width="18" height="14" rx="2" /><path d="m3 6 9 7 9-7" /></I>,
  purchaseOrder: (s) => <I size={s}><path d="M6 3h12v18l-3-2-3 2-3-2-3 2Z" /><path d="M9 7h6M9 11h6M9 15h3" /></I>,
  // the assistant — the scan star (brand/marks.jsx); key kept as `spline` for existing callers
  spline: (s = 24) => <ScanStar size={Math.round(s * 0.84)} style={{ margin: Math.round(s * 0.08) }} />,
  assistant: (s) => icons.spline(s),
  // ── app chrome (round caps) ──
  home: (s) => <I size={s} round><path d="M4 10.5 L 12 4 L 20 10.5 V 20 H 4 Z" /><path d="M10 20 V 14 H 14 V 20" /></I>,
  folder: (s) => <I size={s} round><path d="M3.5 6.5 a1.5 1.5 0 0 1 1.5 -1.5 H 9.5 L 11.5 7 H 19 a1.5 1.5 0 0 1 1.5 1.5 V 17.5 a1.5 1.5 0 0 1 -1.5 1.5 H 5 a1.5 1.5 0 0 1 -1.5 -1.5 Z" /></I>,
  library: (s) => <I size={s} round><path d="M4 4.5 V 19.5 M8 4.5 V 19.5" /><path d="M11.5 5.5 L 15.2 4.6 L 19.4 18.6 L 15.7 19.5 Z" /></I>,
  team: (s) => <I size={s} round><circle cx="9" cy="8.5" r="3.2" /><path d="M3 19.5 a6 6 0 0 1 12 0" /><path d="M15.5 5.6 a3 3 0 0 1 0 5.8 M17.5 14 a5.5 5.5 0 0 1 3.5 5.5" /></I>,
  user: (s) => <I size={s} round><circle cx="12" cy="8.5" r="3.6" /><path d="M5 20 a7 7 0 0 1 14 0" /></I>,
  building: (s) => <I size={s} round><path d="M5 20.5 V 4.5 H 14 V 20.5 M14 9.5 H 19 V 20.5 M3.5 20.5 H 20.5" /><path d="M8 8 H 11 M8 11.5 H 11 M8 15 H 11" /></I>,
  key: (s) => <I size={s} round><circle cx="8" cy="15" r="4" /><path d="M11 12 L 20 3 M17 6 L 19.5 8.5 M14.5 8.5 L 16.5 10.5" /></I>,
  help: (s) => <I size={s} round><circle cx="12" cy="12" r="8.5" /><path d="M9.6 9.6 a2.5 2.5 0 1 1 3.4 2.3 c -.7 .3 -1 .8 -1 1.6 V 14" /><circle cx="12" cy="17" r=".6" fill="currentColor" /></I>,
  feedback: (s) => <I size={s} round><path d="M4.5 6 a1.5 1.5 0 0 1 1.5 -1.5 H 18 a1.5 1.5 0 0 1 1.5 1.5 V 15 a1.5 1.5 0 0 1 -1.5 1.5 H 10 L 6 19.5 V 16.5 a1.5 1.5 0 0 1 -1.5 -1.5 Z" /><path d="M8.5 9 H 15.5 M8.5 12 H 13" /></I>,
  more: (s) => <I size={s} round><circle cx="5.5" cy="12" r="1.2" fill="currentColor" stroke="none" /><circle cx="12" cy="12" r="1.2" fill="currentColor" stroke="none" /><circle cx="18.5" cy="12" r="1.2" fill="currentColor" stroke="none" /></I>,
  edit: (s) => <I size={s} round><path d="M4 20h4L19 9l-4-4L4 16z" /><path d="M13.5 6.5l4 4" /></I>,
  trash: (s) => <I size={s} round><path d="M4.5 6.5 H 19.5 M9.5 6.5 V 4.5 H 14.5 V 6.5 M6.5 6.5 L 7.5 19.5 H 16.5 L 17.5 6.5" /><path d="M10.5 10 V 16 M13.5 10 V 16" /></I>,
  refresh: (s) => <I size={s} round><path d="M19.5 12 a7.5 7.5 0 1 1 -2.2 -5.3" /><path d="M19.5 4.5 V 8.5 H 15.5" /></I>,
  inbox: (s) => <I size={s} round><path d="M4 13.5 L 6.5 5.5 a1.5 1.5 0 0 1 1.4 -1 H 16.1 a1.5 1.5 0 0 1 1.4 1 L 20 13.5 V 18 a1.5 1.5 0 0 1 -1.5 1.5 H 5.5 A1.5 1.5 0 0 1 4 18 Z" /><path d="M4 13.5 H 8.5 L 10 16 H 14 L 15.5 13.5 H 20" /></I>,
  paperclip: (s) => <I size={s} round><path d="M16.5 7.5 L 9.6 14.4 a1.8 1.8 0 0 0 2.5 2.5 L 18.4 10.6 a3.6 3.6 0 0 0 -5.1 -5.1 L 6.6 12.2 a5.4 5.4 0 0 0 7.6 7.6 L 19.5 14.5" /></I>,
  info: (s) => <I size={s} round><circle cx="12" cy="12" r="8.5" /><path d="M12 11 V 16.5" /><circle cx="12" cy="7.8" r=".6" fill="currentColor" /></I>,
  logout: (s) => <I size={s} round><path d="M14 4.5 H 18.5 a1 1 0 0 1 1 1 V 18.5 a1 1 0 0 1 -1 1 H 14" /><path d="M10 8 L 6 12 L 10 16 M6 12 H 15.5" /></I>,
  sun: (s) => <I size={s} round><circle cx="12" cy="12" r="3.8" /><path d="M12 3 V 4.8 M12 19.2 V 21 M3 12 H 4.8 M19.2 12 H 21 M5.6 5.6 L 6.9 6.9 M17.1 17.1 L 18.4 18.4 M5.6 18.4 L 6.9 17.1 M17.1 6.9 L 18.4 5.6" /></I>,
  moon: (s) => <I size={s} round><path d="M19.5 14.5 A 8 8 0 1 1 9.5 4.5 a 6.3 6.3 0 0 0 10 10 Z" /></I>,
  monitor: (s) => <I size={s} round><rect x="3.5" y="4.5" width="17" height="11.5" rx="1.5" /><path d="M9 20 H 15 M12 16 V 20" /></I>,
  download: (s) => <I size={s} round><path d="M12 4.5 V 15.5 M7.5 11 L 12 15.5 L 16.5 11" /><path d="M4.5 14.5 V 18.5 a1.5 1.5 0 0 0 1.5 1.5 H 18 a1.5 1.5 0 0 0 1.5 -1.5 V 14.5" /></I>,
  upload: (s) => <I size={s} round><path d="M12 15.5 V 4.5 M7.5 9 L 12 4.5 L 16.5 9" /><path d="M4.5 14.5 V 18.5 a1.5 1.5 0 0 0 1.5 1.5 H 18 a1.5 1.5 0 0 0 1.5 -1.5 V 14.5" /></I>,
  chevronUpDown: (s) => <I size={s} round><path d="M8 9.5 L 12 5.5 L 16 9.5 M8 14.5 L 12 18.5 L 16 14.5" /></I>,
  menu: (s) => <I size={s} round><path d="M4 7 H 20 M4 12 H 20 M4 17 H 20" /></I>,
  sidebar: (s) => <I size={s} round><rect x="3.5" y="4.5" width="17" height="15" rx="2" /><path d="M9.5 4.5 V 19.5" /></I>,
  calendar: (s) => <I size={s} round><rect x="3.5" y="5" width="17" height="15" rx="2" /><path d="M3.5 10 H 20.5 M8 3 V 6.5 M16 3 V 6.5" /></I>,
  list: (s) => <I size={s} round><path d="M9 6.5 H 20 M9 12 H 20 M9 17.5 H 20" /><circle cx="4.8" cy="6.5" r=".9" fill="currentColor" /><circle cx="4.8" cy="12" r=".9" fill="currentColor" /><circle cx="4.8" cy="17.5" r=".9" fill="currentColor" /></I>,
  archive: (s) => <I size={s} round><rect x="3.5" y="4.5" width="17" height="4.5" rx="1" /><path d="M5 9 V 18.5 a1.5 1.5 0 0 0 1.5 1.5 H 17.5 a1.5 1.5 0 0 0 1.5 -1.5 V 9 M10 13 H 14" /></I>,
  sliders: (s) => <I size={s} round><path d="M4 7 H 13 M17 7 H 20 M4 17 H 7 M11 17 H 20" /><circle cx="15" cy="7" r="2" /><circle cx="9" cy="17" r="2" /></I>,
  sparkle: (s) => icons.spline(s),
  shield: (s) => <I size={s} round><path d="M12 3.5 L 19 6 V 11.5 c 0 4.3 -3 7.5 -7 9 c -4 -1.5 -7 -4.7 -7 -9 V 6 Z" /><path d="M9 12 L 11.2 14.2 L 15.2 10" /></I>,
  lock: (s) => <I size={s} round><rect x="5.5" y="10.5" width="13" height="9.5" rx="1.5" /><path d="M8.5 10.5 V 7.5 a3.5 3.5 0 0 1 7 0 V 10.5" /></I>,
  unlock: (s) => <I size={s} round><rect x="5.5" y="10.5" width="13" height="9.5" rx="1.5" /><path d="M8.5 10.5 V 7.5 a3.5 3.5 0 0 1 6.8 -1.2" /></I>,
  eye: (s) =><I size={s} round><path d="M2.5 12 C 5 7, 8.5 5, 12 5 S 19 7, 21.5 12 C 19 17, 15.5 19, 12 19 S 5 17, 2.5 12 Z" /><circle cx="12" cy="12" r="3" /></I>,
  eyeOff: (s) => <I size={s} round><path d="M4 4 L 20 20" /><path d="M9.9 5.3 A 9.9 9.9 0 0 1 12 5 c 3.5 0 7 2 9.5 7 a 15 15 0 0 1 -2.6 3.6 M6.1 6.9 C 4.7 8 3.5 9.7 2.5 12 c 2.5 5 6 7 9.5 7 c 1.6 0 3.2 -.4 4.6 -1.3" /><path d="M9.9 9.9 a3 3 0 0 0 4.2 4.2" /></I>,
  arrowRight: (s) => <I size={s} round><path d="M5 12 H 19 M13 6 L 19 12 L 13 18" /></I>,
  external: (s) => <I size={s} round><path d="M14 4.5 H 19.5 V 10 M19.5 4.5 L 11 13" /><path d="M17 14 V 18.5 a1 1 0 0 1 -1 1 H 5.5 a1 1 0 0 1 -1 -1 V 8 a1 1 0 0 1 1 -1 H 10" /></I>,
  warning: (s) => <I size={s} round><path d="M12 4 L 21 19.5 H 3 Z" /><path d="M12 10 V 14" /><circle cx="12" cy="16.8" r=".6" fill="currentColor" /></I>,
  spec: (s) => <I size={s}><path d="M5 3 H 16 L 19 6 V 21 H 5 Z" /><line x1="8" y1="9" x2="16" y2="9" /><line x1="8" y1="13" x2="16" y2="13" /><line x1="8" y1="17" x2="13" y2="17" /></I>,
  document: (s) => <I size={s}><path d="M6 3 H 16 L 19 6 V 21 H 6 Z" /><path d="M16 3 V 6 H 19" /><line x1="9" y1="12" x2="16" y2="12" /><line x1="9" y1="16" x2="16" y2="16" /></I>,
  risk: (s) => <I size={s}><path d="M12 3 L 22 20 H 2 Z" /><line x1="12" y1="10" x2="12" y2="15" /><circle cx="12" cy="18" r="0.8" fill="currentColor" /></I>,
  agent: (s) => <I size={s}><circle cx="12" cy="9" r="3.5" /><path d="M5 21 V 19 a 7 7 0 0 1 14 0 V 21" /><path d="M16 7 L 18 5 M 8 7 L 6 5" /></I>,
  robot: (s) => <I size={s} round><rect x="5" y="7" width="14" height="13" rx="2" /><path d="M12 7 V 4 M2 11 V 16 M22 11 V 16 M9 16 H15" /><circle cx="12" cy="3" r="1" /><circle cx="9" cy="12" r="1" /><circle cx="15" cy="12" r="1" /></I>,
  audit: (s) => <I size={s}><rect x="3" y="3" width="18" height="18" /><path d="M7 12 L 10 15 L 17 8" /></I>,
  field: (s) => <I size={s}><path d="M12 3 V 21" /><circle cx="12" cy="9" r="3" /><path d="M9 19 H 15" /></I>,
  product: (s) => <I size={s}><rect x="3" y="7" width="18" height="13" /><path d="M3 7 L 12 3 L 21 7" /><line x1="12" y1="3" x2="12" y2="20" /></I>,
  database: (s) => <I size={s}><ellipse cx="12" cy="5.5" rx="8" ry="2.5" /><path d="M4 5.5 V 12 C 4 13.5, 7.5 14.5, 12 14.5 S 20 13.5, 20 12 V 5.5" /><path d="M4 12 V 18.5 C 4 20, 7.5 21, 12 21 S 20 20, 20 18.5 V 12" /></I>,
  search: (s) => <I size={s}><circle cx="10" cy="10" r="6" /><line x1="14.5" y1="14.5" x2="20" y2="20" /></I>,
  settings: (s) => <I size={s}><circle cx="12" cy="12" r="3" /><path d="M12 3 V 6 M12 18 V 21 M3 12 H 6 M18 12 H 21 M5.5 5.5 L 7.5 7.5 M16.5 16.5 L 18.5 18.5 M5.5 18.5 L 7.5 16.5 M16.5 7.5 L 18.5 5.5" /></I>,
  takeoff: (s) => <I size={s}><rect x="3" y="3" width="18" height="18" /><line x1="3" y1="9" x2="21" y2="9" /><line x1="9" y1="3" x2="9" y2="21" /><circle cx="15" cy="15" r="1.2" fill="currentColor" /></I>,
  plus: (s) => <I size={s}><line x1="12" y1="5" x2="12" y2="19" /><line x1="5" y1="12" x2="19" y2="12" /></I>,

  // ── takeoff canvas set — drafting monoline, vertex-dot motif on measure tools ──
  pan: (s) => <I size={s}><path d="M12 2 V 22 M2 12 H 22" /><path d="M12 2 L 9.6 4.4 M12 2 L 14.4 4.4 M12 22 L 9.6 19.6 M12 22 L 14.4 19.6 M2 12 L 4.4 9.6 M2 12 L 4.4 14.4 M22 12 L 19.6 9.6 M22 12 L 19.6 14.4" /></I>,
  select: (s) => <I size={s}><path d="M7 3 L 7 17 L 11 13.5 L 13.5 19.2 L 16 18 L 13.5 12.5 L 18.5 12 Z" /></I>,
  calibrate: (s) => <I size={s}><circle cx="12" cy="4.6" r="1.4" /><path d="M11.2 5.9 L 7 19 M12.8 5.9 L 17 19" /><path d="M5.8 17.4 L 8.2 18.4 M18.2 17.4 L 15.8 18.4" /></I>,
  // a sheet with an inset detail drawn at its own scale (regional scales)
  regionScale: (s) => <I size={s}><rect x="3" y="4" width="18" height="16" rx="1.2" /><rect x="11.5" y="10.5" width="7" height="7" strokeDasharray="2.2 1.6" /><path d="M6 8 H 9.5" /></I>,
  scaleRule: (s) => <I size={s}><rect x="2.5" y="9" width="19" height="6" /><path d="M6.5 9 V 12 M10.5 9 V 13.8 M14.5 9 V 12 M18.5 9 V 13.8" /></I>,
  area: (s) => <I size={s}><path d="M12 4 L 20 10 L 17 19 L 7 19 L 4 10 Z" /><circle cx="12" cy="4" r="1.1" fill="currentColor" /><circle cx="20" cy="10" r="1.1" fill="currentColor" /><circle cx="17" cy="19" r="1.1" fill="currentColor" /><circle cx="7" cy="19" r="1.1" fill="currentColor" /><circle cx="4" cy="10" r="1.1" fill="currentColor" /></I>,
  rectTool: (s) => <I size={s}><rect x="4" y="6" width="16" height="12" /><circle cx="4" cy="6" r="1.1" fill="currentColor" /><circle cx="20" cy="6" r="1.1" fill="currentColor" /><circle cx="20" cy="18" r="1.1" fill="currentColor" /><circle cx="4" cy="18" r="1.1" fill="currentColor" /></I>,
  linear: (s) => <I size={s}><path d="M3 17 L 9 9 L 15 13 L 21 5" /><circle cx="3" cy="17" r="1.1" fill="currentColor" /><circle cx="9" cy="9" r="1.1" fill="currentColor" /><circle cx="15" cy="13" r="1.1" fill="currentColor" /><circle cx="21" cy="5" r="1.1" fill="currentColor" /></I>,
  curve: (s) => <I size={s}><path d="M3 18 C 8 18, 8 6, 12.5 6 C 17 6, 17 13, 21 13" /><circle cx="3" cy="18" r="1.1" fill="currentColor" /><circle cx="12.5" cy="6" r="1.1" fill="currentColor" /><circle cx="21" cy="13" r="1.1" fill="currentColor" /></I>,
  surface: (s) => <I size={s}><line x1="3" y1="20" x2="21" y2="20" /><path d="M8 20 V 7 H 16 V 20" /><path d="M12 16.5 V 10 M12 10 L 10.2 11.8 M12 10 L 13.8 11.8" /></I>,
  count: (s) => <I size={s}><rect x="4" y="4" width="4.5" height="4.5" fill="currentColor" stroke="none" /><rect x="15" y="5.5" width="4.5" height="4.5" fill="currentColor" stroke="none" /><rect x="6.5" y="13.5" width="4.5" height="4.5" fill="currentColor" stroke="none" /><rect x="15" y="15" width="4.5" height="4.5" /></I>,
  scissors: (s) => <I size={s}><circle cx="6" cy="6" r="3" /><circle cx="6" cy="18" r="3" /><path d="M8.2 8.2 L 20 20 M8.2 15.8 L 20 4" /></I>,
  deduct: (s) => <I size={s}><path d="M12 4 L 20 10 L 17 19 L 7 19 L 4 10 Z" /><line x1="9" y1="13" x2="15" y2="13" /></I>,
  deductRect: (s) => <I size={s}><rect x="4" y="6" width="16" height="12" /><line x1="9" y1="12" x2="15" y2="12" /></I>,
  traceLine: (s) => <I size={s}><path d="M3 18 H 11 V 8 H 21" /><circle cx="11" cy="13" r="2.2" fill="currentColor" /><path d="M14.5 15.5 L 18 19" /></I>,
  snap: (s) => <I size={s}><path d="M7 4 V 12 a 5 5 0 0 0 10 0 V 4" /><path d="M7 4 H 10.5 M13.5 4 H 17" /><path d="M7 7.5 H 10.5 M13.5 7.5 H 17" /><circle cx="12" cy="20.6" r="0.9" fill="currentColor" /></I>,
  angle: (s) => <I size={s}><path d="M4 19 H 20" /><path d="M4 19 L 17 6" /><path d="M12 19 a 8 8 0 0 0 -2.3 -5.7" /></I>,
  cloud: (s) => <I size={s}><path d="M6 9 a2.3 2.3 0 0 1 4 -1.4 a2.3 2.3 0 0 1 4 0 a2.3 2.3 0 0 1 4 1.4 a2.3 2.3 0 0 1 0.4 3 a2.3 2.3 0 0 1 -0.4 3 a2.3 2.3 0 0 1 -4 1.4 a2.3 2.3 0 0 1 -4 0 a2.3 2.3 0 0 1 -4 -1.4 a2.3 2.3 0 0 1 -0.4 -3 a2.3 2.3 0 0 1 0.4 -3 Z" /></I>,
  callout: (s) => <I size={s}><circle cx="6" cy="17" r="1.1" fill="currentColor" /><line x1="6.8" y1="16.2" x2="13" y2="10" /><rect x="13" y="5.5" width="8" height="6" /></I>,
  dimension: (s) => <I size={s}><line x1="3" y1="12" x2="21" y2="12" /><line x1="3" y1="8" x2="3" y2="16" /><line x1="21" y1="8" x2="21" y2="16" /><path d="M1.8 13.4 L 4.2 10.6 M19.8 13.4 L 22.2 10.6" /></I>,
  image: (s) => <I size={s}><rect x="3" y="5" width="18" height="14" /><circle cx="8.5" cy="10.5" r="1.7" /><path d="M3 16 L 9 11 L 13 14.5 L 16.5 11.5 L 21 16" /></I>,
  textNote: (s) => <I size={s}><path d="M5 5 H 19 M5 5 V 7.5 M19 5 V 7.5 M12 5 V 19 M9.5 19 H 14.5" /></I>,
  copy: (s) => <I size={s}><rect x="8" y="8" width="12" height="12" /><path d="M16 8 V 4 H 4 V 16 H 8" /></I>,
  paste: (s) => <I size={s}><rect x="5" y="5" width="14" height="16" /><rect x="9" y="3" width="6" height="4" /><line x1="9" y1="12" x2="15" y2="12" /><line x1="9" y1="16" x2="15" y2="16" /></I>,
  duplicate: (s) => <I size={s}><rect x="8" y="8" width="12" height="12" /><path d="M16 8 V 4 H 4 V 16 H 8" /><path d="M12 14 H 16 M14 12 V 16" /></I>,
  undo: (s) => <I size={s}><path d="M9 5 L 5 9 L 9 13" /><path d="M5 9 H 14.5 a 4.8 4.8 0 0 1 0 9.6 H 8" /></I>,
  // UI rewrite 2026-10-30 (audit #15, #51): redo mirrors undo; the three Check tools that reused Count / Linear / Trace
  // glyphs get their own — a boxed seed with found copies, a run between two snapped ends, a run lit under a pointer.
  redo: (s) => <I size={s}><path d="M15 5 L 19 9 L 15 13" /><path d="M19 9 H 9.5 a 4.8 4.8 0 0 0 0 9.6 H 16" /></I>,
  symbolSweep: (s) => <I size={s}><rect x="3" y="3" width="7" height="7" strokeDasharray="2 1.5" /><circle cx="6.5" cy="6.5" r="1.4" fill="currentColor" /><circle cx="16.5" cy="7" r="1.4" fill="currentColor" /><circle cx="7" cy="17" r="1.4" fill="currentColor" /><circle cx="17" cy="17" r="1.4" fill="currentColor" /><path d="M12 6.5 H 14 M6.5 12 V 14" /></I>,
  runPoint: (s) => <I size={s}><path d="M4 18 H 10 V 7 H 20" /><circle cx="4" cy="18" r="2.2" /><circle cx="20" cy="7" r="2.2" /></I>,
  runPick: (s) => <I size={s}><path d="M3 15 H 12 V 5 H 21" strokeWidth="2.6" /><path d="M13.5 13 L 19 18.5 M13.5 13 V 18 M13.5 13 H 18.5" /></I>,
  keyboard: (s) => <I size={s}><rect x="2.5" y="6" width="19" height="12" rx="1.5" /><path d="M6 10 H 7 M9.5 10 H 10.5 M13 10 H 14 M16.5 10 H 17.5 M6 13.5 H 7 M17 13.5 H 18 M9 14 H 15" /></I>,
  check: (s) => <I size={s}><path d="M5 13 L 10 18 L 19 7" /></I>,
  sheets: (s) => <I size={s}><rect x="4" y="4" width="7" height="7" /><rect x="13" y="4" width="7" height="7" /><rect x="4" y="13" width="7" height="7" /><rect x="13" y="13" width="7" height="7" /></I>,
  layers: (s) => <I size={s} round><path d="M12 4 L 21 9 L 12 14 L 3 9 Z" /><path d="M3 13 L 12 18 L 21 13" /></I>,
  sideBySide: (s) => <I size={s}><rect x="4" y="5" width="7" height="14" /><rect x="13" y="5" width="7" height="14" /></I>,
  close: (s) => <I size={s}><path d="M6 6 L 18 18 M18 6 L 6 18" /></I>,
  chevronDown: (s) => <I size={s}><path d="M6 9 L 12 15 L 18 9" /></I>,
  chevronLeft: (s) => <I size={s}><path d="M15 6 L 9 12 L 15 18" /></I>,
  chevronRight: (s) => <I size={s}><path d="M9 6 L 15 12 L 9 18" /></I>,
  fit: (s) => <I size={s}><path d="M4 8 V 4 H 8 M16 4 H 20 V 8 M20 16 V 20 H 16 M8 20 H 4 V 16" /></I>,
  zoomIn: (s) => <I size={s}><circle cx="10" cy="10" r="6" /><line x1="14.5" y1="14.5" x2="20" y2="20" /><path d="M10 7.5 V 12.5 M7.5 10 H 12.5" /></I>,
  zoomOut: (s) => <I size={s}><circle cx="10" cy="10" r="6" /><line x1="14.5" y1="14.5" x2="20" y2="20" /><path d="M7.5 10 H 12.5" /></I>,
  markup: (s) => <I size={s}><path d="M12 3 L 17 10 L 12 21 L 7 10 Z" /><line x1="12" y1="3" x2="12" y2="12.5" /><circle cx="12" cy="13" r="1" fill="currentColor" /></I>,
  // stamp — a press-down rubber stamp over its impression line (the tool-chest motif)
  stamp: (s) => <I size={s}><rect x="8" y="3" width="8" height="6" rx="1" /><path d="M6 15 L 9 9 H 15 L 18 15 Z" /><line x1="4" y1="19" x2="20" y2="19" /></I>,
  // approve — the circular approval seal with its check (the on-canvas glyph in miniature)
  approve: (s) => <I size={s}><circle cx="12" cy="12" r="8.5" /><path d="M8.2 12.4 L 11 15.2 L 16 9.4" /></I>,
  takeoffs: (s) => <I size={s}><rect x="4" y="5" width="3" height="3" fill="currentColor" stroke="none" /><line x1="10" y1="6.5" x2="20" y2="6.5" /><rect x="4" y="10.5" width="3" height="3" fill="currentColor" stroke="none" /><line x1="10" y1="12" x2="20" y2="12" /><rect x="4" y="16" width="3" height="3" fill="currentColor" stroke="none" /><line x1="10" y1="17.5" x2="20" y2="17.5" /></I>,
  revisions: (s) => <I size={s}><circle cx="12" cy="12" r="8" /><path d="M12 7.5 V 12 L 15.4 14" /><circle cx="12" cy="12" r="0.9" fill="currentColor" /></I>,
  flag: (s) => <I size={s}><line x1="6" y1="3" x2="6" y2="21" /><path d="M6 4 H 18 L 15 8 L 18 12 H 6" /></I>,
  highlighter: (s) => <I size={s}><path d="M5 21 L8.5 17.5 M8.5 17.5 L6.8 14 L14 6.8 L17.2 10 L10 17.2 Z M14 6.8 L15.8 5 L19 8.2 L17.2 10" /></I>,
  zone: (s) => <I size={s}><path d="M4 4 H 8 M11 4 H 15 M18 4 H 20 V 6 M20 9 H 20 V 13 M20 16 V 20 H 17 M14 20 H 10 M7 20 H 4 V 16 M4 13 V 9 M4 6 V 4" /><circle cx="12" cy="12" r="2.2" fill="currentColor" stroke="none" /></I>,
  target: (s) => <I size={s}><circle cx="12" cy="12" r="6" /><path d="M12 3 V 7 M12 17 V 21 M3 12 H 7 M17 12 H 21" /><circle cx="12" cy="12" r="1" fill="currentColor" /></I>,
  height: (s) => <I size={s}><line x1="6" y1="4" x2="18" y2="4" /><line x1="6" y1="20" x2="18" y2="20" /><path d="M12 6.5 V 17.5 M12 6.5 L 9.8 8.7 M12 6.5 L 14.2 8.7 M12 17.5 L 9.8 15.3 M12 17.5 L 14.2 15.3" /></I>,
  thickness: (s) => <I size={s}><line x1="5" y1="5" x2="5" y2="19" /><line x1="19" y1="5" x2="19" y2="19" /><path d="M7.5 12 H 16.5 M7.5 12 L 9.7 9.8 M7.5 12 L 9.7 14.2 M16.5 12 L 14.3 9.8 M16.5 12 L 14.3 14.2" /></I>,
  oneClick: (s) => <I size={s}><path d="M9 3 H 3 V 9" /><path d="M15 3 H 21 V 9" /><path d="M3 15 V 21 H 9" /><path d="M21 15 V 21 H 15" /><path d="M12 7.4 L 13.2 10.8 L 16.6 12 L 13.2 13.2 L 12 16.6 L 10.8 13.2 L 7.4 12 L 10.8 10.8 Z" /></I>,
  hiRes: (s) => <I size={s}><rect x="3" y="5" width="18" height="14" /><path d="M7 15 V 9 M7 12 H 10.5 M10.5 9 V 15" /><path d="M14 9 V 15 M14 9 H 15.6 A 3 3 0 0 1 15.6 15 H 14" /></I>,
  // pushpin / thumbtack — the quick-access palette "pin this condition" action.
  // Cap bar at top, tapered body to a collar, needle to the point.
  pin: (s) => <I size={s}><line x1="8" y1="3" x2="16" y2="3" /><path d="M10 3 V 8 L 7 11 H 17 L 14 8 V 3" /><line x1="12" y1="11" x2="12" y2="20" /></I>,
  // flip selection — a shape and its filled mirror image about a dashed axis
  flipH: (s) => <I size={s}><path d="M9 6 L 3 18 H 9 Z" /><path d="M15 6 L 21 18 H 15 Z" fill="currentColor" stroke="none" /><path d="M12 3 V 5.5 M12 8 V 10.5 M12 13 V 15.5 M12 18 V 20.5" /></I>,
  flipV: (s) => <I size={s}><path d="M6 9 L 18 3 V 9 Z" /><path d="M6 15 L 18 21 V 15 Z" fill="currentColor" stroke="none" /><path d="M3 12 H 5.5 M8 12 H 10.5 M13 12 H 15.5 M18 12 H 20.5" /></I>,
  // focus mode — four arrows closing in on a solid selection (chrome collapsed, zoomed to what is selected). Deliberately
  // nothing like `fit` (corner brackets, the whole sheet) or `target` (a ring and ticks): the two sat side by side as
  // near-identical bracket glyphs (OpenTakeoff #676)
  focus: (s) => <I size={s}><rect x="9.5" y="9.5" width="5" height="5" fill="currentColor" stroke="none" /><path d="M12 2.5 V 7 M9.8 4.8 L 12 7 L 14.2 4.8 M12 21.5 V 17 M9.8 19.2 L 12 17 L 14.2 19.2 M2.5 12 H 7 M4.8 9.8 L 7 12 L 4.8 14.2 M21.5 12 H 17 M19.2 9.8 L 17 12 L 19.2 14.2" /></I>,
};

export function Icon({ name, size = 18 }) {
  const fn = icons[name] || icons.spec;
  return fn(size);
}
