"use client";
import { ArrowRight, RotateCw } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { mouths, palette, sprites, type Mouth, type Persona } from "./pixel-data";

const NAMES: Record<Persona, string> = { pip: "Pip", sage: "Sage", penny: "Penny" };
const ROLES: Record<Persona, string> = { pip: "Study buddy", sage: "Academics guide", penny: "Fees helper" };

/** One pixel character, drawn as square cells. Same-coloured neighbours in a row are joined, so it stays a handful of shapes. */
export function PixelPal({ persona, mood = "smile", blinking = false, className = "" }: { persona: Persona; mood?: Mouth; blinking?: boolean; className?: string }) {
  const { grid, eyes, blink } = sprites[persona];
  const runs: { x: number; y: number; w: number; c: string }[] = [];
  grid.forEach((row, y) => {
    let x = 0;
    while (x < row.length) {
      const c = row[x];
      let w = 1;
      while (row[x + w] === c) w++;
      if (c !== ".") runs.push({ x, y, w, c });
      x += w;
    }
  });
  const ink = palette.K;
  return (
    <svg viewBox="0 0 20 20" aria-hidden shapeRendering="crispEdges" className={className}>
      {runs.map((r) => <rect key={`${r.x}-${r.y}`} x={r.x} y={r.y} width={r.w} height={1} fill={palette[r.c]} />)}
      {(blinking ? blink : eyes).map(([x, y]) => <rect key={`e${x}-${y}`} x={x} y={y} width={1} height={1} fill={ink} />)}
      {mouths[mood].map(([x, y]) => <rect key={`m${x}-${y}`} x={x} y={y} width={1} height={1} fill={ink} />)}
    </svg>
  );
}

export type Tip = { text: string; href?: string; action?: string };

/**
 * A pixel character that explains the screen in plain words. Each tip comes from the student's own records.
 * Tap the character or "Next tip" to hear another: it types the line out and moves its mouth while it does.
 * With reduced motion the line appears at once. Screen readers get the whole line, not the typing.
 */
export function Buddy({ persona, tips, title, compact }: { persona: Persona; tips: Tip[]; title?: string; compact?: boolean }) {
  const [index, setIndex] = useState(0);
  const [shown, setShown] = useState(tips[0]?.text.length ?? 0);
  const [blinking, setBlinking] = useState(false);
  const [hop, setHop] = useState(0);
  const tip = tips[index];
  const text = tip?.text ?? "";
  const talking = shown < text.length;

  // Type the line out, one letter at a time, whenever a new tip is picked.
  useEffect(() => {
    if (shown >= text.length) return;
    const every = setInterval(() => setShown((n) => Math.min(text.length, n + 1)), 22);
    return () => clearInterval(every);
  }, [shown, text.length]);

  // Blink now and then.
  useEffect(() => {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    let off: ReturnType<typeof setTimeout>;
    let on: ReturnType<typeof setTimeout>;
    const loop = () => {
      on = setTimeout(() => { setBlinking(true); off = setTimeout(() => { setBlinking(false); loop(); }, 140); }, 2600 + Math.random() * 2600);
    };
    loop();
    return () => { clearTimeout(on); clearTimeout(off); };
  }, []);

  if (!tip) return null;
  const next = () => {
    const to = (index + 1) % tips.length;
    setIndex(to);
    setHop((n) => n + 1);
    setShown(window.matchMedia("(prefers-reduced-motion: reduce)").matches ? tips[to].text.length : 0);
  };
  const size = compact ? "size-20" : "size-20 sm:size-28";

  return (
    <section aria-label={`${NAMES[persona]}, ${ROLES[persona].toLowerCase()}`} className="soft flex flex-wrap items-start gap-x-4 gap-y-4 rounded-xl bg-card p-4 motion-safe:animate-rise sm:items-center sm:gap-x-5 sm:p-5">
      <button type="button" onClick={next} aria-label={`Hear another tip from ${NAMES[persona]}`}
        className={`group relative flex ${size} shrink-0 items-end justify-center overflow-hidden rounded-xl bg-[#dbe8ff] pb-0 ring-1 ring-line`}>
        <span key={hop} className={`block size-[88%] origin-bottom ${hop ? "motion-safe:animate-hop" : "motion-safe:animate-bob"} motion-safe:group-hover:animate-hop`}>
          <PixelPal persona={persona} mood={talking ? (shown % 4 < 2 ? "open" : "smile") : "smile"} blinking={blinking} className="size-full" />
        </span>
        <span aria-hidden className="absolute inset-x-0 bottom-0 h-1.5 bg-[#1d4ed8]" />
      </button>

      <div className="min-w-0 flex-1 basis-48 sm:basis-60">
        <p className="mb-1 flex flex-wrap items-center gap-x-2 text-sm text-muted">
          <span className="font-semibold text-ink">{title ?? NAMES[persona]}</span>
          <span>{ROLES[persona]} · tip {index + 1} of {tips.length}</span>
        </p>
        <div className="relative rounded-lg bg-field px-4 py-3">
          <span aria-hidden className="absolute top-6 -left-1.5 hidden size-3 rotate-45 bg-field max-sm:hidden sm:block" />
          <p className="sr-only" aria-live="polite">{text}</p>
          <p aria-hidden className="text-base">{text.slice(0, shown)}<span className={talking ? "ml-0.5 inline-block h-4 w-1.5 translate-y-0.5 bg-ink" : "hidden"} /></p>
        </div>
        <div className="mt-3 flex flex-wrap items-center gap-3">
          {tips.length > 1 && (
            <button type="button" onClick={next} className="inline-flex min-h-11 items-center gap-2 rounded-full border border-edge px-4 text-sm font-semibold hover:bg-surface">
              <RotateCw size={16} aria-hidden />Next tip
            </button>
          )}
          {tip.href && (
            <Link href={tip.href} className="inline-flex min-h-11 items-center gap-2 rounded-full bg-blue px-4 text-sm font-semibold text-on-blue hover:bg-blue-deep">
              {tip.action ?? "Open"}<ArrowRight size={16} aria-hidden />
            </Link>
          )}
        </div>
      </div>
    </section>
  );
}
