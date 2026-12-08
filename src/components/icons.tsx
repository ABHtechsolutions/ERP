// Minimal animated icons: bold solid shapes with cut-out details, drawn as plain SVG with CSS motion (no player, no packages, no files).
// The body takes the text colour; the one small part that moves takes the accent. Each icon plays once when its link or button is
// hovered, focused or becomes the current page, and never when the person prefers reduced motion (see "ai-" in globals.css).
// Icons are decoration: the words next to them (or an aria-label on the link) carry the meaning.
import type { ReactNode } from "react";

export const iconNames = ["bell", "book", "books", "box", "building", "bus", "calendar", "camera", "cap", "case", "chat", "check", "clock", "coin", "exam", "folder", "form", "gear", "gift", "grid", "home", "hotel", "idcard", "lifebuoy", "mail", "medal", "megaphone", "moon", "person", "quiz", "request", "search", "star", "sun", "ticket"] as const;
export type IconName = (typeof iconNames)[number];

const AC = "var(--ai-ac)";
const ON = "var(--color-on-blue)";
const m = (name: string) => `ai-m ai-${name}`;

type P = [number, number];
const f = (n: number) => +n.toFixed(2);
/** A rounded rectangle as a path, so it can also be cut out of a bigger shape (fill-rule evenodd). */
const rr = (x: number, y: number, w: number, h: number, r = 1) =>
  `M${x + r} ${y}h${w - 2 * r}a${r} ${r} 0 0 1 ${r} ${r}v${h - 2 * r}a${r} ${r} 0 0 1 ${-r} ${r}h${-(w - 2 * r)}a${r} ${r} 0 0 1 ${-r} ${-r}v${-(h - 2 * r)}a${r} ${r} 0 0 1 ${r} ${-r}z`;
const ci = (cx: number, cy: number, r: number) => `M${cx - r} ${cy}a${r} ${r} 0 1 0 ${2 * r} 0a${r} ${r} 0 1 0 ${-2 * r} 0z`;
/** A stroke turned into an outline, so a line can be cut out of a solid shape. */
const band = (pts: P[], w: number) => {
  const h = w / 2, L: P[] = [], R: P[] = [];
  pts.forEach((p, i) => {
    const a = pts[Math.max(0, i - 1)], b = pts[Math.min(pts.length - 1, i + 1)];
    let dx = b[0] - a[0], dy = b[1] - a[1];
    const l = Math.hypot(dx, dy) || 1; dx /= l; dy /= l;
    L.push([p[0] - dy * h, p[1] + dx * h]); R.push([p[0] + dy * h, p[1] - dx * h]);
  });
  return "M" + [...L, ...R.reverse()].map((p) => `${f(p[0])} ${f(p[1])}`).join("L") + "Z";
};
const arcPts = (cx: number, cy: number, r: number, a0: number, a1: number, n = 18): P[] =>
  Array.from({ length: n + 1 }, (_, i) => { const a = ((a0 + ((a1 - a0) * i) / n) * Math.PI) / 180; return [cx + r * Math.cos(a), cy + r * Math.sin(a)] as P; });
const starPts = (cx: number, cy: number, ro: number, ri: number, n = 5) =>
  "M" + Array.from({ length: 2 * n }, (_, i) => { const a = ((-90 + (i * 180) / n) * Math.PI) / 180, r = i % 2 ? ri : ro; return `${f(cx + r * Math.cos(a))} ${f(cy + r * Math.sin(a))}`; }).join("L") + "Z";
const E = (d: string) => <path fillRule="evenodd" d={d} />;
const pencil = <path d="M10.5 13.6 11.5 10.3 17.9 3.9l2.2 2.2-6.4 6.4z" fill={AC} stroke={AC} strokeWidth="1" strokeLinejoin="round" />;

