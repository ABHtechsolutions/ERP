"use client";
import { useEffect, useState } from "react";

const HOUR = 3_600_000;
const DAY = 24 * HOUR;
const two = (n: number) => String(n).padStart(2, "0");

/** Time left to a deadline, ticking by the second. `start` is the server's clock, so the first render matches on both sides. */
export function Countdown({ due, start, dark }: { due: string; start: number; dark?: boolean }) {
  const [now, setNow] = useState(start);
  useEffect(() => {
    const tick = () => setNow(Date.now());
    const first = setTimeout(tick, 0);
    const every = setInterval(tick, 1000);
    return () => { clearTimeout(first); clearInterval(every); };
  }, []);

  const left = Math.max(0, Date.parse(due) - now);
  const clock = `${two(Math.floor((left % DAY) / HOUR))}:${two(Math.floor((left % HOUR) / 60_000))}:${two(Math.floor((left % 60_000) / 1000))}`;
  return (
    <p data-countdown className="flex flex-wrap items-baseline gap-x-3">
      <span className={`text-3xl font-light tabular-nums`}>{left >= DAY ? `${Math.floor(left / DAY)}d ` : ""}{clock}</span>
      <span className={`text-sm ${dark ? "text-night-muted" : "text-muted"}`}>{left === 0 ? "time is up" : "left"}</span>
    </p>
  );
}
