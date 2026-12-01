import { useEffect, useState } from 'react'
import { BatteryCharging, CarFront, CircleAlert, CircleCheck, RefreshCw, Route } from 'lucide-react'
import type { ChargerState, VehicleSnapshot } from '../types'
import { api, ApiError } from '../lib/api'
import { fmtAgo, fmtHm, fmtMinutes } from '../lib/format'
import { useToast } from '../lib/toast'
import { IconBadge } from './Card'

const SOURCE_LABEL: Record<string, string> = {
  charging_status: '云端缓存',
  realtime: '实时读取',
  mqtt: '车辆推送',
  mock: '模拟',
}

function useNow(stepMs = 1000) {
  const [now, setNow] = useState(() => Date.now() / 1000)
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now() / 1000), stepMs)
    return () => clearInterval(t)
  }, [stepMs])
  return now
}

/** BYD vehicle: SoC bar with target marker, range, freshness, manual refresh, target-SoC auto-stop. */
export function VehicleCard({ vehicle, charger }: { vehicle: VehicleSnapshot; charger: ChargerState | null }) {
  const toast = useToast()
  const now = useNow()
  const [busy, setBusy] = useState(false)
  const r = vehicle.reading
  const soc = r?.soc ?? null
  const target = vehicle.target_soc
  const cooldown = Math.max(0, Math.ceil(vehicle.refresh_available_at - now))
  const charging = charger?.status === 'charging'
  const autoStopThisPlug = vehicle.auto_stop && now - vehicle.auto_stop.at < 12 * 3600 && charger?.status !== 'idle'

  const refresh = async () => {
    setBusy(true)
    try {
      await api.vehicleRefresh()
    } catch (e) {
      toast(e instanceof ApiError ? e.message : '刷新失败', 'error')
    } finally {
      setBusy(false)
    }
  }
  const setTarget = async (t: number | null) => {
    try {
      await api.vehicleTarget(t)
      toast(t ? `达到 ${t}% 时自动停充` : '已关闭目标电量停充', 'success')
    } catch (e) {
      toast(e instanceof ApiError ? e.message : '设置失败', 'error')
    }
  }

  const pollText = !vehicle.follow_charger
    ? '充电桩为 Mock：车辆不随桩状态轮询、不自动停充，仅手动刷新'
    : vehicle.polling.mode === 'active'
      ? `已插枪 · 每 ${Math.round((vehicle.polling.interval_s ?? 0) / 60) || '<1'} 分钟自动更新${vehicle.polling.next_poll_at ? `（下次 ${fmtHm(vehicle.polling.next_poll_at)}）` : ''}`
      : '未插枪 · 不自动轮询（保护 12V 小电瓶）'
  const eta = charging ? (vehicle.minutes_to_target ?? r?.time_to_full_min ?? null) : null

  return (
    <section aria-label={`${vehicle.name} 车辆状态`} className="rounded-3xl bg-card p-4 ring-1 ring-white/[0.04]">
      <header className="flex items-center gap-3">
        <IconBadge tone={charging ? 'accent' : 'muted'}>
          <CarFront className="size-5" strokeWidth={2.3} />
        </IconBadge>
        <div className="min-w-0 flex-1">
          <h2 className="truncate font-bold">{vehicle.name}</h2>
          <p className="truncate text-xs text-ink-2">
            {r ? `${fmtAgo(r.data_time ?? r.fetched_at, now)}更新 · ${SOURCE_LABEL[r.source] ?? r.source}` : '尚无数据'}
          </p>
        </div>
        <button
          type="button"
          onClick={refresh}
          disabled={cooldown > 0 || busy || vehicle.fetching}
          aria-label={cooldown > 0 ? `刷新电量（${cooldown} 秒后可用）` : '刷新电量'}
          className="flex h-10 items-center gap-1.5 rounded-full bg-card-2 px-3.5 text-xs font-semibold ring-1 ring-white/[0.06] hover:bg-card-3 disabled:opacity-50"
        >
          <RefreshCw className={`size-4 ${busy || vehicle.fetching ? 'animate-spin motion-reduce:animate-none' : ''}`} aria-hidden />
          {cooldown > 0 ? `${cooldown}s` : '刷新'}
        </button>
      </header>

      {/* SoC + range */}
      <div className="mt-4 flex items-end justify-between">
        <div>
          <div className="text-xs text-ink-2">电池电量</div>
          <div className="text-4xl font-extrabold tracking-tight">
            {soc !== null ? Math.round(soc) : '—'}
            <span className="text-lg font-bold text-ink-2">%</span>
          </div>
        </div>
        <div className="text-right">
          <div className="flex items-center justify-end gap-1 text-xs text-ink-2"><Route className="size-3.5" aria-hidden />预估续航</div>
          <div className="text-xl font-bold">
            {r?.range_km != null ? Math.round(r.range_km) : '—'} <span className="text-sm font-semibold text-ink-2">km</span>
          </div>
        </div>
      </div>

      {/* battery bar with target marker */}
      <div className="relative mt-3 pt-4">
        <div
          role="meter"
          aria-label="车辆电量"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={soc ?? 0}
          aria-valuetext={soc !== null ? `${Math.round(soc)}%${target ? `，目标 ${target}%` : ''}` : '未知'}
          className="h-3.5 overflow-hidden rounded-full bg-accent-dim/70"
        >
          <div className={`h-full rounded-full bg-accent transition-[width] duration-700 ${charging ? 'glow' : ''}`} style={{ width: `${soc ?? 0}%` }} />
        </div>
        {target && (
          <div aria-hidden className="absolute top-0 -translate-x-1/2 text-center" style={{ left: `${target}%` }}>
            <div className="text-[10px] font-bold text-ink">{target}%</div>
            <div className="mx-auto h-5 w-0.5 rounded bg-ink" />
          </div>
        )}
      </div>

      <p className="mt-2 flex items-center gap-1.5 text-xs text-ink-2">
        {charging && <BatteryCharging className="size-3.5 text-accent" aria-hidden />}
        {eta != null && soc !== null
          ? `约 ${fmtMinutes(eta)}达到 ${target ?? 100}%`
          : pollText}
      </p>
      {eta != null && <p className="text-xs text-ink-2">{pollText}</p>}

      {vehicle.error && (
        <p role="status" className="mt-2 flex items-start gap-1.5 rounded-xl bg-warn/10 px-3 py-2 text-xs text-warn">
          <CircleAlert className="mt-px size-3.5 shrink-0" aria-hidden />
          <span>{vehicle.error.message}{r ? ' · 显示上次数据' : ''}（充电桩控制不受影响）</span>
        </p>
      )}
      {autoStopThisPlug && vehicle.auto_stop && (
        <p role="status" className="mt-2 flex items-start gap-1.5 rounded-xl bg-accent/10 px-3 py-2 text-xs text-accent">
          <CircleCheck className="mt-px size-3.5 shrink-0" aria-hidden />
          <span>
            {fmtHm(vehicle.auto_stop.at)} 已自动停充：{vehicle.auto_stop.reason}
            {vehicle.override && '。你已手动重新启动，本次插枪期间不再自动停充'}
          </span>
        </p>
      )}

      {/* target SoC */}
      <fieldset className="mt-4">
        <legend className="mb-2 text-xs font-semibold text-ink-2">目标电量自动停充</legend>
        <div className="flex rounded-full bg-card-2 p-1 ring-1 ring-white/[0.05]">
          {[null, ...vehicle.target_choices].map((t) => (
            <label key={t ?? 'off'} className="flex-1 cursor-pointer">
              <input type="radio" name="target_soc" checked={target === t} onChange={() => setTarget(t)} className="peer sr-only" />
              <span className="flex h-9 items-center justify-center rounded-full text-sm font-semibold text-ink-2 transition peer-checked:bg-accent peer-checked:text-accent-ink peer-focus-visible:outline-2 peer-focus-visible:outline-offset-2 peer-focus-visible:outline-accent">
                {t ? `${t}%` : '关闭'}
              </span>
            </label>
          ))}
        </div>
      </fieldset>
    </section>
  )
}
