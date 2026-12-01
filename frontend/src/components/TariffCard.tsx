import { Moon, Sun } from 'lucide-react'
import type { AppConfig, ChargerState } from '../types'
import { api, ApiError } from '../lib/api'
import { PERIOD_LABEL, TIER_LABEL, fmtHm } from '../lib/format'
import { useToast } from '../lib/toast'
import { Card } from './Card'

const toMin = (hhmm: string) => {
  const [h, m] = hhmm.split(':').map(Number)
  return h * 60 + m
}

/** Wall-clock minutes + weekday (0 = Mon) in the tariff's timezone. */
function nowIn(tz: string) {
  const parts = new Intl.DateTimeFormat('en-GB', { timeZone: tz, hour: '2-digit', minute: '2-digit', weekday: 'short', hourCycle: 'h23' }).formatToParts(new Date())
  const get = (t: string) => parts.find((p) => p.type === t)?.value ?? ''
  const weekday = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'].indexOf(get('weekday'))
  return { minutes: Number(get('hour')) * 60 + Number(get('minute')), weekday }
}

/** TNB ToU tariff: today's 24 h strip (thin segmented bar), rates, and "wait for off-peak". */
export function TariffCard({ state, config, online }: { state: ChargerState | null; config: AppConfig | null; online: boolean }) {
  const toast = useToast()
  const t = config?.tariff
  const cost = state?.cost
  if (!t?.enabled) return null

  const tou = t.mode === 'tou'
  const { minutes, weekday } = nowIn(t.timezone)
  const ps = toMin(t.peak_start)
  const pe = toMin(t.peak_end)
  const inPeakWindow = minutes >= ps && minutes < pe
  // today has a peak window unless it's a weekend — or a public holiday (backend says off-peak inside the window)
  const peakToday = tou && t.peak_weekdays.includes(weekday) && !(inPeakWindow && cost?.period === 'offpeak')
  const parts = peakToday
    ? [
        { from: 0, to: ps, p: 'offpeak' },
        { from: ps, to: pe, p: 'peak' },
        { from: pe, to: 1440, p: 'offpeak' },
      ]
    : [{ from: 0, to: 1440, p: tou ? 'offpeak' : 'flat' }]
  const rates = t.total_rate_sen
  const extra = Object.values(t.additional_sen_per_kwh).reduce((a, b) => a + b, 0)
  const ticks = peakToday ? [0, ps, pe] : [0, 720, 1440]

  const waitForOffpeak = async () => {
    if (!cost?.next_change_at) return
    const mins = Math.max(1, Math.ceil((cost.next_change_at * 1000 - Date.now()) / 60000))
    try {
      await api.schedule(mins)
      toast(`已预约 ${fmtHm(cost.next_change_at)}（Off-Peak）开始充电`, 'success')
    } catch (e) {
      toast(e instanceof ApiError ? e.message : '预约失败', 'error')
    }
  }

  return (
    <Card title={`TNB 电价 · ${tou ? 'ToU' : '统一电价'}`} aside={<span className="text-xs text-ink-2">{TIER_LABEL[t.tier] ?? t.tier}</span>}>
      {/* today's strip */}
      <div className="relative pt-5">
        <div
          role="img"
          aria-label={peakToday ? `今天 ${t.peak_start}–${t.peak_end} 为 Peak，其余时间 Off-Peak` : '今天全天 Off-Peak'}
          className="flex h-2.5 gap-0.5"
        >
          {parts.map((s, i) => (
            <div
              key={i}
              className={`h-full first:rounded-l-full last:rounded-r-full ${s.p === 'peak' ? 'bg-warn' : 'bg-accent'}`}
              style={{ width: `${((s.to - s.from) / 1440) * 100}%` }}
            />
          ))}
        </div>
        <div aria-hidden className="absolute top-0 -translate-x-1/2 text-[10px] font-bold text-ink" style={{ left: `${(minutes / 1440) * 100}%` }}>
          现在
          <div className="mx-auto mt-0.5 h-4 w-0.5 rounded bg-ink" />
        </div>
        <div aria-hidden className="tnum relative mt-1.5 h-4 text-[10px] text-ink-2">
          {ticks.map((m, i) => (
            <span key={m} className={`absolute ${i === 0 ? '' : m === 1440 ? '-translate-x-full' : '-translate-x-1/2'}`} style={{ left: `${(m / 1440) * 100}%` }}>
              {String(Math.floor(m / 60)).padStart(2, '0')}:{String(m % 60).padStart(2, '0')}
            </span>
          ))}
        </div>
      </div>

      {/* legend + rates */}
      <ul className="mt-3 space-y-2 text-sm">
        {(tou ? (['offpeak', 'peak'] as const) : (['flat'] as const)).map((p) => (
          <li key={p} className="flex items-center justify-between gap-2">
            <span className="flex items-center gap-2">
              {p === 'peak' ? <Sun className="size-4 text-warn" aria-hidden /> : <Moon className="size-4 text-accent" aria-hidden />}
              <span className="font-semibold">{PERIOD_LABEL[p]}</span>
              {p === 'peak' && <span className="text-xs text-ink-2">工作日 {t.peak_start}–{t.peak_end}</span>}
              {p === 'offpeak' && <span className="text-xs text-ink-2">其余时间 · 周末 · 公假</span>}
            </span>
            <span className="tnum text-right">
              <span className="font-bold">{rates[p]?.toFixed(2)}</span>
              <span className="text-xs text-ink-2"> sen/kWh</span>
            </span>
          </li>
        ))}
      </ul>
      <p className="mt-2 text-[11px] leading-relaxed text-ink-2">
        = 能源费 {tou ? `${t.energy_rate_sen.offpeak} / ${t.energy_rate_sen.peak}` : t.energy_rate_sen.flat} sen
        {extra > 0 && ` + 容量/网络 ${extra.toFixed(2)} sen`}
        {t.afa_sen !== 0 && ` ${t.afa_sen > 0 ? '+' : '−'} AFA ${Math.abs(t.afa_sen).toFixed(2)} sen（${t.afa_month}）`}
        {t.tax_percent > 0 && ` + 税 ${t.tax_percent}%`}。可在 config/tariff.yaml 调整。
      </p>

      {tou && cost?.period === 'peak' && cost.next_change_at && !state?.schedule.active && state?.status !== 'charging' && (
        <button
          type="button"
          disabled={!online || !state?.connected}
          onClick={waitForOffpeak}
          className="mt-3 flex h-12 w-full items-center justify-center gap-2 rounded-2xl bg-accent text-sm font-bold text-accent-ink glow disabled:opacity-40"
        >
          <Moon className="size-4" aria-hidden /> 等到 Off-Peak（{fmtHm(cost.next_change_at)}）再开始充电
        </button>
      )}
    </Card>
  )
}
