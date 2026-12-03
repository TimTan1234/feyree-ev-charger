import { Activity, Thermometer, Waves } from 'lucide-react'
import type { ChargerState } from '../types'
import { fmt } from '../lib/format'
import { StatCard } from '../components/Card'
import { PowerChart } from '../components/PowerChart'
import { DailyChargeChart } from '../components/DailyChargeChart'

const TEMP_WARN = 60
const TEMP_CRIT = 75
const TEMP_MAX = 85
const BARS = 5

function TempCard({ t }: { t: number | null }) {
  const level = t === null ? 0 : Math.min(1, Math.max(0, t / TEMP_MAX))
  const filled = Math.round(level * BARS)
  const tone = t === null ? 'normal' : t >= TEMP_CRIT ? 'crit' : t >= TEMP_WARN ? 'warn' : 'normal'
  const fill = tone === 'crit' ? 'bg-crit' : tone === 'warn' ? 'bg-warn' : 'bg-accent glow'
  const note = tone === 'crit' ? '⚠ 温度过高' : tone === 'warn' ? '▲ 温度偏高' : '✓ 正常'
  return (
    <section aria-label="桩体温度" className="row-span-2 flex items-center gap-4 rounded-3xl bg-card p-4 ring-1 ring-white/[0.04]">
      <div role="meter" aria-label="桩体温度" aria-valuemin={0} aria-valuemax={TEMP_MAX} aria-valuenow={t ?? 0} aria-valuetext={t === null ? '无数据' : `${t.toFixed(1)} 摄氏度`} className="flex h-28 w-10 flex-col-reverse gap-1.5">
        {Array.from({ length: BARS }, (_, i) => (
          <div key={i} className={`flex-1 rounded-md ${i < filled ? fill : 'bg-accent-dim/70'}`} />
        ))}
      </div>
      <div className="min-w-0">
        <div className="flex items-center gap-1 text-xs text-ink-2"><Thermometer className="size-3.5" aria-hidden />桩体温度</div>
        <div className="text-2xl font-extrabold">{fmt(t, 1)}<span className="ml-0.5 text-sm font-semibold text-ink-2">°C</span></div>
        <div className={`mt-1 text-xs font-semibold ${tone === 'crit' ? 'text-crit-ink' : tone === 'warn' ? 'text-warn' : 'text-good-ink'}`}>{note}</div>
      </div>
    </section>
  )
}

export function MonitorView({ state, history }: { state: ChargerState | null; history: [number, number][] }) {
  return (
    <div className="space-y-4">
      <h1 className="text-center text-2xl font-extrabold tracking-tight">电气监控</h1>
      <div className="grid grid-cols-2 gap-3">
        <TempCard t={state?.temperature_c ?? null} />
        <StatCard icon={<Waves className="size-5" strokeWidth={2.4} />} label="电压" value={fmt(state?.voltage_v, 1)} unit="V" />
        <StatCard icon={<Activity className="size-5" strokeWidth={2.4} />} label="电流" value={fmt(state?.current_a, 1)} unit="A" />
      </div>
      <PowerChart history={history} />
      <DailyChargeChart days={state?.cost?.daily} />
    </div>
  )
}