const art: Record<IconName, ReactNode> = {
  home: (<>
    <g className={m("hop")}>{E(rr(3, 3, 18, 14.5, 5) + rr(8.2, 7, 2.1, 5.4, 1.05) + rr(13.7, 7, 2.1, 5.4, 1.05))}</g>
    <path d={rr(8, 18.8, 8, 2.7, 1.35)} />
  </>),
  search: (<g className={m("tilt")}>
    {E(ci(10.5, 10.5, 8) + ci(10.5, 10.5, 4.6))}
    <path d="m17 17 3.6 3.6" stroke={AC} strokeWidth="3.4" strokeLinecap="round" />
  </g>),
  book: (<>
    {E(rr(3.5, 2.5, 13.5, 19, 3.5) + rr(7, 7, 6.5, 1.8, 0.9) + rr(7, 10.6, 4.2, 1.8, 0.9))}
    <g className={m("write")}>{pencil}</g>
  </>),
  box: (<>
    {E(rr(3, 9.5, 18, 11, 3.2) + rr(9, 13.2, 6, 2, 1))}
    <g className={m("lift")}><path d={rr(6, 3.6, 4.8, 6, 1.3) + rr(12.6, 2, 4.8, 7.6, 1.3)} fill={AC} /></g>
  </>),
  form: (<>
    {E(rr(4.5, 4, 15, 17.5, 3.8) + rr(8, 10, 8, 1.8, 0.9) + rr(8, 13.5, 8, 1.8, 0.9) + rr(8, 17, 5, 1.8, 0.9))}
    <path className={m("hop")} d={rr(8.2, 2, 7.6, 4.4, 2)} fill={AC} />
  </>),
  coin: (<>
    {E(ci(12, 12, 9.5) + ci(12, 12, 7.3))}
    <g className={m("flip")}><path d="M8.6 7.6h6.8M8.6 11h6.8M9 11c3.8 0 3.8-3.4 0-3.4M9 11l5.4 5.6" stroke={AC} strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" fill="none" /></g>
  </>),
  calendar: (<>
    {E(rr(3.5, 4.5, 17, 16.5, 4.2) + band([[7.8, 14.4], [10.6, 17], [16.2, 11.2]], 2))}
    <g className={m("hop")}><path d={rr(7.2, 2, 2.2, 4.6, 1.1) + rr(14.6, 2, 2.2, 4.6, 1.1)} fill={AC} /></g>
  </>),
  building: (<>
    <path d={rr(3.5, 18.6, 17, 2.6, 1.1) + rr(5.2, 11, 2.7, 6.4, 1.2) + rr(9.1, 11, 2.7, 6.4, 1.2) + rr(13.1, 11, 2.7, 6.4, 1.2) + rr(16.9, 11, 2.7, 6.4, 1.2)} />
    <path className={m("hop")} d="M3.6 9.6 12 4l8.4 5.6z" fill={AC} stroke={AC} strokeWidth="1.4" strokeLinejoin="round" />
  </>),
  hotel: (<>
    {E(rr(4.5, 3, 10.5, 18, 2.2) + rr(7, 6, 2.2, 2.2, 0.6) + rr(10.4, 6, 2.2, 2.2, 0.6) + rr(7, 10, 2.2, 2.2, 0.6) + rr(10.4, 10, 2.2, 2.2, 0.6))}
    <path d={rr(14.5, 9.5, 5.5, 11.5, 2)} />
    <path className={m("lift")} d={rr(7.4, 15.6, 3.4, 5.4, 1)} fill={AC} />
  </>),
  mail: (<g className={m("lift")}>
    {E(rr(2.5, 5, 19, 14, 4.2) + "M4.3 7.4 12 13l7.7-5.6v2.4L12 15.4 4.3 9.8z")}
  </g>),
  grid: (<>
    <path d={rr(3.5, 3.5, 7.5, 7.5, 2.6) + rr(3.5, 13, 7.5, 7.5, 2.6) + rr(13, 13, 7.5, 7.5, 2.6)} />
    <path className={m("rot")} d={rr(13, 3.5, 7.5, 7.5, 2.6)} fill={AC} />
  </>),
  lifebuoy: (<>
    {E(ci(12, 12, 9.6) + ci(12, 12, 4.4))}
    <g className={m("spin")}><path d="M5.2 5.2 8.7 8.7M15.3 15.3 18.8 18.8M18.8 5.2 15.3 8.7M8.7 15.3 5.2 18.8" stroke={AC} strokeWidth="4.6" /></g>
  </>),
  gear: (<g className={m("spin")}>
    {E(ci(12, 12, 7.4) + ci(12, 12, 2.9))}
    {[0, 45, 90, 135, 180, 225, 270, 315].map((a) => <rect key={a} x="10.1" y="2.2" width="3.8" height="5.2" rx="1.4" transform={`rotate(${a} 12 12)`} />)}
  </g>),
  person: (<>
    <circle className={m("hop")} cx="12" cy="7.8" r="4.3" fill={AC} />
    <path d="M4.2 20.6c0-4.4 3.5-7 7.8-7s7.8 2.6 7.8 7c0 .5-.4.9-.9.9H5.1c-.5 0-.9-.4-.9-.9z" />
  </>),
  bell: (<>
    <g className={m("swing")}><path d="M12 2.6c.8 0 1.5.7 1.5 1.5v.5a6.3 6.3 0 0 1 4.6 6v3.3l1.7 2.6c.5.8 0 1.8-.9 1.8H5.1c-.9 0-1.4-1-.9-1.8L5.9 14v-3.4a6.3 6.3 0 0 1 4.6-6v-.5c0-.8.7-1.5 1.5-1.5z" /></g>
    <path d="M9.4 19.6h5.2a2.6 2.6 0 0 1-5.2 0z" fill={AC} />
  </>),
  check: (<g className={m("pop")}>{E(ci(12, 12, 9.5) + band([[7.6, 12.4], [10.6, 15.3], [16.6, 9]], 2.2))}</g>),
  medal: (<>
    <path d="M6.4 2.8h4.3l2.1 6.4-3.2 1.7zM17.6 2.8h-4.3l-2.1 6.4 3.2 1.7z" fill={AC} />
    <g className={m("pop")}>{E(ci(12, 15, 6.4) + starPts(12, 15, 3.4, 1.5))}</g>
  </>),
  megaphone: (<>
    <path d="M3.4 9.6v4.8a1.6 1.6 0 0 0 1.6 1.6h1.6l1 3.6a1 1 0 0 0 1 .8h1.2a1 1 0 0 0 1-1.2L9.8 16l5.2 3.2V4.8L9.4 8H5a1.6 1.6 0 0 0-1.6 1.6z" />
    <path className={m("pulse")} d="M18.2 9a4.2 4.2 0 0 1 0 6M20.7 6.4a7.8 7.8 0 0 1 0 11.2" stroke={AC} strokeWidth="1.9" strokeLinecap="round" fill="none" />
  </>),
  quiz: (<g className={m("hop")}>{E(rr(4.5, 2.5, 15, 19, 4.2) + band([...arcPts(12, 9.2, 2.7, 200, 340, 12), [14.7, 11.4], [12, 13.4]], 1.9) + ci(12, 17.2, 1.15))}</g>),
  exam: (<>
    {E(rr(3.5, 2.5, 13, 19, 3.8) + rr(6.5, 7, 7, 1.8, 0.9) + rr(6.5, 10.6, 4.4, 1.8, 0.9))}
    <g className={m("write")}><path d="m20.4 12.6-5.2 5.2-.7 3 3-.7 5.2-5.2z" fill={AC} stroke={AC} strokeWidth="1" strokeLinejoin="round" transform="translate(-1.6 -1.6)" /></g>
  </>),
  request: (<>
    {E("M7.4 2.5h7.1L20 8v10.1a3.4 3.4 0 0 1-3.4 3.4H7.4A3.4 3.4 0 0 1 4 18.1V5.9a3.4 3.4 0 0 1 3.4-3.4z" + rr(7.5, 11, 7, 1.8, 0.9) + rr(7.5, 14.6, 4.4, 1.8, 0.9))}
    <g className={m("rot")}><circle cx="17.6" cy="17.8" r="5" fill={AC} /><path d="M17.6 15.2v5.2M15 17.8h5.2" stroke={ON} strokeWidth="1.7" strokeLinecap="round" /></g>
  </>),
  folder: (<>
    <path d="M3 7.6A2.6 2.6 0 0 1 5.6 5h3.6c.6 0 1.2.3 1.6.8l1 1.2h6.6A2.6 2.6 0 0 1 21 9.6v8a2.6 2.6 0 0 1-2.6 2.6H5.6A2.6 2.6 0 0 1 3 17.6z" />
    <path className={m("lift")} d={rr(6.4, 9.6, 11.2, 2.4, 1.2)} fill={AC} />
  </>),
  chat: (<g className={m("hop")}>{E("M6.6 3.6h10.8a3.6 3.6 0 0 1 3.6 3.6v6.4a3.6 3.6 0 0 1-3.6 3.6H12l-4.2 3.6c-.6.5-1.5.1-1.5-.7v-2.9h-.2A3.6 3.6 0 0 1 3 13.6V7.2a3.6 3.6 0 0 1 3.6-3.6z" + ci(8, 10.4, 1.3) + ci(12, 10.4, 1.3) + ci(16, 10.4, 1.3))}</g>),
  camera: (<>
    <path d={rr(2.5, 6, 13.6, 12, 3.6)} />
    <path className={m("hop")} d="M17 10.4 20.4 8c.6-.4 1.1-.2 1.1.5v7c0 .7-.5.9-1.1.5L17 13.6z" fill={AC} />
  </>),
  books: (<>
    <path d={rr(3.5, 5, 4.6, 15.5, 1.5) + rr(9.4, 3, 4.6, 17.5, 1.5)} />
    <g transform="rotate(-9 17.6 12)"><rect className={m("lift")} x="15.3" y="4.5" width="4.6" height="16" rx="1.5" fill={AC} /></g>
  </>),
  bus: (<>
    {E(rr(3, 3.5, 18, 14, 4.2) + rr(5.6, 6.2, 12.8, 4.6, 1.3))}
    <path d={rr(5.6, 16.6, 3.2, 4, 1.2) + rr(15.2, 16.6, 3.2, 4, 1.2)} />
    <g className={m("hop")}><circle cx="7.6" cy="13.6" r="1.4" fill={AC} /><circle cx="16.4" cy="13.6" r="1.4" fill={AC} /></g>
  </>),
  ticket: (<g className={m("tilt")}>{E("M4 8.2A2.2 2.2 0 0 1 6.2 6h11.6A2.2 2.2 0 0 1 20 8.2v2.2a2 2 0 0 0 0 3.6v2.2a2.2 2.2 0 0 1-2.2 2.2H6.2A2.2 2.2 0 0 1 4 16.2V14a2 2 0 0 0 0-3.6z" + rr(14.2, 8.2, 1.8, 2.2, 0.7) + rr(14.2, 11.4, 1.8, 1.9, 0.7) + rr(14.2, 14.4, 1.8, 2.2, 0.7))}</g>),
  case: (<>
    {E(rr(2.5, 7.2, 19, 13.3, 3.6))}
    {E(rr(8, 2.8, 8, 6, 2.3) + rr(10.1, 4.9, 3.8, 3.9, 1))}
    <rect className={m("hop")} x="10.3" y="11.8" width="3.4" height="3.4" rx="1" fill={AC} />
  </>),
  cap: (<>
    <path d="M12 3.4 1.8 8.7 12 14l10.2-5.3z" stroke="currentColor" strokeWidth="1" strokeLinejoin="round" />
    <path d="M6.2 12.2v4c0 1.8 2.6 3.4 5.8 3.4s5.8-1.6 5.8-3.4v-4L12 15.2z" />
    <g className={m("swing2")}><rect x="20.7" y="9" width="1.6" height="6" rx="0.8" fill={AC} /><circle cx="21.5" cy="16.2" r="1.5" fill={AC} /></g>
  </>),
  clock: (<>
    {E(ci(12, 12, 9.5) + ci(12, 12, 7.4))}
    <path d="M12 7.4V12" stroke={AC} strokeWidth="2" strokeLinecap="round" />
    <path className={m("tick")} d="M12 12l3.5 2.1" stroke={AC} strokeWidth="2" strokeLinecap="round" />
  </>),
  sun: (<>
    <circle cx="12" cy="12" r="4.8" fill={AC} />
    <g className={m("spin")}>{[0, 45, 90, 135, 180, 225, 270, 315].map((a) => <rect key={a} x="10.9" y="1.9" width="2.2" height="3.6" rx="1.1" transform={`rotate(${a} 12 12)`} />)}</g>
  </>),
  moon: (<>
    <path className={m("tilt")} d="M20.2 14.4A8.6 8.6 0 0 1 9.6 3.8a8.6 8.6 0 1 0 10.6 10.6z" stroke="currentColor" strokeWidth="1" strokeLinejoin="round" />
    <path className={m("pop")} d="M18 2.8l.7 1.9 1.9.7-1.9.7L18 8l-.7-1.9-1.9-.7 1.9-.7z" fill={AC} />
  </>),
  gift: (<>
    {E(rr(3, 8.4, 18, 4.2, 1.4) + rr(4.5, 12.6, 15, 8.4, 2.4) + rr(10.8, 8.4, 2.4, 12.6, 0))}
    <g className={m("hop")}><path d="M12 8.4C9.4 8.4 7.6 7.4 7.6 5.8s1.4-2.6 2.8-2.1C11.6 4.1 12 5.6 12 8.4zM12 8.4c2.6 0 4.4-1 4.4-2.6s-1.4-2.6-2.8-2.1C12.4 4.1 12 5.6 12 8.4z" fill={AC} /></g>
  </>),
  idcard: (<g className={m("hop")}>{E(rr(2.5, 4.5, 19, 15, 4.2) + ci(8.2, 10.4, 2.1) + "M4.9 16.6c.3-1.8 1.6-2.7 3.3-2.7s3 .9 3.3 2.7z" + rr(13, 9.4, 5.6, 1.7, 0.85) + rr(13, 12.8, 3.8, 1.7, 0.85))}</g>),
  star: (<path className={m("pop")} d={starPts(12, 12.6, 9.2, 4.2)} stroke="currentColor" strokeWidth="2" strokeLinejoin="round" />),
};

