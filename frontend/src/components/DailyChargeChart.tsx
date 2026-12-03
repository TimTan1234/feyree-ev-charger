import { useState } from 'react'
import type { DailyCharge } from '../types'
import { Card } from './Card'

const dateLabel = (date: string) => date.slice(5).replace('-', '/')
const energyLabel = (kwh: number | null) => kwh === null ? '—' : `${kwh.toFixed(2)} kWh`
const costLabel = (day: DailyCharge) => day.cost === null ? '—' : `${day.currency} ${day.cost.toFixed(2)}`

export function DailyChargeChart({ days }: { days?: DailyCharge[] }) {
  const [week, setWeek] = useState(0)
  const [metric, setMetric] = useState<'kwh' | 'cost'>('kwh')
  const [selected, setSelected] = useState<string>()
  const end = (days?.length ?? 0) - week * 7
  const visible = days?.slice(Math.max(0, end - 7), end) ?? []
  const active = visible.find((day) => day.date === selected) ?? visible.at(-1)
  const values = visible.map((day) => day[metric] ?? 0)
  const currencies = new Set(visible.filter((day) => day.cost && day.kwh).map((day) => day.currency))
  const mixedCurrency = metric === 'cost' && currencies.size > 1
  const min = Math.min(0, ...values)
  const range = Math.max(0, ...values) - min || 1
  const position = (value: number) => (value - min) / range * 100

  return (
    <Card title="每日充电" aside={active && (
      <select
        aria-label="图表指标"
        className="min-h-10 rounded-xl bg-card-2 px-3 text-sm text-ink"
        value={metric}
        onChange={(event) => setMetric(event.target.value === 'cost' ? 'cost' : 'kwh')}
      >
        <option value="kwh">充电量</option>
        <option value="cost">预估费用</option>
      </select>
    )}>
      {!active ? <p className="text-sm text-ink-2">暂无每日充电记录。</p> : (
        <>
          <div className="mb-4 flex flex-wrap items-center justify-between gap-2 border-b border-line pb-3">
            <time dateTime={active.date} className="text-xs text-ink-2">{active.date}</time>
            <div className="tnum flex flex-wrap items-baseline gap-3">
              <span className="text-lg font-extrabold">{energyLabel(active.kwh)}</span>
              <span className="text-sm font-semibold text-ink-2">{costLabel(active)}</span>
            </div>
          </div>
          {mixedCurrency ? <p className="text-sm text-ink-2">这段期间使用了不同币种，请查看明细。</p> : (
            <div className="grid grid-cols-7 gap-1" role="group" aria-label={metric === 'kwh' ? '每日充电量' : '每日预估费用'}>
              {visible.map((day) => {
                const value = day[metric]
                const height = Math.abs(value ?? 0) / range * 100
                const current = day === active
                return (
                  <button
                    key={day.date}
                    type="button"
                    aria-pressed={current}
                    aria-label={`${dateLabel(day.date)}，充电量 ${energyLabel(day.kwh)}，预估费用 ${costLabel(day)}`}
                    onClick={() => setSelected(day.date)}
                    className={`flex min-w-0 flex-col items-center rounded-xl px-1 py-1.5 text-[11px] hover:bg-card-2 ${current ? 'bg-card-2 font-bold text-ink' : 'text-ink-2'}`}
                  >
                    <span aria-hidden className="relative mb-2 block h-24 w-full">
                      <span className="absolute inset-x-0 border-t border-axis" style={{ bottom: `${position(0)}%` }} />
                      {value !== null && (
                        <span
                          className={`absolute inset-x-[18%] min-h-0.5 rounded-sm ${current ? 'bg-accent' : 'bg-accent-2/70'}`}
                          style={{ bottom: `${position(Math.min(0, value))}%`, height: `${height}%` }}
                        />
                      )}
                    </span>
                    {dateLabel(day.date)}
                  </button>
                )
              })}
            </div>
          )}
          <div className="mt-2 flex items-center justify-between gap-2 text-xs">
            <button type="button" disabled={end <= 7} onClick={() => setWeek(week + 1)} className="min-h-11 px-1 text-ink hover:text-accent disabled:text-ink-2/50">前 7 天</button>
            <span className="text-ink-2">{dateLabel(visible[0].date)}–{dateLabel(visible[visible.length - 1].date)}</span>
            <button type="button" disabled={week === 0} onClick={() => setWeek(week - 1)} className="min-h-11 px-1 text-ink hover:text-accent disabled:text-ink-2/50">后 7 天</button>
          </div>
          <details className="border-t border-line pt-1 text-xs text-ink-2">
            <summary className="min-h-11 cursor-pointer py-3">每日明细</summary>
            <table className="tnum w-full text-start">
              <caption className="sr-only">每日充电量与预估费用</caption>
              <thead>
                <tr>
                  <th scope="col" className="text-left">日期</th>
                  <th scope="col" className="text-right">充电量</th>
                  <th scope="col" className="text-right">预估费用</th>
                </tr>
              </thead>
              <tbody>
                {visible.map((day) => (
                  <tr key={day.date} className="border-b border-line">
                    <th scope="row" className="py-2 text-left font-normal">{dateLabel(day.date)}</th>
                    <td className="text-right">{energyLabel(day.kwh)}</td>
                    <td className="text-right">{costLabel(day)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="mt-2">— 表示无记录或无法计算费用。</p>
          </details>
        </>
      )}
    </Card>
  )
}
