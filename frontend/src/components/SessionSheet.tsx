import { useState } from 'react'
import type { AppConfig, ChargerState, TariffPeriod } from '../types'
import { api, ApiError } from '../lib/api'
import { PERIOD_LABEL, fmt, fmtHm, fmtMoney } from '../lib/format'
import { useToast } from '../lib/toast'
import { SlideToConfirm } from './SlideToConfirm'

function PeriodChip({ period }: { period: TariffPeriod }) {
  const peak = period === 'peak'
  return (
    <span className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-bold ${peak ? 'bg-warn/15 text-warn' : 'bg-accent/15 text-accent'}`}>
      <span aria-hidden>{peak ? '▲' : '●'}</span>
      {PERIOD_LABEL[period]}
    </span>
  )
}

/** Bottom-sheet style summary (energy, ToU split, cost) + the start/stop slider. */
export function SessionSheet({ state, config, online }: { state: ChargerState | null; config: AppConfig | null; online: boolean }) {
  const toast = useToast()
  const [busy, setBusy] = useState(false)
  const status = state?.status ?? 'unknown'
  const isCharging = status === 'charging' || status === 'paused'
  const canControl = online && !!state?.connected && status !== 'offline'
  const cost = state?.cost
  const cur = cost?.currency ?? 'RM'
  const periods = (['peak', 'offpeak', 'flat'] as TariffPeriod[]).filter((p) => cost?.session.by_period[p])

  const run = async (fn: () => Promise<{ result: string }>, ok: string) => {
    setBusy(true)
    try {
      const r = await fn()
      toast(r.result === 'ignored_duplicate' ? '重复指令已忽略' : ok, 'success')
    } catch (e) {
      toast(e instanceof ApiError ? e.message : '请求失败', 'error')
    } finally {
      setBusy(false)
    }
  }

  const hint = !canControl
    ? '设备未连接，暂不可操作'
    : status === 'fault'
      ? '设备故障中，请先排查'
      : status === 'idle'
        ? '未检测到插枪，启动指令可能被设备忽略'
        : status === 'stopped'
          ? '已手动停止 / 停用，滑动可重新启动'
          : status === 'waiting'
            ? '设备在等待（预约 / 刷卡 / 车辆请求），滑动可立即启动'
            : `为保护继电器，${config?.debounce_seconds ?? 5} 秒内不可反复启停`

  return (
    <section aria-label="本次充电" className="rounded-t-4xl rounded-b-3xl bg-card px-5 pb-5 pt-3 ring-1 ring-white/[0.04]">
      <div aria-hidden className="mx-auto mb-4 h-1 w-10 rounded-full bg-card-3" />

      {cost?.enabled && (
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2 rounded-2xl bg-card-2 px-3 py-2 text-xs">
          <span className="flex items-center gap-2">
            当前 <PeriodChip period={cost.period} />
            <span className="tnum font-semibold text-ink">{cost.rate_sen.toFixed(2)} sen/kWh</span>
          </span>
          {cost.next_change_at && cost.next_period && (
            <span className="text-ink-2">{fmtHm(cost.next_change_at)} 转 {PERIOD_LABEL[cost.next_period]}</span>
          )}
        </div>
      )}

      <dl className="space-y-2.5 text-sm">
        <div className="flex justify-between">
          <dt className="text-ink-2">本次电量</dt>
          <dd className="tnum font-semibold">{fmt(state?.session_energy_kwh, 2)} kWh</dd>
        </div>
        {cost?.enabled &&
          periods.map((p) => {
            const b = cost.session.by_period[p]!
            return (
              <div key={p} className="flex items-center justify-between">
                <dt className="flex items-center gap-2 text-ink-2">
                  <PeriodChip period={p} />
                  <span className="tnum">{b.kwh.toFixed(2)} kWh × {b.rate_sen.toFixed(2)} sen</span>
                </dt>
                <dd className="tnum font-semibold">{fmtMoney(b.cost, cur)}</dd>
              </div>
            )
          })}
        <div className="flex items-baseline justify-between border-t border-line pt-3">
          <dt className="font-semibold">
            本次费用
            {cost?.session.estimated && <span className="ml-1 text-[11px] font-normal text-warn" title="服务启动前已充入的电量按当前时段估算">（含估算）</span>}
          </dt>
          <dd className="text-2xl font-extrabold">{cost?.enabled ? fmtMoney(cost.session.cost, cur) : '—'}</dd>
        </div>
      </dl>

      <div className="mt-5">
        {isCharging ? (
          <SlideToConfirm key="stop" tone="stop" label="滑动停止充电" busy={busy} disabled={!canControl} onConfirm={() => run(api.stop, '已发送停止指令')} />
        ) : (
          <SlideToConfirm key="start" tone="go" label="滑动开始充电" busy={busy} disabled={!canControl || status === 'fault'} onConfirm={() => run(api.start, '已发送启动指令')} />
        )}
        <p className="mt-2 text-center text-xs text-ink-2">{hint}</p>
      </div>
    </section>
  )
}