/** Where each drawing sits: [x, y, size] of the part of the 24-unit grid shown, found by measuring every icon so its centre and its visual weight match. */
const frame: Record<IconName, [number, number, number]> = {
  bell: [-0.25, 0.15, 24.50],
  book: [-0.07, 0.12, 23.75],
  books: [1.25, 0.78, 22.20],
  box: [0.44, -0.31, 23.12],
  building: [1.25, 1.85, 21.50],
  bus: [0.75, 0.80, 22.50],
  calendar: [0.12, -0.38, 23.75],
  camera: [0.12, 0.12, 23.75],
  cap: [-0.85, -1.75, 26.50],
  case: [0.12, -0.23, 23.75],
  chat: [0.75, 1.06, 22.50],
  check: [0.12, 0.12, 23.75],
  clock: [0.12, 0.12, 23.75],
  coin: [0.12, 0.12, 23.75],
  exam: [0.43, 0.12, 23.75],
  folder: [0.75, 1.35, 22.50],
  form: [-0.19, -0.44, 24.38],
  gear: [-0.25, -0.25, 24.50],
  gift: [0.75, 1.04, 22.50],
  grid: [1.38, 1.38, 21.25],
  home: [0.44, 0.69, 23.12],
  hotel: [1.00, 0.75, 22.50],
  idcard: [0.12, 0.12, 23.75],
  lifebuoy: [0.00, 0.00, 24.00],
  mail: [0.12, 0.12, 23.75],
  medal: [0.38, 0.48, 23.25],
  megaphone: [0.94, 0.31, 24.59],
  moon: [0.79, 0.56, 22.35],
  person: [0.75, 1.25, 22.50],
  quiz: [0.12, 0.12, 23.75],
  request: [0.61, -0.04, 25.38],
  search: [0.24, 0.24, 22.62],
  star: [1.06, 0.78, 21.88],
  sun: [-0.62, -0.62, 25.25],
  ticket: [1.50, 1.70, 21.00],
};

/** One icon, drawn exactly `size` pixels wide so it lines up with the text beside it. `chip` puts it in a soft rounded square (the box is `size * 1.7`), for card and tile headings. */
export function Glyph({ name, size = 24, className = "", chip }: { name: IconName; size?: number; className?: string; chip?: boolean | "dark" }) {
  const [x, y, s] = frame[name];
  const svg = (
    <svg viewBox={`${x} ${y} ${s} ${s}`} width={size} height={size} aria-hidden fill="currentColor" stroke="none" focusable="false" className={`ai shrink-0 ${chip ? "" : className}`}>{art[name]}</svg>
  );
  if (!chip) return svg;
  const box = Math.round(size * 1.7);
  return (
    <span aria-hidden style={{ width: box, height: box }} className={`flex shrink-0 items-center justify-center rounded-2xl ${chip === "dark" ? "bg-night-soft text-white" : "bg-field"} ${className}`}>{svg}</span>
  );
}
