import type { ReactNode } from "react";

const SEGMENTS = 20;
const tick = (n: number) => (Number.isInteger(n) ? String(n) : n.toFixed(1));

/**
 * A segmented meter: twenty upright bars, the first ones filled and the last few filled ones fading out, the rest a pale track.
 * A scale (0 to the maximum, in quarters) sits above, lined up with the bars. The bars rise one after another when it appears.
 * An optional dashed line marks a minimum. `compact` drops the scale and shrinks the bars, for use inside a list row.
 * It is a picture of one number, so it is one labelled image; the number itself is written next to it.
 */
export function SegMeter({ value, max = 100, label, minimum, fill = "bg-chart", compact, delay = 0 }: { value: number; max?: number; label: string; minimum?: number; fill?: string; compact?: boolean; delay?: number }) {
  const on = Math.max(0, Math.min(SEGMENTS, Math.round((value / max) * SEGMENTS)));
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((q) => tick(q * max));
  const grid = { gridTemplateColumns: `repeat(${SEGMENTS}, minmax(0, 1fr))`, columnGap: compact ? 2 : 4 };
  return (
    <div role="img" aria-label={label}>
      {!compact && (
        <div aria-hidden className="mb-3 grid text-sm text-muted tabular-nums" style={grid}>
          {ticks.map((t, k) => (k < 4
            ? <span key={k} className="whitespace-nowrap" style={{ gridColumn: 1 + k * (SEGMENTS / 4) }}>{t}</span>
            : <span key={k} className="justify-self-end whitespace-nowrap" style={{ gridColumn: SEGMENTS }}>{t}</span>))}
        </div>
      )}
      <div aria-hidden className={`relative grid ${compact ? "h-3" : "h-16"}`} style={grid}>
        {Array.from({ length: SEGMENTS }, (_, i) => {
          const tail = on - 1 - i; // 0 for the last filled bar
          const fade = tail >= 4 ? 1 : 1 - (4 - tail) * 0.17;
          return (
            <span key={i} className={`relative overflow-hidden bg-chart-rest ${compact ? "rounded-[3px]" : "rounded-[6px]"}`}>
              {i < on && <span className={`absolute inset-0 origin-bottom ${fill} motion-safe:animate-seg`} style={{ opacity: fade, animationDelay: `${delay + i * 40}ms` }} />}
            </span>
          );
        })}
        {minimum !== undefined && <span className={`absolute border-l-2 border-dashed border-ink ${compact ? "-inset-y-1" : "-inset-y-2"}`} style={{ left: `${(minimum / max) * 100}%` }} />}
      </div>
    </div>
  );
}

/** A metric the way the meter reads best: the meter, the big number, then what it means in a line or two. */
export function Metric({ title, figure, unit, caption, meter, aside }: { title?: ReactNode; figure: ReactNode; unit?: ReactNode; caption?: ReactNode; meter: ReactNode; aside?: ReactNode }) {
  return (
    <div className="flex h-full flex-col gap-5">
      {(title || aside) && <div className="flex items-center justify-between gap-3"><p className="min-w-0 font-semibold">{title}</p>{aside}</div>}
      {meter}
      <div className="mt-auto">
        <p className="text-4xl leading-none font-light tracking-tight tabular-nums">{figure}{unit && <span className="ml-1 text-2xl text-muted">{unit}</span>}</p>
        {caption && <p className="mt-2 text-muted">{caption}</p>}
      </div>
    </div>
  );
}

/** A measure with its own bar and a figure: the course progress bar on a course page. */
export function GlassBar({ percent, label, minimum, fill = "bg-chart", compact }: { percent: number; label: string; minimum?: number; fill?: string; compact?: boolean }) {
  return <SegMeter value={Math.max(0, Math.min(100, percent))} label={label} minimum={minimum} fill={fill} compact={compact} />;
}
