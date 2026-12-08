// The left-hand side of the sign-in screens: two soft ribbons in the portal's blue and white. Decorative only.
export function AuthArt() {
  return (
    <aside aria-hidden className="relative hidden overflow-hidden bg-surface lg:block">
      <svg viewBox="0 0 720 900" preserveAspectRatio="xMidYMid slice" className="absolute inset-0 size-full motion-safe:animate-drift">
        <defs>
          <linearGradient id="rib-a" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" stopColor="#c9dcff" />
            <stop offset="1" stopColor="#5b8def" />
          </linearGradient>
          <linearGradient id="rib-b" x1="0" y1="1" x2="1" y2="0">
            <stop offset="0" stopColor="#1d4ed8" />
            <stop offset="1" stopColor="#9db9f5" />
          </linearGradient>
          <filter id="soft" filterUnits="userSpaceOnUse" x="-400" y="-400" width="1600" height="1800"><feGaussianBlur stdDeviation="24" /></filter>
        </defs>
        {/* The back ribbon, crossing from the lower left to the upper right */}
        <path d="M-80 700C160 650 420 380 820 150" fill="none" stroke="url(#rib-b)" strokeWidth="170" strokeLinecap="round" />
        <path d="M-80 700C160 650 420 380 820 150" fill="none" stroke="#ffffff" strokeWidth="60" strokeLinecap="round" filter="url(#soft)" opacity="0.35" />
        {/* The front ribbon: a tall S-curve with a soft, deep core */}
        <path d="M380 -100C560 100 560 290 450 480C350 650 300 780 360 1000" fill="none" stroke="url(#rib-a)" strokeWidth="220" strokeLinecap="round" />
        <path d="M380 -100C560 100 560 290 450 480C350 650 300 780 360 1000" fill="none" stroke="#1d4ed8" strokeWidth="120" strokeLinecap="round" filter="url(#soft)" />
        <path d="M380 -100C560 100 560 290 450 480C350 650 300 780 360 1000" fill="none" stroke="#0a1a52" strokeWidth="30" strokeLinecap="round" filter="url(#soft)" opacity="0.5" />
      </svg>
    </aside>
  );
}
