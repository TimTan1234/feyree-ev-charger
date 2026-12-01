import type { ChargerStatus } from '../types'

/**
 * Original top-down car illustration on glowing rings.
 * Colors follow the charger status: mint while charging, red on fault, muted when offline.
 */
export function HeroCar({ status }: { status: ChargerStatus }) {
  const charging = status === 'charging'
  const fault = status === 'fault'
  const dim = status === 'offline' || status === 'unknown'
  const plugged = !['idle', 'offline', 'unknown'].includes(status)
  const ring = fault ? '#dc3c3d' : dim ? '#3b423e' : '#46e08c'

  return (
    <div className="relative mx-auto aspect-[16/10] w-full max-w-sm" aria-hidden>
      <svg viewBox="0 0 320 200" className="h-full w-full overflow-visible">
        <defs>
          <radialGradient id="hero-glow" cx="50%" cy="55%" r="55%">
            <stop offset="0%" stopColor={ring} stopOpacity={charging ? 0.32 : 0.14} />
            <stop offset="70%" stopColor={ring} stopOpacity="0" />
          </radialGradient>
          <linearGradient id="car-body" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#f4f6f5" />
            <stop offset="100%" stopColor="#c9cfcb" />
          </linearGradient>
          <linearGradient id="car-glass" x1="0" y1="0" x2="1" y2="0">
            <stop offset="0%" stopColor="#141816" />
            <stop offset="100%" stopColor="#2a312d" />
          </linearGradient>
          <filter id="car-shadow" x="-20%" y="-20%" width="140%" height="160%">
            <feDropShadow dx="0" dy="6" stdDeviation="7" floodColor="#000" floodOpacity="0.6" />
          </filter>
        </defs>

        {/* glow + rings */}
        <ellipse cx="160" cy="104" rx="160" ry="104" fill="url(#hero-glow)" />
        <circle cx="160" cy="104" r="88" fill="none" stroke={ring} strokeOpacity="0.18" strokeWidth="1.5" />
        <circle cx="160" cy="104" r="66" fill="none" stroke={ring} strokeOpacity="0.28" strokeWidth="1.5" />
        {charging && (
          <>
            <circle className="ring-out" cx="160" cy="104" r="88" fill="none" stroke={ring} strokeWidth="2" />
            <circle className="ring-out delay" cx="160" cy="104" r="88" fill="none" stroke={ring} strokeWidth="2" />
          </>
        )}

        {/* charging cable from the left edge to the port */}
        {plugged && (
          <path
            d="M0 150 C 30 150, 40 128, 66 118"
            fill="none"
            stroke={charging ? ring : '#59625c'}
            strokeWidth="3"
            strokeLinecap="round"
            strokeDasharray={charging ? '6 6' : undefined}
            className={charging ? 'flow' : undefined}
            opacity={dim ? 0.4 : 1}
          />
        )}

        {/* car, top view, nose to the right */}
        <g filter="url(#car-shadow)" opacity={dim ? 0.55 : 1}>
          {/* wheels peeking out */}
          {[[92, 58], [92, 140], [214, 58], [214, 140]].map(([x, y]) => (
            <rect key={`${x}-${y}`} x={x} y={y - 6} width="30" height="12" rx="5" fill="#0c0e0d" />
          ))}
          {/* body */}
          <rect x="68" y="56" width="186" height="96" rx="34" fill="url(#car-body)" />
          {/* mirrors */}
          <rect x="172" y="48" width="12" height="9" rx="3" fill="#d7dcd9" />
          <rect x="172" y="151" width="12" height="9" rx="3" fill="#d7dcd9" />
          {/* glass house */}
          <path d="M112 68 H190 Q214 70 220 104 Q214 138 190 140 H112 Q98 138 96 104 Q98 70 112 68 Z" fill="url(#car-glass)" />
          {/* roof */}
          <rect x="118" y="74" width="64" height="60" rx="14" fill="#e3e7e4" />
          <rect x="124" y="80" width="52" height="48" rx="10" fill="#d4d9d6" />
          {/* headlights (front = right) */}
          <rect x="240" y="66" width="8" height="18" rx="4" fill={charging ? ring : '#f6f8f7'} opacity="0.9" />
          <rect x="240" y="124" width="8" height="18" rx="4" fill={charging ? ring : '#f6f8f7'} opacity="0.9" />
          {/* tail lights */}
          <rect x="70" y="70" width="5" height="14" rx="2.5" fill="#b33a3b" />
          <rect x="70" y="124" width="5" height="14" rx="2.5" fill="#b33a3b" />
          {/* charging port */}
          <circle cx="70" cy="117" r="6" fill={plugged ? ring : '#8a938e'} opacity={plugged ? 1 : 0.6} />
          {plugged && <path d="M71 112.5 l-3.2 5 h2.6 l-1.4 4.2 l3.6 -5.4 h-2.6 z" fill="#05210f" />}
        </g>
      </svg>
    </div>
  )
}
