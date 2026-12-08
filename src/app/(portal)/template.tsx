// A template remounts on every page change, so each page fades in. Opacity only, so nothing shifts.
export default function Template({ children }: { children: React.ReactNode }) {
  return <div className="motion-safe:animate-fade">{children}</div>;
}
