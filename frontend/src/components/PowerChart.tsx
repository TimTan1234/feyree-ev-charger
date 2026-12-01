import { useEffect, useId, useMemo, useRef, useState, type KeyboardEvent, type PointerEvent } from 'react'
import { fmtClock } from '../lib/format'

const H = 180
const M = { top: 34, right: 14, bottom: 22, left: 30 }
const GAP_S = 12 // break the line if samples are further apart (backend/device was down)
const SURFACE = '#161917'
const RANGES = [
  { s: 60, label: '最近 1 分钟' },
  { s: 300, label: '最近 5 分钟' },
  { s: 900, label: '最近 15 分钟' },
]

function niceStep(max: number): number {
  for (const s of [0.5, 1, 2, 2.5, 5, 10]) if (max / s <= 4) return s
  return 10
}

/** Monotone cubic (Fritsch–Carlson) path — smooth but never overshoots the data. */
function smoothPath(pts: [number, number][]): string {
  const n = pts.length
  if (n < 3) return pts.map(([x, y], i) => `${i ? 'L' : 'M'}${x.toFixed(1)},${y.toFixed(1)}`).join('')
  const dx = pts.slice(1).map((p, i) => p[0] - pts[i][0])
  const sl = pts.slice(1).map((p, i) => (p[1] - pts[i][1]) / (dx[i] || 1))
  const m = pts.map((_, i) => (i === 0 ? sl[0] : i === n - 1 ? sl[n - 2] : sl[i - 1] * sl[i] <= 0 ? 0 : (sl[i - 1] + sl[i]) / 2))
  for (let i = 0; i < n - 1; i++) {
    if (sl[i] === 0) {
      m[i] = m[i + 1] = 0
      continue
    }
    const a = m[i] / sl[i]
    const b = m[i + 1] / sl[i]
    const h = a * a + b * b
    if (h > 9) {
      const t = 3 / Math.sqrt(h)
      m[i] = t * a * sl[i]
      m[i + 1] = t * b * sl[i]
    }
  }
  let d = `M${pts[0][0].toFixed(1)},${pts[0][1].toFixed(1)}`
  for (let i = 0; i < n - 1; i++) {
    const [x0, y0] = pts[i]
    const [x1, y1] = pts[i + 1]
    const h = dx[i] / 3
    d += `C${(x0 + h).toFixed(1)},${(y0 + m[i] * h).toFixed(1)} ${(x1 - h).toFixed(1)},${(y1 - m[i + 1] * h).toFixed(1)} ${x1.toFixed(1)},${y1.toFixed(1)}`
  }
  return d
}

