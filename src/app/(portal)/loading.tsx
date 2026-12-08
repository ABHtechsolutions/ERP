export default function Loading() {
  return (
    <div role="status">
      <p className="mb-4 text-sm text-muted">Loading…</p>
      <div aria-hidden className="flex flex-col gap-4">
        {["w-1/3", "w-full", "w-2/3", "w-full", "w-1/2"].map((width, i) => <div key={i} className={`h-6 rounded-full bg-line motion-safe:animate-pulse ${width}`} />)}
      </div>
    </div>
  );
}