/** Real-time power curve (single series → no legend; the card title names it). */
export function PowerChart({ history }: { history: [number, number][] }) {
  const wrap = useRef<HTMLDivElement>(null)
  const gid = useId().replace(/:/g, '')
  const [w, setW] = useState(320)
  const [hover, setHover] = useState<number | null>(null)
  const [range, setRange] = useState(300)

  useEffect(() => {
    const el = wrap.current
    if (!el) return
    const ro = new ResizeObserver(([e]) => setW(Math.max(200, e.contentRect.width)))
    ro.observe(el)
    return () => ro.disconnect()
  }, [])

  const data = useMemo(() => {
    if (!history.length) return history
    const end = history[history.length - 1][0]
    return history.filter(([t]) => t >= end - range)
  }, [history, range])

  const g = useMemo(() => {
    const iw = w - M.left - M.right
    const ih = H - M.top - M.bottom
    const last = data.length ? data[data.length - 1][0] : range
    const x0 = last - range
    const x1 = last
    const maxV = Math.max(1, ...data.map((d) => d[1])) * 1.1
    const step = niceStep(maxV)
    const yMax = Math.ceil(maxV / step) * step
    const x = (t: number) => M.left + ((t - x0) / (x1 - x0 || 1)) * iw
    const y = (v: number) => M.top + ih - (v / yMax) * ih
    const yTicks = Array.from({ length: Math.round(yMax / step) + 1 }, (_, i) => +(i * step).toFixed(2))
    const xTicks = [x0, (x0 + x1) / 2, x1]

    const segs: [number, number][][] = []
    data.forEach((d, i) => {
      if (i === 0 || d[0] - data[i - 1][0] > GAP_S) segs.push([])
      segs[segs.length - 1].push(d)
    })
    const scaled = segs.map((s) => s.map(([t, v]) => [x(t), y(v)] as [number, number]))
    const line = scaled.map(smoothPath).join('')
    const area = scaled
      .filter((s) => s.length > 1)
      .map((s) => smoothPath(s) + `L${s[s.length - 1][0].toFixed(1)},${y(0)}L${s[0][0].toFixed(1)},${y(0)}Z`)
      .join('')
    return { iw, ih, x, y, x0, x1, yTicks, xTicks, line, area }
  }, [data, w, range])

  const nearest = (clientX: number) => {
    const rect = wrap.current!.getBoundingClientRect()
    const t = g.x0 + ((clientX - rect.left - M.left) / g.iw) * (g.x1 - g.x0)
    let best = 0
    for (let i = 1; i < data.length; i++) if (Math.abs(data[i][0] - t) < Math.abs(data[best][0] - t)) best = i
    return best
  }
  const onMove = (e: PointerEvent) => data.length && setHover(nearest(e.clientX))
  const onKey = (e: KeyboardEvent) => {
    if (!data.length) return
    const cur = hover ?? data.length - 1
    if (e.key === 'ArrowLeft') setHover(Math.max(0, cur - 1))
    else if (e.key === 'ArrowRight') setHover(Math.min(data.length - 1, cur + 1))
    else if (e.key === 'Home') setHover(0)
    else if (e.key === 'End') setHover(data.length - 1)
    else if (e.key === 'Escape') setHover(null)
    else return
    e.preventDefault()
  }

  const lastPt = data[data.length - 1]
  const focus = hover !== null ? data[hover] : lastPt
  const pillX = focus ? Math.min(Math.max(g.x(focus[0]), M.left + 34), w - M.right - 34) : 0

  return (
    <section aria-label="实时功率" className="rounded-3xl bg-card p-4 ring-1 ring-white/[0.04]">
      <header className="flex items-start justify-between gap-2">
        <div>
          <h2 className="text-xs font-semibold text-ink-2">实时功率</h2>
          <div className="mt-0.5 text-2xl font-extrabold">
            {lastPt ? lastPt[1].toFixed(2) : '—'} <span className="text-sm font-semibold text-ink-2">kW</span>
          </div>
        </div>
        <select
          name="power_range"
          aria-label="时间范围"
          value={range}
          onChange={(e) => setRange(Number(e.target.value))}
          className="h-9 rounded-xl bg-card-2 px-3 text-xs font-semibold text-ink ring-1 ring-white/[0.06]"
        >
          {RANGES.map((r) => (
            <option key={r.s} value={r.s}>{r.label}</option>
          ))}
        </select>
      </header>

      <div ref={wrap} className="relative mt-1">
        <svg
          width={w}
          height={H}
          role="img"
          aria-label={lastPt ? `实时功率曲线，最新 ${lastPt[1].toFixed(2)} kW。方向键查看历史数据点` : '实时功率曲线，暂无数据'}
          tabIndex={0}
          onPointerMove={onMove}
          onPointerDown={onMove}
          onPointerLeave={() => setHover(null)}
          onKeyDown={onKey}
          onBlur={() => setHover(null)}
          className="block touch-pan-y rounded-xl"
        >
          <defs>
            <linearGradient id={`${gid}-area`} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="var(--color-series)" stopOpacity="0.22" />
              <stop offset="100%" stopColor="var(--color-series)" stopOpacity="0" />
            </linearGradient>
          </defs>

          {g.yTicks.map((v) => (
            <g key={v}>
              <line x1={M.left} x2={w - M.right} y1={g.y(v)} y2={g.y(v)} stroke={v === 0 ? '#3b423e' : '#232825'} strokeWidth={1} shapeRendering="crispEdges" />
              <text x={M.left - 6} y={g.y(v)} dy="0.32em" textAnchor="end" className="tnum fill-ink-2 text-[10px]">{v}</text>
            </g>
          ))}
          {data.length > 0 &&
            g.xTicks.map((t, i) => (
              <text key={i} x={g.x(t)} y={H - 6} textAnchor={i === 0 ? 'start' : i === 2 ? 'end' : 'middle'} className="tnum fill-ink-2 text-[10px]">
                {range < 300 ? fmtClock(t) : fmtClock(t).slice(0, 5)}
              </text>
            ))}

          <path d={g.area} fill={`url(#${gid}-area)`} />
          <path d={g.line} fill="none" stroke="var(--color-series)" strokeWidth={2.5} strokeLinejoin="round" strokeLinecap="round" style={{ filter: 'drop-shadow(0 0 6px rgb(70 224 140 / 0.55))' }} />

          {focus && (
            <>
              <line x1={g.x(focus[0])} x2={g.x(focus[0])} y1={M.top - 6} y2={M.top + g.ih} stroke="#98a29c" strokeOpacity={0.6} strokeWidth={1} shapeRendering="crispEdges" />
              <circle cx={g.x(focus[0])} cy={g.y(focus[1])} r={5} fill="var(--color-series)" stroke={SURFACE} strokeWidth={2} />
              <g transform={`translate(${pillX}, ${M.top - 18})`}>
                <rect x={-34} y={-11} width={68} height={22} rx={11} fill="var(--color-accent)" />
                <text textAnchor="middle" dy="0.35em" className="fill-accent-ink text-[11px] font-bold">{focus[1].toFixed(2)} kW</text>
              </g>
            </>
          )}
          {!data.length && <text x={w / 2} y={H / 2} textAnchor="middle" className="fill-ink-2 text-xs">等待数据…</text>}
        </svg>
        {hover !== null && focus && (
          <div aria-hidden className="tnum pointer-events-none absolute bottom-6 rounded-md bg-card-3 px-1.5 py-0.5 text-[10px] text-ink-2" style={{ left: Math.min(Math.max(g.x(focus[0]) - 28, 0), w - 60) }}>
            {fmtClock(focus[0])}
          </div>
        )}
        <p className="sr-only" aria-live="polite">{hover !== null && focus ? `${fmtClock(focus[0])} ${focus[1].toFixed(2)} 千瓦` : ''}</p>
      </div>

      <details className="mt-1 text-xs text-ink-2">
        <summary className="cursor-pointer select-none">数据表（最近 20 个采样）</summary>
        <table className="tnum mt-2 w-full text-left">
          <thead>
            <tr className="border-b border-line">
              <th className="py-1 font-normal">时间</th>
              <th className="py-1 text-right font-normal">功率 (kW)</th>
            </tr>
          </thead>
          <tbody>
            {data.slice(-20).reverse().map(([t, v]) => (
              <tr key={t} className="border-b border-line/40 text-ink">
                <td className="py-1">{fmtClock(t)}</td>
                <td className="py-1 text-right">{v.toFixed(2)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </section>
  )
}
